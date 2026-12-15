"""Temporary: run the app's own Monid client once with the owner's key.

Prints counts and which fields were filled in only: no names, no key, no amounts,
because GitHub Actions logs of a public repo are public."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.modules.integrations import monid  # noqa: E402

key = os.environ["MONID_API_KEY"].strip()
monid.verify_key(key)
print("key check: ok")
DESC = "marketing managers at restaurant companies in Lagos, Nigeria"
try:
    people = monid.search_people(key, DESC, 3)
except monid.MonidError as exc:
    print("search failed:", exc)
    # Diagnose: status and Monid's error code only (no people's details exist in an error).
    with monid._client(key, monid.SEARCH_TIMEOUT) as c:
        r = c.post(
            "/run",
            json={
                "provider": monid.SEARCH_PROVIDER,
                "endpoint": monid.SEARCH_ENDPOINT,
                "input": {"body": {"description": DESC, "limit": 3}},
            },
        )
    print("raw status:", r.status_code)
    try:
        body = r.json()
        print("body keys:", sorted(body) if isinstance(body, dict) else type(body).__name__)
        for k in ("error", "code", "message", "status", "reason"):
            if isinstance(body, dict) and k in body:
                print(f"{k}:", str(body[k])[:200])
    except ValueError:
        print("body is not JSON, length", len(r.content))
    sys.exit(1)
print("people returned:", len(people))
for i, p in enumerate(people):
    filled = sorted(k for k, v in p.items() if v)
    link_ok = bool(p["linkedin_url"]) and p["linkedin_url"].startswith("https://www.linkedin.com/")
    print(f"person {i}: fields filled = {filled}; linkedin in standard form = {link_ok}")
