import time
import random
import networkx as nx
from .models import Router, Packet, MPLSHeader, RouterInterfaceQueue, RSVPTunnel, IMPLICIT_NULL
from .vpn import VRF, MPBGPManager
class Network:
    def __init__(self):
        self.graph=nx.Graph()
        self.routers={}
        self.failed=set()
        self.ldp_messages=0
        self.explicit={}
        self.rsvp_tunnels={}
        self.timeline=[]
        self._te_label=100
        self._rsvp_label=300
        self.bgp_manager=MPBGPManager()
    def add_router(self,name,prefix):
        self.routers[name]=Router(name,prefix)
        self.graph.add_node(name)
    def add_link(self,a,b,cost,capacity=100):
        self.graph.add_edge(a,b,cost=cost,capacity=float(capacity),reserved=0.0)
    def active_graph(self):
        g=nx.Graph()
        g.add_nodes_from(self.graph.nodes)
        for a,b,d in self.graph.edges(data=True):
            if frozenset((a,b)) not in self.failed:
                g.add_edge(a,b,cost=d['cost'],capacity=d.get('capacity',100.0),reserved=d.get('reserved',0.0))
        return g
    def link_available_bw(self,a,b):
        if not self.graph.has_edge(a,b) or frozenset((a,b)) in self.failed:
            return 0.0
        d=self.graph[a][b]
        return max(0.0, float(d.get('capacity',100.0)) - float(d.get('reserved',0.0)))
    def reserve_link_bw(self,a,b,bw):
        if self.graph.has_edge(a,b):
            self.graph[a][b]['reserved'] = round(float(self.graph[a][b].get('reserved',0.0)) + float(bw), 2)
    def release_link_bw(self,a,b,bw):
        if self.graph.has_edge(a,b):
            self.graph[a][b]['reserved'] = max(0.0, round(float(self.graph[a][b].get('reserved',0.0)) - float(bw), 2))
    def cspf(self,src,dst,bandwidth,explicit_hops=None):
        """Constrained Shortest Path First (CSPF) algorithm:
        Prunes links with insufficient available bandwidth or failed state,
        then calculates shortest path using link cost weights.
        """
        bw = float(bandwidth)
        g = self.active_graph()
        if explicit_hops:
            # Validate explicit route object
            path = list(explicit_hops)
            for u, v in zip(path, path[1:]):
                if not g.has_edge(u, v):
                    return None, f"Link {u}-{v} does not exist or is failed"
                avail = g[u][v].get('capacity',100.0) - g[u][v].get('reserved',0.0)
                if avail < bw:
                    return None, f"Link {u}-{v} has insufficient bandwidth ({avail}M available < {bw}M requested)"
            return path, "OK"

        valid_edges = []
        for u, v, d in g.edges(data=True):
            avail = d.get('capacity', 100.0) - d.get('reserved', 0.0)
            if avail >= bw:
                valid_edges.append((u, v))
        
        sub = g.edge_subgraph(valid_edges)
        if not (sub.has_node(src) and sub.has_node(dst)) or not nx.has_path(sub, src, dst):
            return None, f"CSPF: No path with at least {bw}M available bandwidth between {src} and {dst}"
        
        return nx.shortest_path(sub, src, dst, weight='cost'), "OK"

    def signal_rsvp_tunnel(self, tunnel_id, src, dst, bandwidth, ero=None):
        """Simulates RFC 3209 RSVP-TE signaling with downstream PATH and upstream RESV messages."""
        tunnel_id = int(tunnel_id)
        bw = float(bandwidth)
        if tunnel_id in self.rsvp_tunnels:
            return {'success': False, 'error': f"Tunnel ID {tunnel_id} already exists"}
        if src not in self.routers or dst not in self.routers or src == dst:
            return {'success': False, 'error': "Invalid source or destination router"}
        
        path, msg = self.cspf(src, dst, bw, explicit_hops=ero)
        if not path:
            return {'success': False, 'error': msg}

        tunnel = RSVPTunnel(tunnel_id, src, dst, bw, ero=path)
        k = len(path) - 1

        # 1. Downstream PATH message traversal
        for i in range(k):
            u, v = path[i], path[i+1]
            tunnel.messages.append({
                'type': 'PATH',
                'from': u,
                'to': v,
                'tunnel_id': tunnel_id,
                'bandwidth': bw,
                'ero_remaining': path[i+1:],
                'detail': f"PATH: Requesting {bw}M bandwidth reservation along {path[i+1:]}"
            })

        # 2. Upstream RESV message traversal with label allocation and bandwidth reservation
        allocated_in_labels = [None] * (k + 1)
        # Egress router allocates implicit null (3) or delivers
        for i in range(k - 1, 0, -1):
            allocated_in_labels[i] = self._rsvp_label
            self._rsvp_label += 1

        fwd = {}
        for i in range(k):
            u, v = path[i], path[i+1]
            # Reserve link bandwidth
            self.reserve_link_bw(u, v, bw)
            if i == 0:
                out_lbl = allocated_in_labels[1] if k > 1 else None
                fwd[u] = {'action': 'push' if out_lbl is not None else 'ip-forward', 'in': None, 'out': out_lbl, 'nh': v, 'lookup': 'IP'}
                tunnel.labels[u] = fwd[u]
            else:
                out_lbl = allocated_in_labels[i+1]
                fwd[u] = {'action': 'swap' if out_lbl is not None else 'pop', 'in': allocated_in_labels[i], 'out': out_lbl, 'nh': v, 'lookup': 'LABEL'}
                tunnel.labels[u] = fwd[u]
                # Also install into router's LFIB
                if out_lbl is not None:
                    self.routers[u].lfib[allocated_in_labels[i]] = ('swap', out_lbl, v, f"RSVP-{tunnel_id}")
                else:
                    self.routers[u].lfib[allocated_in_labels[i]] = ('pop', None, v, f"RSVP-{tunnel_id}")

        fwd[path[k]] = {'action': 'deliver', 'in': None, 'out': None, 'nh': None, 'lookup': 'IP'}
        tunnel.labels[path[k]] = fwd[path[k]]

        # Record upstream RESV messages
        for i in range(k, 0, -1):
            u, v = path[i], path[i-1]
            lbl = allocated_in_labels[i] if i < k else IMPLICIT_NULL
            tunnel.messages.append({
                'type': 'RESV',
                'from': u,
                'to': v,
                'tunnel_id': tunnel_id,
                'bandwidth': bw,
                'label': lbl,
                'detail': f"RESV: Allocated label {lbl}, reserved {bw}M on link {v}-{u}"
            })

        self.rsvp_tunnels[tunnel_id] = tunnel
        self.explicit[(src, dst)] = {'path': list(path), 'fwd': fwd, 'tunnel_id': tunnel_id, 'type': 'rsvp'}
        return {'success': True, 'tunnel': tunnel.to_dict(), 'path': path}

    def teardown_rsvp_tunnel(self, tunnel_id):
        """Tears down an RSVP tunnel, releasing reserved link bandwidth and cleaning up labels."""
        tunnel_id = int(tunnel_id)
        tunnel = self.rsvp_tunnels.get(tunnel_id)
        if not tunnel:
            return False, f"Tunnel {tunnel_id} not found"
        
        path = tunnel.ero
        for u, v in zip(path, path[1:]):
            self.release_link_bw(u, v, tunnel.bandwidth)
        
        # Remove forwarding LFIB entries
        for r_name, spec in tunnel.labels.items():
            in_lbl = spec.get('in')
            if in_lbl and r_name in self.routers and in_lbl in self.routers[r_name].lfib:
                del self.routers[r_name].lfib[in_lbl]

        key = (tunnel.src, tunnel.dst)
        if key in self.explicit and self.explicit[key].get('tunnel_id') == tunnel_id:
            del self.explicit[key]

        del self.rsvp_tunnels[tunnel_id]
        return True, f"Tunnel {tunnel_id} torn down and bandwidth released"
    def compute_routes(self):
        g=self.active_graph()
        for r in self.routers.values():
            r.routing_table={r.prefix:(None,0)}
            dist,paths=nx.single_source_dijkstra(g,r.name,weight='cost')
            for dest,path in paths.items():
                if dest!=r.name:
                    r.routing_table[self.routers[dest].prefix]=(path[1],dist[dest])
    def run_ldp(self):
        self.ldp_messages=0
        g=self.active_graph()
        for r in self.routers.values():
            r.reset_labels()
        for r in self.routers.values():
            for fec in r.routing_table:
                r.allocate_label(fec,fec==r.prefix)
        for r in self.routers.values():
            for nb in g.neighbors(r.name):
                for fec,label in r.local_labels.items():
                    self.routers[nb].bindings.setdefault(r.name,{})[fec]=label
                    self.ldp_messages+=1
        for r in self.routers.values():
            for fec,(nh,cost) in r.routing_table.items():
                if nh is None:
                    continue
                out=r.bindings.get(nh,{}).get(fec)
                if out is None:
                    continue
                if out==IMPLICIT_NULL:
                    r.ftn[fec]=('none',None,nh)
                    r.lfib[r.local_labels[fec]]=('pop',None,nh,fec)
                else:
                    r.ftn[fec]=('push',out,nh)
                    r.lfib[r.local_labels[fec]]=('swap',out,nh,fec)
    def converge(self):
        start=time.perf_counter()
        self.compute_routes()
        self.run_ldp()
        return {'ldp_messages':self.ldp_messages,'ms':round((time.perf_counter()-start)*1000,3)}
    def _watch(self,watch):
        if not watch or watch[0] not in self.routers or watch[1] not in self.routers or watch[0]==watch[1]:
            names=sorted(self.routers)
            if len(names)<2:
                return {'src':None,'dst':None,'path':None,'cost':None}
            watch=(names[0],names[-1])
        a,b=watch
        r=self.send(a,self.host_ip(b),'mpls',use_te=False)
        if not r['delivered']:
            return {'src':a,'dst':b,'path':None,'cost':None}
        return {'src':a,'dst':b,'path':r['path'],'cost':r['cost']}
    def _drop_broken_te(self):
        gone=[]
        for key,ex in list(self.explicit.items()):
            path=ex['path']
            ok=all(self.graph.has_edge(u,v) and frozenset((u,v)) not in self.failed for u,v in zip(path,path[1:]))
            if not ok:
                gone.append(list(path))
                del self.explicit[key]
        return gone
    def _record(self,action,a,b,stats,before,after,dropped):
        self.timeline.append({
            'action':action,'a':a,'b':b,
            'ldp_messages':stats['ldp_messages'],'ms':stats['ms'],
            'src':before['src'],'dst':before['dst'],
            'before_path':before['path'],'before_cost':before['cost'],
            'after_path':after['path'],'after_cost':after['cost'],
            'dropped_lsps':dropped,
        })
    def fail_link(self,a,b,watch=None):
        before=self._watch(watch)
        self.failed.add(frozenset((a,b)))
        dropped=self._drop_broken_te()
        stats=self.converge()
        after=self._watch(watch)
        self._record('fail',a,b,stats,before,after,dropped)
        return stats
    def restore_link(self,a,b,watch=None):
        before=self._watch(watch)
        self.failed.discard(frozenset((a,b)))
        stats=self.converge()
        after=self._watch(watch)
        self._record('restore',a,b,stats,before,after,[])
        return stats
    def set_explicit(self,path):
        if not isinstance(path,list) or len(path)<2:
            raise ValueError('An explicit path needs at least two routers, like R1-R5-R6-R4')
        if len(path)!=len(set(path)):
            raise ValueError('The explicit path cannot repeat a router')
        for name in path:
            if name not in self.routers:
                raise ValueError('Unknown router '+str(name))
        for u,v in zip(path,path[1:]):
            if not self.graph.has_edge(u,v):
                raise ValueError('No link between %s and %s'%(u,v))
            if frozenset((u,v)) in self.failed:
                raise ValueError('Link %s to %s is failed'% (u,v))
        k=len(path)-1
        in_lab=[None]*(k+1)
        for i in range(k-1,0,-1):
            in_lab[i]=self._te_label
            self._te_label+=1
        fwd={}
        for i in range(k):
            nh=path[i+1]
            if i==0:
                out=in_lab[1] if k>1 else None
                fwd[path[0]]={'action':'push' if out is not None else 'ip-forward','in':None,'out':out,'nh':nh,'lookup':'IP'}
            else:
                out=in_lab[i+1]
                fwd[path[i]]={'action':'swap' if out is not None else 'pop','in':in_lab[i],'out':out,'nh':nh,'lookup':'LABEL'}
        fwd[path[k]]={'action':'deliver','in':None,'out':None,'nh':None,'lookup':'IP'}
        self.explicit[(path[0],path[k])]={'path':list(path),'fwd':fwd}
        return self.explicit[(path[0],path[k])]
    def clear_explicit(self):
        self.explicit.clear()
    def _shim(self,label,ttl,tc=0,s=1):
        if label is None:
            return None
        hdr = MPLSHeader(label=int(label), tc=int(tc), s=1 if s else 0, ttl=int(ttl))
        return hdr.to_dict()
    def _finish(self,delivered,reason,hops,counts,mode,ttl,at,te,shortest):
        path=[h['router'] for h in hops]
        cost=sum(self.graph[a][b]['cost'] for a,b in zip(path,path[1:])) if len(path)>1 else 0
        out={'delivered':delivered,'reason':reason,'expired':reason.startswith('TTL expired'),'mode':mode,'path':path,'cost':cost,'hops':hops,'ip_lookups':counts['ip'],'label_lookups':counts['label'],'dropped_at':at,'ttl_start':ttl,'te':bool(te)}
        if te and shortest:
            out['shortest_path']=shortest['path']
            out['shortest_cost']=shortest['cost']
        return out
    def _send_explicit(self,src,dst_ip,ttl,ex,mode):
        pkt=Packet(src,dst_ip,ttl)
        hops=[]
        counts={'ip':0,'label':0}
        path=ex['path']
        fwd=ex['fwd']
        i=0
        current=path[0]
        def expire(lookup):
            hops.append({'router':current,'action':'ttl-expired','lookup':lookup,'in_label':None,'out_label':None,'next_hop':None,'ttl':0,'shim':None,'tc':0})
            return self._finish(False,'TTL expired at '+current,hops,counts,mode,ttl,current,True,None)
        while True:
            current=path[i]
            spec=fwd[current]
            if spec['lookup']=='LABEL':
                counts['label']+=1
                if pkt.ttl<=1:
                    return expire('LABEL')
                pkt.ttl-=1
                if spec['action']=='swap':
                    pkt.labels=[spec['out']]
                else:
                    pkt.labels=[]
                hops.append({'router':current,'action':spec['action'],'lookup':'LABEL','in_label':spec['in'],'out_label':spec['out'],'next_hop':spec['nh'],'ttl':pkt.ttl,'shim':self._shim(spec['out'],pkt.ttl),'tc':0})
                i+=1
                continue
            counts['ip']+=1
            if spec['action']=='deliver':
                hops.append({'router':current,'action':'deliver','lookup':'IP','in_label':None,'out_label':None,'next_hop':None,'ttl':pkt.ttl,'shim':None,'tc':0})
                done=self._finish(True,'delivered',hops,counts,mode,ttl,None,True,None)
                return done
            if pkt.ttl<=1:
                return expire('IP')
            pkt.ttl-=1
            if spec['action']=='push':
                pkt.labels=[spec['out']]
            hops.append({'router':current,'action':spec['action'],'lookup':'IP','in_label':None,'out_label':spec['out'],'next_hop':spec['nh'],'ttl':pkt.ttl,'shim':self._shim(spec['out'],pkt.ttl),'tc':0})
            i+=1
    def _owner(self,dst_ip):
        best=None
        best_len=-1
        import ipaddress
        addr=ipaddress.ip_address(dst_ip)
        for r in self.routers.values():
            net=ipaddress.ip_network(r.prefix)
            if addr in net and net.prefixlen>best_len:
                best=r.name
                best_len=net.prefixlen
        return best
    def send(self,src,dst_ip,mode='mpls',ttl=64,use_te=False,traffic_class='BEST_EFFORT',exp=None):
        ex=None
        if mode=='mpls' and use_te:
            owner=self._owner(dst_ip)
            ex=self.explicit.get((src,owner)) if owner else None
        if ex:
            shortest=self.send(src,dst_ip,'mpls',ttl,use_te=False,traffic_class=traffic_class,exp=exp)
            out=self._send_explicit(src,dst_ip,ttl,ex,mode)
            out['shortest_path']=shortest['path']
            out['shortest_cost']=shortest['cost']
            out['te']=True
            return out
        pkt=Packet(src,dst_ip,ttl,traffic_class=traffic_class,exp=exp)
        hops=[]
        counts={'ip':0,'label':0}
        current=src
        pkt_exp=pkt.exp
        def result(delivered,reason,at=None):
            return self._finish(delivered,reason,hops,counts,mode,ttl,at,False,None)
        def expire(lookup):
            hops.append({'router':current,'action':'ttl-expired','lookup':lookup,'in_label':None,'out_label':None,'next_hop':None,'ttl':0,'shim':None,'tc':pkt_exp})
            return result(False,'TTL expired at '+current,current)
        while True:
            r=self.routers[current]
            if pkt.labels:
                counts['label']+=1
                top=pkt.labels[-1]
                in_label=top.label if isinstance(top,MPLSHeader) else top
                entry=r.lfib.get(in_label)
                if entry is None:
                    return result(False,'no label entry at '+current,current)
                if pkt.ttl<=1:
                    return expire('LABEL')
                action,out,nh,fec=entry
                pkt.ttl-=1
                if action=='swap':
                    if isinstance(top,MPLSHeader):
                        top.label=out
                        top.ttl=pkt.ttl
                    else:
                        pkt.labels[-1]=out
                else:
                    pkt.pop_label()
                hops.append({'router':current,'action':action,'lookup':'LABEL','in_label':in_label,'out_label':out,'next_hop':nh,'ttl':pkt.ttl,'shim':self._shim(out,pkt.ttl,tc=pkt_exp),'tc':pkt_exp})
                current=nh
                continue
            counts['ip']+=1
            found=r.lookup_ip(dst_ip)
            if found is None:
                return result(False,'no route at '+current,current)
            fec,(nh,c)=found
            if nh is None:
                hops.append({'router':current,'action':'deliver','lookup':'IP','in_label':None,'out_label':None,'next_hop':None,'ttl':pkt.ttl,'shim':None,'tc':pkt_exp})
                return result(True,'delivered')
            if pkt.ttl<=1:
                return expire('IP')
            pkt.ttl-=1
            action='ip-forward'
            out=None
            if mode=='mpls':
                f=r.ftn.get(fec)
                if f and f[0]=='push':
                    pkt.push_label(label=f[1],tc=pkt_exp,ttl=pkt.ttl)
                    action='push'
                    out=f[1]
            hops.append({'router':current,'action':action,'lookup':'IP','in_label':None,'out_label':out,'next_hop':nh,'ttl':pkt.ttl,'shim':self._shim(out,pkt.ttl,tc=pkt_exp),'tc':pkt_exp})
            current=nh
    def traceroute(self,src,dst_ip,mode='mpls',max_ttl=30,use_te=False):
        probes=[]
        for t in range(1,max_ttl+1):
            r=self.send(src,dst_ip,mode,t,use_te=use_te)
            status='reached' if r['delivered'] else ('expired' if r['expired'] else 'failed')
            probes.append({'ttl':t,'status':status,'router':r['dropped_at'] or r['path'][-1],'path':r['path'],'reason':r['reason']})
            if status!='expired':
                break
        return probes
    def host_ip(self,name):
        return self.routers[name].prefix.split('/')[0].rsplit('.',1)[0]+'.5'
    def load_test(self,n,seed=None):
        rng=random.Random(seed if seed is not None else 1)
        names=list(self.routers)
        if len(names)<2:
            raise ValueError('Need at least two routers')
        acc={'packets':0,'delivered':0,'hops':0,'mpls_ip':0,'mpls_label':0,'ip_only':0}
        for _ in range(n):
            a=rng.choice(names)
            b=rng.choice(names)
            while b==a:
                b=rng.choice(names)
            dst=self.host_ip(b)
            ip=self.send(a,dst,'ip',use_te=False)
            m=self.send(a,dst,'mpls',use_te=False)
            acc['packets']+=1
            if ip['delivered'] and m['delivered']:
                acc['delivered']+=1
                acc['hops']+=len(ip['path'])-1
                acc['mpls_ip']+=m['ip_lookups']
                acc['mpls_label']+=m['label_lookups']
                acc['ip_only']+=ip['ip_lookups']
        d=acc['delivered'] or 1
        saved=round(100*(acc['ip_only']-acc['mpls_ip'])/acc['ip_only'],1) if acc['ip_only'] else 0
        return {
            'packets':acc['packets'],'delivered':acc['delivered'],
            'avg_hops':round(acc['hops']/d,2) if acc['delivered'] else 0,
            'avg_mpls_ip':round(acc['mpls_ip']/d,2) if acc['delivered'] else 0,
            'avg_mpls_label':round(acc['mpls_label']/d,2) if acc['delivered'] else 0,
            'avg_ip_only':round(acc['ip_only']/d,2) if acc['delivered'] else 0,
            'ip_replaced_pct':saved,
        }
    def lookup_stats(self):
        groups={}
        unreachable=0
        total={'ip_only':0,'mpls_ip':0,'mpls_label':0}
        names=sorted(self.routers)
        for a in names:
            for b in names:
                if a==b:
                    continue
                dst=self.host_ip(b)
                i=self.send(a,dst,'ip')
                m=self.send(a,dst,'mpls')
                if not (i['delivered'] and m['delivered']):
                    unreachable+=1
                    continue
                g=groups.setdefault(len(i['path'])-1,{'pairs':0,'ip_only':0,'mpls_ip':0,'mpls_label':0})
                g['pairs']+=1
                g['ip_only']+=i['ip_lookups']
                g['mpls_ip']+=m['ip_lookups']
                g['mpls_label']+=m['label_lookups']
                total['ip_only']+=i['ip_lookups']
                total['mpls_ip']+=m['ip_lookups']
                total['mpls_label']+=m['label_lookups']
        rows=[{'hops':h,'pairs':g['pairs'],'ip_only':round(g['ip_only']/g['pairs'],2),'mpls_ip':round(g['mpls_ip']/g['pairs'],2),'mpls_label':round(g['mpls_label']/g['pairs'],2)} for h,g in sorted(groups.items())]
        pairs=sum(g['pairs'] for g in groups.values())
        avg_hops=round(sum(h*g['pairs'] for h,g in groups.items())/pairs,2) if pairs else 0
        saved=round(100*(total['ip_only']-total['mpls_ip'])/total['ip_only'],1) if total['ip_only'] else 0
        return {'rows':rows,'pairs':pairs,'unreachable':unreachable,'avg_hops':avg_hops,'totals':total,'ip_replaced_pct':saved,'routers':len(self.routers),'links':self.active_graph().number_of_edges()}
    def to_dict(self):
        return {
            'nodes':[{'id':n,'prefix':self.routers[n].prefix} for n in self.graph.nodes],
            'edges':[{'from':a,'to':b,'cost':d['cost'],'capacity':d.get('capacity',100.0),'reserved':d.get('reserved',0.0),'available':round(d.get('capacity',100.0)-d.get('reserved',0.0),2),'failed':frozenset((a,b)) in self.failed} for a,b,d in self.graph.edges(data=True)],
            'ldp_messages':self.ldp_messages,
            'te':[{'src':k[0],'dst':k[1],'path':ex['path'],'tunnel_id':ex.get('tunnel_id'),'type':ex.get('type','manual')} for k,ex in self.explicit.items()],
            'rsvp_tunnels':[t.to_dict() for t in self.rsvp_tunnels.values()],
            'timeline':self.timeline,
        }
    def setup_sample_l3vpn(self):
        """Sets up a realistic RFC 4364 BGP/MPLS L3VPN topology with two tenants:
        - Customer RED: Sites at R1 and R4 (using subnet 192.168.1.0/24)
        - Customer BLUE: Sites at R1 and R4 (also using overlapping subnet 192.168.1.0/24)
        """
        if 'R1' not in self.routers or 'R4' not in self.routers:
            return False
        
        self.bgp_manager = MPBGPManager()

        # Customer RED on R1 and R4
        vrf_red_r1 = self.routers['R1'].create_vrf('RED', rd='65000:1', export_rt=['65000:100'], import_rt=['65000:100'])
        vrf_red_r1.add_interface('CE_Red_Site1', '192.168.1.0/24')
        vrf_red_r4 = self.routers['R4'].create_vrf('RED', rd='65000:1', export_rt=['65000:100'], import_rt=['65000:100'])
        vrf_red_r4.add_interface('CE_Red_Site2', '192.168.2.0/24')

        # Customer BLUE on R1 and R4 with identical overlapping subnet
        vrf_blue_r1 = self.routers['R1'].create_vrf('BLUE', rd='65000:2', export_rt=['65000:200'], import_rt=['65000:200'])
        vrf_blue_r1.add_interface('CE_Blue_Site1', '192.168.1.0/24')
        vrf_blue_r4 = self.routers['R4'].create_vrf('BLUE', rd='65000:2', export_rt=['65000:200'], import_rt=['65000:200'])
        vrf_blue_r4.add_interface('CE_Blue_Site2', '192.168.2.0/24')

        # Advertise through MP-BGP
        self.bgp_manager.advertise_vrf_routes('R1', vrf_red_r1, self.routers['R1'].vpn_labels)
        self.bgp_manager.advertise_vrf_routes('R4', vrf_red_r4, self.routers['R4'].vpn_labels)
        self.bgp_manager.advertise_vrf_routes('R1', vrf_blue_r1, self.routers['R1'].vpn_labels)
        self.bgp_manager.advertise_vrf_routes('R4', vrf_blue_r4, self.routers['R4'].vpn_labels)

        # Distribute based on Route Targets (RT)
        self.bgp_manager.distribute_routes(self.routers)
        return True

    def send_vpn(self, src_pe, vrf_name, dst_ip, ttl=64):
        """Sends a customer packet across the MPLS backbone using a 2-level label stack:
        [Outer Transport Label (LDP to Egress PE), Inner VPN Label (Target Customer VRF)]
        """
        vrf_name = vrf_name.upper()
        if src_pe not in self.routers:
            return {'delivered': False, 'reason': f"Unknown PE {src_pe}"}
        pe = self.routers[src_pe]
        if vrf_name not in pe.vrfs:
            return {'delivered': False, 'reason': f"VRF {vrf_name} not configured on {src_pe}"}
        
        vrf = pe.vrfs[vrf_name]
        # VRF route lookup for destination IP
        import ipaddress
        addr = ipaddress.ip_address(dst_ip)
        matched_route = None
        for prefix, entry in vrf.routes.items():
            net = ipaddress.ip_network(prefix)
            if addr in net:
                matched_route = entry
                break
        
        if not matched_route:
            return {'delivered': False, 'reason': f"No route to {dst_ip} in VRF {vrf_name}"}

        egress_pe = matched_route.get('next_hop_pe')
        if not egress_pe:
            # Local delivery on the same PE
            return {
                'delivered': True,
                'path': [src_pe],
                'hops': [{'router': src_pe, 'action': 'local-vrf-deliver', 'vrf': vrf_name, 'labels': []}],
                'cost': 0,
                'mode': 'vpn'
            }

        inner_vpn_label = matched_route['vpn_label']
        # Find outer transport route to egress PE's prefix
        egress_prefix = self.routers[egress_pe].prefix
        fec_entry = pe.routing_table.get(egress_prefix)
        if not fec_entry:
            return {'delivered': False, 'reason': f"No transport route from {src_pe} to egress PE {egress_pe}"}
        
        nh, dist = fec_entry
        outer_transport_label = pe.ftn.get(egress_prefix, ('push', 16, nh))[1]

        # Construct packet with 2-level label stack
        pkt = Packet(src_pe, dst_ip, ttl=ttl)
        # 1. Push Inner VPN Label (Bottom of stack, S=1)
        inner_hdr = pkt.push_label(label=inner_vpn_label, tc=0, ttl=pkt.ttl)
        inner_hdr.s = 1
        # 2. Push Outer Transport Label (Top of stack, S=0)
        outer_hdr = pkt.push_label(label=outer_transport_label, tc=0, ttl=pkt.ttl)
        outer_hdr.s = 0

        hops = []
        current = src_pe
        hops.append({
            'router': current,
            'action': 'vpn-ingress-push-2-labels',
            'vrf': vrf_name,
            'outer_label': outer_transport_label,
            'inner_label': inner_vpn_label,
            'labels': [h.label for h in pkt.labels],
            'next_hop': nh,
            'ttl': pkt.ttl
        })
        current = nh

        # Traverse core LSRs (Core LSRs only inspect top outer label!)
        while True:
            r = self.routers[current]
            pkt.ttl -= 1
            if current == egress_pe:
                # Arrived at Egress PE: Outer transport label has already been popped (via PHP) or is popped here
                # Egress PE pops outer label if present
                if len(pkt.labels) > 1:
                    pkt.pop_label()
                # Inspect inner VPN label
                active_inner = pkt.labels[-1].label if pkt.labels else inner_vpn_label
                vpn_info = r.vpn_labels.get(active_inner)
                pkt.pop_label() # Pop inner label
                hops.append({
                    'router': current,
                    'action': 'vpn-egress-demux-and-deliver',
                    'inner_label': active_inner,
                    'vrf': vpn_info.get('vrf') if vpn_info else vrf_name,
                    'interface': vpn_info.get('interface') if vpn_info else 'CE',
                    'labels': [],
                    'next_hop': None,
                    'ttl': pkt.ttl
                })
                break
            else:
                # Core transit router: Only swaps outer transport label
                top_label = pkt.labels[-1].label
                entry = r.lfib.get(top_label)
                if not entry:
                    # Forward along shortest path if explicit lfib not found
                    fec_e = r.routing_table.get(egress_prefix)
                    if not fec_e:
                        return {'delivered': False, 'reason': f"Transport drop at {current}"}
                    next_r = fec_e[0]
                    next_out = r.ftn.get(egress_prefix, ('swap', top_label, next_r))[1]
                    action = 'swap'
                else:
                    action, next_out, next_r, fec = entry

                if action == 'pop':
                    pkt.pop_label() # Penultimate Hop Popping for outer transport label!
                else:
                    pkt.labels[-1].label = next_out if next_out is not None else top_label

                hops.append({
                    'router': current,
                    'action': f"core-{action}-outer-label",
                    'outer_label': next_out,
                    'inner_label': inner_vpn_label, # Untouched!
                    'labels': [h.label for h in pkt.labels],
                    'next_hop': next_r,
                    'ttl': pkt.ttl
                })
                current = next_r

        path = [h['router'] for h in hops]
        cost = sum(self.graph[a][b]['cost'] for a, b in zip(path, path[1:])) if len(path) > 1 else 0
        return {
            'delivered': True,
            'vrf': vrf_name,
            'dst_ip': dst_ip,
            'path': path,
            'cost': cost,
            'hops': hops,
            'two_label_stack': True,
            'inner_vpn_label': inner_vpn_label,
            'outer_transport_label': outer_transport_label
        }

    def simulate_qos_congestion(self, bottleneck=('R2','R3'), packet_counts=None, buffer_size=8):
        """Simulates interface congestion over a specified link under mixed EXP traffic.
        packet_counts: dict like {'VOICE': 5, 'VIDEO': 5, 'BEST_EFFORT': 10}
        buffer_size: interface queue capacity.
        Returns detailed transmission order, queuing delays, and drop statistics.
        """
        counts = packet_counts or {'VOICE': 4, 'VIDEO': 6, 'BEST_EFFORT': 10}
        q = RouterInterfaceQueue(max_buffer=buffer_size)
        
        # Ingest packets in mixed order
        all_packets = []
        pid = 1
        for tc, n in counts.items():
            for _ in range(n):
                pkt = Packet('R1', '10.0.4.5', traffic_class=tc)
                pkt.id = f"{tc}-{pid}"
                pid += 1
                all_packets.append(pkt)
        
        random.seed(42)
        random.shuffle(all_packets)
        
        enqueued_log = []
        for pkt in all_packets:
            success, reason = q.enqueue(pkt)
            enqueued_log.append({'id': pkt.id, 'tc': pkt.traffic_class, 'exp': pkt.exp, 'success': success, 'reason': reason})
        
        # Service packets with Strict Priority scheduler
        served = []
        order = 1
        while True:
            pkt = q.dequeue()
            if not pkt:
                break
            served.append({
                'order': order,
                'id': getattr(pkt, 'id', 'unknown'),
                'tc': pkt.traffic_class,
                'exp': pkt.exp,
                'priority': 'Strict Priority EF' if pkt.exp==5 else ('AF' if pkt.exp==4 else 'BE')
            })
            order += 1
            
        return {
            'bottleneck': bottleneck,
            'buffer_size': buffer_size,
            'total_offered': len(all_packets),
            'delivered': len(served),
            'dropped': len(q.dropped_packets),
            'dropped_details': [{'id': getattr(d['packet'], 'id', 'pkt'), 'tc': d['packet'].traffic_class, 'exp': d['packet'].exp, 'reason': d['reason']} for d in q.dropped_packets],
            'served_order': served
        }

    def router_info(self,name):
        r=self.routers[name]
        te=[]
        for ex in self.explicit.values():
            spec=ex['fwd'].get(name)
            if spec:
                te.append({'path':' - '.join(ex['path']),'action':spec['action'],'in_label':spec['in'],'out_label':spec['out'],'next_hop':spec['nh']})
        return {'name':name,'prefix':r.prefix,'routing_table':[{'fec':f,'next_hop':e[0],'cost':e[1]} for f,e in sorted(r.routing_table.items())],'lfib':[{'in_label':l,'action':e[0],'out_label':e[1],'next_hop':e[2],'fec':e[3]} for l,e in sorted(r.lfib.items())],'ftn':[{'fec':f,'action':e[0],'label':e[1],'next_hop':e[2]} for f,e in sorted(r.ftn.items())],'local_labels':r.local_labels,'te':te}