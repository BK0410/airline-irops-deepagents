"""Deterministic knock-on model.

The agents decide WHAT is wrong (by reading unstructured messages) and express it
as effects. This module works out what those effects do to the day: it walks every
flight in departure order and takes the latest of schedule, aircraft-ready,
crew-ready and airport constraints. It never guesses, and the agents never do sums.

All times are minutes after midnight, India time.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parent.parent / "data"
REPORT_BEFORE = 60        # crew sign on this long before first departure
CREW_CHANGE_AIRCRAFT = 40  # minutes for a crew to move between aircraft
DELAY_THRESHOLD = 15      # the industry's "on time" cut-off
# Simplified flight duty limits by number of sectors. Illustrative, not regulatory.
FDP_LIMIT = {1: 780, 2: 780, 3: 750, 4: 720, 5: 690, 6: 660}
BLOCKED = {"no_aircraft", "no_crew", "cancelled"}


def hhmm(m: int | None) -> str:
    if m is None:
        return "unknown"
    return f"{m // 60 % 24:02d}:{m % 60:02d}" + ("+1" if m >= 1440 else "")


def mins(t: str) -> int:
    h, m = t.strip().split(":")
    h, m = int(h), int(m)
    if not (0 <= h <= 29 and 0 <= m < 60):
        raise ValueError(f"'{t}' is not a valid HH:MM time")
    return h * 60 + m


def load_network() -> dict[str, Any]:
    return json.loads((DATA / "network.json").read_text())


def _in(t: int, e: dict) -> bool:
    return e["start"] <= t < (e["end"] if e["end"] is not None else 10_000)


def simulate(net: dict, disruptions: list[dict], options: list[dict] | None = None) -> dict:
    """Project the day. `options` are recovery ideas to test on top of the disruptions."""
    options = options or []
    effects = [dict(e, root=d["id"]) for d in disruptions for e in d["effects"]]
    of = lambda kind, target=None: [e for e in effects if e["type"] == kind and (target is None or e["target"] == target)]
    aircraft = {a["id"]: a for a in net["aircraft"]}
    standby = {s["id"]: s for s in net["standby"]}
    flights = [dict(f) for f in net["flights"]]
    by_id = {f["id"]: f for f in flights}
    hold: dict[str, int] = {}
    report_shift: dict[str, int] = {}

    for o in options:
        if o["type"] == "swap_aircraft":
            a, b, t = o["a"], o["b"], o["from_time"]
            for f in flights:
                if f["std"] >= t and f["tail"] in (a, b):
                    f["tail"] = b if f["tail"] == a else a
        elif o["type"] == "use_standby_crew":
            for fid in o["flights"]:
                by_id[fid]["crew"] = o["a"]
        elif o["type"] == "drop_flights":
            for fid in o["flights"]:
                by_id[fid]["board_status"], by_id[fid]["dropped"] = "cancelled", True
        elif o["type"] == "hold_flight":
            hold[o["a"]] = o["minutes"]
        elif o["type"] == "delay_crew_report":
            report_shift[o["a"]] = o["minutes"]

    tail_at = {a["id"]: {"loc": a["start"], "ready": 0, "src": None} for a in net["aircraft"]}
    crew_at: dict[str, dict] = {}
    crew_legs: dict[str, int] = {}
    crew_first: dict[str, int] = {}
    for f in flights:
        if f["board_status"] != "cancelled":
            crew_legs[f["crew"]] = crew_legs.get(f["crew"], 0) + 1
            crew_first[f["crew"]] = min(crew_first.get(f["crew"], 9999), f["std"])
    out: dict[str, dict] = {}
    cat3_loss = {e["target"]: e["root"] for e in of("cat3_loss")}

    for f in sorted(flights, key=lambda x: (x["std"], x["id"])):
        r = {"id": f["id"], "tail": f["tail"], "crew": f["crew"], "status": "on_time", "why": "", "parent": None, "roots": []}
        out[f["id"]] = r
        dur = f["sta"] - f["std"]
        if f["board_status"] == "cancelled":
            r.update(status="cancelled", why="Dropped (option under test)" if f.get("dropped") else "Cancelled on the status board", dep=None, arr=None, delay=None)
            continue
        ac, ta = aircraft[f["tail"]], tail_at[f["tail"]]
        ca = crew_at.get(f["crew"])
        sb = standby.get(f["crew"])

        def block(status, why, parent=None, roots=()):
            r.update(status=status, why=why, parent=parent, roots=sorted(set(roots)), dep=None, arr=None, delay=None)

        if ac["type"] != f["type"]:
            block("no_aircraft", f"{f['tail']} is the wrong type for this flight"); continue
        if ta["loc"] != f["origin"]:
            src = out.get(ta.get("stuck") or ta["src"] or "")
            block("no_aircraft", f"{f['tail']} is in {ta['loc']}, not {f['origin']}", src and src["id"], src["roots"] if src else ()); 
            ta["stuck"] = f["id"]; continue
        gone = [e for e in of("aircraft_out", f["tail"]) if e["end"] is None and f["sta"] > e["start"]]
        if gone:
            block("no_aircraft", f"{f['tail']} has no return-to-service time", None, [e["root"] for e in gone]); ta["stuck"] = f["id"]; continue
        if any(e["end"] is None and f["std"] >= e["start"] for e in of("crew_out", f["crew"])):
            block("no_crew", f"Crew {f['crew']} unavailable", None, [e["root"] for e in of("crew_out", f["crew"])]); ta["stuck"] = f["id"]; continue
        crew_loc = ca["loc"] if ca else (sb["base"] if sb else f["origin"])
        if crew_loc != f["origin"]:
            src = out.get(ca["src"]) if ca else None
            block("no_crew", f"Crew {f['crew']} is in {crew_loc}", src and src["id"], src["roots"] if src else ()); ta["stuck"] = f["id"]; continue

        # each constraint: earliest time, reason, parent flight, root disruptions
        c = [(f["std"], "", None, [])]
        if f["board_delay"]:
            c.append((f["std"] + f["board_delay"], "Delay already on the status board", None, []))
        if ta["src"]:
            p = out[ta["src"]]
            c.append((ta["ready"], f"Aircraft arrives late from {ta['src']}", ta["src"], p["roots"]))
        if ca:
            p = out[ca["src"]]
            c.append((ca["arr"] + (ac["min_turn"] if ca["tail"] == f["tail"] else CREW_CHANGE_AIRCRAFT),
                      f"Crew {f['crew']} arrives late from {ca['src']}", ca["src"], p["roots"]))
        if sb and not ca:
            c.append((sb["available_from"] + REPORT_BEFORE, f"Standby {f['crew']} sign-on", None, []))
        if not ca and report_shift.get(f["crew"]):
            c.append((f["std"] + report_shift[f["crew"]], f"Crew {f['crew']} sign-on moved later", None, []))
        for e in of("aircraft_out", f["tail"]):
            if f["std"] < e["end"] and f["sta"] > e["start"]:
                c.append((e["end"], f"{f['tail']} back in service {hhmm(e['end'])}", None, [e["root"]]))
        for e in of("crew_out", f["crew"]):
            if e["end"] is not None and e["start"] <= f["std"] < e["end"]:
                c.append((e["end"], f"Crew {f['crew']} ready {hhmm(e['end'])}", None, [e["root"]]))
        for e in of("flight_delay", f["id"]):
            c.append((f["std"] + e["delay_min"], "Delay specific to this flight", None, [e["root"]]))
        if f["id"] in hold:
            c.append((f["std"] + hold[f["id"]], "Held on purpose (option under test)", None, []))
        dep, why, parent, roots = max(c, key=lambda x: x[0])
        roots = list(roots)
        for e in of("airport_closed", f["origin"]):
            if e["movement"] != "arrivals" and e["end"] is not None and _in(dep, e):
                dep, why = e["end"], f"{f['origin']} closed until {hhmm(e['end'])}"; roots.append(e["root"])
        flow = [e for e in of("airport_delay", f["origin"]) if e["movement"] != "arrivals" and _in(dep, e)]
        if flow:
            e = max(flow, key=lambda x: x["delay_min"])
            if dep + e["delay_min"] > f["std"] + f["board_delay"]:
                # a posted delay and a flow delay overlap; they do not add up
                base = f["std"] if why.startswith("Delay already") else dep
                dep = max(dep, base + e["delay_min"])
                why = (why + "; " if parent else "") + f"departure queue at {f['origin']}"
                roots.append(e["root"])
        arr = dep + dur
        flow = [e for e in of("airport_delay", f["dest"]) if e["movement"] != "departures" and _in(arr, e)]
        if flow:
            e = max(flow, key=lambda x: x["delay_min"])
            arr += e["delay_min"]; roots.append(e["root"])
            why = (why + "; " if why else "") + f"arrival queue at {f['dest']}"
        for e in of("airport_closed", f["dest"]):
            if e["movement"] != "departures" and e["end"] is not None and _in(arr, e):
                dep, arr = dep + e["end"] - arr, e["end"]; roots.append(e["root"]); why = f"{f['dest']} closed until {hhmm(e['end'])}"
        lost = [x for x in (f["tail"], f["crew"]) if x in cat3_loss]
        for e in of("cat3_only", f["dest"]):
            if lost and e["end"] is not None and _in(arr, e):
                dep, arr = dep + e["end"] - arr, e["end"]
                roots += [e["root"]] + [cat3_loss[x] for x in lost]
                why = f"{' and '.join(lost)} cannot land at {f['dest']} in low visibility before {hhmm(e['end'])}"
        delay = max(arr - f["sta"], dep - f["std"], 0)
        r.update(dep=dep, arr=arr, delay=delay, why=why if delay else "", parent=parent if delay else None,
                 roots=sorted(set(roots)) if delay else [])
        if delay >= DELAY_THRESHOLD:
            r["status"] = "delayed"
        # duty check
        first = crew_first.get(f["crew"], f["std"]) - REPORT_BEFORE + report_shift.get(f["crew"], 0)
        late = [e["end"] for e in of("crew_out", f["crew"]) if e["end"] is not None and e["start"] <= first + REPORT_BEFORE < e["end"]]
        if late:
            first = max(first, max(late) - REPORT_BEFORE)
        limit = FDP_LIMIT[min(crew_legs[f["crew"]], 6)] if f["crew"] in crew_legs else 780
        r["duty"], r["duty_limit"] = arr - first, limit
        if arr - first > limit:
            r["status"] = "crew_timeout"
            r["why"] = f"Crew {f['crew']} would exceed duty limit by {arr - first - limit} min" + (f" ({r['why']})" if r["why"] else "")
        tail_at[f["tail"]] = {"loc": f["dest"], "ready": arr + ac["min_turn"], "src": f["id"]}
        crew_at[f["crew"]] = {"loc": f["dest"], "arr": arr, "src": f["id"], "tail": f["tail"]}

    missed = []
    for c in net["connections"]:
        a, b = out[c["from"]], out[c["to"]]
        reason = None
        if a["status"] in BLOCKED:
            reason = f"{c['from']} does not operate"
        elif b["status"] in BLOCKED:
            reason = f"{c['to']} does not operate"
        elif a["arr"] + c["mct"] > b["dep"]:
            reason = f"{b['dep'] - a['arr']} min to connect, needs {c['mct']}"
        if reason:
            dest = by_id[c["to"]]["dest"]
            alt = [x["id"] for x in flights if x["origin"] == by_id[c["to"]]["origin"] and x["dest"] == dest and x["id"] != c["to"]
                   and out[x["id"]]["dep"] is not None and a.get("arr") is not None and out[x["id"]]["dep"] >= a["arr"] + c["mct"]]
            missed.append({**c, "reason": reason, "later_flights": alt})

    affected = [r for r in out.values() if r["status"] != "on_time"]
    pax = {f["id"]: f["pax"] for f in flights}
    return {"flights": out, "missed": missed, "totals": {
        "affected": len(affected),
        "delay_minutes": sum(r["delay"] or 0 for r in out.values()),
        "blocked": sum(r["status"] in ("no_aircraft", "no_crew") for r in out.values()),
        "crew_timeouts": sum(r["status"] == "crew_timeout" for r in out.values()),
        "pax_affected": sum(pax[r["id"]] for r in affected),
        "missed_connections": sum(m["pax"] for m in missed),
    }}


def score(disruptions: list[dict]) -> dict:
    """Compare what the agents found with the scenario's answer key."""
    key = json.loads((DATA / "answer_key.json").read_text())
    effects = [e for d in disruptions for e in d["effects"]]

    def hit(e, pat):
        for k, v in pat.items():
            if isinstance(v, list):
                if e.get(k) is None or not v[0] <= e[k] <= v[1]:
                    return False
            elif e.get(k) != v:
                return False
        return True

    match = lambda e, item: any(hit(e, p) for p in item["any"])
    found = [{"label": i["label"], "found": any(match(e, i) for e in effects)} for i in key["expected"]]
    known = key["expected"] + key["optional"]
    extra = [f"{e['type']} {e['target']}" for e in effects if not any(match(e, i) for i in known)]
    return {"expected": found, "found": sum(x["found"] for x in found), "total": len(found), "false_alarms": extra}
