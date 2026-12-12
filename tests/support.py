"""Temporary production schema and a deterministic offline registry for inventory tests."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import catalog
from inventory import Inventory, vendor_for
from lanpulse_config import config
from monitor import Store
from tools import build_catalog, import_oui


def use_catalog(test):
    """Exercise the importer and the runtime without network access or a bundled database."""
    root = Path(test.enterContext(TemporaryDirectory())).resolve()
    records = {
        "apple": {
            "MacBookPro18,1": {"name": "MacBook Pro 16", "type": "macos"},
            "Mac14,12": {"name": "Mac mini", "type": "macos"},
            "iPhone17,2": {"name": "iPhone 16", "type": "ios"},
            "iPad13,18": {"name": "iPad 10", "type": "ios"},
        },
        "android": {
            "Pixel 9": {"brand": "Google", "name": "Pixel 9"},
            "XM222": {"brand": "Xiaomi", "name": "Pad 5 Pro"},
            "RD123": {"brand": "Redmi", "name": "Redmi K80 Pro"},
            "IN123": {"brand": "Intel", "name": "Sample 3"},
            "VI123": {"brand": "vivo", "name": "Sample 3"},
        },
    }
    sources = {}
    for kind, items in records.items():
        directory = root / kind
        directory.mkdir()
        data = json.dumps(items).encode()
        (directory / "records.json").write_bytes(data)
        (directory / "LICENSE").write_bytes(b"Test")
        sources[kind] = dict(
            repository=kind,
            revision="test",
            path="records.json",
            license="test",
            sha256=hashlib.sha256(data).hexdigest(),
            license_sha256=hashlib.sha256(b"Test").hexdigest(),
        )
    database = root / "catalog.sqlite3"
    build_catalog.build(database, sources, root)
    test.enterContext(patch("catalog.DATABASE", database))
    for fn in (catalog.lookup, catalog.registered_brand, catalog.families):
        fn.cache_clear()
        test.addCleanup(fn.cache_clear)
    return root, sources


class InventoryCase(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / "traffic.sqlite3"
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.inv = Inventory(self.path)
        self.addCleanup(self.inv.close)

    def use_registry(self):
        source = self.root / "assignments.csv"
        database = self.root / "oui.sqlite3"
        source.write_text(
            "Assignment,Organization Name\n"
            "B827EB,Raspberry Pi Foundation\n"
            "001122,Example L\n"
            "0011223,Example M\n"
            "001122334,Example S\n"
        )
        import_oui.build(database, [source])
        self.enterContext(patch("device_catalog.config", replace(config, oui_database=database)))
        vendor_for.cache_clear()
        self.addCleanup(vendor_for.cache_clear)
