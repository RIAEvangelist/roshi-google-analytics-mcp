#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_DIR="${HOME}/.gemini/config/plugins/roshi-google-analytics-mcp"
INSTALL_PLUGIN=0
DRY_RUN=0

for arg in "$@"; do
  case "$arg" in
    --install-plugin) INSTALL_PLUGIN=1 ;;
    --dry-run) DRY_RUN=1 ;;
  esac
done

echo "[roshi-google-analytics-mcp] Setup starting (dry_run=${DRY_RUN})..."
if [[ "$DRY_RUN" -eq 0 ]]; then
  python3 "${REPO_ROOT}/bootstrap_mcp.py" --cli doctor >/dev/null
  if [[ "$INSTALL_PLUGIN" -eq 1 ]]; then
    mkdir -p "$PLUGIN_DIR"
    rsync -a --exclude ".git" --exclude ".venv" --exclude "__pycache__" "${REPO_ROOT}/" "${PLUGIN_DIR}/"
    echo "[roshi-google-analytics-mcp] Installed plugin bundle to ${PLUGIN_DIR}"
  fi
fi
echo "[roshi-google-analytics-mcp] Canonical Studio URL: https://roshi.analytics.local/"
