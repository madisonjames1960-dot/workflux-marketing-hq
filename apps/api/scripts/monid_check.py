"""One-off check of Monid's real endpoint names and inputs.

Reads the key from the MONID_API_KEY environment variable, or from the MONID_API_KEY line in
apps/api/.env (git-ignored) when you run it on your own computer:
    cd apps/api
    python scripts/monid_check.py
It never prints the key or money amounts. It prints only Monid's own endpoint descriptions and,
for the
optional single test run, the FIELD NAMES of the result and how many people came back,
never anyone's name, email or other details.

Stage 1 (default): who am I, discover people-search endpoints, inspect the best matches.
Stage 2 (MONID_RUN_PROVIDER + MONID_RUN_ENDPOINT + MONID_RUN_INPUT set): one small run.
"""

from __future__ import annotations

import json
import os
import sys
import time

import httpx

BASE = "https://api.monid.ai/v1"
QUERIES = ["find people", "free people search", "people search by job title and company"]


def show(label: str, resp: httpx.Response, limit: int = 6000) -> None:
    print(f"\n=== {label}: HTTP {resp.status_code}")
    try:
        text = json.dumps(resp.json(), indent=2)
    except ValueError:
        text = resp.text
    print(text[:limit] + ("\n... (cut)" if len(text) > limit else ""))


def shape(value, depth: int = 0):
    """Field names and types only, no values."""
    if isinstance(value, dict):
        return {k: shape(v, depth + 1) for k, v in value.items()} if depth < 5 else "{...}"
    if isinstance(value, list):
        return [f"list of {len(value)}", shape(value[0], depth + 1)] if value else "empty list"
    return type(value).__name__


def key_from_env_file() -> str:
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env")
    try:
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                name, sep, value = line.strip().partition("=")
                if sep and name.strip() == "MONID_API_KEY":
                    return value.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def main() -> int:
    key = os.environ.get("MONID_API_KEY", "").strip() or key_from_env_file()
    if not key:
        print("MONID_API_KEY is not set. Add it to apps/api/.env and run again.")
        return 1
    if not key.startswith("monid_live_"):
        print("MONID_API_KEY does not start with monid_live_. Check the key.")
        return 1
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    with httpx.Client(base_url=BASE, headers=headers, timeout=150) as c:
        r = c.get("/auth/whoami")
        print(f"=== whoami: HTTP {r.status_code} (details hidden)")
        if r.status_code != 200:
            return 1
        # The repo is public, so its logs are too: show the balance's field names, not amounts.
        r = c.get("/wallet/balance")
        print(f"\n=== wallet balance: HTTP {r.status_code}, fields (no amounts):")
        if r.status_code == 200:
            print(json.dumps(shape(r.json()), indent=2)[:2000])

        provider = os.environ.get("MONID_RUN_PROVIDER", "").strip()
        endpoint = os.environ.get("MONID_RUN_ENDPOINT", "").strip()
        run_input = os.environ.get("MONID_RUN_INPUT", "").strip()
        if not (provider and endpoint and run_input):
            for q in QUERIES:
                show(f"discover '{q}'", c.post("/discover", json={"query": q}))
            for pair in os.environ.get("MONID_INSPECT", "").split(";"):
                if "|" in pair:
                    p, e = pair.split("|", 1)
                    show(
                        f"inspect {p} {e}",
                        c.post("/inspect", json={"provider": p, "endpoint": e}),
                        12000,
                    )
            return 0

        r = c.post(
            "/run",
            json={"provider": provider, "endpoint": endpoint, "input": json.loads(run_input)},
        )
        print(f"\n=== run: HTTP {r.status_code}")
        try:
            first = r.json()
            print("first answer shape:", json.dumps(shape(first))[:3000])
            for k in ("status", "runId", "id", "error", "code", "message"):
                if isinstance(first, dict) and k in first:
                    print(f"  {k} = {str(first[k])[:200]}")
        except ValueError:
            print("first answer is not JSON:", r.text[:300])
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        run_id = body.get("runId") or body.get("id") or (body.get("run") or {}).get("id")
        for _ in range(40):
            if r.status_code != 202 or not run_id:
                break
            time.sleep(5)
            r = c.get(f"/runs/{run_id}")
            body = r.json()
            print(f"poll: HTTP {r.status_code} status={body.get('status')}")
            if body.get("status") not in ("queued", "running", "QUEUED", "RUNNING", None):
                break
        print("\n=== result shape (field names only, no values):")
        print(json.dumps(shape(body), indent=2)[:12000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
