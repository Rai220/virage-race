"""Validate an entire finish before accepting it. Only timed runs have a finish flag."""

import hashlib
import hmac
import json
import re
from uuid import UUID

from .auth import digest


class Invalid(Exception):
    def __init__(self, status=400):
        self.status = status


def require(condition, status=400):
    if not condition:
        raise Invalid(status)


def integer(value, low=0, high=2**53 - 1):
    require(type(value) is int and low <= value <= high)
    return value


def uuid(value):
    require(isinstance(value, str) and len(value) == 36)
    try:
        parsed = UUID(value)
    except ValueError:
        raise Invalid() from None
    require(parsed.version == 4 and str(parsed) == value)
    return value


def name(value):
    require(isinstance(value, str) and 1 <= len(value) <= 120 and "\x00" not in value)
    try:
        value.encode()
    except UnicodeError:
        raise Invalid() from None
    return value


def validate(race):
    rid = uuid(race.get("id"))
    start = integer(race.get("started_at"), 1)
    end = integer(race.get("ended_at"), start)
    elapsed = integer(race.get("elapsed_ms"), 0, end - start)
    mode = race.get("mode")
    require(mode in ("mass", "staggered"))
    limit = integer(race.get("limit_ms"))
    minimum = integer(race.get("minimum_ms"))
    decoder = integer(race.get("start_decoder_ms"), -(2**31), 2**32 - 1)
    pauses = race.get("pauses")
    require(isinstance(pauses, list) and len(pauses) <= 10000)
    previous = start
    paused = 0
    for interval in pauses:
        require(isinstance(interval, list) and len(interval) == 2)
        left = integer(interval[0], previous, end)
        previous = integer(interval[1], left, end)
        paused += previous - left
    require(elapsed == end - start - paused)

    passes = race.get("passings")
    require(isinstance(passes, list) and 1 <= len(passes) <= 25000)
    accepted = {}
    rows = []
    for index, item in enumerate(passes, start=1):
        require(isinstance(item, dict))
        tid = integer(item.get("tid"), 0, 65535)
        at = integer(item.get("at"), start, end)
        tick = integer(item.get("decoder_ms"), -(2**31), 2**32 - 1)
        status = item.get("status")
        require(status in ("start", "lap", "paused", "finished", "late", "short"))
        lap = number = None
        if status == "start":
            require(tid not in accepted)
            accepted[tid] = (tick, [])
            number = 0
        elif status == "lap":
            require(tid in accepted)
            last, laps = accepted[tid]
            lap = integer(item.get("lap_ms"), 1, 2**32 - 1)
            require(lap == tick - last)
            laps.append(lap)
            number = len(laps)
            accepted[tid] = (tick, laps)
        rows.append(
            (
                rid,
                index,
                at,
                tid,
                name(item.get("name")),
                tick,
                status,
                number,
                lap,
                integer(item.get("minimum_ms")),
            )
        )

    results = race.get("results")
    require(isinstance(results, list) and len(results) == len(accepted))
    standings = []
    for position, item in enumerate(results, start=1):
        require(isinstance(item, dict))
        tid = integer(item.get("tid"), 0, 65535)
        require(tid in accepted)
        last, laps = accepted.pop(tid)
        count = len(laps)
        require(integer(item.get("laps")) == count)
        require(type(item.get("finished")) is bool)
        total = integer(item.get("total_ms"), -(2**33), 2**33)
        require(last - decoder == total)
        best3 = min((sum(laps[i : i + 3]) for i in range(count - 2)), default=None)
        average = (sum(laps) + count // 2) // count if count else None
        standings.append(
            (
                rid,
                tid,
                position,
                name(item.get("name")),
                int(item["finished"]),
                total,
                count,
                min(laps, default=None),
                average,
                best3,
                laps[-1] if count else None,
            )
        )
    require(standings == sorted(standings, key=lambda row: (-row[6], row[5], row[1])))
    return (start, end, elapsed, mode, limit, minimum, decoder, json.dumps(pauses)), rows, standings


def ingest(db, payload, received_at):
    browser = uuid(payload.get("browser_id"))
    key = payload.get("write_key")
    require(isinstance(key, str) and re.fullmatch("[0-9a-f]{64}", key))
    write_hash = digest(key)
    races = payload.get("races")
    require(payload.get("version") == 1 and isinstance(races, list) and 1 <= len(races) <= 20)
    owner = db.execute("SELECT write_hash FROM browsers WHERE id=?", (browser,)).fetchone()
    if owner is None:
        db.execute("INSERT INTO browsers VALUES (?,?)", (browser, write_hash))
    else:
        require(hmac.compare_digest(owner[0], write_hash), 409)
    saved = []
    for race in races:
        require(isinstance(race, dict))
        rid = uuid(race.get("id"))
        fingerprint = hashlib.sha256(
            json.dumps(race, sort_keys=True, separators=(",", ":")).encode()
        ).digest()
        existing = db.execute("SELECT browser_id, digest FROM races WHERE id=?", (rid,)).fetchone()
        if existing:
            require(existing[0] == browser and hmac.compare_digest(existing[1], fingerprint), 409)
        else:
            header, rows, results = validate(race)
            db.execute(
                "INSERT INTO races VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (rid, browser, fingerprint, *header[:2], received_at, *header[2:]),
            )
            db.executemany("INSERT INTO passings VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
            db.executemany("INSERT INTO results VALUES (?,?,?,?,?,?,?,?,?,?,?)", results)
        saved.append(rid)
    return {"saved": saved}


def rename_browser(db, payload):
    browser = uuid(payload.get("browser_id"))
    value = payload.get("name")
    require(isinstance(value, str))
    value = value.strip()
    require(len(value) <= 64 and value.isprintable())
    require(db.execute("SELECT 1 FROM browsers WHERE id=?", (browser,)).fetchone(), 404)
    db.execute(
        """INSERT INTO browser_labels(browser_id, name) VALUES (?, ?)
        ON CONFLICT(browser_id) DO UPDATE SET name=excluded.name
        WHERE name <> excluded.name""",
        (browser, value),
    )
    return {"browser_id": browser, "browser_name": value}
