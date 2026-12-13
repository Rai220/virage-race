"""Read-only reports. Times in the API are Unix milliseconds, including filter bounds."""

import json

from .races import integer, require, uuid

COLUMNS = """
    SELECT r.id AS race_id, r.browser_id, coalesce(b.name, '') AS browser_name, coalesce(b.is_demo, 0) AS is_demo,
           r.mode, r.started_at, r.elapsed_ms, r.limit_ms,
           p.n, p.at, p.decoder_ms, p.tid, p.status, p.lap_no, p.lap_ms, p.minimum_ms,
           p.name AS signal_name, coalesce(s.name, p.name) AS driver, s.position, s.finished
    FROM races r LEFT JOIN browser_labels b ON b.browser_id=r.browser_id JOIN passings p ON r.id=p.race_id
    LEFT JOIN results s ON s.race_id=p.race_id AND s.tid=p.tid
"""

REPORTS = {
    "races": """
        SELECT m.race_id, m.started_at, m.elapsed_ms, m.mode, m.limit_ms, m.browser_id,
               m.browser_name, m.is_demo, count(DISTINCT m.tid) AS drivers, count(*) AS passings,
               count(m.lap_ms) AS laps, min(m.lap_ms) AS best_ms,
               w.name AS winner, w.laps AS winner_laps
        FROM matched m LEFT JOIN results w ON w.race_id=m.race_id AND w.position=1
        GROUP BY m.race_id ORDER BY m.started_at DESC, m.race_id DESC
    """,
    "results": """
        SELECT m.browser_id, m.browser_name, m.is_demo, m.started_at, m.mode, m.driver, s.*
        FROM matched m JOIN results s ON s.race_id=m.race_id AND s.tid=m.tid
        WHERE m.status='start'
        ORDER BY m.started_at DESC, m.race_id DESC, s.position
    """,
    "drivers": """
        SELECT browser_id, browser_name, is_demo, tid, driver, count(DISTINCT race_id) AS races, count(*) AS passings,
               count(lap_ms) AS laps, min(lap_ms) AS best_ms, round(avg(lap_ms)) AS avg_ms,
               min(at) AS first_at, max(at) AS last_at
        FROM matched GROUP BY browser_id, tid, driver
        ORDER BY last_at DESC, browser_id, tid, driver
    """,
    "passings": """
        SELECT * FROM matched ORDER BY started_at DESC, race_id DESC, n
    """,
    "browsers": """
        SELECT browser_id, browser_name, is_demo, count(DISTINCT race_id) AS races,
               count(DISTINCT tid) AS transponders, count(*) AS passings, count(lap_ms) AS laps,
               min(started_at) AS first_at, max(started_at) AS last_at
        FROM matched GROUP BY browser_id ORDER BY last_at DESC, browser_id
    """,
}


def report(db, fields):
    tab = fields.get("tab", "races")
    require(isinstance(tab, str) and tab in REPORTS)
    browser = fields.get("browser", "")
    driver = fields.get("driver", "")
    mode = fields.get("mode", "")
    scope = fields.get("scope", "")
    require(scope in ("", "real", "demo"))
    require(isinstance(browser, str) and len(browser) <= 64)
    require(isinstance(driver, str) and len(driver) <= 120)
    require(mode in ("", "mass", "staggered"))
    limit = integer(fields.get("limit", 30), 1, 1000)
    offset = integer(fields.get("offset", 0))
    start = integer(fields.get("from", 0))
    end = integer(fields.get("until", 2**53 - 1), start)
    params = [start, end]
    conditions = ["r.started_at>=?", "r.started_at<?"]
    if scope:
        conditions.append("coalesce(b.is_demo, 0)=?")
        params.append(int(scope == "demo"))
    if len(browser) == 36 and browser.count("-") == 4:
        conditions.append("r.browser_id=?")
        params.append(browser.lower())
    elif browser:
        conditions.append("(instr(r.browser_id, ?) > 0 OR instr(fold(coalesce(b.name, '')), ?) > 0)")
        params.extend((browser.lower(), browser.casefold()))
    if mode:
        conditions.append("r.mode=?")
        params.append(mode)
    if driver:
        conditions.append("(instr(fold(coalesce(s.name, p.name)), ?) > 0 OR cast(p.tid AS TEXT)=?)")
        params.extend((driver.casefold(), driver.removeprefix("#")))
    if fields.get("race_id"):
        conditions.append("r.id=?")
        params.append(uuid(fields["race_id"]))
    # Pin subsequent pages and exports to the rows visible on the first request.
    last = db.execute("SELECT coalesce(max(rowid), 0) FROM races").fetchone()[0]
    cursor = integer(fields.get("cursor", last))
    conditions.append("r.rowid<=?")
    params.append(cursor)
    cte = "WITH matched AS (" + COLUMNS + " WHERE " + " AND ".join(conditions) + ") "
    data = db.execute(cte + REPORTS[tab] + " LIMIT ? OFFSET ?", [*params, limit + 1, offset]).fetchall()
    response = {"rows": [dict(r) for r in data[:limit]], "more": len(data) > limit, "cursor": cursor}
    if not offset:
        response["stats"] = dict(
            db.execute(
                cte
                + """
            SELECT count(DISTINCT race_id) AS races, count(DISTINCT browser_id) AS browsers,
                   count(*) AS passings, count(lap_ms) AS laps, min(lap_ms) AS best_ms
            FROM matched
        """,
                params,
            ).fetchone()
        )
    return response


def detail(db, fields):
    rid = uuid(fields.get("race_id"))
    header = db.execute(
        """
        SELECT r.id, r.browser_id, coalesce(b.name, '') AS browser_name, coalesce(b.is_demo, 0) AS is_demo, mode, started_at, ended_at, received_at,
               elapsed_ms, limit_ms, minimum_ms, start_decoder_ms, pauses
        FROM races r LEFT JOIN browser_labels b ON b.browser_id=r.browser_id WHERE r.id=?
    """,
        (rid,),
    ).fetchone()
    require(header, 404)
    race = dict(header)
    race["pauses"] = json.loads(race["pauses"])
    race["results"] = [
        dict(row)
        for row in db.execute("SELECT * FROM results WHERE race_id=? ORDER BY position", (rid,))
    ]
    race["passings"] = [
        dict(row)
        for row in db.execute(
            """
        SELECT n, at, tid, name, decoder_ms, status, lap_no, lap_ms, minimum_ms
        FROM passings WHERE race_id=? ORDER BY n
    """,
            (rid,),
        )
    ]
    return race
