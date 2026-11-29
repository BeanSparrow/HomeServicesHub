#!/usr/bin/env bash
# Home Services Hub: connect this computer's Claude Desktop (and Claude Code) to the hub's MCP server.
#
#   bash <(curl -fsSL __HSH_BASE__/connect.sh)
#
# Steps: pair with a one-time code -> make sure Node.js is installed (for the mcp-remote bridge)
#        -> add "__HSH_SERVER_NAME__" to claude_desktop_config.json (backup first) -> add to Claude Code if installed.
# Unattended: export HSH_PAIR_CODE / HSH_DEVICE_NAME first. HSH_SKIP_CLAUDE_CODE=1 skips the Claude Code step.
set -euo pipefail

BASE='__HSH_BASE__'
NAME='__HSH_SERVER_NAME__'
say() { printf '%b\n' "$*"; }
ask() {  # ask "prompt" -> answer (reads the terminal even when the script itself is piped in)
  local answer=""
  if [ -r /dev/tty ]; then read -r -p "$1" answer </dev/tty || true; else read -r -p "$1" answer || true; fi
  printf '%s' "$answer"
}

say ""
say "\033[36mHome Services Hub: connect Claude to the hub\033[0m"
say "Hub: $BASE"
say ""

# ---- 1. Pair -------------------------------------------------------------------------
CODE="${HSH_PAIR_CODE:-}"
[ -n "$CODE" ] || CODE="$(ask 'Pairing code (hub: AI Access > Devices > Add a device): ')"
DEFAULT_DEV="$(hostname -s 2>/dev/null || hostname)"
DEV="${HSH_DEVICE_NAME:-}"
[ -n "$DEV" ] || DEV="$(ask "Device name [$DEFAULT_DEV]: ")"
DEV="${DEV:-$DEFAULT_DEV}"

RESP="$(curl -sS -X POST --data-urlencode "code=$CODE" --data-urlencode "device_name=$DEV" \
        --data-urlencode "format=env" -w '\n%{http_code}' "$BASE/api/pair")" \
  || { say "\033[31mCould not reach the hub at $BASE\033[0m"; exit 1; }
STATUS="$(printf '%s\n' "$RESP" | tail -n1)"
BODY="$(printf '%s\n' "$RESP" | sed '$d')"
field() { printf '%s\n' "$BODY" | sed -n "s/^$1=//p" | head -n1; }
if [ "$STATUS" != "200" ]; then
  say "\033[31mPairing failed: $(field ERROR)\033[0m"
  exit 1
fi
KEY="$(field HSH_KEY)"; RPC="$(field HSH_RPC_URL)"; CLIENT="$(field HSH_CLIENT)"
say "\033[32mPaired as '$CLIENT'.\033[0m"

# ---- 2. Node.js (Claude Desktop runs the mcp-remote bridge with npx) ------------------
OS="$(uname -s)"
if ! command -v node >/dev/null 2>&1; then
  if [ "$OS" = "Darwin" ] && command -v brew >/dev/null 2>&1; then
    say "\033[33mInstalling Node.js with Homebrew...\033[0m"
    brew install node
  else
    say "\033[33mNode.js is required for Claude Desktop's bridge. Install the LTS, then restart Claude:\033[0m"
    say "  macOS:          https://nodejs.org  (or: brew install node)"
    say "  Debian/Ubuntu:  sudo apt install nodejs npm"
    say "  Fedora:         sudo dnf install nodejs"
    say "  Arch:           sudo pacman -S nodejs npm"
    say "Continuing with the configuration..."
  fi
fi
NPX="$(command -v npx || echo npx)"
NODE_BIN_DIR="$(dirname "$(command -v node 2>/dev/null || echo /usr/local/bin/node)")"
# GUI apps on macOS don't inherit your shell PATH, so give the bridge an explicit one.
BRIDGE_PATH="$NODE_BIN_DIR:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
command -v node >/dev/null 2>&1 && say "Node.js $(node -v) found."

# ---- 3. Claude Desktop config -----------------------------------------------------------
case "$OS" in
  Darwin) CFG_DIR="$HOME/Library/Application Support/Claude" ;;
  *)      CFG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/Claude" ;;
esac
CFG="$CFG_DIR/claude_desktop_config.json"
# Keys are URL-safe base64, so plain string interpolation into JSON is safe here.
ENTRY="$(printf '{"command":"%s","args":["-y","mcp-remote","%s","--allow-http","--header","Authorization:${HSH_MCP_AUTH}"],"env":{"HSH_MCP_AUTH":"Bearer %s","PATH":"%s"}}' \
          "$NPX" "$RPC" "$KEY" "$BRIDGE_PATH")"

write_config() {
  mkdir -p "$CFG_DIR"
  [ -f "$CFG" ] && cp "$CFG" "$CFG.bak-$(date +%Y%m%d-%H%M%S)"
  if command -v node >/dev/null 2>&1; then
    HSH_CFG="$CFG" HSH_NAME="$NAME" HSH_ENTRY="$ENTRY" node -e '
      const fs = require("fs"); const f = process.env.HSH_CFG; let c = {};
      try { const t = fs.readFileSync(f, "utf8"); if (t.trim()) c = JSON.parse(t); } catch (e) { if (e.code !== "ENOENT") throw e; }
      c.mcpServers = c.mcpServers || {}; c.mcpServers[process.env.HSH_NAME] = JSON.parse(process.env.HSH_ENTRY);
      fs.writeFileSync(f, JSON.stringify(c, null, 2) + "\n");'
  elif command -v python3 >/dev/null 2>&1; then
    HSH_CFG="$CFG" HSH_NAME="$NAME" HSH_ENTRY="$ENTRY" python3 -c '
import json, os
f = os.environ["HSH_CFG"]
try:
    with open(f, encoding="utf-8") as fh: text = fh.read()
    c = json.loads(text) if text.strip() else {}
except FileNotFoundError:
    c = {}
c.setdefault("mcpServers", {})[os.environ["HSH_NAME"]] = json.loads(os.environ["HSH_ENTRY"])
with open(f, "w", encoding="utf-8") as fh: json.dump(c, fh, indent=2); fh.write("\n")'
  else
    say "\033[33mNeither node nor python3 found; add this to $CFG under \"mcpServers\":\033[0m"
    say "  \"$NAME\": $ENTRY"
    return 0
  fi
  say "\033[32mClaude Desktop configured: $CFG\033[0m"
}

if [ "$OS" = "Darwin" ] || [ -d "$CFG_DIR" ]; then
  write_config
else
  say "Claude Desktop config folder not found ($CFG_DIR); skipping Claude Desktop."
fi

# ---- 4. Claude Code (native HTTP, no bridge) ---------------------------------------------
if [ "${HSH_SKIP_CLAUDE_CODE:-0}" != "1" ] && command -v claude >/dev/null 2>&1; then
  claude mcp remove "$NAME" --scope user >/dev/null 2>&1 || true
  if claude mcp add --transport http --scope user "$NAME" "$RPC" --header "Authorization: Bearer $KEY"; then
    say "\033[32mClaude Code configured (user scope).\033[0m"
  else
    say "\033[33mClaude Code setup failed; see the message above.\033[0m"
  fi
fi

say ""
say "\033[36mDone. Quit Claude Desktop completely and start it again.\033[0m"
say 'Then ask Claude: "What can the home hub do?"'
