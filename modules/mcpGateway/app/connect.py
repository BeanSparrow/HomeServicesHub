"""Device pairing endpoint + connect scripts for Windows (PowerShell) and macOS/Linux (bash).

    POST /api/pair  {code, device_name}           -> JSON {key, client, rpc_url, server_name}
    POST /api/pair  {code, device_name, format: "env"} -> text/plain KEY=VALUE lines (easy to parse in bash)
    GET  /connect.ps1, /connect.sh                -> scripts with this hub's address filled in
"""
from __future__ import annotations

from pathlib import Path

from flask import Response, jsonify, request

from . import SERVER_NAME, get_db, hub, now, registry
from .registry import RegistryError

SCRIPTS = Path(__file__).resolve().parent / "scripts"


def register(app):
    from .views import public_base

    @app.post("/api/pair")
    def pair():
        body = request.get_json(silent=True) or request.form.to_dict()
        as_env = body.get("format") == "env"
        try:
            client, key = registry.redeem(get_db(), str(body.get("code", "")), body.get("device_name"),
                                          request.remote_addr or "unknown", now())
        except RegistryError as exc:
            if as_env:
                return Response(f"ERROR={exc}\n", status=exc.status, mimetype="text/plain")
            return jsonify(error=str(exc)), exc.status
        hub.audit(client.get("created_by") or "household", "paired AI device", f"{client['name']} from {request.remote_addr}")
        rpc_url = f"{public_base()}/rpc"
        if as_env:
            text = f"HSH_KEY={key}\nHSH_RPC_URL={rpc_url}\nHSH_CLIENT={client['name']}\nHSH_SERVER_NAME={SERVER_NAME}\n"
            return Response(text, mimetype="text/plain")
        return jsonify(key=key, rpc_url=rpc_url, client=client["name"], server_name=SERVER_NAME)

    def script(name: str, mimetype: str):
        text = (SCRIPTS / name).read_text(encoding="utf-8")
        text = text.replace("__HSH_BASE__", public_base()).replace("__HSH_SERVER_NAME__", SERVER_NAME)
        resp = Response(text, mimetype=mimetype)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/connect.ps1")
    def connect_ps1():
        return script("connect.ps1", "text/plain")

    @app.get("/connect.sh")
    def connect_sh():
        return script("connect.sh", "text/x-shellscript")
