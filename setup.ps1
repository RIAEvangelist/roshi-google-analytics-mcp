param(
    [switch]$InstallPlugin,
    [switch]$DryRun
)
$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot
$PluginDir = Join-Path $HOME ".gemini\config\plugins\roshi-google-analytics-mcp"
Write-Host "[roshi-google-analytics-mcp] Setup starting (DryRun=$DryRun)..."
if (-not $DryRun) {
    python (Join-Path $RepoRoot "bootstrap_mcp.py") --cli doctor | Out-Null
    if ($InstallPlugin) {
        New-Item -ItemType Directory -Force -Path $PluginDir | Out-Null
        Copy-Item -Path (Join-Path $RepoRoot "*") -Destination $PluginDir -Recurse -Force -Exclude ".git",".venv","__pycache__","*.pyc"
        Write-Host "[roshi-google-analytics-mcp] Installed plugin bundle to $PluginDir"
    }
}
Write-Host "[roshi-google-analytics-mcp] Canonical Studio URL: https://roshi.analytics.local/"
