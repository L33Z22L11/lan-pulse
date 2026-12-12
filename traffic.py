"""Calendar accounting over the original UTC-hour SQLite ledger."""

import re
import sqlite3
from contextlib import closing
from datetime import date, datetime, time, timedelta

from sources import ACCOUNTING_ZONE as ZONE

DAY = timedelta(days=1)
RETENTION_DAYS = 180


def calendar_range(params, epoch):
    today = datetime.fromtimestamp(epoch, ZONE).date()
    preset = params.get("preset", "today")
    monday = today - today.weekday() * DAY
    month = today.replace(day=1)
    ranges = {
        "today": (today, today),
        "yesterday": (today - DAY, today - DAY),
        "this_week": (monday, today),
        "last_week": (monday - 7 * DAY, monday - DAY),
        "this_month": (month, today),
        "last_month": ((month - DAY).replace(day=1), month - DAY),
        "7d": (today - 6 * DAY, today),
        "30d": (today - 29 * DAY, today),
    }
    if preset == "custom":
        values = [params.get(key, "") for key in ("start", "end")]
        if not all(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", v) for v in values):
            raise ValueError("invalid dates")
        start, end = map(date.fromisoformat, values)
        if end < start or end > today or (end - start).days >= RETENTION_DAYS:
            raise ValueError("invalid range")
    elif preset in ranges and not params.keys() & {"start", "end"}:
        start, end = ranges[preset]
    else:
        raise ValueError("invalid preset")
    return start, end


def volume(pair):
    return dict(upload_bytes=pair[0], download_bytes=pair[1], total_bytes=sum(pair))


def add(target, key, up, down):
    pair = target.setdefault(key, [0, 0])
    pair[0] += up
    pair[1] += down


def report(inventory, params, epoch, interfaces):
    if params.keys() - {"preset", "start", "end", "device_id", "device_scope", "bucket"}:
        raise ValueError("unexpected fields")
    start, end = calendar_range(params, epoch)
    first = int(datetime.combine(start, time.min, ZONE).timestamp()) // 3600
    stop = min(epoch // 3600 + 1, int(datetime.combine(end + DAY, time.min, ZONE).timestamp()) // 3600)
    hourly = start == end
    buckets, hour_keys = {}, {}
    for hour in range(first, stop):
        local = datetime.fromtimestamp(hour * 3600, ZONE)
        key = local.isoformat(timespec="minutes") if hourly else local.date().isoformat()
        hour_keys[hour] = key
        buckets.setdefault(key, {})
    bucket = params.get("bucket")
    if bucket is not None:
        hours = [h for h, key in hour_keys.items() if key == bucket]
        if not hours:
            raise ValueError("bucket outside selected period")
        first, stop = hours[0], hours[-1] + 1
        start = end = datetime.fromtimestamp(first * 3600, ZONE).date()
        buckets = {bucket: {}}
    paired = {}
    totals, ranks = {}, {k: {} for k in ("devices", "rd16_devices", "proxy_devices")}
    ranking = {key: [] for key in (*ranks, "domains", "nodes")}
    sources = {"rd16_wan", "total", *("iface_" + name for name in interfaces)}
    selected = params.get("device_id")
    scope = params.get("device_scope", "devices")
    if scope not in ("devices", "rd16_devices", "proxy_devices") or (
        "device_scope" in params and not selected
    ):
        raise ValueError("invalid device scope")
    # Long calendar reads use their own WAL snapshot so sampling can continue.
    with closing(sqlite3.connect(inventory.path)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA cache_size=-256")
        with inventory.lock:
            db.execute("BEGIN")
            db.execute("SELECT hour FROM traffic LIMIT 1").fetchone()
            owners = {ip: tuple(history) for ip, history in inventory.owners.items()}
            names = {ident: inventory.display_name(ident) for ident in inventory.meta}
        if selected is None:
            for hour, kind, up, down in db.execute(
                """SELECT hour,kind,up,down FROM traffic
                     WHERE hour BETWEEN ? AND ? AND label=''""",
                (first, stop - 1),
            ):
                if kind in ("paired_proxy", "paired_wan"):
                    add(paired, kind, up, down)
                if kind in sources or kind.startswith("iface_"):
                    sources.add(kind)
                    add(buckets[hour_keys[hour]], kind, up, down)
                    add(totals, kind, up, down)
            for kind, label, up, down in db.execute(
                """SELECT kind,label,SUM(up),SUM(down) FROM traffic
                     WHERE hour BETWEEN ? AND ? AND kind IN ('domain','node') GROUP BY kind,label""",
                (first, stop - 1),
            ):
                group = "domains" if kind == "domain" else "nodes"
                ranking[group].append({"id": label, "name": label, **volume((up, down))})
        for hour, router, proxy in inventory.device_hours(db, owners, first, stop - 1):
            combined = {**proxy, **router}
            if selected is not None:
                layer = {"devices": combined, "rd16_devices": router, "proxy_devices": proxy}[scope]
                if selected in layer:
                    add(buckets[hour_keys[hour]], "device", *layer[selected])
                    add(totals, "device", *layer[selected])
                continue
            for group, values in (("devices", combined), ("rd16_devices", router), ("proxy_devices", proxy)):
                for ident, pair in values.items():
                    add(ranks[group], ident, *pair)
    for group, entries in ranks.items():
        ranking[group] = [
            {"id": ident, "name": names.get(ident, ident), **volume(pair)} for ident, pair in entries.items()
        ]
    for rows in ranking.values():
        rows.sort(key=lambda r: (-r["total_bytes"], r["id"]))
    return dict(
        preset=params.get("preset", "today"),
        start=str(start),
        end=str(end),
        timezone=ZONE.key,
        proxy_percent=(
            100 * sum(paired["paired_proxy"]) / sum(paired["paired_wan"])
            if "paired_proxy" in paired and sum(paired.get("paired_wan", ()))
            else None
        ),
        granularity="hour" if hourly else "day",
        as_of=epoch,
        totals={
            k: volume(totals[k]) if k in totals else None
            for k in sorted({"device"} if selected is not None else sources)
        },
        buckets=[
            {"date": k, "sources": {s: volume(pair) for s, pair in row.items()}} for k, row in buckets.items()
        ],
        rankings=ranking,
    )
