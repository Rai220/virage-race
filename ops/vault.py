"""Provision an isolated vault, export verified backups and rotate the admin password."""

import argparse
import datetime as dt
import getpass
import hmac
import io
import os
import re
import secrets
import subprocess
from pathlib import Path

import modal

from server import auth, storage

NAME = os.environ.get("VIRAGE_APP", "virage-race")
if not re.fullmatch(r"virage-race(?:-[a-z0-9-]{1,24})?", NAME):
    raise ValueError("Expected a virage-race deployment name")
HOME = Path.home() / ".config" / NAME
KEY = HOME / "vault.key"
SERVICE = NAME + ".admin"
INITIAL = "state-00000000000000000000-initial.enc"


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


def new_password():
    # Only URL-safe random bytes go to the interactive security command on stdin.
    # Do not put passwords in argv, the terminal, log files, or the repository.
    password = secrets.token_urlsafe(24)
    command = f"add-generic-password -a admin -s {SERVICE} -w {password}\n"
    result = subprocess.run(
        ["/usr/bin/security", "-i"], input=command.encode(), capture_output=True, check=False
    )
    if result.returncode or not hmac.compare_digest(keychain(), password):
        raise RuntimeError("Could not create a new password. Check the macOS login keychain.")
    return password


def prompt():
    password = getpass.getpass("Новый пароль администратора (от 16 символов): ")
    if not 16 <= len(password) <= 256 or password != getpass.getpass("Повторите пароль: "):
        raise SystemExit("Пароль слишком короткий, длинный или не совпадает.")
    return password


def setup(resume=False, password=None):
    volume_name, secret_name = NAME + "-vault", NAME + "-keys"
    if not resume:
        if KEY.exists() or any(v.name == volume_name for v in modal.Volume.objects.list()):
            raise SystemExit("Vault exists. Refusing to overwrite it.")
        if any(s.name == secret_name for s in modal.Secret.objects.list()):
            raise SystemExit("Secret already exists.")
        password = password or new_password()
        private_file(KEY, secrets.token_bytes(32))
    else:
        password = password or keychain()
    key = KEY.read_bytes()
    modal.Volume.objects.create(volume_name, version=2, allow_existing=resume)
    volume = modal.Volume.from_name(volume_name)
    files = {f.path for f in volume.listdir("/")}
    if not files:
        blob = storage.seal(storage.initial(), key)
        with volume.batch_upload() as batch:
            batch.put_file(io.BytesIO(blob), "/" + INITIAL)
    elif not resume or files != {INITIAL}:
        raise SystemExit("Nonempty vault. Refusing to replace any snapshots.")
    restored = storage.restore(b"".join(volume.read_file(INITIAL)), key)
    restored.close()
    modal.Secret.objects.create(
        secret_name,
        {"VAULT_KEY": key.hex(), "ADMIN_VERIFIER": auth.password_hash(password)},
        allow_existing=resume,
    )
    print("Initialized", volume_name, "and", secret_name, "· recovery key", KEY)


def backup():
    volume = modal.Volume.from_name(NAME + "-vault")
    paths = sorted(f.path for f in volume.listdir("/") if re.fullmatch(r"state-\d{20}-.+\.enc", f.path))
    if not paths or len({p.split("-")[1] for p in paths}) != len(paths):
        raise RuntimeError("No unique snapshot history")
    blob = b"".join(volume.read_file(paths[-1]))
    db = storage.restore(blob, KEY.read_bytes())
    counts = {
        t: db.execute("SELECT count(*) FROM " + t).fetchone()[0]
        for t in ("races", "results", "passings")
    }
    db.close()
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S%fZ")
    dest = HOME / "backups" / f"{stamp}-{paths[-1]}"
    private_file(dest, blob)
    print("Verified", counts, "·", dest)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["setup", "resume", "backup", "restore-local", "password"])
    parser.add_argument(
        "--manual", action="store_true", help="Enter the password instead of using Keychain"
    )
    parser.add_argument("--source", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.command in ("setup", "resume"):
        setup(args.command == "resume", prompt() if args.manual else None)
    elif args.command == "password":
        modal.Secret.from_name(NAME + "-keys").update({"ADMIN_VERIFIER": auth.password_hash(prompt())})
        print(
            "Verifier changed. Redeploy to revoke old sessions. Update your password manager separately."
        )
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
