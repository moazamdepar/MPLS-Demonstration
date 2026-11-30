# MPLS Demonstration & Simulation (Version 2)

An interactive, educational network simulator comparing traditional IP Routing (Hop-by-Hop Longest Prefix Match) and MPLS (Multi-Protocol Label Switching).

The project demonstrates core concepts of MPLS, including RFC 3032 32-bit Shim Header encoding, LDP (Label Distribution Protocol), PHP (Penultimate Hop Popping), label operations (push, swap, pop), RSVP-TE with CSPF bandwidth constraint routing, MPLS L3VPN multi-tenancy (RFC 4364), Quality of Service (QoS / EXP bits), dynamic link failure rerouting, TTL expiration, and lookup overhead comparisons.

Current Status: Version 2 Complete and Fully Functional. All 36 automated unit tests pass.

---

## Key Features

### 1. Dual Forwarding Engine
* Traditional IP Forwarding: Demonstrates longest prefix matching (LPM) at every intermediate router.
* MPLS Forwarding: Demonstrates ingress label push, core label swapping via LFIB, and penultimate hop popping (PHP) using IMPLICIT_NULL (label 3).

### 2. RFC 3032 32-bit MPLS Shim Header
* Implements the formal 32-bit shim header structure: Label (20 bits), Traffic Class / EXP (3 bits), Bottom of Stack S (1 bit), and TTL (8 bits).
* Bitwise packing (to_int) and unpacking (from_int) with hex representation export.

### 3. RSVP-TE and CSPF Bandwidth Signaling
* Link Bandwidth Tracking: Links track total capacity and reserved bandwidth.
* CSPF (Constrained Shortest Path First): Automatically prunes links with insufficient available bandwidth before running shortest path calculations.
* Signaling Protocol: Simulates downstream PATH messages and upstream RESV messages allocating labels and locking bandwidth.
* Call Admission Control (CAC): Rejects tunnels when network bandwidth is exhausted.

### 4. MPLS L3VPN Multi-Tenancy (RFC 4364)
* Multi-Tenancy: Customer RED and Customer BLUE use overlapping private IP subnets (such as 192.168.1.0/24) without interference.
* VRF (Virtual Routing and Forwarding): Dedicated virtual routing tables on Provider Edge (PE) routers.
* Route Distinguishers (RD) and Route Targets (RT): Translates IPv4 into 96-bit VPN-IPv4 addresses and distributes routes via MP-BGP simulation.
* Two-Level Label Stack: Ingress pushes an inner VPN label (S=1) and an outer transport label (S=0). Core routers only swap the outer transport label, while egress PEs demultiplex by inner label into customer VRFs.

### 5. Quality of Service (QoS / EXP Bits)
* DiffServ traffic classification: VOICE (EXP 5 - Expedited Forwarding Strict Priority), VIDEO (EXP 4 - Assured Forwarding), and BEST_EFFORT (EXP 0 - Best Effort).
* Strict Priority queue scheduling and buffer congestion simulation with low-priority preemption and tail drop.

### 6. Interactive Visualization and Animation
* Step-by-Step Playback: Walk forward (Next or Space) and backward (Back or Shift+Space) through packet hops.
* Live Shim Header Inspector: Displays label, TC, S, and TTL updates at each hop.
* Bulk Load Test Generator: Simulates random packet flows to measure lookup replacement statistics.

---

## Project Structure

```text
MPLS-Demonstration/
├── engine/                 # Core network simulation engine
│   ├── models.py           # MPLSHeader, Packet, Router, Queue, and RSVPTunnel models
│   ├── network.py          # Routing, LDP, RSVP-TE, L3VPN forwarding, and failure handling
│   ├── topology.py         # Sample 6-router topology and random graph generator
│   └── vpn.py              # VRF models and MP-BGP control plane simulation
├── dashboard/              # Web-based interactive dashboard
│   ├── app.py              # Flask backend exposing REST APIs
│   └── static/             # Frontend assets (index.html, styles, canvas network)
├── tests/                  # Automated test suite (pytest)
│   ├── test_engine.py      # Tests for Dijkstra, LDP, LFIB, TTL, and 32-bit shim headers
│   ├── test_qos.py         # Tests for DiffServ mapping, EXP bits, and priority queueing
│   ├── test_rsvp.py        # Tests for CSPF, PATH/RESV signaling, CAC, and teardown
│   └── test_vpn.py         # Tests for VRFs, MP-BGP route targets, and two-label forwarding
└── requirements.txt        # Python dependencies
```

---

## Getting Started and How to Run

### 1. Prerequisites

Python 3.9 or higher installed on your system.

### 2. Setup Virtual Environment (Recommended)

In PowerShell or Command Prompt:

```powershell
cd "d:\Semester 5\CN\Project\MPLS-Demonstration"
python -m venv venv
.\venv\Scripts\Activate.ps1
```

### 3. Install Dependencies

Install the required packages from requirements.txt:

```bash
pip install -r requirements.txt
```

---

## Running the Web Dashboard

Start the Flask development server:

```bash
python dashboard/app.py
```

Open your browser and navigate to:
```text
http://127.0.0.1:5000/
```

### Dashboard Workflows to Try

1. Normal MPLS vs Plain IP Forwarding:
   * Select a source and destination router.
   * Choose Forwarding Mode (MPLS or Plain IP).
   * Click Send Packet and view the hop-by-hop lookup comparison.

2. Quality of Service (QoS / EXP Bits):
   * Select a Traffic Class (Voice, Video, or Best Effort).
   * Send the packet and observe the TC value (5, 4, or 0) inside the live 32-bit shim header widget.

3. Step-by-Step Animation:
   * Toggle Animation from Play to Step.
   * Use Next and Back buttons, or press Space on your keyboard, to walk through each router transition.

4. RSVP-TE Traffic Engineering:
   * Enter a bandwidth requirement (such as 20 Mbps) and Tunnel ID.
   * Click Signal RSVP-TE (CSPF). The engine computes the constrained path, exchanges PATH/RESV messages, and locks link capacity.

5. MPLS L3VPN Multi-Tenancy:
   * Select Forwarding Mode: L3VPN.
   * Choose Customer RED or Customer BLUE.
   * Send to 192.168.2.5. The engine pushes two labels: an outer transport label and an inner VPN label, preserving complete customer isolation across overlapping subnets.

---

## Running Automated Tests

Run the entire test suite (all 36 tests):

```bash
python -m pytest
```

---

## License

This project is licensed under the MIT License.
