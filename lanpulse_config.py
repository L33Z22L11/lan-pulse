"""Non-secret startup settings. Existing environment overrides remain supported."""

import os
import re
from dataclasses import dataclass, field
from ipaddress import ip_address, ip_network
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parent
DEFAULT_FILE = Path.home() / ".config/lanpulse/config.toml"


@dataclass(frozen=True)
class Config:
    listen: str = "0.0.0.0"
    port: int = 9095
    database: Path = BASE / "traffic.sqlite3"
    timezone: str = "Asia/Shanghai"
    sample_seconds: int = 5
    gateway: str = ""
    interfaces: tuple = ()
    networks: tuple = ()
    services: tuple = ()
    mihomo_url: str = "http://127.0.0.1:9090"
    mihomo_secret_file: Path | None = None
    leases: Path = Path("/var/lib/misc/dnsmasq.leases")
    router_credentials: Path = Path.home() / ".config/mihomo-traffic-monitor/rd16.env"
    oui_database: Path = BASE / "oui.sqlite3"
    direct_url: str = "https://www.baidu.com/"
    proxy_url: str = "https://www.gstatic.com/generate_204"
    proxy_port: int = 7890
    plugin_directory: Path = DEFAULT_FILE.parent / "plugins"
    router: str = "xiaomi"
    providers: tuple = ("discovery",)
    options: dict = field(default_factory=dict)


def load(path=None):
    defaults = Config()
    explicit = path or os.getenv("LANPULSE_CONFIG")
    path = Path(explicit or DEFAULT_FILE).expanduser()
    if not explicit and not path.exists():
        return defaults
    import tomllib

    with path.open("rb") as stream:
        raw = tomllib.load(stream)
    sections = {
        "server": {"listen", "port", "database", "timezone", "sample_seconds"},
        "network": {"gateway", "interfaces", "networks", "services"},
        "sources": {"mihomo_url", "mihomo_secret_file", "leases", "router_credentials", "oui_database"},
        "probes": {"direct_url", "proxy_url", "proxy_port"},
        "plugins": {"plugin_directory", "providers", "router", "options"},
    }
    values = {}
    for group, entries in raw.items():
        if group not in sections or not isinstance(entries, dict) or entries.keys() - sections[group]:
            raise ValueError("Unknown LanPulse configuration section or field")
        for key, value in entries.items():
            default = getattr(defaults, key)
            if isinstance(default, Path) or key == "mihomo_secret_file":
                if not isinstance(value, str) or not value:
                    raise ValueError(f"Invalid path for {key}")
                # Keep the final component intact for O_NOFOLLOW on private files.
                value = Path(os.path.abspath(path.parent / Path(value).expanduser()))
            elif isinstance(default, tuple):
                if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
                    raise ValueError(f"Expected a list of names for {key}")
                value = tuple(dict.fromkeys(value))
            elif type(value) is not type(default):
                raise ValueError(f"Invalid type for {key}")
            values[key] = value
    cfg = Config(**values)
    if not (
        1 <= cfg.port <= 65535 and 1 <= cfg.proxy_port <= 65535 and cfg.sample_seconds in (1, 2, 3, 5, 10)
    ):
        raise ValueError("Invalid server port or sampling interval")
    # The current HTTPServer listens on IPv4.
    if ip_address(cfg.listen).version != 4:
        raise ValueError("Expected an IPv4 listen address")
    if cfg.gateway:
        ip_address(cfg.gateway)
    for network in cfg.networks:
        ip_network(network)
    ZoneInfo(cfg.timezone)
    endpoint = urlsplit(cfg.mihomo_url)
    if (
        endpoint.scheme not in ("http", "https")
        or not endpoint.hostname
        or endpoint.port == 0
        or endpoint.username is not None
        or endpoint.query
        or endpoint.fragment
    ):
        raise ValueError("Invalid Mihomo API base URL")
    if cfg.mihomo_secret_file and endpoint.scheme == "http":
        if endpoint.hostname != "localhost" and not ip_address(endpoint.hostname).is_loopback:
            raise ValueError("Use loopback or HTTPS with Mihomo authentication")
    for target in filter(None, (cfg.direct_url, cfg.proxy_url)):
        parsed = urlsplit(target)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.port not in (None, 443)
            or parsed.username is not None
            or parsed.query
            or parsed.fragment
            or not target.isascii()
            or any(c.isspace() for c in target)
        ):
            raise ValueError("Expected HTTPS probe URL without credentials or query")
    if not all(re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name) for name in (*cfg.providers, cfg.router)):
        raise ValueError("Invalid discovery provider name")
    if not all(isinstance(options, dict) for options in cfg.options.values()):
        raise ValueError("Expected a table for each plugin's options")
    return cfg


config = load()
