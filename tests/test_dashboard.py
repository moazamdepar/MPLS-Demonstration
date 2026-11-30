import pytest
import re
import subprocess
from dashboard.app import app

@pytest.fixture
def client():
    app.config['TESTING'] = True
    with app.test_client() as client:
        yield client

def test_dashboard_index_html_serves_and_validates(client):
    """Verifies that the index page returns 200, contains all essential UI containers,
    and has valid, error-free embedded JavaScript.
    """
    res = client.get('/')
    assert res.status_code == 200
    html = res.get_data(as_text=True)

    # 1. Essential UI elements must exist in DOM
    required_ids = [
        'net', 'themeBtn', 'src', 'dst', 'modeSeg', 'ttl', 'playSeg', 'speedSeg',
        'tcSel', 'vrfSel', 'tepath', 'rsvpBw', 'rsvpId', 'tables', 'log', 'toasts'
    ]
    for dom_id in required_ids:
        assert f'id="{dom_id}"' in html, f"Missing required element id='{dom_id}' in index.html"

    # 2. Extract embedded script and verify syntax using node compiler
    script_match = re.search(r'<script>(.*?)</script>', html, re.DOTALL)
    assert script_match is not None, "Missing <script> tag in index.html"
    js_code = script_match.group(1)

    node_res = subprocess.run(['node', '--check', '-'], input=js_code, capture_output=True, text=True)
    assert node_res.returncode == 0, f"JavaScript syntax error in index.html:\n{node_res.stderr}"

def test_dashboard_api_endpoints_functional(client):
    """Verifies that all REST endpoints used by the dashboard JavaScript respond correctly."""
    # 1. Topology
    r_topo = client.get('/api/topology')
    assert r_topo.status_code == 200
    topo = r_topo.get_json()
    assert len(topo['nodes']) >= 2
    assert len(topo['edges']) >= 1

    # 2. Stats
    r_stats = client.get('/api/stats')
    assert r_stats.status_code == 200

    # 3. Router tables
    first_router = topo['nodes'][0]['id']
    r_rinfo = client.get(f'/api/router/{first_router}')
    assert r_rinfo.status_code == 200
    assert 'routing_table' in r_rinfo.get_json()

    # 4. Packet Send (MPLS & IP with QoS)
    r_send = client.post('/api/send', json={
        'src': topo['nodes'][0]['id'],
        'dst': topo['nodes'][-1]['id'],
        'ttl': 64,
        'traffic_class': 'VOICE'
    })
    assert r_send.status_code == 200
    send_data = r_send.get_json()
    assert 'mpls' in send_data and 'ip' in send_data
    assert send_data['mpls']['delivered'] is True
    assert send_data['mpls']['hops'][0]['tc'] == 5

    # 5. Traceroute
    r_trace = client.post('/api/traceroute', json={
        'src': topo['nodes'][0]['id'],
        'dst': topo['nodes'][-1]['id'],
        'mode': 'mpls'
    })
    assert r_trace.status_code == 200
    assert 'probes' in r_trace.get_json()

    # 6. RSVP-TE
    r_rsvp = client.post('/api/rsvp/create', json={
        'tunnel_id': 999,
        'src': topo['nodes'][0]['id'],
        'dst': topo['nodes'][-1]['id'],
        'bandwidth': 10
    })
    assert r_rsvp.status_code == 200
    # Clean up tunnel
    r_del = client.post('/api/rsvp/delete', json={'tunnel_id': 999})
    assert r_del.status_code == 200

    # 7. L3VPN
    r_vrf = client.get('/api/vpn/vrfs')
    assert r_vrf.status_code == 200
    r_vpn_send = client.post('/api/vpn/send', json={
        'src_pe': 'R1',
        'vrf': 'RED',
        'dst_ip': '192.168.2.5'
    })
    assert r_vpn_send.status_code == 200
    assert r_vpn_send.get_json()['delivered'] is True

