# Meridian Air disruption desk

A team of AI agents that reads an airline's overnight messages, works out which of 66 flights are really in trouble,
and ranks the decisions a duty manager has to make. Meridian Air and all its data are fictional.

    ./run.sh        # then open http://localhost:8000

New here? Click **Show me around** for an 11-step tour on a real recorded result. It needs no model access.

A live analysis makes about a dozen model calls and takes a few minutes. Finished runs are saved and can be replayed
from "Recorded runs", which needs no model access.

## Why it needs AI

The status board shows 4 problem flights. The other problems exist only in text: raw weather reports, NOTAMs in UTC,
a mechanic's note, a training record. No message names the flights it affects, and some only matter in combination.
One example: an autoland fault on VT-MZC is harmless, and so is Delhi fog for most aircraft. Together they mean MZ121
cannot land. 8 of the 24 messages are noise that must be ruled out.

| Work | Done by |
|---|---|
| Reading messages, linking them, ruling out noise | Agents |
| Judging consequences, choosing options to test, ranking | Agents |
| Delay propagation, duty hours, connections | `backend/engine.py`, plain code |
| Cancelling anything | A person |

Agents never do the sums, and everything they submit is checked against real flight, crew and message IDs. Invalid work
is sent back to them.

## The team (deepagents)

    Duty manager (lead)
      1. Weather and airspace | Fleet and crew messages          in parallel
      2. Aircraft | Crew | Passengers and cargo | Challenger     in parallel
      3. Recovery strategist: simulates options, ranks flights
      4. Duty manager publishes the brief

The challenger re-reads every message and tries to prove its colleagues wrong.
After a run you can send a new message or ask a question; the lead agent picks which specialists to involve.
Messages can add a problem, change one for better or worse, close it, or be ruled out.

## Accuracy check

`data/answer_key.json` lists the 8 planted problems. The agents never see it. Each full run is scored for misses and
false alarms, shown at the bottom of the page. It tests one scenario, so it is a sanity check, not a benchmark.

## Model provider

Set `LLM_PROVIDER` in `.env`. `azure` is what this was built and tested on. `bedrock` uses Amazon Bedrock through
`ChatBedrockConverse`; set `BEDROCK_MODEL_ID` and AWS credentials. The Bedrock path has not been run yet.

## Limits

- Crew duty limits, turnaround times and queue delays are simplified, not regulatory values.
- Data is static JSON. Live use would replace `data/*.json` with feeds from operations systems.
- Live runs are held in memory; a restart keeps recordings but ends conversations.
- There is no login. Run it locally.

## Files

    backend/agents.py     team, prompts, tools        backend/engine.py     knock-on model, scoring
    backend/schemas.py    what agents may submit      backend/run_state.py  state and event log
    backend/main.py       API                         data/generate.py      rebuilds network.json

Tests: `.venv/bin/python -m pytest`
