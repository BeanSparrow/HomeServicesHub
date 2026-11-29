"""Example READ tool: no side effects. Copy this file as a starting point."""
from .. import tap_stats

TOOL = {
    "description": "Get the shared tap counter: taps today and all time.",
    "tier": "read",
    "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
}


def run(args, ctx):
    total, today = tap_stats()
    return {"today": today, "total": total}
