import logging
import re
import threading
import time
from collections import defaultdict, deque

from flask import Flask, abort, g, jsonify, request
from werkzeug.exceptions import HTTPException

from . import auth, races, reports


def now_ms():
    return time.time_ns() // 1_000_000


def create_app(vault, verifier, origins, *, trust_proxy=False):
    app = Flask(__name__, static_folder=None)
    app.config.update(MAX_CONTENT_LENGTH=6 * 1024 * 1024, PROPAGATE_EXCEPTIONS=False)
    attempts = defaultdict(deque)
    lock = threading.Lock()

    def throttle(bucket, maximum):
        # Single worker. A cold start clears these short, in-memory rate limits.
        ip = request.remote_addr
        if trust_proxy:
            ip = request.headers.get("X-Forwarded-For", "").split(",")[-1].strip() or ip
        now = time.monotonic()
        with lock:
            if len(attempts) > 2048:
                for key in list(attempts):
                    if not attempts[key] or attempts[key][-1] <= now - 60:
                        del attempts[key]
                if len(attempts) > 2048:
                    abort(429)
            queue = attempts[(bucket, ip)]
            while queue and queue[0] <= now - 60:
                queue.popleft()
            if len(queue) >= maximum:
                abort(429)
            queue.append(now)

    @app.before_request
    def check_request():
        if not request.path.startswith("/api/v1/"):
            return None
        if request.headers.get("Origin") not in (None, *origins):
            abort(403)
        if request.method == "OPTIONS":
            return "", 204
        if request.method == "POST":
            if request.mimetype != "application/json":
                abort(415)
            if request.path != "/api/v1/races" and (request.content_length or 0) > 4096:
                abort(413)
            if request.path.startswith("/api/v1/admin/") and request.path != "/api/v1/admin/login":
                header = request.headers.get("Authorization", "")
                if not re.fullmatch("Bearer [a-zA-Z0-9_-]{43}", header):
                    abort(401)
                g.session_hash = auth.digest(verifier + header[7:])
            g.payload = request.get_json()
            if not isinstance(g.payload, dict):
                abort(400)
        return None

    @app.after_request
    def secure(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.vary.add("Origin")
        origin = request.headers.get("Origin")
        if origin in origins:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
            response.headers["Access-Control-Allow-Methods"] = "POST, GET, OPTIONS"
            response.headers["Access-Control-Max-Age"] = "3600"
        return response

    @app.errorhandler(Exception)
    def error(exc):
        if isinstance(exc, HTTPException):
            status = exc.code
        elif isinstance(exc, races.Invalid):
            status = exc.status
        elif isinstance(exc, (UnicodeError, RecursionError)):
            status = 400
        else:
            # Do not log names, request bodies, passwords or authorization headers.
            logging.error("Virage request failed (%s)", type(exc).__name__)
            status = 503
        return jsonify(error=status), status

    @app.get("/api/v1/health")
    def health():
        return vault.run(lambda db: {"ok": db.execute("SELECT 1").fetchone()[0] == 1})

    @app.post("/api/v1/races")
    def save():
        throttle("save", 60)
        return vault.run(lambda db: races.ingest(db, g.payload, now_ms()))

    @app.post("/api/v1/admin/login")
    def login():
        throttle("login", 8)
        if not auth.matches(g.payload.get("password"), verifier):
            abort(401)
        return vault.run(lambda db: auth.login(db, now_ms(), verifier))

    @app.post("/api/v1/admin/<action>")
    def admin(action):
        def run(db):
            if not db.execute(
                "SELECT 1 FROM sessions WHERE digest=? AND expires_at>?", (g.session_hash, now_ms())
            ).fetchone():
                abort(401)
            if action == "logout":
                db.execute("DELETE FROM sessions WHERE digest=?", (g.session_hash,))
                return {"ok": True}
            if action == "report":
                return reports.report(db, g.payload)
            if action == "race":
                return reports.detail(db, g.payload)
            if action == "browser-name":
                return races.rename_browser(db, g.payload)
            if action == "examples":
                from .examples import seed

                return seed(db, now_ms())
            abort(404)

        return vault.run(run)

    return app
