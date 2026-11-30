import pytest
from engine.topology import build_sample_network
from engine.models import RSVPTunnel

def test_link_bandwidth_initialization():
    net = build_sample_network()
    # Sample network links default to 100M capacity and 0 reserved
    for u, v, d in net.graph.edges(data=True):
        assert d['capacity'] == 100.0
        assert d['reserved'] == 0.0
        assert net.link_available_bw(u, v) == 100.0

def test_cspf_finds_shortest_bandwidth_path():
    net = build_sample_network()
    # Default Dijkstra for R1 to R4 is R1-R2-R3-R4 (cost 3)
    path, msg = net.cspf('R1', 'R4', bandwidth=10)
    assert path == ['R1', 'R2', 'R3', 'R4']
    assert msg == 'OK'

def test_cspf_detours_around_congested_link():
    net = build_sample_network()
    # Saturate link R2-R3 with 95M (only 5M remains)
    net.reserve_link_bw('R2', 'R3', 95.0)
    assert net.link_available_bw('R2', 'R3') == 5.0

    # Request tunnel with 20M: CSPF must prune R2-R3 and detour via R1-R5-R6-R4
    path, msg = net.cspf('R1', 'R4', bandwidth=20)
    assert path == ['R1', 'R5', 'R6', 'R4']
    assert msg == 'OK'

def test_rsvp_signaling_path_and_resv_messages():
    net = build_sample_network()
    # Signal RSVP tunnel 101 from R1 to R4 with 25M
    res = net.signal_rsvp_tunnel(tunnel_id=101, src='R1', dst='R4', bandwidth=25)
    assert res['success'] is True
    assert res['path'] == ['R1', 'R2', 'R3', 'R4']

    tunnel = net.rsvp_tunnels[101]
    assert tunnel.bandwidth == 25.0
    assert tunnel.status == 'up'

    # Check that PATH messages went downstream and RESV messages went upstream
    types = [m['type'] for m in tunnel.messages]
    assert 'PATH' in types
    assert 'RESV' in types
    path_msgs = [m for m in tunnel.messages if m['type'] == 'PATH']
    resv_msgs = [m for m in tunnel.messages if m['type'] == 'RESV']
    assert len(path_msgs) == 3  # R1->R2, R2->R3, R3->R4
    assert len(resv_msgs) == 3  # R4->R3, R3->R2, R2->R1

    # Check bandwidth reservation on all links along path
    assert net.graph['R1']['R2']['reserved'] == 25.0
    assert net.graph['R2']['R3']['reserved'] == 25.0
    assert net.graph['R3']['R4']['reserved'] == 25.0

def test_call_admission_control_bandwidth_exhaustion():
    net = build_sample_network()
    # Request 150M bandwidth (capacity is only 100M)
    res = net.signal_rsvp_tunnel(tunnel_id=102, src='R1', dst='R4', bandwidth=150)
    assert res['success'] is False
    assert 'CSPF' in res['error']

def test_rsvp_forwarding_and_teardown():
    net = build_sample_network()
    # Reserve R1-R5-R6-R4 explicitly via RSVP
    res = net.signal_rsvp_tunnel(tunnel_id=200, src='R1', dst='R4', bandwidth=30, ero=['R1', 'R5', 'R6', 'R4'])
    assert res['success'] is True

    # Send packet: should follow RSVP tunnel
    pkt_res = net.send('R1', '10.0.4.5', mode='mpls', use_te=True)
    assert pkt_res['delivered'] is True
    assert pkt_res['path'] == ['R1', 'R5', 'R6', 'R4']

    # Teardown tunnel
    ok, msg = net.teardown_rsvp_tunnel(200)
    assert ok is True
    assert 200 not in net.rsvp_tunnels
    # Bandwidth released
    assert net.graph['R1']['R5']['reserved'] == 0.0
    assert net.graph['R5']['R6']['reserved'] == 0.0
    assert net.graph['R6']['R4']['reserved'] == 0.0

    # Traffic should revert to shortest path (R1-R2-R3-R4)
    pkt_res2 = net.send('R1', '10.0.4.5', mode='mpls', use_te=True)
    assert pkt_res2['path'] == ['R1', 'R2', 'R3', 'R4']

