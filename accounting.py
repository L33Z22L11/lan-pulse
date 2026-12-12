"""Account for independent observation points in local hourly buckets."""

from collections import defaultdict

HOUR = 3600


class IntervalAccounting:
    def __init__(self):
        self.previous = {}
        self.remainders = defaultdict(float)

    def record(self, pending, kind, label, epoch, monotonic, counters, rates):
        key = kind, label
        old = self.previous.get(key)
        self.previous[key] = epoch, monotonic, counters, rates
        if old is None:
            return None
        start, previous_time, old_counts, old_rates = old
        elapsed = monotonic - previous_time
        if epoch <= start or elapsed <= 0 or elapsed > 60 or abs(epoch - start - elapsed) > 3:
            return None
        parts = []
        for i, (new, before) in enumerate(zip(counters, old_counts)):
            if new is not None and before is not None:
                if new < before:
                    return None
                parts.append(new - before)
            elif rates[i] is not None and old_rates[i] is not None:
                parts.append(None)
            else:
                return None
        first = int(start // HOUR)
        last = int(epoch // HOUR)
        allocated = [0, 0]
        for hour in range(first, last + 1):
            left = max(start, hour * HOUR)
            right = min(epoch, (hour + 1) * HOUR)
            if right <= left:
                continue
            bucket = pending[hour, kind, label]
            for i, count in enumerate(parts):
                if count is not None:
                    through = count if right == epoch else int(count * ((right - start) / (epoch - start)))
                    bucket[i] += through - allocated[i]
                    allocated[i] = through
                else:
                    a, b = (left - start) / (epoch - start), (right - start) / (epoch - start)
                    mean = old_rates[i] + (rates[i] - old_rates[i]) * (a + b) / 2
                    carry = key, i
                    amount = mean * elapsed * (b - a) + self.remainders[carry]
                    bucket[i] += int(amount)
                    self.remainders[carry] = amount - int(amount)
        return True

    def retain(self, keys):
        self.previous = {k: v for k, v in self.previous.items() if k in keys}
        self.remainders = defaultdict(float, {k: v for k, v in self.remainders.items() if k[0] in keys})


def pair(row, up, down):
    return row.get(up), row.get(down)


class Household:
    def __init__(self):
        self.router = IntervalAccounting()
        self.interfaces = IntervalAccounting()
        self.last_snapshot = None
        self.uptime = None
        self.proxy_total = None

    def record_interfaces(self, pending, totals, epoch, mono):
        self.interfaces.retain({("iface_" + name, "") for name in totals})
        for name, counts in totals.items():
            self.interfaces.record(pending, "iface_" + name, "", epoch, mono, counts, (None, None))

    def record_router(self, pending, snapshot, proxy_total):
        if snapshot is self.last_snapshot:
            return
        self.last_snapshot = snapshot
        previous_proxy, self.proxy_total = self.proxy_total, proxy_total
        uptime = snapshot.get("uptime")
        reset = self.uptime is not None and uptime is not None and uptime < self.uptime
        self.uptime = uptime
        if reset or snapshot.get("state") != "ok":
            self.router.retain(set())
        if snapshot.get("state") != "ok":
            return
        at, mono = snapshot["observed_at"], snapshot["monotonic"]
        rows = [("rd16_wan", "", snapshot["wan"])]
        rows.extend(("rd16_device", d["mac"], d) for d in snapshot["devices"])
        keys = {(kind, label) for kind, label, _ in rows}
        keys.update({("paired_wan", ""), ("paired_proxy", "")})
        self.router.retain(keys)
        for kind, label, row in rows:
            counts, rates = pair(row, "upload_bytes", "download_bytes"), pair(row, "up", "down")
            accepted = self.router.record(pending, kind, label, at, mono, counts, rates)
            if kind == "rd16_wan":
                # Both sides must cover this same pair of consecutive router observations.
                proxy_ok = (
                    previous_proxy
                    and proxy_total
                    and all(n >= o for n, o in zip(proxy_total, previous_proxy))
                )
                if not accepted or not proxy_ok:
                    for source in ("paired_proxy", "paired_wan"):
                        self.router.previous.pop((source, ""), None)
                self.router.record(pending, "paired_wan", "", at, mono, counts, rates)
                self.router.record(
                    pending, "paired_proxy", "", at, mono, proxy_total or (None, None), (None, None)
                )
