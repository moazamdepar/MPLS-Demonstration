import pytest
from engine.topology import build_sample_network,build_random_network
def test_ip_path():
    net=build_sample_network()
    r=net.send('R1','10.0.4.5','ip')
    assert r['delivered']
    assert r['path']==['R1','R2','R3','R4']
    assert r['ip_lookups']==4
    assert r['label_lookups']==0
def test_mpls_actions_and_lookups():
    net=build_sample_network()
    r=net.send('R1','10.0.4.5','mpls')
    assert r['delivered']
    assert [h['action'] for h in r['hops']]==['push','swap','pop','deliver']
    assert r['ip_lookups']==2
    assert r['label_lookups']==2
def test_labels_not_reserved():
    net=build_sample_network()
    for r in net.routers.values():
        for label in r.lfib:
            assert label>=16
def test_failure_reroute_and_restore():
    net=build_sample_network()
    net.fail_link('R2','R3')
    r=net.send('R1','10.0.4.5','mpls')
    assert r['path']==['R1','R5','R6','R4']
    assert r['cost']==6
    net.restore_link('R2','R3')
    r=net.send('R1','10.0.4.5','mpls')
    assert r['path']==['R1','R2','R3','R4']
def test_ttl_expires():
    net=build_sample_network()
    r=net.send('R1','10.0.4.5','mpls',ttl=2)
    assert not r['delivered']
    assert r['reason'].startswith('TTL expired')
def test_unreachable_destination():
    net=build_sample_network()
    net.fail_link('R3','R4')
    net.fail_link('R6','R4')
    r=net.send('R1','10.0.4.5','mpls')
    assert not r['delivered']
    assert 'no route' in r['reason']
def test_ttl_expires_at_correct_router():
    net=build_sample_network()
    assert net.send('R1','10.0.4.5','mpls',ttl=1)['dropped_at']=='R1'
    assert net.send('R1','10.0.4.5','mpls',ttl=2)['dropped_at']=='R2'
    assert net.send('R1','10.0.4.5','mpls',ttl=3)['dropped_at']=='R3'
    assert net.send('R1','10.0.4.5','mpls',ttl=4)['delivered']
def test_traceroute_discovers_path():
    net=build_sample_network()
    for mode in ('ip','mpls'):
        probes=net.traceroute('R1','10.0.4.5',mode)
        assert [p['router'] for p in probes]==['R1','R2','R3','R4']
        assert [p['status'] for p in probes]==['expired','expired','expired','reached']
def test_random_network_sizes():
    net=build_random_network(8,12,seed=1)
    assert len(net.routers)==8
    assert net.graph.number_of_edges()==12
def test_random_network_validation():
    with pytest.raises(ValueError):
        build_random_network(1,0)
    with pytest.raises(ValueError):
        build_random_network(5,3)
    with pytest.raises(ValueError):
        build_random_network(5,11)
def test_random_network_same_seed_same_network():
    a=build_random_network(7,10,seed=42)
    b=build_random_network(7,10,seed=42)
    assert sorted(a.graph.edges(data='cost'))==sorted(b.graph.edges(data='cost'))
def test_random_networks_all_pairs_deliver():
    for seed in range(20):
        n=3+seed%8
        m=n-1+seed%3
        net=build_random_network(n,min(m,n*(n-1)//2),seed=seed)
        for a in net.routers:
            for b in net.routers:
                if a==b:
                    continue
                dst=net.routers[b].prefix.split('/')[0].rsplit('.',1)[0]+'.5'
                i=net.send(a,dst,'ip')
                m_=net.send(a,dst,'mpls')
                assert i['delivered'] and m_['delivered']
                assert i['path']==m_['path']
def test_lookup_stats_match_theory():
    for seed in range(10):
        n=4+seed
        net=build_random_network(n,n+2,seed=seed)
        st=net.lookup_stats()
        assert st['pairs']==n*(n-1)
        assert st['unreachable']==0
        for row in st['rows']:
            assert row['ip_only']==row['hops']+1
            assert row['mpls_ip']==2
            assert row['mpls_label']==row['hops']-1
def test_lookup_stats_after_failure():
    net=build_sample_network()
    net.fail_link('R3','R4')
    net.fail_link('R6','R4')
    st=net.lookup_stats()
    assert st['unreachable']==10
    assert st['pairs']==20
    assert st['links']==6


def test_mpls_header_32bit_encoding_and_decoding():
    from engine.models import MPLSHeader
    hdr = MPLSHeader(label=18, tc=5, s=1, ttl=63)
    raw = hdr.to_int()
    assert raw == 0x00012B3F
    assert hdr.to_dict()['raw_hex'] == '0x00012B3F'

    decoded = MPLSHeader.from_int(raw)
    assert decoded.label == 18
    assert decoded.tc == 5
    assert decoded.s == 1
    assert decoded.ttl == 63
    assert decoded == hdr


def test_mpls_header_field_boundaries():
    from engine.models import MPLSHeader
    max_hdr = MPLSHeader(label=0xFFFFF, tc=7, s=1, ttl=255)
    assert max_hdr.to_int() == 0xFFFFFFFF
    assert max_hdr.to_dict()['raw_hex'] == '0xFFFFFFFF'

    overflow_hdr = MPLSHeader(label=0xFFFFFF, tc=15, s=2, ttl=300)
    assert overflow_hdr.label == 0xFFFFF
    assert overflow_hdr.tc == 7
    assert overflow_hdr.s == 1
    assert overflow_hdr.ttl == (300 & 0xFF)


def test_mpls_header_int_equality_and_hashing():
    from engine.models import MPLSHeader
    hdr = MPLSHeader(label=25, tc=0, s=1, ttl=64)
    assert hdr == 25
    assert int(hdr) == 25
    d = {25: 'success'}
    assert d[hdr] == 'success'


def test_packet_push_pop_header_stack():
    from engine.models import Packet
    pkt = Packet(src='R1', dst_ip='10.0.4.5', ttl=64)
    h1 = pkt.push_label(label=100, tc=2, ttl=60)
    assert h1.label == 100
    assert h1.s == 1
    assert h1.tc == 2
    assert h1.ttl == 60
    assert len(pkt.labels) == 1

    h2 = pkt.push_label(label=200, tc=0, ttl=59)
    assert h2.label == 200
    assert h2.s == 0
    assert len(pkt.labels) == 2

    popped = pkt.pop_label()
    assert popped.label == 200
    assert len(pkt.labels) == 1
    assert pkt.labels[0].label == 100


def test_mpls_forwarding_includes_header_inspection():
    net = build_sample_network()
    r = net.send('R1', '10.0.4.5', 'mpls')
    assert r['delivered']
    hop_r1 = r['hops'][0]
    assert hop_r1['action'] == 'push'
    assert hop_r1['shim'] is not None
    assert hop_r1['shim']['label'] == hop_r1['out_label']
    assert hop_r1['shim']['s'] == 1
    assert hop_r1['shim']['raw_hex'].startswith('0x')
