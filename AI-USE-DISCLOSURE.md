# AI-Use Disclosure — MPLS Demonstration & Simulation

## What this file is

A complete, honest record of where AI assistance was used in this
submission package, and where it was **not** used. Nothing in the
simulator's behaviour depends on an undisclosed AI step.

## 1. The simulator code (engine, dashboard, tests)

The core code — `engine/` (models, network, topology, VPN),
`dashboard/app.py` + `dashboard/static/index.html`, and `tests/` —
was developed as the student's CN course project. It was **not**
rewritten by AI for this submission. It runs standalone, and its
correctness is demonstrated by its own test suite:

```bash
python -m pytest -q    # 38 passed
```

## 2. What AI (Muse) did for this submission package — 1 Dec 2026

| Item | AI role | Human / code role |
|---|---|---|
| `architecture-diagram-addressing-plan.md` | Drafted the document from data read out of the running simulator (topology, LFIB/FTN tables, VPN labels, RSVP results) | Every number was produced by executing `engine/`; the document cites the exact functions that generate it |
| `Technical-Report.pdf` (5 pages) | Drafted the report text and tables | All experimental numbers are outputs of `run_experiments.py`, which calls the submitted engine directly; no result was typed in by hand or invented |
| `Project-Proposal.pdf` | Drafted from the project scope already present in the README and the implemented features | Scope matches the implemented code, feature for feature |
| `README.md` (developer style) | Rewrote the README (badges, quick start, API table) | API endpoints verified against `dashboard/app.py`; test count corrected 36 → 38 after actually running pytest |
| Packet captures (`.pcapng`) | Wrote the generator script that converts the engine's own per-hop trace (`send()` hop records, including the real shim-header bytes from `MPLSHeader.to_int()`) into pcapng frames | The shim bytes, labels, paths and TTL values inside the captures are the engine's own outputs, not hand-made |
| Annotated figures (`.png`) | Generated the topology, packet-trace and evaluation charts from the same measured data | Charts plot the numbers in §4 of the Technical Report, computed by the engine |
| This disclosure | Written by Muse at the student's request | Reviewed against the actual work done |

## 3. What AI did not do

- AI did **not** write the MPLS forwarding, LDP, RSVP-TE, L3VPN or QoS
  logic. That logic is the submitted code and is exercised by 38 tests.
- AI did **not** fabricate, smooth or round experimental results. The
  evaluation reports the engine's raw outputs, including the
  unflattering ones (e.g. under the heaviest QoS load only VOICE
  packets survive the 8-packet buffer; see Technical Report §4).
- AI did **not** generate the demo. The working POC is the Flask
  dashboard in `dashboard/`; it is demonstrated live from the submitted
  code (`python dashboard/app.py`, http://127.0.0.1:5000/).

## 4. Reproducibility

Anyone can reproduce every number in the Technical Report without any
AI tool:

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python -m pytest -q
python dashboard/app.py
```

The experiment harness used for the report calls only public engine
functions (`build_sample_network`, `send`, `load_test`,
`simulate_qos_congestion`, `fail_link`, `signal_rsvp_tunnel`,
`setup_sample_l3vpn`, `send_vpn`) with the seeds and mixes stated in
the report.
