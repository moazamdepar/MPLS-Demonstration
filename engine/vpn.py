class VRF:
    """Virtual Routing and Forwarding (VRF) instance on a PE router (RFC 4364)."""
    def __init__(self, name: str, rd: str, export_rt: list = None, import_rt: list = None):
        self.name = name.upper()
        self.rd = str(rd)
        self.export_rt = export_rt or []
        self.import_rt = import_rt or []
        self.routes = {}       # prefix -> {'next_hop_pe': str, 'vpn_label': int, 'is_local': bool, 'cost': int}
        self.interfaces = {}   # iface_name -> prefix (e.g. 'CE-Red1' -> '192.168.1.0/24')

    def add_interface(self, iface_name: str, prefix: str):
        self.interfaces[iface_name] = prefix
        self.routes[prefix] = {'next_hop_pe': None, 'vpn_label': None, 'is_local': True, 'cost': 0, 'interface': iface_name}

    def to_dict(self) -> dict:
        return {
            'name': self.name,
            'rd': self.rd,
            'export_rt': self.export_rt,
            'import_rt': self.import_rt,
            'interfaces': self.interfaces,
            'routes': [{'prefix': p, 'next_hop_pe': r['next_hop_pe'], 'vpn_label': r['vpn_label'], 'is_local': r['is_local']} for p, r in self.routes.items()]
        }


class MPBGPManager:
    """Simulates Multi-Protocol BGP (MP-BGP) control plane distributing VPN-IPv4 routes."""
    def __init__(self):
        self.advertisements = []  # list of advertised VPN-IPv4 NLRI updates
        self.next_vpn_label = 2000

    def allocate_vpn_label(self) -> int:
        lbl = self.next_vpn_label
        self.next_vpn_label += 1
        return lbl

    def advertise_vrf_routes(self, pe_name: str, vrf: VRF, router_vpn_table: dict):
        """Advertises local VRF routes to all remote PEs with unique inner labels."""
        for prefix, entry in list(vrf.routes.items()):
            if entry.get('is_local'):
                lbl = self.allocate_vpn_label()
                router_vpn_table[lbl] = {'vrf': vrf.name, 'interface': entry.get('interface'), 'prefix': prefix}
                self.advertisements.append({
                    'prefix': prefix,
                    'rd': vrf.rd,
                    'vpn_prefix': f"{vrf.rd}:{prefix}",
                    'next_hop_pe': pe_name,
                    'vpn_label': lbl,
                    'rt_list': vrf.export_rt
                })

    def distribute_routes(self, pe_routers: dict):
        """Distributes VPN-IPv4 routes to remote PEs based on Route Target (RT) import matching."""
        for update in self.advertisements:
            origin_pe = update['next_hop_pe']
            for pe_name, router in pe_routers.items():
                if pe_name == origin_pe or not hasattr(router, 'vrfs'):
                    continue
                for vrf_name, vrf in router.vrfs.items():
                    # Check if any exported RT matches remote VRF import RT
                    common_rts = set(update['rt_list']).intersection(set(vrf.import_rt))
                    if common_rts:
                        vrf.routes[update['prefix']] = {
                            'next_hop_pe': origin_pe,
                            'vpn_label': update['vpn_label'],
                            'is_local': False,
                            'cost': 1
                        }

