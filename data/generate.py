"""Builds data/network.json: one operating day for a fictional airline.

Rotations are written by hand so that the day is realistic; times, loads and
flight numbers are derived. Deterministic: running it twice gives the same file.
"""
import json, math, random
from pathlib import Path

random.seed(7)
AIRPORTS = {
    "DEL": ("Delhi", 28.56, 77.10), "BOM": ("Mumbai", 19.09, 72.87), "BLR": ("Bengaluru", 13.20, 77.71),
    "MAA": ("Chennai", 12.99, 80.17), "HYD": ("Hyderabad", 17.24, 78.43), "CCU": ("Kolkata", 22.65, 88.45),
    "COK": ("Kochi", 10.15, 76.40), "GOI": ("Goa", 15.38, 73.83), "PNQ": ("Pune", 18.58, 73.92),
    "AMD": ("Ahmedabad", 23.07, 72.63), "JAI": ("Jaipur", 26.82, 75.81), "IXC": ("Chandigarh", 30.67, 76.79),
    "LKO": ("Lucknow", 26.76, 80.88), "GAU": ("Guwahati", 26.11, 91.59), "DXB": ("Dubai", 25.25, 55.36),
    "SIN": ("Singapore", 1.36, 103.99),
}
INTL = {"DXB", "SIN"}
# tail: (type, first departure, stations flown in order)
LINES = {
    "VT-MZA": ("A320neo", "06:50", "DEL BOM DEL BLR DEL"),
    "VT-MZB": ("A320neo", "06:30", "BOM DEL BOM COK BOM"),
    "VT-MZC": ("A320neo", "06:25", "BLR DEL BLR CCU BLR"),
    "VT-MZD": ("A320neo", "07:00", "HYD DEL HYD BOM HYD"),
    "VT-MZE": ("A320neo", "06:40", "CCU DEL CCU GAU CCU"),
    "VT-MZF": ("A320neo", "07:10", "BOM BLR BOM DXB BOM"),
    "VT-MZG": ("A320neo", "07:00", "MAA BOM MAA DEL MAA"),
    "VT-MZH": ("A320neo", "07:30", "BLR BOM GOI BOM BLR"),
    "VT-MZJ": ("A320neo", "09:40", "DEL GAU DEL AMD DEL"),
    "VT-MZK": ("A320neo", "08:15", "MAA SIN MAA HYD MAA"),
    "VT-MZL": ("A320neo", "11:15", "DEL DXB DEL LKO DEL"),
    "VT-MZM": ("A320neo", "07:20", "COK BLR COK HYD COK"),
    "VT-MRA": ("ATR72", "07:00", "BLR MAA BLR MAA BLR COK BLR"),
    "VT-MRB": ("ATR72", "07:15", "HYD GOI HYD PNQ HYD MAA HYD"),
    "VT-MRC": ("ATR72", "08:20", "DEL JAI DEL IXC DEL JAI DEL"),
}
SEATS = {"A320neo": 186, "ATR72": 72}
MIN_TURN = {"A320neo": 35, "ATR72": 25}

def mins(t): h, m = t.split(":"); return int(h) * 60 + int(m)
def hhmm(m): return f"{m // 60:02d}:{m % 60:02d}"
def km(a, b):
    (_, la1, lo1), (_, la2, lo2) = AIRPORTS[a], AIRPORTS[b]
    p1, p2 = math.radians(la1), math.radians(la2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lo2 - lo1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))
def block(a, b, typ):
    raw = 32 + km(a, b) / 13.2 if typ == "A320neo" else 24 + km(a, b) / 7.6
    return int(math.ceil(raw / 5) * 5)

def build_flights():
    flights, n = [], 101
    for tail, (typ, start, path) in LINES.items():
        stops, t = path.split(), mins(start)
        for i, (a, b) in enumerate(zip(stops, stops[1:])):
            dur = block(a, b, typ)
            flights.append(dict(id=f"MZ{n}", tail=tail, type=typ, leg=i + 1, origin=a, dest=b, std=t, sta=t + dur,
                                seats=SEATS[typ], pax=int(SEATS[typ] * random.uniform(.72, .98)), intl=bool({a, b} & INTL)))
            n += 1
            t += dur + MIN_TURN[typ] + (25 if {a, b} & INTL else random.choice([5, 10, 15, 20] if typ == "A320neo" else [0, 5, 10]))
            t = math.ceil(t / 5) * 5
        n = (n // 10 + 1) * 10 + 1
    return flights

# crew: (type, base, legs in order as "tail:leg")
CREWS = {
    "C01": ("A320neo", "DEL", "MZA:1 MZA:2"), "C02": ("A320neo", "DEL", "MZA:3 MZA:4"),
    "C03": ("A320neo", "BOM", "MZB:1 MZB:2 MZB:3 MZB:4"),
    "C04": ("A320neo", "BLR", "MZC:1 MZC:2"), "C05": ("A320neo", "BLR", "MZC:3 MZC:4"),
    "C06": ("A320neo", "HYD", "MZD:1 MZD:2"), "C07": ("A320neo", "HYD", "MZD:3 MZD:4"),
    "C08": ("A320neo", "CCU", "MZE:1 MZE:2 MZE:3 MZE:4"),
    "C09": ("A320neo", "BOM", "MZF:1 MZF:2"), "C10": ("A320neo", "BOM", "MZF:3 MZF:4"),
    "C11": ("A320neo", "MAA", "MZG:1 MZH:2 MZH:3 MZH:4"), "C12": ("A320neo", "MAA", "MZG:3 MZG:4"),
    "C13": ("A320neo", "BLR", "MZH:1 MZG:2"),
    "C14": ("A320neo", "DEL", "MZJ:1 MZJ:2"), "C15": ("A320neo", "DEL", "MZJ:3 MZJ:4"),
    "C16": ("A320neo", "MAA", "MZK:1 MZK:2"), "C17": ("A320neo", "MAA", "MZK:3 MZK:4"),
    "C18": ("A320neo", "DEL", "MZL:1 MZL:2"), "C19": ("A320neo", "DEL", "MZL:3 MZL:4"),
    "C20": ("A320neo", "COK", "MZM:1 MZM:2 MZM:3 MZM:4"),
    "C21": ("ATR72", "BLR", "MRA:1 MRA:2 MRA:3 MRA:4 MRA:5 MRA:6"),
    "C22": ("ATR72", "HYD", "MRB:1 MRB:2 MRB:3 MRB:4"), "C23": ("ATR72", "HYD", "MRB:5 MRB:6"),
    "C24": ("ATR72", "DEL", "MRC:1 MRC:2 MRC:3 MRC:4 MRC:5 MRC:6"),
}
STANDBY = [
    {"id": "SB-BOM", "type": "A320neo", "base": "BOM", "available_from": 480},
    {"id": "SB-DEL", "type": "A320neo", "base": "DEL", "available_from": 540},
    {"id": "SB-BLR", "type": "A320neo", "base": "BLR", "available_from": 420},
]

def build_connections(flights):
    """Passengers connecting between our own flights at the same airport."""
    out, seen = [], {}
    for a in flights:
        for b in flights:
            mct = 75 if a["intl"] or b["intl"] else 45
            gap = b["std"] - a["sta"]
            if a["dest"] == b["origin"] and b["dest"] != a["origin"] and a["tail"] != b["tail"] and mct <= gap <= 150:
                if random.random() < .62 and seen.get(b["id"], 0) < 45:
                    n = random.randint(3, 21)
                    seen[b["id"]] = seen.get(b["id"], 0) + n
                    out.append({"from": a["id"], "to": b["id"], "pax": n, "mct": mct})
    return out

if __name__ == "__main__":
    flights = build_flights()
    by_leg = {(f["tail"][3:], f["leg"]): f for f in flights}
    for cid, (typ, base, legs) in CREWS.items():
        prev = None
        for ref in legs.split():
            tail, leg = ref.split(":")
            f = by_leg[(tail, int(leg))]
            assert "crew" not in f and f["type"] == typ, ref
            assert prev is None or (prev["dest"] == f["origin"] and f["std"] - prev["sta"] >= 25), ref
            f["crew"], prev = cid, f
    assert all("crew" in f for f in flights)
    # What the airline's own status board shows at 06:10
    board = {"MZ101": ("delayed", 30), "MZ241": ("delayed", 20), "MZ231": ("cancelled", 0), "MZ232": ("cancelled", 0)}
    for f in flights:
        f["board_status"], f["board_delay"] = board.get(f["id"], ("on_time", 0))
    net = {
        "airline": "Meridian Air", "date": "2026-12-30", "now": 370,
        "airports": {k: {"name": n, "lat": la, "lon": lo} for k, (n, la, lo) in AIRPORTS.items()},
        "aircraft": [{"id": t, "type": v[0], "start": v[2].split()[0], "min_turn": MIN_TURN[v[0]], "spare": False} for t, v in LINES.items()]
        + [{"id": "VT-MZS", "type": "A320neo", "start": "BOM", "min_turn": 35, "spare": True}],
        "crews": [{"id": c, "type": v[0], "base": v[1]} for c, v in CREWS.items()],
        "standby": STANDBY, "flights": flights, "connections": build_connections(flights),
    }
    Path(__file__).with_name("network.json").write_text(json.dumps(net, indent=1))
    print(len(flights), "flights", len(net["connections"]), "connections", sum(c["pax"] for c in net["connections"]), "connecting pax")
