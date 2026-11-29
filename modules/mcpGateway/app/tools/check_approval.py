"""Built-in: status/result of a protected request this client made."""
from .. import approvals
from . import ToolError

TOOL = {
    "description": (
        "Check a protected request you made earlier (by approval id). Returns 'pending' until a household member "
        "approves or denies it on the hub; once approved it returns the tool's result. Requests expire after a while."
    ),
    "tier": "read",
    "input_schema": {
        "type": "object",
        "properties": {"approval_id": {"type": "integer", "minimum": 1}},
        "required": ["approval_id"],
        "additionalProperties": False,
    },
}


def run(args, ctx):
    a = approvals.get(ctx.conn, args["approval_id"], ctx.now)
    if a is None or a["client_id"] != ctx.client["id"]:
        raise ToolError(f"No approval #{args['approval_id']} for this client", 404)
    out = {"approval_id": a["id"], "tool": f"{a['module']}__{a['tool']}", "status": a["status"],
           "requested_at": a["created_at"], "expires_at": a["expires_at"]}
    if a["status"] in ("executed", "failed", "denied"):
        out.update(decided_by=a["decided_by"], decided_at=a["decided_at"])
    if a["status"] == "executed":
        out["result"] = a["result"]
    if a["status"] == "failed":
        out["error"] = a["error"]
    if a["status"] == "pending":
        out["hint"] = "Still waiting for a household member to approve it on the hub (AI Access > Approvals)."
    return out
