import asyncio

import pytest

from backend.agents import build_team
from backend.engine import load_network, score, simulate
from backend.run_state import RunState
from backend.schemas import Effect


def effect(**kw):
    return {"start": 0, "end": None, "delay_min": 0, "movement": "both", **kw}


def day(*effects, options=None):
    return simulate(load_network(), [{"id": f"D{i}", "effects": [e]} for i, e in enumerate(effects, 1)], options)


GROUNDED = effect(type="aircraft_out", target="VT-MZK", end=690)


def test_network_is_consistent():
    net = load_network()
    assert len(net["flights"]) >= 50
    assert day()["totals"]["blocked"] == 0


def test_grounded_aircraft_delays_its_day_and_breaks_crew_duty():
    r = day(GROUNDED)["flights"]
    assert r["MZ191"]["delay"] == 195
    assert r["MZ192"]["parent"] == "MZ191" and r["MZ192"]["status"] == "crew_timeout"
    assert r["MZ193"]["roots"] == ["D1"]


def test_fog_and_lost_capability_only_bite_together():
    fog = effect(type="cat3_only", target="DEL", start=330, end=630)
    lost = effect(type="cat3_loss", target="VT-MZC")
    assert day(fog)["flights"]["MZ121"]["delay"] == 0
    assert day(lost)["flights"]["MZ121"]["delay"] == 0
    both = day(fog, lost)["flights"]["MZ121"]
    assert both["arr"] == 630 and both["roots"] == ["D1", "D2"]


def test_no_return_time_blocks_aircraft_and_crew_downstream():
    r = day(effect(type="aircraft_out", target="VT-MZK"))
    assert r["flights"]["MZ191"]["status"] == "no_aircraft"
    assert r["flights"]["MZ192"]["status"] == "no_aircraft"


def test_later_sign_on_fixes_duty_limit():
    fixed = day(GROUNDED, options=[{"type": "delay_crew_report", "a": "C16", "minutes": 195}])
    assert fixed["totals"]["crew_timeouts"] == 0


def test_swap_to_an_aircraft_elsewhere_is_blocked():
    r = day(options=[{"type": "swap_aircraft", "a": "VT-MZA", "b": "VT-MZS", "from_time": 0}])
    assert r["flights"]["MZ101"]["status"] == "no_aircraft"


def test_simulating_does_not_change_the_network():
    net = load_network()
    simulate(net, [], [{"type": "drop_flights", "flights": ["MZ101"]}])
    assert net == load_network()


def test_bad_effects_are_rejected():
    run = RunState()
    _, errors = run.check_effects([Effect(type="aircraft_out", target="VT-XXX"), Effect(type="airport_closed", target="DEL"),
                                   Effect(type="crew_out", target="C01", start="12:00", end="11:00")])
    assert len(errors) == 3


def test_score_reports_misses_and_false_alarms():
    s = score([{"effects": [effect(type="cat3_loss", target="C06"), effect(type="aircraft_out", target="VT-MZF")]}])
    assert s["found"] == 1 and s["false_alarms"] == ["aircraft_out VT-MZF"]


def test_followers_see_every_event():
    async def go():
        run = RunState()
        run.emit("a")
        feed = run.follow()
        first = await anext(feed)
        asyncio.get_running_loop().call_later(.01, lambda: run.emit("b"))
        return first["type"], (await asyncio.wait_for(anext(feed), 1))["type"]
    assert asyncio.run(go()) == ("a", "b")


def test_team_builds():
    assert build_team(RunState())


def _registered():
    from backend.schemas import Disruption
    run = RunState()
    e = Effect(type="aircraft_out", target="VT-MZK", end="11:30")
    d = Disruption(title="Leak", cause="aircraft", evidence=["M2"], reasoning="r", confidence=1, effects=[e])
    run.add_disruption(d, run.check_effects([e])[0], "t")
    return run


def test_good_news_shortens_and_closes_a_disruption():
    from backend.schemas import Correction
    run = _registered()
    assert run.cascade["flights"]["MZ191"]["delay"] == 195
    fix = Correction(disruption_id="D1", action="replace_effects", why="fixed", evidence=["M2"], effects=[Effect(type="aircraft_out", target="VT-MZK", end="08:30")])
    fixes, errors = run.check_corrections([fix])
    assert not errors
    run.apply_corrections(fixes, "t")
    assert run.cascade["flights"]["MZ191"]["delay"] == 15
    run.apply_corrections(run.check_corrections([Correction(disruption_id="D1", action="withdraw", why="over")])[0], "t")
    assert run.disruptions == [] and run.cascade["flights"]["MZ191"]["delay"] == 0


def test_bad_corrections_are_rejected():
    from backend.schemas import Correction
    errors = _registered().check_corrections([Correction(disruption_id="D9", action="withdraw", why="x"), Correction(disruption_id="D1", action="replace_effects", why="x")])[1]
    assert len(errors) == 2
