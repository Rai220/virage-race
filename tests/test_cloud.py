import io
import secrets
from pathlib import Path
from unittest.mock import Mock

import pytest
from cryptography.exceptions import InvalidTag

from ops import deploy, vault
from server import storage


def test_cloud_backup_checks_last_production_object(tmp_path, monkeypatch):
    key = secrets.token_bytes(32)
    source = storage.seal(storage.initial(), key)
    key_file = tmp_path / "vault.key"
    key_file.write_bytes(key)
    monkeypatch.setattr(vault, "HOME", tmp_path)
    monkeypatch.setattr(vault, "KEY", key_file)
    monkeypatch.setattr(vault, "settings", lambda: {"bucket": "test-bucket"})
    client = Mock()
    monkeypatch.setattr(vault, "bucket_client", lambda config: client)
    paginator = client.get_paginator.return_value
    latest = "production/state-00000000000000000010-abcdef.enc"
    paginator.paginate.return_value = [
        {"Contents": [{"Key": "production/state-00000000000000000009-abcd.enc"}]},
        {"Contents": [{"Key": latest}]},
    ]
    client.get_object.return_value = {"Body": io.BytesIO(source)}
    dest = vault.backup()
    paginator.paginate.assert_called_once_with(Bucket="test-bucket", Prefix="production/")
    client.get_object.assert_called_once_with(Bucket="test-bucket", Key=latest)
    assert dest.read_bytes() == source
    assert not dest.stat().st_mode & 0o077
    client.get_object.return_value = {"Body": io.BytesIO(source[:-1])}
    with pytest.raises(InvalidTag):
        vault.backup()
    assert list(dest.parent.iterdir()) == [dest]


def test_deploy_rejects_multiple_writers_or_test_archive():
    config = dict(project="p", bucket="b", tenant="t")
    env = [
        dict(name="VIRAGE_ARCHIVE", value="production"),
        dict(name="VAULT_KEY", type="secret"),
        dict(name="ADMIN_VERIFIER", type="secret"),
    ]
    template = {
        "containers": [{"env": env}],
        "volumes": [{"volumeAttributes": {"bucketName": "b", "tenantId": "t"}}],
        "scaling": {"minInstanceCount": 0, "maxInstanceCount": 1},
    }
    service = dict(
        name=deploy.NAME, projectId="p", configuration={}, template=template, status="running"
    )
    assert deploy.production_template(service, config) == template
    with pytest.raises(RuntimeError):
        deploy.production_template(service, {**config, "tenant": "other"})
    template["scaling"]["maxInstanceCount"] = 2
    with pytest.raises(RuntimeError):
        deploy.production_template(service, config)
    template["scaling"]["maxInstanceCount"] = 1
    env[0]["value"] = "probe"
    with pytest.raises(RuntimeError):
        deploy.production_template(service, config)


def test_timing_and_archive_are_local_only():
    from ops.local import FILES, preview

    root = Path(__file__).resolve().parents[1]
    for file in FILES:
        if file.endswith((".html", ".js")):
            text = (root / file).read_text()
            for remote in (
                "fetch(",
                "XMLHttpRequest",
                "sendBeacon",
                "WebSocket",
                "containerapps.ru",
                "/api/v1",
                "VIRAGE_API",
            ):
                assert remote not in text
            if file.endswith(".html"):
                assert "connect-src 'none'" in text
    with preview().test_client() as client:
        assert client.post("/api/v1/races").status_code in (404, 405)
        for file in ("api-config.js", "archive.js", "local/recovered.sqlite3"):
            assert client.get("/" + file).status_code == 404


def test_export_old_snapshot_without_browser_or_session_data(tmp_path, monkeypatch):
    import json
    import sys

    from server.examples import seed

    key_file = tmp_path / "vault.key"
    key_file.write_bytes(secrets.token_bytes(32))
    monkeypatch.setattr(vault, "KEY", key_file)
    source = tmp_path / "backup.enc"
    out = tmp_path / "virage-races.json"
    db = storage.restore(storage.seal(storage.initial(), key_file.read_bytes()), key_file.read_bytes())
    with db:
        seed(db, 1750000000000)
    source.write_bytes(storage.seal(db.serialize(), key_file.read_bytes()))
    db.close()
    monkeypatch.setattr(
        sys, "argv", ["ops.vault", "export-local", "--source", str(source), "--out", str(out)]
    )
    vault.main()
    data = json.loads(out.read_text())
    assert not out.stat().st_mode & 0o077
    assert set(data) == {"format", "races"} and data["format"] == "virage-race-v1"
    assert len(data["races"]) == 6
    for race in data["races"]:
        assert not {"browser_id", "browser_name", "received_at", "is_demo"}.intersection(race)
        assert race["passings"] and race["results"]
        assert all(isinstance(r["finished"], bool) for r in race["results"])
    with pytest.raises(FileExistsError):
        vault.main()
