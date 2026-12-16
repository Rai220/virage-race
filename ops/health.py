"""Check the deployed API's access boundaries without adding any races."""

import argparse
import getpass
import time

import requests

from .vault import keychain


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--manual", action="store_true", help="Prompt instead of using the local keychain"
    )
    args = parser.parse_args()
    url = "https://virage-race.containerapps.ru/api/v1/"
    origin = "https://krestnikov.org"
    session = requests.Session()
    session.headers["Origin"] = origin

    def request(path, body=None, status=200, headers=None):
        then = time.monotonic()
        response = session.request(
            "GET" if body is None else "POST",
            url + path,
            json=body,
            headers=headers,
            timeout=70,
            allow_redirects=False,
        )
        print(path, response.status_code, round(time.monotonic() - then, 2), "s", flush=True)
        assert response.status_code == status
        assert "no-store" in response.headers["Cache-Control"]
        assert response.headers.get("Access-Control-Allow-Origin") == (None if status == 403 else origin)
        return response.json()

    assert request("health") == {"ok": True}
    for allowed in (origin, "https://rai220.github.io"):
        for route in ("races", "admin/report"):
            preflight = session.options(
                url + route,
                headers={
                    "Origin": allowed,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type,authorization",
                },
                allow_redirects=False,
                timeout=70,
            )
            assert preflight.status_code in (200, 204)
            assert preflight.headers.get("Access-Control-Allow-Origin") == allowed
            assert "POST" in preflight.headers["Access-Control-Allow-Methods"]
            fields = preflight.headers["Access-Control-Allow-Headers"].lower()
            assert "authorization" in fields and "content-type" in fields
        print("CORS", allowed, "ok")
    request("admin/report", {}, 401)
    request("admin/race", {}, 401)
    request("admin/browser-name", {}, 401)
    request("health", status=403, headers={"Origin": "https://unrelated.invalid"})
    request("races", {}, 400)
    password = getpass.getpass("Пароль: ") if args.manual else keychain()
    token = request("admin/login", {"password": password})["token"]
    session.headers["Authorization"] = "Bearer " + token
    try:
        for tab in ("races", "results", "drivers", "passings", "browsers"):
            summary = request("admin/report", {"tab": tab, "limit": 1})
            print(tab, "· races", summary["stats"]["races"], "· passings", summary["stats"]["passings"])
    finally:
        request("admin/logout", {})
    request("admin/report", {}, 401)


if __name__ == "__main__":
    main()
