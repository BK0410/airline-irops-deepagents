"""What the agents are allowed to submit. Tool calls that don't fit are sent back to them."""
from typing import Literal, Optional

from pydantic import BaseModel, Field


class Effect(BaseModel):
    type: Literal["flight_delay", "aircraft_out", "crew_out", "airport_delay", "airport_closed", "cat3_only", "cat3_loss"] = Field(
        description="flight_delay: one flight late for its own reason. aircraft_out / crew_out: unavailable until `end`. "
        "airport_delay: average queue delay in a window. airport_closed: no movements in a window. "
        "cat3_only: airport accepts only CAT III capable aircraft AND crews in a window. "
        "cat3_loss: this tail or crew cannot do CAT III landings today.")
    target: str = Field(description="Flight (MZ101), tail (VT-MZA), crew (C01) or airport (DEL)")
    start: str = Field("00:00", description="HH:MM India time")
    end: Optional[str] = Field(None, description="HH:MM India time. null only if there is genuinely no estimate")
    delay_min: int = Field(0, ge=0, le=600)
    movement: Literal["departures", "arrivals", "both"] = "both"


class Disruption(BaseModel):
    title: str = Field(description="Plain, under 10 words")
    cause: Literal["weather", "airport restriction", "aircraft", "crew", "ground equipment", "other"]
    evidence: list[str] = Field(description="IDs of the messages this rests on", min_length=1)
    reasoning: str = Field(description="How the messages lead to these effects, including unit or time-zone conversions. Max 45 words")
    confidence: float = Field(ge=0, le=1)
    effects: list[Effect] = Field(min_length=1)


class Dismissed(BaseModel):
    signal: str
    why: str = Field(description="Max 15 words")


class Correction(BaseModel):
    disruption_id: str
    action: Literal["withdraw", "replace_effects"]
    why: str = Field(description="What changed or was wrong. Max 30 words")
    effects: list[Effect] = Field([], description="For replace_effects: the COMPLETE new set of effects, not just the changed one")
    evidence: list[str] = Field([], description="IDs of messages supporting this change")


class Finding(BaseModel):
    headline: str = Field(description="One plain sentence, max 18 words")
    detail: str = Field(description="Why it matters and the chain that causes it. Max 45 words")
    flights: list[str] = Field(min_length=1)
    severity: Literal["critical", "high", "medium"]


class Option(BaseModel):
    type: Literal["swap_aircraft", "use_standby_crew", "delay_crew_report", "hold_flight", "drop_flights"] = Field(
        description="swap_aircraft: tails a and b exchange every flight from from_time. use_standby_crew: standby a flies `flights`. "
        "delay_crew_report: crew a signs on `minutes` later (resets their duty clock). hold_flight: hold flight a by `minutes`. "
        "drop_flights: show the effect of not flying `flights` (evidence for a human, never a decision)")
    a: str = ""
    b: str = ""
    from_time: str = "00:00"
    minutes: int = Field(0, ge=0, le=600)
    flights: list[str] = []


class Choice(BaseModel):
    action: str = Field(description="Max 20 words")
    tradeoff: str = Field(description="What it costs. Max 25 words")
    plan_id: Optional[str] = Field(None, description="ID of the simulated plan backing this, e.g. P2")


class Priority(BaseModel):
    flight: str
    tier: Literal["critical", "high", "watch"]
    why: str = Field(description="Why it ranks here: chain, people, deadlines. Max 45 words")
    decision: str = Field(description="The question the duty manager must answer. Max 20 words")
    decide_by: str = Field(description="HH:MM India time, the last moment the best option still works")
    choices: list[Choice] = Field(min_length=1, max_length=3)
    evidence: list[str] = Field(description="Message IDs", default=[])
