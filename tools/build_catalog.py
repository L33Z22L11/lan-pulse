"""Build the read-only product database on the development machine, never on the Pi."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from catalog import DATABASE, model_key

MANIFEST = DATABASE.with_name("sources.json")
SCHEMA = 3


def fingerprint(source):
    return hashlib.sha256(json.dumps(source, sort_keys=True).encode()).hexdigest()


def read_verified(source, path, digest, directory):
    if directory:
        data = (directory / source["repository"] / path).read_bytes()
    else:
        url = f"https://raw.githubusercontent.com/{source['repository']}/{source['revision']}/{path}"
        with urlopen(url, timeout=30) as response:
            data = response.read(16 * 1024 * 1024 + 1)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Checksum mismatch for {source['repository']}/{path}")
    return data.decode("utf-8")


def entries(kind, records):
    for identifier, row in records.items():
        name = (row.get("name") or "").strip()
        if kind == "apple":
            brand = "Apple"
            platform = row.get("type", "")
            if platform == "ios" and identifier.startswith("iPad"):
                platform = "ipados"
            if platform in ("unknown", "accessory"):
                platform = ""
        else:
            brand = (row.get("brand") or "").strip()
            platform = "android"
        if not name or not brand or len(name) > 100 or len(brand) > 64:
            continue
        if not (name + brand).isprintable() or any(c in name + brand for c in "/?=<>"):
            continue
        yield identifier, brand, name, platform


def build(output, sources, directory=None):
    products = {}
    brands = Counter()
    families = {}
    licenses = []
    for kind, source in sources.items():
        contents = read_verified(source, source["path"], source["sha256"], directory)
        license_text = read_verified(source, "LICENSE", source["license_sha256"], directory)
        licenses.append(
            (
                kind,
                source["repository"],
                source["revision"],
                source["license"],
                license_text,
                fingerprint(source),
            )
        )
        count = 0
        for code, brand, name, platform in entries(kind, json.loads(contents)):
            brands[brand] += 1
            record = (brand, name, platform, kind)
            # A hostname may identify a family but cannot establish an exact SKU.
            # Require the same word in a hardware ID and in the marketing name.
            word = name.split()[0]
            family = word.casefold()
            if (
                kind == "apple"
                and platform
                and re.fullmatch("[a-z]{4,}", family)
                and re.fullmatch(r"[A-Za-z]+\d+,\d+", code)
                and code.casefold().startswith(family)
                and (code[len(word)].isdigit() or not word[1:].islower())
            ):
                families.setdefault(family, set()).add(platform)
            for value in (code, name, brand + " " + name):
                key = model_key(value)
                if not key:
                    continue
                item = (*record, int(value == code))
                old = products.get(key, item)
                # Ambiguous names never get picked by input order.
                products[key] = max(old, item) if old and old[:4] == record else None
            count += 1
        if not count:
            raise ValueError(f"No usable records from {kind}")
    with TemporaryDirectory(dir=output.parent) as tmp:
        path = Path(tmp) / "catalog.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(f"PRAGMA user_version={SCHEMA}")
            db.execute("""CREATE TABLE products(alias TEXT PRIMARY KEY,brand TEXT,name TEXT,
                           platform TEXT,source TEXT,code INTEGER) WITHOUT ROWID""")
            db.execute("""CREATE TABLE sources(kind TEXT PRIMARY KEY,repository TEXT,revision TEXT,
                           license TEXT,notice TEXT,fingerprint TEXT) WITHOUT ROWID""")
            db.execute("CREATE TABLE families(alias TEXT PRIMARY KEY,platform TEXT) WITHOUT ROWID")
            db.executemany(
                "INSERT INTO families VALUES(?,?)",
                ((alias, next(iter(options))) for alias, options in families.items() if len(options) == 1),
            )
            db.execute("CREATE TABLE brands(alias TEXT PRIMARY KEY,brand TEXT) WITHOUT ROWID")
            db.executemany(
                "INSERT OR IGNORE INTO brands VALUES(?,?)",
                ((brand.casefold(), brand) for brand, _ in brands.most_common()),
            )
            db.executemany(
                "INSERT INTO products VALUES(?,?,?,?,?,?)",
                ((k, *v) for k, v in sorted(products.items()) if v),
            )
            db.executemany("INSERT INTO sources VALUES(?,?,?,?,?,?)", licenses)
            size = db.execute("SELECT count(*) FROM products").fetchone()[0]
        if not size:
            raise ValueError("No unambiguous product identifiers")
        os.replace(path, output)
        return size


def current(path, sources):
    if not path.is_file():
        return False
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA:
                return False
            versions = dict(db.execute("SELECT kind,fingerprint FROM sources"))
            return (
                versions == {k: fingerprint(s) for k, s in sources.items()}
                and db.execute("SELECT 1 FROM products LIMIT 1").fetchone() is not None
            )
    except sqlite3.Error:
        return False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--from-dir", type=Path, help="Use local <owner>/<repo> checkouts matching sources.json"
    )
    parser.add_argument("--ensure", action="store_true", help="Skip current index")
    args = parser.parse_args()
    sources = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if not (args.ensure and current(DATABASE, sources)):
        count = build(DATABASE, sources, args.from_dir)
        print(f"Indexed {count:,} unambiguous model keys")
