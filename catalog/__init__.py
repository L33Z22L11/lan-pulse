"""Offline product lookup. The server never downloads or loads the full catalog."""

import re
import sqlite3
import unicodedata
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

DATABASE = Path(__file__).with_name("devices.sqlite3")


def model_key(value):
    # Keep punctuation in hardware IDs. Mac1,21 and Mac12,1 are distinct.
    return re.sub(r"[\s_-]+", "", unicodedata.normalize("NFKC", value).casefold())


class Product(NamedTuple):
    brand: str
    name: str
    platform: str
    source: str
    code: bool


@lru_cache(maxsize=512)
def lookup(key):
    try:
        with closing(sqlite3.connect(DATABASE.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            row = db.execute(
                "SELECT brand,name,platform,source,code FROM products WHERE alias=?", (key,)
            ).fetchone()
    except sqlite3.Error:
        return None
    return Product(*row[:4], bool(row[4])) if row else None


@lru_cache(maxsize=1)
def families():
    try:
        with closing(sqlite3.connect(DATABASE.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            return dict(db.execute("SELECT alias,platform FROM families"))
    except sqlite3.Error:
        return {}


def product_for(labels):
    # Never infer a product from a user note, nickname, MAC or opaque service instance.
    for sources in (("型号",), ("DHCP", "路由器", "Bonjour", ".local", "Tailscale", "UPnP", "hostname")):
        matches = {}
        for source in sources:
            for raw in labels.get(source, ()):
                name = raw.rstrip(".").split(".", 1)[0] if source == ".local" else raw
                key = model_key(name)
                if source != "型号" and (len(key) < 5 or not any(c.isdigit() for c in key)):
                    continue
                product = lookup(key)
                # An unqualified marketing name may be shared across brands.
                if product and source != "型号" and not product.code and model_key(product.brand) not in key:
                    continue
                if product:
                    matches[product.brand, product.name] = product
        if matches:
            return next(iter(matches.values())) if len(matches) == 1 else None
    return None


@lru_cache(maxsize=256)
def registered_brand(vendor):
    """Shorten an OUI registration only when it contains a unique indexed brand."""
    words = set(re.findall(r"[^\W_]{4,}", vendor.casefold()))
    if not words:
        return None
    slots = ",".join("?" for _ in words)
    try:
        with closing(sqlite3.connect(DATABASE.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            matches = db.execute(
                f"SELECT brand FROM brands WHERE alias IN ({slots})", tuple(words)
            ).fetchall()
    except sqlite3.Error:
        return None
    return matches[0][0] if len(matches) == 1 else None
