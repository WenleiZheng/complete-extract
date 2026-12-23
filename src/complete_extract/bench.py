"""Run both extractors against each fault and compare what they return with what they claim."""

from .api import Parcel, ParcelAPI, make_parcels
from .client import ExtractionError, Extractor, naive

HORIZON = 100_000


def _burst() -> list[Parcel]:
    """1,500 parcels in the same second, same status, same depot: no filter can separate them."""
    return make_parcels() + [Parcel(10_000 + i, 500, "created", "lyon") for i in range(1500)]


SCENARIOS = {
    "small data, no fault": lambda: ParcelAPI(make_parcels(800)),
    "result window (6,000 records)": lambda: ParcelAPI(make_parcels()),
    "rate limits and server errors": lambda: ParcelAPI(make_parcels(800), failure_rate=0.2),
    "short pages": lambda: ParcelAPI(make_parcels(800), hidden={50}),
    "records deleted during the run": lambda: ParcelAPI(make_parcels(800), delete_on_call={3: 40}),
    "indivisible burst": lambda: ParcelAPI(_burst()),
    "status filter silently ignored": lambda: ParcelAPI(_burst(), ignored={"status"}),
}


def run_scenarios() -> list[dict]:
    rows = []
    for name, build in SCENARIOS.items():
        row = {"scenario": name}
        for label in ("naive", "careful"):
            api = build()
            try:
                if label == "naive":
                    result = naive(api.search)
                else:
                    result = Extractor(api.search, sleep=lambda _: None).run(0, HORIZON)
            except ExtractionError:
                row[label] = {"found": None, "claims_complete": False}
                continue
            truth = api.visible_ids()
            row[label] = {"found": len(truth & result.records.keys()) / len(truth), "claims_complete": result.complete}
        rows.append(row)
    return rows


def silent_loss(outcome: dict) -> bool:
    """The failure that matters: records are missing and the result says it is complete."""
    return outcome["claims_complete"] and outcome["found"] < 1


def _cell(outcome: dict) -> str:
    if outcome["found"] is None:
        return "stopped with an error"
    claim = "says complete" if outcome["claims_complete"] else "says incomplete"
    return f"{outcome['found']:.1%}, {claim}" + (" (silent loss)" if silent_loss(outcome) else "")


def main() -> int:
    rows = run_scenarios()
    print("| scenario | usual loop | this extractor |\n|---|---|---|")
    for row in rows:
        print(f"| {row['scenario']} | {_cell(row['naive'])} | {_cell(row['careful'])} |")
    careful = sum(silent_loss(r["careful"]) for r in rows)
    print(f"\nSilent losses: usual loop {sum(silent_loss(r['naive']) for r in rows)}, this extractor {careful}")
    return 1 if careful else 0
