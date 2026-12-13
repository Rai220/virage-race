"""Optional loopback-only preview. Uses a local vault and no Modal credentials."""

import getpass
import os
from pathlib import Path

from flask import send_from_directory

from server import auth, storage
from server.api import create_app

ROOT = Path(__file__).resolve().parents[1]


def preview(folder, password):
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    keyfile = folder / "local.key"
    if not keyfile.exists():
        keyfile.write_bytes(os.urandom(32))
        (folder / "state-00000000000000000000-init.enc").write_bytes(
            storage.seal(storage.initial(), keyfile.read_bytes())
        )
    vault = storage.Vault(None, folder, keyfile.read_bytes())
    app = create_app(
        vault, auth.password_hash(password), ["http://127.0.0.1:8791", "http://localhost:8791"]
    )

    @app.get("/")
    @app.get("/admin/")
    @app.get("/<path:file>")
    def static_file(file=""):
        from flask import abort, request

        file = file or ("admin/index.html" if request.path == "/admin/" else "index.html")
        if file not in {
            "index.html",
            "logo.png",
            "archive.js",
            "api-config.js",
            "admin/index.html",
            "admin/admin.css",
            "admin/admin.js",
        }:
            abort(404)
        return send_from_directory(ROOT, file)

    return app, vault


if __name__ == "__main__":
    os.umask(0o077)
    password = getpass.getpass("Отдельный пароль локального стенда: ")
    if not password:
        raise SystemExit("Введите непустой пароль.")
    app, _ = preview(ROOT / "local" / "preview", password)
    app.run(host="127.0.0.1", port=8791, debug=False)
