"""Build a local LanPulse registry from IEEE MA-L/MA-M/MA-S/IAB CSV files."""

import argparse
import csv
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path


def build(output, inputs):
    # Replace the prior database only after all sources have been read successfully.
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        temp = Path(folder) / "registry.db"
        with closing(sqlite3.connect(temp)) as db, db:
            db.execute("CREATE TABLE registry(prefix TEXT PRIMARY KEY,vendor TEXT NOT NULL) WITHOUT ROWID")
            for path in inputs:
                with path.open(encoding="utf-8-sig", newline="") as stream:
                    reader = csv.DictReader(stream)
                    count = 0
                    for row in reader:
                        prefix = row["Assignment"].strip().upper()
                        name = row["Organization Name"].strip()
                        if not re.fullmatch(r"(?:[0-9A-F]{6}|[0-9A-F]{7}|[0-9A-F]{9})", prefix) or not name:
                            raise ValueError("Invalid IEEE assignment")
                        db.execute("INSERT OR REPLACE INTO registry VALUES (?,?)", (prefix, name))
                        count += 1
                    if not count:
                        raise ValueError("Empty IEEE registry")
        os.replace(temp, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("csv", nargs="+", type=Path)
    args = parser.parse_args()
    build(args.output, args.csv)
