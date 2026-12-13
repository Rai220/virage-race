"""Deploy only with --strategy recreate. No scheduled jobs or warm pool."""

import os

import modal

NAME = os.environ.get("VIRAGE_APP", "virage-race")
app = modal.App(NAME)
volume = modal.Volume.from_name(NAME + "-vault")
keys = modal.Secret.from_name(NAME + "-keys", required_keys=["VAULT_KEY", "ADMIN_VERIFIER"])
image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install_from_requirements("requirements.txt")
    .add_local_dir("server", "/root/server", ignore=["**/__pycache__/**", "**/*.pyc"])
)


@app.function(
    image=image,
    volumes={"/vault": volume},
    secrets=[keys],
    min_containers=0,
    max_containers=1,
    buffer_containers=0,
    scaledown_window=10,
    timeout=60,
    cpu=0.25,
    memory=512,
    region="eu",
    routing_region="eu-west",
)
@modal.wsgi_app(label=NAME)
def api():
    from server.api import create_app
    from server.storage import Vault

    vault = Vault(volume, "/vault", bytes.fromhex(os.environ["VAULT_KEY"]))
    origins = ("https://krestnikov.org", "https://rai220.github.io")
    return create_app(vault, os.environ["ADMIN_VERIFIER"], origins, trust_proxy=True)
