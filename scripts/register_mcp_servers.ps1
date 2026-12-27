# Re-registers MCP servers for Claude Code (user scope).
# An existing entry is replaced only if the new target file exists.
$ErrorActionPreference = 'Continue'

$claude = Join-Path $env:USERPROFILE '.local\bin\claude.exe'
$base   = Join-Path $env:USERPROFILE 'AI_Coworker_Claude'
$python = Join-Path $base 'Tools_Central\Python\python\python.exe'
$node   = (Get-Command node -ErrorAction SilentlyContinue).Source

$cadExe    = Join-Path $base 'P3D-CAD-Studio\P3D-CAD-Studio_2026.exe'
$pdfScript = Join-Path $base 'Open PDF Studio\mcp-stdio\server.mjs'
$mdmScript = 'C:\Temp\AI Modell\Workspace\MediaDuplicateManager\app\mcp_server.py'

$servers = @(
    @{ Name = 'opencadstudio';           Command = $cadExe; Arguments = @('--mcp');    Needs = @($cadExe) }
    @{ Name = 'openpdfstudio';           Command = $node;   Arguments = @($pdfScript); Needs = @($node, $pdfScript) }
    @{ Name = 'media-duplicate-manager'; Command = $python; Arguments = @($mdmScript); Needs = @($python, $mdmScript) }
)

if (-not (Test-Path -LiteralPath $claude)) {
    Write-Host "claude.exe not found: $claude" -ForegroundColor Red
}
else {
    foreach ($server in $servers) {
        $missing = @($server.Needs | Where-Object { -not $_ -or -not (Test-Path -LiteralPath $_) })
        if ($missing.Count -gt 0) {
            $what = ($missing | ForEach-Object { if ($_) { $_ } else { 'node (not in PATH)' } }) -join ', '
            Write-Host "SKIPPED $($server.Name), missing: $what" -ForegroundColor Yellow
            continue
        }
        & $claude mcp remove --scope user $server.Name 2>&1 | Out-Null
        $addArgs = @('mcp', 'add', '--scope', 'user', $server.Name, '--', $server.Command) + $server.Arguments
        & $claude @addArgs
        if ($LASTEXITCODE -ne 0) {
            Write-Host "FAILED $($server.Name)" -ForegroundColor Red
        }
    }

    Write-Host "`nConnection check:" -ForegroundColor Cyan
    Push-Location -LiteralPath (Split-Path (Split-Path $mdmScript))   # trusted project folder
    & $claude mcp list
    Pop-Location
}

Read-Host "`nPress Enter to close"
