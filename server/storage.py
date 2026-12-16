"""Single-writer SQLite. Only complete, authenticated snapshots touch the mounted bucket."""

import os
import re
import secrets
import sqlite3
import threading
import zlib
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

HEADER = b"VirageRace-SQLite-v1\0"
SCHEMA = """
PRAGMA user_version = 1;
CREATE TABLE browsers (
    id TEXT PRIMARY KEY, write_hash BLOB NOT NULL
);
CREATE TABLE races (
    id TEXT PRIMARY KEY, browser_id TEXT NOT NULL REFERENCES browsers(id),
    digest BLOB NOT NULL, started_at INTEGER NOT NULL, ended_at INTEGER NOT NULL,
    received_at INTEGER NOT NULL, elapsed_ms INTEGER NOT NULL,
    mode TEXT NOT NULL, limit_ms INTEGER NOT NULL, minimum_ms INTEGER NOT NULL,
    start_decoder_ms INTEGER NOT NULL, pauses TEXT NOT NULL
);
CREATE INDEX races_time ON races(started_at DESC, id DESC);
CREATE INDEX races_browser ON races(browser_id, started_at);
CREATE TABLE results (
    race_id TEXT NOT NULL REFERENCES races(id),
    tid INTEGER NOT NULL, position INTEGER NOT NULL, name TEXT NOT NULL,
    finished INTEGER NOT NULL, total_ms INTEGER NOT NULL, laps INTEGER NOT NULL,
    best_ms INTEGER, avg_ms INTEGER, best3_ms INTEGER, last_ms INTEGER,
    PRIMARY KEY(race_id, tid), UNIQUE(race_id, position)
);
CREATE INDEX results_tid ON results(tid, race_id);
CREATE TABLE passings (
    race_id TEXT NOT NULL REFERENCES races(id), n INTEGER NOT NULL,
    at INTEGER NOT NULL, tid INTEGER NOT NULL, name TEXT NOT NULL,
    decoder_ms INTEGER NOT NULL, status TEXT NOT NULL,
    lap_no INTEGER, lap_ms INTEGER, minimum_ms INTEGER NOT NULL,
    PRIMARY KEY(race_id, n)
);
CREATE INDEX passings_driver ON passings(race_id, tid, n);
CREATE TABLE sessions (
    digest BLOB PRIMARY KEY, expires_at INTEGER NOT NULL
);
"""
# Keep the v1 writer and the original tables usable even after a rollback.
BROWSER_LABELS = """
CREATE TABLE IF NOT EXISTS browser_labels (
    browser_id TEXT PRIMARY KEY REFERENCES browsers(id),
    name TEXT NOT NULL DEFAULT '',
    is_demo INTEGER NOT NULL DEFAULT 0 CHECK(is_demo IN (0,1))
);
"""


def connect():
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.create_function("fold", 1, str.casefold, deterministic=True)
    return db


def initial():
    db = connect()
    try:
        db.executescript(SCHEMA + BROWSER_LABELS)
        return db.serialize()
    finally:
        db.close()


def seal(data, key):
    nonce = secrets.token_bytes(12)
    return HEADER + nonce + AESGCM(key).encrypt(nonce, zlib.compress(data, 2), HEADER)


def restore(blob, key):
    if not blob.startswith(HEADER):
        raise ValueError("Invalid snapshot header")
    body = blob[len(HEADER) :]
    data = zlib.decompress(AESGCM(key).decrypt(body[:12], body[12:], HEADER))
    db = connect()
    db.deserialize(data)
    if (
        db.execute("PRAGMA user_version").fetchone()[0] != 1
        or db.execute("PRAGMA quick_check").fetchone()[0] != "ok"
        or db.execute("PRAGMA foreign_key_check").fetchone()
    ):
        db.close()
        raise ValueError("Invalid database")
    db.executescript(BROWSER_LABELS)
    db.execute("SELECT 1 FROM races LIMIT 1")
    return db


def snapshots(names):
    files = sorted(name for name in names if name.startswith("state-") and name.endswith(".enc"))
    if not files:
        raise RuntimeError("Uninitialized vault. Import a verified snapshot first.")
    if any(not re.fullmatch(r"state-[0-9]{20}-[a-z0-9]+\.enc", name) for name in files):
        raise RuntimeError("Invalid snapshot filename")
    if len({name.split("-")[1] for name in files}) != len(files):
        raise RuntimeError("Concurrent writers detected. Check snapshots.")
    return files


class Vault:
    """Retry an interrupted publish before admitting any other operation."""

    def __init__(self, mount, key):
        self.lock = threading.Lock()
        self.mount = Path(mount)
        self.key = key
        self.files = [self.mount / name for name in snapshots(os.listdir(self.mount))]
        self.revision = int(self.files[-1].name.split("-")[1])
        self.db = restore(self.files[-1].read_bytes(), key)
        self.pending = None

    def publish(self, path, blob):
        # S3 mounts do not provide atomic rename. Each revision gets a new object.
        # Never substitute an empty database or overwrite a different writer's state.
        names = snapshots(os.listdir(self.mount))
        others = [name for name in names if name != path.name]
        if not others or others[-1] != self.files[-1].name:
            raise RuntimeError("Archive changed under current writer")
        with path.open("wb") as output:
            output.write(blob)
            output.flush()
            os.fsync(output.fileno())
        if path.read_bytes() != blob or snapshots(os.listdir(self.mount))[-1] != path.name:
            raise OSError("Snapshot readback failed")

    def flush(self):
        if self.pending is None:
            return
        path = self.pending
        self.publish(path, seal(self.db.serialize(), self.key))
        for old in self.files[:-3]:
            old.unlink(missing_ok=True)
        self.files = [*self.files[-3:], path]
        self.revision += 1
        self.pending = None

    def run(self, operation):
        with self.lock:
            self.flush()
            before = self.db.total_changes
            with self.db:
                result = operation(self.db)
            if self.db.total_changes != before:
                # SQLite serialization sees the committed transaction. Keep the path on any failure.
                self.pending = self.mount / f"state-{self.revision + 1:020d}-{secrets.token_hex(8)}.enc"
                self.flush()
            return result
