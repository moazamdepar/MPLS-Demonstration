import pytest
from engine.topology import build_sample_network
from engine.models import Packet, MPLSHeader, TRAFFIC_CLASSES

def test_qos_traffic_class_mapping():
    assert TRAFFIC_CLASSES['VOICE']['exp'] == 5
    assert TRAFFIC_CLASSES['VIDEO']['exp'] == 4
    assert TRAFFIC_CLASSES['BEST_EFFORT']['exp'] == 0

def test_packet_qos_exp_assignment():
    p_voice = Packet('R1', '10.0.4.5', traffic_class='VOICE')
    assert p_voice.exp == 5
    h_voice = p_voice.push_label(label=20)
    assert h_voice.tc == 5
    assert (h_voice.to_int() >> 9) & 0x7 == 5

    p_video = Packet('R1', '10.0.4.5', traffic_class='VIDEO')
    assert p_video.exp == 4
    h_video = p_video.push_label(label=30)
    assert h_video.tc == 4
    assert (h_video.to_int() >> 9) & 0x7 == 4

    p_be = Packet('R1', '10.0.4.5', traffic_class='BEST_EFFORT')
    assert p_be.exp == 0
    h_be = p_be.push_label(label=40)
    assert h_be.tc == 0

def test_network_send_with_qos():
    net = build_sample_network()
    # Send Voice packet
    res_voice = net.send('R1', '10.0.4.5', mode='mpls', traffic_class='VOICE')
    assert res_voice['delivered']
    assert res_voice['hops'][0]['tc'] == 5
    assert res_voice['hops'][0]['shim']['tc'] == 5
    assert res_voice['hops'][1]['tc'] == 5
    assert res_voice['hops'][1]['shim']['tc'] == 5

    # Send Video packet
    res_video = net.send('R1', '10.0.4.5', mode='mpls', traffic_class='VIDEO')
    assert res_video['delivered']
    assert res_video['hops'][0]['tc'] == 4
    assert res_video['hops'][0]['shim']['tc'] == 4


def test_router_interface_queue_strict_priority():
    from engine.models import RouterInterfaceQueue, Packet
    q = RouterInterfaceQueue(max_buffer=5)
    # Enqueue in reverse order: Best effort first, then Voice
    p_be1 = Packet('R1', '10.0.4.5', traffic_class='BEST_EFFORT')
    p_be2 = Packet('R1', '10.0.4.5', traffic_class='BEST_EFFORT')
    p_voice = Packet('R1', '10.0.4.5', traffic_class='VOICE')
    p_video = Packet('R1', '10.0.4.5', traffic_class='VIDEO')

    q.enqueue(p_be1)
    q.enqueue(p_be2)
    q.enqueue(p_video)
    q.enqueue(p_voice)

    # Dequeue must return Voice (EXP 5) first, then Video (EXP 4), then Best Effort (EXP 0)
    assert q.dequeue().exp == 5
    assert q.dequeue().exp == 4
    assert q.dequeue().exp == 0
    assert q.dequeue().exp == 0
    assert q.dequeue() is None


def test_router_interface_queue_preemption_and_tail_drop():
    from engine.models import RouterInterfaceQueue, Packet
    q = RouterInterfaceQueue(max_buffer=2)
    p_be1 = Packet('R1', '10.0.4.5', traffic_class='BEST_EFFORT')
    p_be2 = Packet('R1', '10.0.4.5', traffic_class='BEST_EFFORT')
    
    q.enqueue(p_be1)
    q.enqueue(p_be2)
    assert q.total_packets == 2

    # High priority voice packet arrives; should preempt low priority best effort
    p_voice = Packet('R1', '10.0.4.5', traffic_class='VOICE')
    ok, msg = q.enqueue(p_voice)
    assert ok is True
    assert 'preempted' in msg
    assert len(q.dropped_packets) == 1
    assert q.dropped_packets[0]['packet'].exp == 0

    # Low priority arrives when buffer full of higher priority; should be dropped
    p_be3 = Packet('R1', '10.0.4.5', traffic_class='BEST_EFFORT')
    ok3, msg3 = q.enqueue(p_be3)
    assert ok3 is False
    assert 'Dropped' in msg3


def test_simulate_qos_congestion_method():
    net = build_sample_network()
    res = net.simulate_qos_congestion(packet_counts={'VOICE': 3, 'BEST_EFFORT': 10}, buffer_size=5)
    assert res['total_offered'] == 13
    assert res['delivered'] == 5
    assert res['dropped'] == 8
    # All Voice packets should be prioritized and delivered
    delivered_exps = [p['exp'] for p in res['served_order']]
    assert delivered_exps.count(5) == 3


