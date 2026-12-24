"""Publish a pinned image to an existing Cloud.ru service after operator approval."""

import argparse
import base64
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

import requests

from .cloud import NAME, authenticate, credentials, settings
from .vault import backup, private_file

IMAGE = "localhost/virage-race:cloud"


def push(config, registry):
    info = json.loads(subprocess.check_output(["podman", "image", "inspect", IMAGE]))[0]
    if info["Architecture"] != "amd64" or info["Config"]["User"] != "1000:1000":
        raise RuntimeError("Expected a non-root amd64 image")
    tag = info["Id"].removeprefix("sha256:")[:16]
    target = f"{registry}/api:{tag}"
    with tempfile.TemporaryDirectory() as directory:
        auth = Path(directory) / "auth.json"
        digest = Path(directory) / "digest"
        login = base64.b64encode(":".join(credentials(config)).encode()).decode()
        private_file(auth, json.dumps({"auths": {registry: {"auth": login}}}).encode())
        subprocess.run(
            [
                "podman",
                "push",
                "--format",
                "v2s2",
                "--authfile",
                auth,
                "--digestfile",
                digest,
                IMAGE,
                target,
            ],
            check=True,
        )
        sha = digest.read_text().strip()
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", sha):
            raise RuntimeError("Invalid manifest digest")
        print("Published", target, sha)
        return target, f"{registry}/api@{sha}"


def production_template(service, config):
    template = service["template"]
    (container,) = template["containers"]
    (volume,) = template["volumes"]
    env = {item["name"]: item for item in container["env"]}
    if (
        service["projectId"] != config["project"]
        or service["name"] != NAME
        or service["status"] != "running"
        or service["configuration"].get("autoDeployments", {}).get("enabled")
        or template["scaling"]["maxInstanceCount"] != 1
        or template["scaling"]["minInstanceCount"] != 0
        or volume["volumeAttributes"]["bucketName"] != config["bucket"]
        or volume["volumeAttributes"]["tenantId"] != config["tenant"]
        or env["VIRAGE_ARCHIVE"]["value"] != "production"
        or any(env[key].get("type") != "secret" for key in ("ADMIN_VERIFIER", "VAULT_KEY"))
    ):
        raise RuntimeError("Unexpected service configuration. Refusing to deploy.")
    return template


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--publish", action="store_true", help="Upload image and replace the active revision"
    )
    args = parser.parse_args()
    config = settings()
    if not re.fullmatch("[a-z0-9-]+", config["registry"]):
        raise ValueError("Invalid registry name")
    registry = config["registry"] + ".cr.cloud.ru"
    url = "https://containers.api.cloud.ru/v2/containers/" + NAME
    headers = authenticate(config)
    params = {"projectId": config["project"]}

    def call(method="GET", body=None):
        reply = requests.request(
            method, url, params=params, headers=headers, json=body, allow_redirects=False, timeout=60
        )
        reply.raise_for_status()
        return reply.json()

    service = call()
    if not args.publish and service["status"] == "suspended":
        if service["projectId"] != config["project"] or service["name"] != NAME:
            raise RuntimeError("Unexpected project or service")
        print(NAME, "suspended", service["configuration"]["ingress"]["publicUri"])
        return
    template = production_template(service, config)
    current = template["containers"][0]
    if not current["image"].startswith(registry + "/api@"):
        raise RuntimeError("Unexpected image repository")
    print("Current", current["image"], service["configuration"]["ingress"]["publicUri"])
    if not args.publish:
        return
    print("This uploads a billable image and publishes a revision. Pause archive submissions first.")
    if input(f"Type {NAME} to deploy to project {config['project']}: ") != NAME:
        raise SystemExit("Cancelled")
    backup()
    target, pinned = push(config, registry)
    if current["image"] == pinned:
        print("Already deployed")
        return
    if call()["updatedAt"] != service["updatedAt"]:
        raise RuntimeError("Service changed during upload")
    current["image"] = target
    call("PATCH", {**params, "template": template})
    for _ in range(60):
        time.sleep(10)
        result = call()
        if result["status"] in {"rejected", "error", "suspended_product"}:
            raise RuntimeError("Check the Container Apps revision and logs")
        if result["status"] == "running" and result["template"]["containers"][0]["image"] == pinned:
            production_template(result, config)
            print("Active", pinned)
            return
    raise TimeoutError("Confirm the active revision in Container Apps before retrying")


if __name__ == "__main__":
    main()
