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
people = monid.search_people(key, "marketing managers at restaurant companies in Lagos, Nigeria", 3)
print("people returned:", len(people))
for i, p in enumerate(people):
    filled = sorted(k for k, v in p.items() if v)
    link_ok = bool(p["linkedin_url"]) and p["linkedin_url"].startswith("https://www.linkedin.com/")
    print(f"person {i}: fields filled = {filled}; linkedin in standard form = {link_ok}")
