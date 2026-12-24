"""Zero-config stdlib bootstrapper for Roshi's Google Analytics MCP server & CLI.

Creates an isolated virtual environment on first launch, applies OS-safe process identity
(without runtime PE .exe mutation), and logs setup messages strictly to stderr so stdout
stays clean MCP JSON-RPC. Supports `--cli` to forward arguments to `google_analytics_mcp.cli`.
"""

from __future__ import annotations

import os
import subprocess
import sys
import venv
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent
REQUIREMENTS = [
    "mcp>=1.6.0",
    "httpx>=0.27.0",
    "cryptography>=42.0.0",
]


def _venv_python(venv_dir: Path) -> Path:
    if sys.platform == "win32":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _find_or_create_venv() -> Path:
    local_venv = PLUGIN_DIR / ".venv"
    if _venv_python(local_venv).exists():
        return _venv_python(local_venv)

    cache_root = Path(
        os.environ.get("GA_MCP_VENV_DIR")
        or (Path.home() / ".cache" / "roshi-google-analytics-mcp" / "venv")
    )
    py = _venv_python(cache_root)
    marker = cache_root / ".deps_ready_v1"

    if not py.exists() or not marker.exists():
        sys.stderr.write(f"[roshi-google-analytics-mcp] Initializing Python environment at {cache_root}...\n")
        sys.stderr.flush()
        cache_root.parent.mkdir(parents=True, exist_ok=True)
        if not py.exists():
            venv.create(cache_root, with_pip=True)
        subprocess.run(
            [str(py), "-m", "pip", "install", "--quiet", *REQUIREMENTS],
            stdout=sys.stderr,
            stderr=sys.stderr,
            check=True,
        )
        marker.write_text("ok\n", encoding="utf-8")
        sys.stderr.write("[roshi-google-analytics-mcp] Environment ready.\n")
        sys.stderr.flush()

    return py


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    cli_mode = False
    if args and args[0] == "--cli":
        cli_mode = True
        args = args[1:]

    py = _find_or_create_venv()
    env = dict(os.environ)
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(PLUGIN_DIR) + (os.pathsep + existing_pp if existing_pp else "")
    launch_py = py
    try:
        if str(PLUGIN_DIR) not in sys.path:
            sys.path.insert(0, str(PLUGIN_DIR))
        from google_analytics_mcp.process_identity import ensure_branded_launcher

        logo_png = PLUGIN_DIR / "assets" / "logo.png"
        branded_exe, extra_env = ensure_branded_launcher(
            plugin_id="roshi-google-analytics-mcp",
            display_name="Roshi's Google Analytics MCP",
            venv_dir=py.parent.parent,
            logo_png_path=logo_png if logo_png.exists() else None,
        )
        if branded_exe.exists():
            launch_py = branded_exe
            env.update(extra_env)
    except Exception:
        pass

    entry = PLUGIN_DIR / ("run_cli.py" if cli_mode else "run_mcp.py")
    cmd = [str(launch_py), str(entry), *args]
    if sys.platform != "win32":
        os.execve(cmd[0], cmd, env)
    return subprocess.call(cmd, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
