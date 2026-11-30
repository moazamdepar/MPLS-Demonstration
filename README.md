# MPLS Demonstration & Simulation

[![Python](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/)
[![Flask](https://img.shields.io/badge/flask-web%20dashboard-black)](https://flask.palletsprojects.com/)
[![Tests](https://img.shields.io/badge/tests-38%20passed-brightgreen)](tests/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)]

An interactive network simulator that compares traditional IP routing (hop-by-hop longest prefix match) with MPLS (Multi-Protocol Label Switching) — with a Flask dashboard for step-by-step packet playback.

## Contributors

| Name | Roll number |
|---|---|
| Madni Moazam | 24K-0868 |
| Muhammad Yaseen | 24K-0877 |

## Features

| Area | What it does |
|---|---|
| Dual forwarding engine | IP (LPM at every hop) vs MPLS (push / swap / pop, PHP with `IMPLICIT_NULL` label 3) |
| RFC 3032 shim header | 32-bit header: Label (20 bits), TC/EXP (3 bits), Bottom of Stack (1 bit), TTL (8 bits); `to_int` / `from_int` packing |
| LDP | Label distribution and LFIB lookups |
| RSVP-TE + CSPF | Bandwidth-constrained path computation, PATH/RESV signalling, call admission control, teardown |
| MPLS L3VPN (RFC 4364) | VRFs, route distinguishers / route targets, MP-BGP simulation, two-label stack, customer isolation over overlapping subnets |
| QoS / EXP bits | Voice (EXP 5), Video (EXP 4), Best Effort (EXP 0); strict-priority queueing, preemption, tail drop |
| Failure handling | Dynamic link failure, rerouting, restore, TTL expiry |
| Dashboard | Hop-by-hop playback (forward/back), live shim-header inspector, bulk load test, traceroute |

## Quick start

```bash
git clone https://github.com/moazamdepar/MPLS-Demonstration.git
cd MPLS-Demonstration

python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt

python dashboard/app.py
```

Open http://127.0.0.1:5000/

Set a custom port with the `PORT` environment variable:

```bash
PORT=8080 python dashboard/app.py
```

## Try it in the dashboard

1. **MPLS vs plain IP** — pick a source and destination router, choose a forwarding mode, click *Send Packet* and compare hop-by-hop lookups.
2. **QoS** — pick a traffic class (Voice / Video / Best Effort) and watch the TC value (5 / 4 / 0) in the live shim-header widget.
3. **Step-by-step animation** — switch Animation to *Step* and walk hops with Next / Back (or Space).
4. **RSVP-TE** — enter a bandwidth requirement (e.g. 20 Mbps) and a tunnel ID, then *Signal RSVP-TE (CSPF)* to compute the constrained path and lock link capacity.
5. **L3VPN** — choose forwarding mode *L3VPN*, pick customer RED or BLUE, send to `192.168.2.5`. Two labels are pushed (outer transport, inner VPN) and customers stay isolated across overlapping subnets.

The default topology is a 6-router sample network (R1–R6, 8 links). Use the dashboard's generate option to build a random topology with a seed.

## API reference

Base URL: `http://127.0.0.1:5000` (or `$PORT`)

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/` | Dashboard UI |
| `GET` | `/api/topology` | Current topology (routers, links) |
| `GET` | `/api/router/<name>` | Info for one router |
| `GET` | `/api/stats` | Lookup statistics (MPLS vs IP) |
| `POST` | `/api/send` | Send a packet, MPLS + IP results (`src`, `dst`, `ttl`, `traffic_class`) |
| `POST` | `/api/traceroute` | Hop-by-hop probes (`src`, `dst`, `mode`) |
| `POST` | `/api/generate` | Build a random topology (`routers`, `links`, `seed`) |
| `POST` | `/api/link` | Fail / restore a link (`a`, `b`, `failed`) |
| `POST` | `/api/te` | Set / clear an explicit (forced) path |
| `GET` | `/api/rsvp/tunnels` | List RSVP-TE tunnels |
| `POST` | `/api/rsvp/create` | Signal an RSVP-TE tunnel (`tunnel_id`, `src`, `dst`, `bandwidth`, `ero`) |
| `POST` | `/api/rsvp/delete` | Teardown a tunnel (`tunnel_id`) |
| `GET` | `/api/vpn/vrfs` | List VRFs per router |
| `POST` | `/api/vpn/send` | Send via L3VPN (`src_pe`, `vrf`, `dst_ip`, `ttl`) |
| `POST` | `/api/qos/simulate-congestion` | Simulate queue congestion (`counts`, `buffer_size`) |
| `POST` | `/api/load` | Bulk load test, 1–500 packets (`count`) |
| `POST` | `/api/reset` | Reset to the sample topology |

Example:

```bash
curl -X POST http://127.0.0.1:5000/api/send \
  -H 'Content-Type: application/json' \
  -d '{"src": "R1", "dst": "R4", "ttl": 64, "traffic_class": "BEST_EFFORT"}'
```

## Project structure

```text
MPLS-Demonstration/
├── engine/
│   ├── models.py      # MPLSHeader, Packet, Router, Queue, RSVPTunnel
│   ├── network.py     # Routing, LDP, RSVP-TE, L3VPN forwarding, failure handling
│   ├── topology.py    # 6-router sample topology + random graph generator
│   └── vpn.py         # VRF models + MP-BGP control-plane simulation
├── dashboard/
│   ├── app.py         # Flask backend, REST API
│   └── static/
│       └── index.html # Frontend (canvas network, playback, shim inspector)
├── tests/
│   ├── test_engine.py    # Dijkstra, LDP, LFIB, TTL, shim header
│   ├── test_qos.py       # DiffServ mapping, EXP bits, priority queueing
│   ├── test_rsvp.py      # CSPF, PATH/RESV, CAC, teardown
│   ├── test_vpn.py       # VRFs, MP-BGP route targets, two-label forwarding
│   └── test_dashboard.py # UI serving + API endpoints
├── run_qa_audit.js    # Playwright browser QA audit (optional)
└── requirements.txt   # flask, networkx, matplotlib, pytest
```

## Tests

```bash
python -m pytest
```

38 tests, all passing (verified 1 Dec 2026).

## License

MIT
