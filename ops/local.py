"""Loopback preview. Only the static app is served, never user files or an API."""

from pathlib import Path

from flask import Flask, abort, request, send_from_directory

ROOT = Path(__file__).resolve().parents[1]
FILES = {
    "index.html",
    "logo.png",
    "local-archive.js",
    "race-rules.js",
    "admin/index.html",
    "admin/admin.css",
    "admin/admin.js",
    "admin/reports.js",
}


def preview():
    app = Flask(__name__, static_folder=None)

    @app.get("/")
    @app.get("/admin/")
    @app.get("/<path:file>")
    def static_file(file=""):
        file = file or ("admin/index.html" if request.path == "/admin/" else "index.html")
        if file not in FILES:
            abort(404)
        return send_from_directory(ROOT, file)

    return app


if __name__ == "__main__":
    preview().run(host="127.0.0.1", port=8791, debug=False)
