import copy
import secrets
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
from cryptography.exceptions import InvalidTag

from server import api, auth, storage

ORIGIN = "https://krestnikov.org"
SAVE = "/api/v1/races"
ADMIN = "/api/v1/admin/"


def finish(start=1797149100000, name="Алёна"):
    return {
        "id": str(uuid.uuid4()),
        "started_at": start,
        "ended_at": start + 15000,
        "elapsed_ms": 15000,
        "mode": "mass",
        "limit_ms": 0,
        "minimum_ms": 2000,
        "start_decoder_ms": 200,
        "pauses": [],
        "passings": [
            dict(
                tid=20,
                name=name,
                at=start + 1000 + i * 6000,
                decoder_ms=1200 + i * 6000,
                minimum_ms=2000,
                status="start" if i == 0 else "lap",
                lap_ms=6000 if i else None,
            )
            for i in range(3)
        ],
        "results": [dict(tid=20, name=name, finished=False, laps=2, total_ms=13000)],
    }


def batch():
    return {
        "browser_id": str(uuid.uuid4()),
        "version": 1,
        "write_key": secrets.token_hex(32),
        "races": [finish()],
    }


@pytest.fixture
def vault(tmp_path):
    key = secrets.token_bytes(32)
    (tmp_path / "state-00000000000000000000-init.enc").write_bytes(storage.seal(storage.initial(), key))
    obj = storage.Vault(tmp_path, key)
    yield obj
    obj.db.close()


@pytest.fixture
def client(vault):
    return api.create_app(vault, auth.password_hash("only-in-tests"), [ORIGIN]).test_client()


def login(client):
    result = client.post(ADMIN + "login", json={"password": "only-in-tests"})
    assert result.status_code == 200
    return {"Authorization": "Bearer " + result.json["token"]}


def test_access_control(client, vault, monkeypatch):
    assert client.get("/api/v1/health").json == {"ok": True}
    for action in ["report", "race", "logout"]:
        r = client.post(ADMIN + action, json={})
        assert r.status_code == 401 and "no-store" in r.headers["Cache-Control"]
        assert (
            client.post(
                ADMIN + action, json={}, headers={"Authorization": "Bearer " + secrets.token_urlsafe(32)}
            ).status_code
            == 401
        )
    assert client.get(SAVE).status_code == 405
    assert client.post(SAVE, data=b"{}").status_code == 415
    assert client.post(ADMIN + "login", json={"password": "bad"}).status_code == 401
    wrong = client.post(SAVE, json=batch(), headers={"Origin": "https://unrelated.invalid"})
    assert wrong.status_code == 403 and "Access-Control-Allow-Origin" not in wrong.headers
    preflight = client.options(SAVE, headers={"Origin": ORIGIN, "Access-Control-Request-Method": "POST"})
    assert preflight.status_code == 204 and preflight.headers["Access-Control-Allow-Origin"] == ORIGIN
    assert "Authorization" in preflight.headers["Access-Control-Allow-Headers"]
    assert vault.revision == 0
    headers = login(client)
    assert client.post(ADMIN + "report", json={}, headers=headers).status_code == 200
    assert client.post(ADMIN + "logout", json={}, headers=headers).status_code == 200
    assert client.post(ADMIN + "report", json={}, headers=headers).status_code == 401
    headers = login(client)
    later = api.now_ms() + auth.SESSION_MS + 1000
    monkeypatch.setattr(api, "now_ms", lambda: later)
    assert client.post(ADMIN + "report", json={}, headers=headers).status_code == 401


def test_auth_throttle_and_limits(client):
    for _ in range(8):
        assert client.post(ADMIN + "login", json={"password": "x"}).status_code == 401
    assert client.post(ADMIN + "login", json={"password": "x"}).status_code == 429
    assert client.post(ADMIN + "login", json={"password": "x" * 4500}).status_code == 413
    assert client.post(SAVE, json={"bogus": "x" * 6300000}).status_code == 413


def test_transaction_and_identity(client, vault):
    one = batch()
    bad = copy.deepcopy(one)
    bad["races"].append(finish())
    bad["races"][1]["passings"][1]["lap_ms"] += 1
    assert client.post(SAVE, json=bad).status_code == 400
    assert vault.db.execute("SELECT count(*) FROM browsers").fetchone()[0] == 0
    assert vault.revision == 0
    assert client.post(SAVE, json=one).status_code == 200
    assert client.post(SAVE, json=one).json == {"saved": [one["races"][0]["id"]]}
    assert client.post(SAVE, json={**one, "write_key": secrets.token_hex(32)}).status_code == 409
    assert client.post(SAVE, json={**one, "browser_id": str(uuid.uuid4())}).status_code == 409
    one["races"][0]["results"][0]["name"] = "неправильное имя"
    assert client.post(SAVE, json=one).status_code == 409
    assert vault.revision == 1
    assert vault.db.execute("SELECT count(*) FROM passings").fetchone()[0] == 3


def test_commit_failure_recovery(client, vault):
    publish = vault.publish
    vault.publish = Mock(
        side_effect=[
            OSError("simulated unavailable volume"),
            OSError("still down"),
            None,
        ]
    )
    payload = batch()
    assert client.post(SAVE, json=payload).status_code == 503
    assert client.get("/api/v1/health").status_code == 503
    assert vault.publish.call_count == 2
    vault.publish = publish
    assert client.post(SAVE, json=payload).status_code == 200
    assert vault.revision == 1
    cold = storage.Vault(vault.mount, vault.key)
    assert cold.db.execute("SELECT count(*) FROM races").fetchone()[0] == 1
    assert cold.db.execute("SELECT count(*) FROM passings").fetchone()[0] == 3
    cold.db.close()


def test_multiple_clients_and_dedup(vault):
    app = api.create_app(vault, auth.password_hash("dummy"), [ORIGIN])
    one = batch()
    barrier = threading.Barrier(8)

    def submit(i):
        barrier.wait(timeout=10)
        with app.test_client() as client:
            return client.post(SAVE, json=batch() if i % 2 else one).status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(submit, range(8))) == [200] * 8
    assert vault.revision == 5 and len(list(vault.mount.glob("state-*.enc"))) == 4
    cold = storage.Vault(vault.mount, vault.key)
    assert cold.db.execute("SELECT count(*) FROM races").fetchone()[0] == 5
    cold.db.close()


def test_encryption_and_restore(client, vault):
    one = batch()
    client.post(SAVE, json=one)
    blob = vault.files[-1].read_bytes()
    assert "Алёна".encode() not in blob
    with pytest.raises(InvalidTag):
        storage.restore(blob, secrets.token_bytes(32))
    vault.files[-1].write_bytes(blob[:-1] + bytes([blob[-1] ^ 1]))
    with pytest.raises(InvalidTag):
        storage.Vault(vault.mount, vault.key)


def test_stats_search_and_pagination(client):
    one = batch()
    start = one["races"][0]["started_at"]
    one["races"] += [finish(start + 30000), finish(start + 60000, "Борис")]
    assert client.post(SAVE, json=one).status_code == 200
    headers = login(client)

    def query(**data):
        result = client.post(ADMIN + "report", json=data, headers=headers)
        assert result.status_code == 200
        return result.json

    assert query(driver="АЛЁ", browser=one["browser_id"][:10])["stats"]["passings"] == 6
    assert query(driver="#20", until=start + 60000)["stats"]["laps"] == 4
    assert query(**{"from": start + 30000, "mode": "mass"})["stats"]["races"] == 2
    assert query(mode="staggered")["rows"] == []
    assert query(tab="drivers")["rows"][1]["races"] == 2
    assert query(tab="passings")["rows"][0]["driver"] == "Борис"
    assert query(driver="' OR 1=1 --")["rows"] == []
    first = query(limit=2)
    assert first["more"] and len(first["rows"]) == 2
    other = batch()
    other["races"][0] = finish(start + 90000)
    assert client.post(SAVE, json=other).status_code == 200
    next_page = query(offset=2, limit=2, cursor=first["cursor"])
    assert len(next_page["rows"]) == 1 and not next_page["more"]
    assert next_page["rows"][0]["race_id"] == one["races"][0]["id"]
    assert query()["stats"]["browsers"] == 2
    detail = client.post(ADMIN + "race", json={"race_id": first["rows"][0]["race_id"]}, headers=headers)
    assert detail.status_code == 200 and "digest" not in detail.json
    assert len(detail.json["passings"]) == 3


def test_v1_upgrade_keeps_existing_history_and_write_key(tmp_path):
    payload = batch()
    key = secrets.token_bytes(32)
    old = storage.connect()
    old.executescript(storage.SCHEMA)
    from server.races import ingest

    with old:
        ingest(old, payload, api.now_ms())
    assert old.execute("PRAGMA user_version").fetchone()[0] == 1
    original = storage.seal(old.serialize(), key)
    old.close()
    initial = tmp_path / "state-00000000000000000000-v1.enc"
    initial.write_bytes(original)
    upgraded = storage.Vault(tmp_path, key)
    assert upgraded.db.execute("PRAGMA user_version").fetchone()[0] == 1
    assert upgraded.db.execute("SELECT count(*) FROM passings").fetchone()[0] == 3
    assert upgraded.db.execute("SELECT count(*) FROM browser_labels").fetchone()[0] == 0
    assert initial.read_bytes() == original
    payload["races"] = [finish(1797150100000)]
    upgraded.run(lambda db: ingest(db, payload, api.now_ms()))
    upgraded.db.close()
    restored = storage.Vault(tmp_path, key)
    assert restored.db.execute("SELECT count(*) FROM races").fetchone()[0] == 2
    restored.db.close()


def test_names_are_admin_only_and_survive_cold_start(client, vault):
    data = batch()
    data.update(browser_name="Untrusted", is_demo=True)
    assert client.post(SAVE, json=data).status_code == 200
    bid = data["browser_id"]
    rename = {"browser_id": bid, "name": "  Старт №1  "}
    assert client.post(ADMIN + "browser-name", json=rename).status_code == 401
    assert client.post(ADMIN + "examples", json={}).status_code == 401
    auth_headers = login(client)

    def post(action, body):
        return client.post(ADMIN + action, json=body, headers=auth_headers)

    assert post("report", {"scope": "demo"}).json["rows"] == []
    assert post("report", {}).json["rows"][0]["browser_name"] == ""
    for name in (None, 1, "x" * 65, "A\nB"):
        assert post("browser-name", {**rename, "name": name}).status_code == 400
    assert post("browser-name", {**rename, "browser_id": str(uuid.uuid4())}).status_code == 404
    assert post("browser-name", rename).json == {"browser_id": bid, "browser_name": "Старт №1"}
    assert client.post(SAVE, json=data).status_code == 200
    for tab in ("browsers", "races", "drivers", "results", "passings"):
        response = post("report", {"tab": tab, "browser": "сТаРТ", "scope": "real"})
        assert response.status_code == 200 and response.json["rows"][0]["browser_name"] == "Старт №1"
        assert b"write_hash" not in response.data
    assert post("race", {"race_id": data["races"][0]["id"]}).json["browser_name"] == "Старт №1"
    cold = storage.Vault(vault.mount, vault.key)
    assert (
        cold.db.execute("SELECT name FROM browser_labels WHERE browser_id=?", (bid,)).fetchone()[0]
        == "Старт №1"
    )
    cold.db.close()
    assert post("browser-name", {**rename, "name": "   "}).json["browser_name"] == ""
    assert post("report", {"browser": bid}).json["rows"][0]["browser_name"] == ""


def test_examples_isolated_from_real_races(client):
    assert client.post(SAVE, json=batch()).status_code == 200
    headers = login(client)

    def post(action, body):
        return client.post(ADMIN + action, json=body, headers=headers).json

    assert post("examples", {}) == {"created": 6}
    before = post("report", {"tab": "browsers", "scope": "demo"})
    assert len(before["rows"]) == 2
    assert before["stats"] == {"browsers": 2, "races": 6, "passings": 217, "laps": 196, "best_ms": 7944}
    first, second = before["rows"]
    assert (
        post("browser-name", {"browser_id": first["browser_id"], "name": "Трасса"})["browser_name"]
        == "Трасса"
    )
    assert post("examples", {}) == {"created": 0}
    assert post("report", {"scope": "demo", "browser": "Трасса"})["stats"]["races"] == 3
    assert (
        post("report", {"scope": "demo", "browser": second["browser_id"]})["rows"][0]["browser_name"]
        == second["browser_name"]
    )
    assert post("report", {"scope": "real"})["stats"]["races"] == 1
    assert post("report", {})["stats"]["races"] == 7


def test_snapshot_failure_blocks_receipts(client, vault, monkeypatch):
    payload = batch()
    real_sync = storage.os.fsync
    with monkeypatch.context() as patch:
        patch.setattr(storage.os, "fsync", Mock(side_effect=OSError("sync failed")))
        assert client.post(SAVE, json=payload).status_code == 503
        assert vault.revision == 0
        assert client.get("/api/v1/health").status_code == 503
    assert storage.os.fsync is real_sync
    result = client.post(SAVE, json=payload)
    assert result.json["saved"] == [payload["races"][0]["id"]]
    cold = storage.Vault(vault.mount, vault.key)
    assert cold.revision == 1
    assert cold.db.execute("SELECT count(*) FROM races").fetchone()[0] == 1
    cold.db.close()


def test_stale_writer_refuses_to_publish_and_fork_fails_closed(client, vault):
    stale = storage.Vault(vault.mount, vault.key)
    assert client.post(SAVE, json=batch()).status_code == 200
    with pytest.raises(RuntimeError, match="changed"):
        stale.run(lambda db: db.execute("INSERT INTO sessions VALUES (?,?)", (b"test", 1)))
    stale.db.close()
    fork = vault.mount / "state-00000000000000000001-fork.enc"
    fork.write_bytes(vault.files[-1].read_bytes())
    with pytest.raises(RuntimeError, match="Concurrent"):
        storage.Vault(vault.mount, vault.key)


def test_empty_missing_corrupt_mount(tmp_path):
    with pytest.raises(RuntimeError, match="Uninitialized"):
        storage.Vault(tmp_path, secrets.token_bytes(32))
    with pytest.raises(FileNotFoundError):
        storage.Vault(tmp_path / "missing", secrets.token_bytes(32))
    (tmp_path / "state-00000000000000000001-bad.enc").write_bytes(b"bad")
    with pytest.raises(ValueError, match="Invalid snapshot"):
        storage.Vault(tmp_path, secrets.token_bytes(32))
