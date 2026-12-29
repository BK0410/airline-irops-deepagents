"""Everything one analysis knows, plus the event log the browser follows."""
from __future__ import annotations

import asyncio
import copy
import json
import time
import uuid

from .engine import DATA, load_network, mins, simulate

RUNS = DATA / "runs"


class RunState:
    def __init__(self) -> None:
        self.id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        self.net = load_network()
        self.signals = json.loads((DATA / "signals.json").read_text())
        self.disruptions: list[dict] = []
        self.plans: list[dict] = []
        self.assessments: dict[str, dict] = {}
        self.priorities: list[dict] = []
        self.brief: dict | None = None
        self.finished: set[str] = set()   # agents that have handed in their work this turn
        self.events: list[dict] = []
        self.busy = False
        self.injected = 0
        self._n = 0
        self.version = 0   # goes up whenever the picture changes, so old simulations can be spotted
        self._t0 = time.time()
        self._wake = asyncio.Event()
        self.cascade = simulate(self.net, [])
        self.ids = {
            "flight": {f["id"] for f in self.net["flights"]}, "tail": {a["id"] for a in self.net["aircraft"]},
            "crew": {c["id"] for c in self.net["crews"]}, "airport": set(self.net["airports"]),
            "standby": {s["id"] for s in self.net["standby"]},
        }

    # ---- events
    def emit(self, type_: str, **data) -> None:
        self.events.append({"i": len(self.events), "t": round(time.time() - self._t0, 2), "type": type_, **data})
        self._wake.set()
        self._wake = asyncio.Event()

    async def follow(self, start: int = 0):
        i = start
        while True:
            while i < len(self.events):
                yield self.events[i]
                i += 1
            wake = self._wake
            if i >= len(self.events):
                try:
                    await asyncio.wait_for(wake.wait(), 15)
                except asyncio.TimeoutError:
                    yield None  # keep-alive

    def save(self) -> None:
        RUNS.mkdir(exist_ok=True)
        (RUNS / f"{self.id}.json").write_text(json.dumps({"id": self.id, "saved": time.strftime("%Y-%m-%d %H:%M"), "events": self.events}))

    # ---- disruptions
    def check_effects(self, effects) -> tuple[list[dict], list[str]]:
        kinds = {"flight_delay": ("flight",), "aircraft_out": ("tail",), "crew_out": ("crew",), "airport_delay": ("airport",),
                 "airport_closed": ("airport",), "cat3_only": ("airport",), "cat3_loss": ("tail", "crew")}
        good, errors = [], []
        for e in effects:
            d = e.model_dump()
            try:
                d["start"], d["end"] = mins(e.start), mins(e.end) if e.end else None
            except ValueError as err:
                errors.append(str(err)); continue
            if not any(e.target in self.ids[k] for k in kinds[e.type]):
                errors.append(f"{e.type}: '{e.target}' is not a known {' or '.join(kinds[e.type])}")
            if e.type in ("flight_delay", "airport_delay") and not e.delay_min:
                errors.append(f"{e.type} on {e.target} needs delay_min")
            if e.type in ("airport_delay", "airport_closed", "cat3_only") and d["end"] is None:
                errors.append(f"{e.type} on {e.target} needs an end time")
            if d["end"] is not None and d["end"] <= d["start"]:
                errors.append(f"{e.type} on {e.target}: end must be after start")
            good.append(d)
        return good, errors

    def check_signals(self, ids) -> list[str]:
        known = {s["id"] for s in self.signals}
        return [f"message '{i}' does not exist" for i in ids if i not in known]

    def add_disruption(self, d, effects: list[dict], agent: str) -> str:
        self._n += 1
        item = {**d.model_dump(), "id": f"D{self._n}", "effects": effects, "found_by": agent}
        self.disruptions.append(item)
        self.recompute()
        return item["id"]

    def check_corrections(self, corrections) -> tuple[list[tuple], list[str]]:
        known, fixes, errors = {d["id"] for d in self.disruptions}, [], []
        for c in corrections:
            fx, err = self.check_effects(c.effects)
            errors += err + self.check_signals(c.evidence)
            if c.disruption_id not in known:
                errors.append(f"{c.disruption_id} does not exist")
            if c.action == "replace_effects" and not c.effects:
                errors.append(f"{c.disruption_id}: replace_effects needs the complete new effects")
            fixes.append((c, fx))
        if len({c.disruption_id for c in corrections}) != len(corrections):
            errors.append("correct each disruption only once")
        return fixes, errors

    def apply_corrections(self, fixes: list[tuple], agent: str) -> None:
        for c, fx in fixes:
            d = next(x for x in self.disruptions if x["id"] == c.disruption_id)
            if c.action == "withdraw":
                self.disruptions.remove(d)
            else:
                d["effects"], d["reasoning"] = fx, c.why
                d["evidence"] += [e for e in c.evidence if e not in d["evidence"]]
            self.emit("changed", agent=agent, title=d["title"], action=c.action, why=c.why)
        if fixes:
            self.recompute()

    def recompute(self) -> None:
        self.version += 1
        self.cascade = simulate(self.net, self.disruptions)
        self.emit("picture", disruptions=copy.deepcopy(self.disruptions), cascade=self.cascade)
