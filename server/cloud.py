"""Cloud.ru Container Apps entry point. The platform supplies PORT and mounts the bucket."""

import os
from pathlib import Path

from .api import create_app
from .storage import Vault

ORIGINS = ("https://krestnikov.org", "https://rai220.github.io")


def application():
    prefix = os.environ["VIRAGE_ARCHIVE"]
    if prefix not in {"production", "probe"}:
        raise ValueError("Unknown archive")
    verifier = os.environ["ADMIN_VERIFIER"]
    if not verifier.startswith("$argon2id$"):
        raise ValueError("Missing admin verifier")
    vault = Vault(Path("/vault") / prefix, bytes.fromhex(os.environ["VAULT_KEY"]))
    return create_app(vault, verifier, ORIGINS, trust_proxy=True)
