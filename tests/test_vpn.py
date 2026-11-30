import pytest
from engine.topology import build_sample_network
from engine.vpn import VRF, MPBGPManager

def test_vrf_creation_and_interfaces():
    vrf = VRF(name='RED', rd='65000:1', export_rt=['65000:100'], import_rt=['65000:100'])
    assert vrf.name == 'RED'
    assert vrf.rd == '65000:1'
    vrf.add_interface('CE_Red1', '192.168.1.0/24')
    assert '192.168.1.0/24' in vrf.routes
    assert vrf.routes['192.168.1.0/24']['is_local'] is True

def test_mp_bgp_route_distribution_with_route_targets():
    net = build_sample_network()
    ok = net.setup_sample_l3vpn()
    assert ok is True

    # R1 and R4 should have VRF RED and BLUE
    r1 = net.routers['R1']
    r4 = net.routers['R4']
    assert 'RED' in r1.vrfs and 'BLUE' in r1.vrfs
    assert 'RED' in r4.vrfs and 'BLUE' in r4.vrfs

    # Remote route 192.168.2.0/24 should be imported into R1 VRF RED with next-hop R4
    red_r1 = r1.vrfs['RED']
    assert '192.168.2.0/24' in red_r1.routes
    assert red_r1.routes['192.168.2.0/24']['next_hop_pe'] == 'R4'
    assert red_r1.routes['192.168.2.0/24']['is_local'] is False

def test_l3vpn_two_label_stack_forwarding():
    net = build_sample_network()
    net.setup_sample_l3vpn()

    # Send traffic from Customer RED Site 1 (at R1) to Customer RED Site 2 (192.168.2.5 at R4)
    res = net.send_vpn(src_pe='R1', vrf_name='RED', dst_ip='192.168.2.5')
    assert res['delivered'] is True
    assert res['two_label_stack'] is True
    assert res['path'] == ['R1', 'R2', 'R3', 'R4']

    # Ingress hop pushes 2 labels: [Outer, Inner]
    ingress_hop = res['hops'][0]
    assert ingress_hop['action'] == 'vpn-ingress-push-2-labels'
    assert len(ingress_hop['labels']) == 2
    assert ingress_hop['inner_label'] >= 2000

    # Core transit hops only inspect/swap outer label
    core_hop = res['hops'][1]
    assert 'core' in core_hop['action']
    assert core_hop['inner_label'] == ingress_hop['inner_label'] # Inner label untouched!

    # Egress hop delivers to VRF RED
    egress_hop = res['hops'][-1]
    assert egress_hop['action'] == 'vpn-egress-demux-and-deliver'
    assert egress_hop['vrf'] == 'RED'

def test_l3vpn_customer_isolation_with_overlapping_ip():
    net = build_sample_network()
    net.setup_sample_l3vpn()

    # Customer RED and Customer BLUE both send to 192.168.2.5
    res_red = net.send_vpn('R1', 'RED', '192.168.2.5')
    res_blue = net.send_vpn('R1', 'BLUE', '192.168.2.5')

    assert res_red['delivered'] is True
    assert res_blue['delivered'] is True

    # Inner VPN labels must be different to guarantee multi-tenant demultiplexing
    assert res_red['inner_vpn_label'] != res_blue['inner_vpn_label']
    assert res_red['hops'][-1]['vrf'] == 'RED'
    assert res_blue['hops'][-1]['vrf'] == 'BLUE'

def test_unrouted_ip_fails_gracefully():
    net = build_sample_network()
    net.setup_sample_l3vpn()
    res = net.send_vpn('R1', 'RED', '10.99.99.5')
    assert res['delivered'] is False
    assert 'No route' in res['reason']

