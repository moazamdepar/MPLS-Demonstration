import os,sys,random
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from flask import Flask,jsonify,request,send_from_directory,send_file
from engine.topology import build_sample_network,build_random_network
app=Flask(__name__,static_folder='static')
net=build_sample_network()
def parse_ttl(value):
    try:
        t=int(value if value is not None else 64)
    except (TypeError,ValueError):
        raise ValueError('TTL must be a whole number')
    if t<1 or t>255:
        raise ValueError('TTL must be between 1 and 255')
    return t
def dst_ip_of(name):
    return net.routers[name].prefix.split('/')[0].rsplit('.',1)[0]+'.5'
def watch_of(d):
    src,dst=d.get('src'),d.get('dst')
    if src in net.routers and dst in net.routers and src!=dst:
        return (src,dst)
    return None
@app.route('/')
def index():
    return send_from_directory(app.static_folder,'index.html')
@app.route('/download/MPLS-SIMULATOR-features.zip')
def download_project():
    path=os.environ.get('PROJECT_ZIP','/workspace/artifacts/MPLS-SIMULATOR-features.zip')
    if not os.path.isfile(path):
        return jsonify({'error':'zip not found'}),404
    return send_file(path,as_attachment=True,download_name='MPLS-SIMULATOR-features.zip')
@app.route('/api/topology')
def topology():
    return jsonify(net.to_dict())
@app.route('/api/router/<name>')
def router(name):
    if name not in net.routers:
        return jsonify({'error':'unknown router'}),404
    return jsonify(net.router_info(name))
@app.route('/api/generate',methods=['POST'])
def generate():
    global net
    d=request.get_json()
    try:
        n=int(d.get('routers'))
        m=int(d.get('links'))
        raw_seed=d.get('seed')
        if raw_seed in (None, ''):
            seed=random.randint(1,99999)
        else:
            try:
                seed=int(raw_seed)
            except (ValueError, TypeError):
                seed=raw_seed
    except (TypeError,ValueError):
        return jsonify({'error':'Routers, links and seed must be whole numbers'}),400
    try:
        new=build_random_network(n,m,seed)
    except ValueError as e:
        return jsonify({'error':str(e)}),400
    net=new
    return jsonify({'topology':net.to_dict(),'seed':seed})
@app.route('/api/stats')
def stats():
    return jsonify(net.lookup_stats())
@app.route('/api/send',methods=['POST'])
def send():
    d=request.get_json()
    src=d.get('src')
    dst=d.get('dst')
    if src not in net.routers or dst not in net.routers:
        return jsonify({'error':'unknown router'}),400
    try:
        ttl=parse_ttl(d.get('ttl'))
    except ValueError as e:
        return jsonify({'error':str(e)}),400
    ip=dst_ip_of(dst)
    tc = d.get('traffic_class', 'BEST_EFFORT')
    return jsonify({
        'dst_ip': ip,
        'mpls': net.send(src, ip, 'mpls', ttl, use_te=True, traffic_class=tc),
        'ip': net.send(src, ip, 'ip', ttl, traffic_class=tc)
    })
@app.route('/api/traceroute',methods=['POST'])
def traceroute():
    d=request.get_json()
    src=d.get('src')
    dst=d.get('dst')
    mode=d.get('mode','mpls')
    if src not in net.routers or dst not in net.routers or mode not in ('mpls','ip'):
        return jsonify({'error':'unknown router or mode'}),400
    ip=dst_ip_of(dst)
    return jsonify({'dst_ip':ip,'probes':net.traceroute(src,ip,mode,use_te=(mode=='mpls'))})
@app.route('/api/link',methods=['POST'])
def link():
    d=request.get_json()
    a=d.get('a')
    b=d.get('b')
    if not net.graph.has_edge(a,b):
        return jsonify({'error':'no such link'}),400
    w=watch_of(d)
    stats=net.fail_link(a,b,w) if d.get('failed') else net.restore_link(a,b,w)
    return jsonify({'stats':stats,'topology':net.to_dict()})
@app.route('/api/te',methods=['POST'])
def te():
    d=request.get_json() or {}
    if d.get('clear'):
        net.clear_explicit()
        return jsonify({'topology':net.to_dict()})
    raw=d.get('path') or ''
    if isinstance(raw,str):
        path=[p.strip() for p in raw.replace('>', '-').replace(',', '-').split('-') if p.strip()]
    else:
        path=[str(p).strip() for p in raw]
    try:
        net.set_explicit(path)
    except ValueError as e:
        return jsonify({'error':str(e)}),400
    ip=dst_ip_of(path[-1])
    short=net.send(path[0],ip,'mpls',use_te=False)
    forced=net.send(path[0],ip,'mpls',use_te=True)
    return jsonify({'topology':net.to_dict(),'shortest_path':short['path'],'shortest_cost':short['cost'],'forced_path':forced['path'],'forced_cost':forced['cost'],'forced_ok':forced['delivered']})
@app.route('/api/rsvp/tunnels',methods=['GET'])
def rsvp_tunnels():
    return jsonify({'tunnels':[t.to_dict() for t in net.rsvp_tunnels.values()]})
@app.route('/api/rsvp/create',methods=['POST'])
def rsvp_create():
    d=request.get_json() or {}
    tid=d.get('tunnel_id', 101)
    src=d.get('src')
    dst=d.get('dst')
    bw=d.get('bandwidth', 10)
    ero=d.get('ero')
    if isinstance(ero, str) and ero.strip():
        ero=[p.strip() for p in ero.replace('>','-').replace(',','-').split('-') if p.strip()]
    elif not isinstance(ero, list):
        ero=None
    res=net.signal_rsvp_tunnel(tid, src, dst, bw, ero=ero)
    if not res.get('success'):
        return jsonify({'error':res.get('error')}),400
    return jsonify({'result':res, 'topology':net.to_dict()})
@app.route('/api/rsvp/delete',methods=['POST'])
def rsvp_delete():
    d=request.get_json() or {}
    tid=d.get('tunnel_id')
    if tid is None:
        return jsonify({'error':'tunnel_id required'}),400
    ok,msg=net.teardown_rsvp_tunnel(tid)
    if not ok:
        return jsonify({'error':msg}),400
    return jsonify({'message':msg,'topology':net.to_dict()})
@app.route('/api/vpn/vrfs',methods=['GET'])
def vpn_vrfs():
    net.setup_sample_l3vpn()
    vrf_list = []
    for r_name, r in net.routers.items():
        if hasattr(r, 'vrfs') and r.vrfs:
            vrf_list.append({
                'router': r_name,
                'vrfs': [v.to_dict() for v in r.vrfs.values()]
            })
    return jsonify({'routers': vrf_list})
@app.route('/api/vpn/send',methods=['POST'])
def vpn_send():
    d = request.get_json() or {}
    src_pe = d.get('src_pe', 'R1')
    vrf_name = d.get('vrf', 'RED')
    dst_ip = d.get('dst_ip', '192.168.2.5')
    ttl = int(d.get('ttl', 64))
    net.setup_sample_l3vpn()
    res = net.send_vpn(src_pe, vrf_name, dst_ip, ttl=ttl)
    if not res.get('delivered'):
        return jsonify({'error': res.get('reason')}), 400
    return jsonify(res)
@app.route('/api/qos/simulate-congestion',methods=['POST'])
def qos_congestion():
    d = request.get_json() or {}
    counts = d.get('counts')
    buffer_size = int(d.get('buffer_size', 8))
    res = net.simulate_qos_congestion(packet_counts=counts, buffer_size=buffer_size)
    return jsonify(res)
@app.route('/api/load',methods=['POST'])
def load():
    d=request.get_json() or {}
    try:
        n=int(d.get('count') or 40)
    except (TypeError,ValueError):
        return jsonify({'error':'Count must be a whole number'}),400
    if n<1 or n>500:
        return jsonify({'error':'Count must be between 1 and 500'}),400
    return jsonify(net.load_test(n))
@app.route('/api/reset',methods=['POST'])
def reset():
    global net
    net=build_sample_network()
    return jsonify(net.to_dict())
if __name__=='__main__':
    port=int(os.environ.get('PORT','5000'))
    app.run(host='0.0.0.0',port=port,debug=os.environ.get('PORT') is None)
