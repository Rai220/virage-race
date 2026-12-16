"""Local Cloud.ru management. No cloud account keys are copied into the image."""

import json
import os
import re
from pathlib import Path

import boto3
import requests
from botocore.config import Config

NAME = os.environ.get("VIRAGE_APP", "virage-race")
if not re.fullmatch(r"virage-race(?:-[a-z0-9-]{1,24})?", NAME):
    raise ValueError("Expected a virage-race deployment name")
HOME = Path.home() / ".config" / NAME


def settings():
    return json.loads((HOME / "cloud.json").read_text())


def credentials(config):
    path = Path(config["credentials"]).expanduser()
    if path.stat().st_mode & 0o077:
        raise PermissionError("Use chmod 600 on the credentials file")
    env = dict(
        line.split("=", 1) for line in path.read_text().splitlines() if line.startswith("CLOUDRU_")
    )
    return env["CLOUDRU_KEY_ID"], env["CLOUDRU_SECRET"]


def bucket_client(config):
    key_id, secret = credentials(config)
    return boto3.client(
        "s3",
        endpoint_url="https://s3.cloud.ru",
        region_name="ru-central-1",
        aws_access_key_id=f"{config['tenant']}:{key_id}",
        aws_secret_access_key=secret,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            connect_timeout=10,
            read_timeout=60,
            retries={"total_max_attempts": 3},
        ),
    )


def authenticate(config):
    key_id, secret = credentials(config)
    reply = requests.post(
        "https://iam.api.cloud.ru/api/v1/auth/token",
        json={"keyId": key_id, "secret": secret},
        timeout=30,
        allow_redirects=False,
    )
    reply.raise_for_status()
    return {"Authorization": "Bearer " + reply.json()["access_token"]}
