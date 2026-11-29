"""MAC vendor lookup from the IEEE OUI registry CSV (downloaded at image build time)."""
from __future__ import annotations

import csv
import logging
from pathlib import Path

log = logging.getLogger(__name__)


class OuiLookup:
    def __init__(self, path: Path | None):
        self._table: dict[str, str] = {}
        if path and Path(path).exists():
            try:
                with open(path, newline="", encoding="utf-8", errors="replace") as fh:
                    for row in csv.DictReader(fh):
                        prefix = (row.get("Assignment") or "").strip().upper()
                        name = (row.get("Organization Name") or "").strip()
                        if len(prefix) == 6 and name:
                            self._table[prefix] = name
                log.info("Loaded %d OUI vendors", len(self._table))
            except (OSError, csv.Error) as exc:
                log.warning("OUI file unreadable (%s); vendor lookup disabled", exc)
        else:
            log.info("No OUI file; vendor lookup disabled")

    def vendor(self, mac: str | None) -> str | None:
        if not mac:
            return None
        prefix = mac.replace(":", "").upper()[:6]
        # Private (randomized) MACs have no registered vendor.
        try:
            if int(prefix[:2], 16) & 0x02:
                return None
        except ValueError:
            return None
        return self._table.get(prefix)

    def __len__(self):
        return len(self._table)
