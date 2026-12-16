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


def test_pages_and_admin_point_to_same_cloud_service():
    root = Path(__file__).resolve().parents[1]
    host = "https://virage-race.containerapps.ru"
    assert f"{host}/api/v1" in (root / "api-config.js").read_text()
    assert f"connect-src 'self' {host};" in (root / "admin/index.html").read_text()
    for name in ("index.html", "admin/index.html"):
        assert "api-config.js?v=cloud1" in (root / name).read_text()
