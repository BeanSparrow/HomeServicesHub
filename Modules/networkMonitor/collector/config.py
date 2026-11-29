"""Collector configuration from environment variables (and networkMonitor/.env for local runs)."""
from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass, field
from pathlib import Path

MODULE_ROOT = Path(__file__).resolve().parent.parent  # networkMonitor/


def _load_env_file(path: Path) -> None:
    """Local runs only: fill os.environ from .env without overriding real env vars."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        if key == "TZ":
            # TZ is for the container. On Windows an IANA name like Europe/London
            # silently switches the C runtime clock to UTC, so never import it locally.
            continue
        os.environ.setdefault(key, val.strip().strip('"').strip("'"))


def _bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


@dataclass
class Config:
    data_dir: Path
    deco_host: str
    deco_password: str
    scan_subnet: str
    gateway: str
    ping_targets: list[str]
    dns_test_host: str = "www.google.com"
    lan_scan_mode: str = "ping"           # arp / ping / off
    deco_clients_seconds: int = 30
    deco_nodes_seconds: int = 30
    deco_wlan_seconds: int = 60
    deco_perf_seconds: int = 300
    lan_scan_seconds: int = 60
    internet_seconds: int = 30
    online_grace_seconds: int = 90
    retention_days: int = 90
    speedtest_accept_license: bool = False
    deco_timeout: int = 30
    icmp_privileged: bool = True
    oui_file: Path = field(default_factory=lambda: MODULE_ROOT / "oui.csv")

    @property
    def db_path(self) -> Path:
        return self.data_dir / "network.db"

    def validate(self) -> list[str]:
        problems = []
        if not self.deco_host:
            problems.append("DECO_HOST is not set")
        if not self.deco_password:
            problems.append("DECO_PASSWORD is not set")
        try:
            ipaddress.ip_network(self.scan_subnet, strict=False)
        except ValueError:
            problems.append(f"SCAN_SUBNET is invalid: {self.scan_subnet!r}")
        if self.lan_scan_mode not in {"arp", "ping", "off"}:
            problems.append(f"LAN_SCAN_MODE must be arp, ping or off (got {self.lan_scan_mode!r})")
        return problems


def load_config() -> Config:
    _load_env_file(MODULE_ROOT / ".env")
    host = os.environ.get("DECO_HOST", "").strip()
    if host and not host.startswith(("http://", "https://")):
        host = "http://" + host
    data_dir = Path(os.environ.get("HSH_DATA_DIR", MODULE_ROOT / "data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    targets = [t.strip() for t in os.environ.get("PING_TARGETS", "1.1.1.1,8.8.8.8").split(",") if t.strip()]
    return Config(
        data_dir=data_dir,
        deco_host=host.rstrip("/"),
        deco_password=os.environ.get("DECO_PASSWORD", ""),
        scan_subnet=os.environ.get("SCAN_SUBNET", "192.168.1.0/24"),
        gateway=os.environ.get("GATEWAY", "192.168.1.1"),
        ping_targets=targets,
        dns_test_host=os.environ.get("DNS_TEST_HOST", "www.google.com"),
        lan_scan_mode=os.environ.get("LAN_SCAN_MODE", "ping").strip().lower(),
        deco_clients_seconds=_int("DECO_POLL_SECONDS", 30),
        deco_nodes_seconds=_int("DECO_POLL_SECONDS", 30),
        deco_wlan_seconds=_int("DECO_WLAN_SECONDS", 60),
        deco_perf_seconds=_int("DECO_PERF_SECONDS", 300),
        lan_scan_seconds=_int("LAN_SCAN_SECONDS", 60),
        internet_seconds=_int("INTERNET_CHECK_SECONDS", 30),
        online_grace_seconds=_int("ONLINE_GRACE_SECONDS", 90),
        retention_days=_int("RETENTION_DAYS", 90),
        speedtest_accept_license=_bool("SPEEDTEST_ACCEPT_LICENSE"),
        deco_timeout=_int("DECO_TIMEOUT_SECONDS", 30),
        icmp_privileged=_bool("ICMP_PRIVILEGED", os.name != "nt"),
        oui_file=Path(os.environ.get("OUI_FILE", MODULE_ROOT / "oui.csv")),
    )
