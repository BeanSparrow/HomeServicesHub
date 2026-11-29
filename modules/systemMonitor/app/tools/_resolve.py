"""Shared helpers for the System tools (files starting with "_" aren't tools)."""
from __future__ import annotations

from ..docker import DockerError
from . import ToolError


def docker(ctx):
    return ctx.app.extensions["docker"]


def resolve(ctx, ref: str) -> dict:
    """Find an HSH container by full name (hsh-network-network-1) or by unique service name (network)."""
    try:
        containers = docker(ctx).containers()
    except DockerError as exc:
        raise ToolError(str(exc), 503)
    for c in containers:
        if c["name"] == ref:
            return c
    matches = [c for c in containers if c["service"] == ref]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise ToolError(f"'{ref}' matches several containers; use one of: {', '.join(m['name'] for m in matches)}")
    names = ", ".join(c["name"] for c in containers)
    raise ToolError(f"No HSH container named '{ref}'. Containers: {names}")


def compact(line: dict) -> dict:
    out = {"ts": line["ts"], "level": line["level"], "text": line["text"][:2000]}
    if line["stream"] == "stderr":
        out["stream"] = "stderr"
    return out
