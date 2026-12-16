"""Back up Cloud.ru Object Storage snapshots, recover locally and rotate the admin verifier."""

import argparse
import base64
import datetime as dt
import getpass
import os
import subprocess
from pathlib import Path

import requests

from server import auth, storage

from .cloud import HOME, NAME, authenticate, bucket_client, settings

KEY = HOME / "vault.key"
SERVICE = NAME + ".admin"


def private_file(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.open("xb") as f:
        os.fchmod(f.fileno(), 0o600)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def keychain():
    return (
        subprocess.check_output(
            ["/usr/bin/security", "find-generic-password", "-a", "admin", "-s", SERVICE, "-w"],
            stderr=subprocess.DEVNULL,
        )
        .decode()
        .strip()
    )


def prompt():
    password = getpass.getpass("Новый пароль администратора (от 16 символов): ")
    if not 16 <= len(password) <= 256 or password != getpass.getpass("Повторите пароль: "):
        raise SystemExit("Пароль слишком короткий, длинный или не совпадает.")
    return password


def backup():
    config = settings()
    client = bucket_client(config)
    bucket = config["bucket"]
    prefix = "production/"
    pages = client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix)
    names = (obj["Key"].removeprefix(prefix) for page in pages for obj in page.get("Contents", []))
    latest = storage.snapshots(names)[-1]
    blob = client.get_object(Bucket=bucket, Key=prefix + latest)["Body"].read()
    db = storage.restore(blob, KEY.read_bytes())
    counts = {
        table: db.execute("SELECT count(*) FROM " + table).fetchone()[0]
        for table in ("races", "results", "passings", "browsers", "browser_labels")
    }
    db.close()
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S%fZ")
    dest = HOME / "backups" / f"{stamp}-{latest}"
    private_file(dest, blob)
    print("Verified", counts, "·", dest)
    return dest


def change_password():
    config = settings()
    verifier = auth.password_hash(prompt())
    reply = requests.post(
        "https://secretmanager.api.cloud.ru/v2/version",
        json={
            "projectId": config["project"],
            "path": "virage-admin-verifier",
            "payload": base64.b64encode(verifier.encode()).decode(),
        },
        headers=authenticate(config),
        timeout=30,
        allow_redirects=False,
    )
    if reply.status_code != 200:
        raise RuntimeError(f"Password update failed (HTTP {reply.status_code})")
    print("Verifier changed. Restart the service and update your password manager separately.")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["backup", "restore-local", "password"])
    parser.add_argument("--source", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.command == "password":
        change_password()
    elif args.command == "backup":
        backup()
    elif args.command == "restore-local":
        if not args.source or not args.out:
            parser.error("Both --source and --out are required")
        db = storage.restore(args.source.read_bytes(), KEY.read_bytes())
        db.execute("DELETE FROM sessions")
        db.commit()
        private_file(args.out, db.serialize())
        db.close()


if __name__ == "__main__":
    main()
