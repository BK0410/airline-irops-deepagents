"""HTTP API: start a run, follow it live, send it new messages or questions."""
from __future__ import annotations

import asyncio
import json
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config
from .agents import build_team, picture_text
from .engine import DATA, hhmm, load_network, score, simulate
from .run_state import RUNS, RunState

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
RUNS_LIVE: dict[str, tuple[RunState, object]] = {}
TASKS: set[asyncio.Task] = set()


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    for t in TASKS:
        t.cancel()


app = FastAPI(title="Meridian Air disruption desk", lifespan=lifespan)


class Message(BaseModel):
    kind: Literal["signal", "question"]
    text: str = Field(min_length=3, max_length=1500)


def text_of(message) -> str:
    c = message.content
    return c if isinstance(c, str) else "".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")


async def drive(run: RunState, team, prompt: str, kind: str) -> None:
    """One turn of the lead agent. Failures are shown to the user, never papered over."""
    run.finished.clear()
    before = run.cascade["totals"]
    try:
        out = await team.ainvoke({"messages": [{"role": "user", "content": prompt}]},
                                 {"configurable": {"thread_id": run.id}, "recursion_limit": 80})
        if kind == "question":
            run.emit("answer", text=text_of(out["messages"][-1]))
        else:
            if not run.brief:
                raise RuntimeError("The agents stopped before publishing a brief.")
            if kind == "full":
                run.emit("score", **score(run.disruptions))
            run.emit("complete", kind=kind, before=before, after=run.cascade["totals"])
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001 - surfaced in the UI
        run.emit("error", message=f"{type(e).__name__}: {e}"[:500])
    finally:
        run.busy = False
        run.emit("idle")
        run.save()


def launch(run: RunState, team, prompt: str, kind: str) -> None:
    run.busy = True
    task = asyncio.create_task(drive(run, team, prompt, kind))
    TASKS.add(task)
    task.add_done_callback(TASKS.discard)


@app.get("/api/network")
def network():
    net = load_network()
    return {**net, "signals": json.loads((DATA / "signals.json").read_text()), "baseline": simulate(net, []),
            "model": config.model_name(), "provider": config.PROVIDER}


@app.post("/api/runs")
async def start():
    if any(r.busy for r, _ in RUNS_LIVE.values()):
        raise HTTPException(409, "An analysis is already running.")
    run = RunState()
    team = build_team(run)
    RUNS_LIVE[run.id] = (run, team)
    launch(run, team, "Run a full analysis of today's operation.", "full")
    return {"id": run.id}


@app.get("/api/runs")
def recorded():
    out = []
    for p in sorted(RUNS.glob("*.json"), reverse=True)[:20]:
        d = json.loads(p.read_text())
        if any(e["type"] == "complete" for e in d["events"]):
            out.append({"id": d["id"], "saved": d["saved"], "seconds": d["events"][-1]["t"], "live": d["id"] in RUNS_LIVE})
    return out


@app.get("/api/tour")
def tour():
    """A real recorded run kept with the project, used by the guided tour."""
    path = DATA / "tour_run.json"
    if not path.exists():
        raise HTTPException(404, "The tour recording is missing.")
    return FileResponse(path)


@app.get("/api/live")
def live():
    """The newest run still in memory, so a refreshed page can pick it up again."""
    return {"id": next(reversed(RUNS_LIVE), None)}


@app.get("/api/runs/{run_id}/recording")
def recording(run_id: str):
    path = RUNS / f"{run_id}.json"
    if not re.fullmatch(r"[\w-]+", run_id) or not path.exists():
        raise HTTPException(404, "No such recording.")
    return FileResponse(path)


@app.get("/api/runs/{run_id}/events")
async def events(run_id: str, start: int = 0):
    if run_id not in RUNS_LIVE:
        raise HTTPException(404, "This run is no longer live. Open its recording instead.")
    run = RUNS_LIVE[run_id][0]

    async def stream():
        async for e in run.follow(start):
            yield ": keep-alive\n\n" if e is None else f"data: {json.dumps(e)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/runs/{run_id}/messages")
async def message(run_id: str, body: Message):
    if run_id not in RUNS_LIVE:
        raise HTTPException(404, "This run is no longer live. Start a new analysis.")
    run, team = RUNS_LIVE[run_id]
    if run.busy:
        raise HTTPException(409, "The agents are still working.")
    if body.kind == "question":
        run.emit("question", text=body.text)
        launch(run, team, f"QUESTION FROM A HUMAN: {body.text}\n\nThe current picture:\n{picture_text(run)}", "question")
    else:
        run.injected += 1
        s = {"id": f"N{run.injected}", "channel": "live", "source": "Live message", "time": hhmm(run.net["now"]), "text": body.text}
        run.signals.append(s)
        run.emit("signal", signal=s)
        launch(run, team, f"NEW MESSAGE ARRIVES [{s['id']}]: {body.text}\n\nThe current picture:\n{picture_text(run)}", "update")
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(FRONTEND / "index.html")


app.mount("/static", StaticFiles(directory=FRONTEND), name="static")
