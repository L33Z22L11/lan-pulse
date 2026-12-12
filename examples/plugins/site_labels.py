"""Map observed addresses to locally configured asset names."""

API_VERSION = 1
SOURCE = "站点目录"


def collect(devices, stopped, options):
    names = options.get("names", {})
    for device in devices:
        if stopped.is_set():
            break
        ip = device["ip"]
        if ip in names:
            yield {"ip": ip, "kind": "name", "value": names[ip]}
