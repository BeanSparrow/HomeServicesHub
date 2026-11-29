# Home Services Hub: connect this computer's Claude Desktop (and Claude Code) to the hub's MCP server.
#
#   irm __HSH_BASE__/connect.ps1 | iex
#
# Steps: pair with a one-time code -> make sure Node.js is installed (for the mcp-remote bridge)
#        -> add "__HSH_SERVER_NAME__" to claude_desktop_config.json (backup first) -> add to Claude Code if installed.
# Unattended: set HSH_PAIR_CODE / HSH_DEVICE_NAME first. HSH_SKIP_CLAUDE_CODE=1 skips the Claude Code step.
& {
    $ErrorActionPreference = 'Stop'
    $Base = '__HSH_BASE__'
    $ServerName = '__HSH_SERVER_NAME__'
    function Say([string]$Message, [string]$Color = 'Gray') { Write-Host $Message -ForegroundColor $Color }

    Say ''
    Say 'Home Services Hub: connect Claude to the hub' 'Cyan'
    Say "Hub: $Base"
    Say ''

    # ---- 1. Pair -------------------------------------------------------------------
    $code = $env:HSH_PAIR_CODE
    if (-not $code) { $code = Read-Host 'Pairing code (hub: AI Access > Devices > Add a device)' }
    $device = $env:HSH_DEVICE_NAME
    if (-not $device) { $device = Read-Host "Device name [$env:COMPUTERNAME]" }
    if (-not $device) { $device = $env:COMPUTERNAME }
    try {
        $body = @{ code = $code; device_name = $device } | ConvertTo-Json
        $pair = Invoke-RestMethod -Method Post -Uri "$Base/api/pair" -ContentType 'application/json' -Body $body -TimeoutSec 20
    } catch {
        $msg = $_.ErrorDetails.Message
        if ($msg) { try { $msg = ($msg | ConvertFrom-Json).error } catch { } } else { $msg = $_.Exception.Message }
        Say "Pairing failed: $msg" 'Red'
        return
    }
    Say "Paired as '$($pair.client)'." 'Green'

    # ---- 2. Node.js (Claude Desktop runs the mcp-remote bridge with npx) ----------
    function Test-Node { [bool](Get-Command node -ErrorAction SilentlyContinue) }
    if (-not (Test-Node)) {
        if (Get-Command winget -ErrorAction SilentlyContinue) {
            Say 'Installing Node.js LTS with winget...' 'Yellow'
            winget install --id OpenJS.NodeJS.LTS -e --silent --accept-source-agreements --accept-package-agreements | Out-Host
            $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
        }
        if (-not (Test-Node)) {
            Say 'Node.js is not installed. Install the LTS from https://nodejs.org, then restart Claude Desktop.' 'Yellow'
            Say 'Continuing with the configuration...' 'Yellow'
        }
    }
    if (Test-Node) { Say "Node.js $(node -v) found." }

    # ---- 3. Claude Desktop config ---------------------------------------------------
    # Standard installer: %APPDATA%\Claude. Microsoft Store (MSIX) build: %LOCALAPPDATA%\Packages\Claude_*\LocalCache\Roaming\Claude.
    $targets = @()
    $standard = Join-Path $env:APPDATA 'Claude'
    $packages = Join-Path $env:LOCALAPPDATA 'Packages'
    if (Test-Path $packages) {
        Get-ChildItem $packages -Directory -Filter 'Claude_*' -ErrorAction SilentlyContinue | ForEach-Object {
            $dir = Join-Path $_.FullName 'LocalCache\Roaming\Claude'
            if (Test-Path $dir) { $targets += $dir }
        }
    }
    if ((Test-Path $standard) -or $targets.Count -eq 0) { $targets = @($standard) + $targets }

    # The key goes in "env" so the space in "Bearer <key>" survives Windows argument handling.
    $entry = [pscustomobject]@{
        command = 'cmd'
        args    = @('/c', 'npx', '-y', 'mcp-remote', $pair.rpc_url, '--allow-http', '--header', 'Authorization:${HSH_MCP_AUTH}')
        env     = [pscustomobject]@{ HSH_MCP_AUTH = "Bearer $($pair.key)" }
    }
    foreach ($dir in $targets) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
        $file = Join-Path $dir 'claude_desktop_config.json'
        $cfg = [pscustomobject]@{}
        if (Test-Path $file) {
            $raw = Get-Content -Raw -Path $file
            if ($raw -and $raw.Trim()) { $cfg = $raw | ConvertFrom-Json }
            Copy-Item $file "$file.bak-$(Get-Date -Format yyyyMMdd-HHmmss)"
        }
        if (-not ($cfg.PSObject.Properties.Name -contains 'mcpServers') -or $null -eq $cfg.mcpServers) {
            $cfg | Add-Member -NotePropertyName mcpServers -NotePropertyValue ([pscustomobject]@{}) -Force
        }
        $cfg.mcpServers | Add-Member -NotePropertyName $ServerName -NotePropertyValue $entry -Force
        $json = $cfg | ConvertTo-Json -Depth 32
        [IO.File]::WriteAllText($file, $json, (New-Object Text.UTF8Encoding $false))   # no BOM
        Say "Claude Desktop configured: $file" 'Green'
    }

    # ---- 4. Claude Code (native HTTP, no bridge) -------------------------------------
    if ($env:HSH_SKIP_CLAUDE_CODE -ne '1' -and (Get-Command claude -ErrorAction SilentlyContinue)) {
        $ErrorActionPreference = 'Continue'
        try { claude mcp remove $ServerName --scope user *> $null } catch { }
        claude mcp add --transport http --scope user $ServerName $pair.rpc_url --header "Authorization: Bearer $($pair.key)" | Out-Host
        if ($LASTEXITCODE -eq 0) { Say 'Claude Code configured (user scope).' 'Green' }
        else { Say 'Claude Code setup failed; see the message above.' 'Yellow' }
    }

    Say ''
    Say 'Done. Fully quit Claude Desktop (system tray icon > Quit) and start it again.' 'Cyan'
    Say 'Then ask Claude: "What can the home hub do?"'
}
