"""Make the list of web addresses a fraudster might register to look like yours.

Pure functions, no network. Covers the common tricks: a letter missing, doubled, swapped or
replaced by a nearby key; letters that look alike (rn/m, 0/o, 1/l); hyphens; other endings
(.com, .ng, .com.ng ...); and added words ("login", "order", "official" ...).
"""

from __future__ import annotations

import re

# Endings made of two parts; anything else is treated as a one-part ending (.com, .ng).
TWO_PART_SUFFIXES = {
    "com.ng",
    "org.ng",
    "net.ng",
    "gov.ng",
    "edu.ng",
    "name.ng",
    "co.uk",
    "org.uk",
    "com.gh",
    "com.au",
    "co.za",
    "co.ke",
    "or.ke",
    "com.br",
    "co.in",
    "com.eg",
}
ALT_ENDINGS = (
    "com",
    "net",
    "org",
    "ng",
    "com.ng",
    "co",
    "info",
    "online",
    "shop",
    "store",
    "site",
    "xyz",
    "app",
    "biz",
    "top",
)
ADDED_WORDS = (
    "login",
    "online",
    "shop",
    "store",
    "official",
    "ng",
    "support",
    "pay",
    "app",
    "secure",
    "verify",
    "order",
    "help",
    "deals",
    "promo",
)
KEYBOARD = {
    "q": "wa",
    "w": "qes",
    "e": "wrd",
    "r": "etf",
    "t": "ryg",
    "y": "tuh",
    "u": "yij",
    "i": "uok",
    "o": "ipl",
    "p": "ol",
    "a": "qsz",
    "s": "awdz",
    "d": "sefx",
    "f": "drgc",
    "g": "fthv",
    "h": "gyjb",
    "j": "hukn",
    "k": "jilm",
    "l": "kop",
    "z": "asx",
    "x": "zsdc",
    "c": "xdfv",
    "v": "cfgb",
    "b": "vghn",
    "n": "bhjm",
    "m": "njk",
}
LOOK_ALIKE = {
    "o": ["0"],
    "0": ["o"],
    "l": ["1", "i"],
    "i": ["1", "l"],
    "1": ["l", "i"],
    "e": ["3"],
    "a": ["4"],
    "s": ["5"],
    "m": ["rn", "nn"],
    "w": ["vv"],
    "g": ["q"],
    "b": ["d"],
    "d": ["b"],
    "n": ["m"],
    "u": ["v"],
    "v": ["u"],
}
LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
MAX_CANDIDATES = 400


def normalise_domain(value: str) -> str:
    """'https://www.MamaPut.ng/menu' -> 'mamaput.ng'. Raises ValueError if not a domain."""
    v = value.strip().lower()
    v = re.sub(r"^[a-z]+://", "", v).split("/")[0].split("?")[0].split("#")[0].split(":")[0]
    v = v.rstrip(".")
    if v.startswith("www."):
        v = v[4:]
    try:
        v = v.encode("idna").decode("ascii")
    except UnicodeError:
        raise ValueError("Not a valid web address") from None
    parts = v.split(".")
    if len(parts) < 2 or len(v) > 253 or not all(LABEL.match(p) for p in parts):
        raise ValueError("Not a valid web address")
    if parts[-1].isdigit():
        raise ValueError("Use a web address, not an IP address")
    return v


def split(domain: str) -> tuple[str, str]:
    """'shop.mamaput.com.ng' -> ('mamaput', 'com.ng')."""
    parts = domain.split(".")
    if len(parts) >= 3 and ".".join(parts[-2:]) in TWO_PART_SUFFIXES:
        return parts[-3], ".".join(parts[-2:])
    return parts[-2], parts[-1]


def _typos(name: str) -> set[str]:
    out: set[str] = set()
    n = len(name)
    for i in range(n):
        out.add(name[:i] + name[i + 1 :])  # letter missing
        out.add(name[:i] + name[i] + name[i:])  # letter doubled
        if i < n - 1:
            out.add(name[:i] + name[i + 1] + name[i] + name[i + 2 :])  # two letters swapped
        for k in KEYBOARD.get(name[i], ""):
            out.add(name[:i] + k + name[i + 1 :])  # nearby key
        for g in LOOK_ALIKE.get(name[i], []):
            out.add(name[:i] + g + name[i + 1 :])  # looks the same
        if 0 < i < n:
            out.add(name[:i] + "-" + name[i:])  # hyphen added
    return {t for t in out if t and t != name and LABEL.match(t)}


def candidates(domain: str) -> list[str]:
    """Look-alike addresses for one of your domains, most dangerous kinds first."""
    name, suffix = split(domain)
    found: list[str] = []
    seen = {domain}

    def add(label: str, ending: str) -> None:
        d = f"{label}.{ending}"
        if d not in seen and LABEL.match(label) and len(found) < MAX_CANDIDATES:
            seen.add(d)
            found.append(d)

    for ending in ALT_ENDINGS:  # same name, other ending
        add(name, ending)
    for word in ADDED_WORDS:  # name + word, on common endings
        for ending in dict.fromkeys((suffix, "com", "ng", "com.ng")):
            add(f"{name}{word}", ending)
            add(f"{name}-{word}", ending)
    for t in sorted(_typos(name)):  # typos, same ending then .com
        add(t, suffix)
    for t in sorted(_typos(name)):
        add(t, "com")
    return found


def mentions_brand(domain: str, keywords: list[str]) -> bool:
    """True when a domain contains one of the brand words (ignoring dots and hyphens)."""
    flat = domain.replace("-", "").replace(".", "")
    return any(k and k in flat for k in keywords)
