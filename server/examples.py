"""Optional admin-only examples. Never run at startup or on anonymous writes."""

import secrets
from random import Random
from uuid import uuid4

from .races import ingest

TRACKS = [
    ("Основная трасса", [(117, "Алиса"), (208, "Ваня"), (315, "Миша"), (422, "Лиза")]),
    ("Малый зал", [(501, "Кирилл"), (608, "Соня"), (720, "Даня")]),
]


def example(start, drivers, index):
    rng = Random(index)
    mode = "staggered" if index in (1, 4) else "mass"
    limit = [60000, 120000, 0][index % 3]
    decoder = 54000 + index * 218000
    results, passes = [], []
    for slot, (tid, name) in enumerate(drivers):
        first = 1200 + slot * (3500 if mode == "staggered" else 280) + rng.randrange(160)
        deadline = (first if mode == "staggered" else 0) + (limit or 90000)
        pace = 8500 + (index + slot) % len(drivers) * 415 + (1200 if index < 3 else 0)
        tick, laps, lap = first, 0, None
        while True:
            passes.append(
                {
                    "tid": tid,
                    "name": name,
                    "at": start + tick,
                    "decoder_ms": decoder + tick,
                    "status": "lap" if laps else "start",
                    "lap_ms": lap,
                    "minimum_ms": 2000,
                }
            )
            if tick >= deadline:
                break
            lap = pace + rng.randint(-570, 670)
            if not limit and tick + lap > deadline:
                break
            tick += lap
            laps += 1
        results.append(
            {"tid": tid, "name": name, "total_ms": tick, "laps": laps, "finished": bool(limit)}
        )
    passes.sort(key=lambda p: p["at"])
    results.sort(key=lambda r: (-r["laps"], r["total_ms"], r["tid"]))
    elapsed = passes[-1]["at"] - start + 1800 if limit else 90000
    return {
        "id": str(uuid4()),
        "started_at": start,
        "ended_at": start + elapsed,
        "elapsed_ms": elapsed,
        "mode": mode,
        "limit_ms": limit,
        "minimum_ms": 2000,
        "start_decoder_ms": decoder,
        "pauses": [],
        "passings": passes,
        "results": results,
    }


def seed(db, now):
    # One transaction and only synthetic browser IDs. Repeated calls preserve edited names.
    if db.execute("SELECT 1 FROM browser_labels WHERE is_demo=1").fetchone():
        return {"created": 0}
    latest = (now // 900000 - 1) * 900000
    offsets = [0, 20, 40, 24 * 60, 24 * 60 + 20, 48 * 60]
    for number, (label, drivers) in enumerate(TRACKS):
        browser = str(uuid4())
        races = [
            example(latest - offsets[i] * 60000, drivers, i) for i in range(number * 3, number * 3 + 3)
        ]
        ingest(
            db,
            {"version": 1, "browser_id": browser, "write_key": secrets.token_hex(32), "races": races},
            now,
        )
        db.execute(
            "INSERT INTO browser_labels(browser_id, name, is_demo) VALUES (?,?,1)", (browser, label)
        )
    return {"created": len(offsets)}
