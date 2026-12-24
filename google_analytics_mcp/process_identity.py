"""Smart App Control & Avast-safe cross-OS process identity for Roshi's Google Analytics MCP.

Security & Integrity Design:
  - ZERO runtime PE `.exe` cloning or `BeginUpdateResourceW`/`UpdateResourceW` patching:
    Windows always reuses the signed, unmodified Python executable inside the venv/system
    so Windows Smart App Control and AV engines never flag unsigned mutated binaries.
  - Runtime OS process identity is applied safely in-memory via `SetConsoleTitleW` and
    `SetCurrentProcessExplicitAppUserModelID` on Windows, and via `<venv>/bin/<plugin_id>`
    symlink + `prctl(PR_SET_NAME)` (and optional `setproctitle`) on POSIX.
"""

from __future__ import annotations

import ctypes
import os
import re
import sys
from pathlib import Path
from typing import Any

if sys.platform == "win32":
    import winreg
else:
    winreg = None  # type: ignore[assignment]


def _safe_exe_slug(plugin_id: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", (plugin_id or "roshi-mcp").strip()).strip("-")
    return slug or "roshi-mcp"


def _parse_pyvenv_home(venv_dir: Path) -> Path | None:
    cfg = venv_dir / "pyvenv.cfg"
    if not cfg.exists():
        return None
    try:
        for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                if k.strip().lower() == "home":
                    p = Path(v.strip())
                    if p.exists():
                        return p
    except Exception:
        pass
    return None


def is_windows_smart_app_control_enabled() -> bool:
    """Detect whether Windows Smart App Control policy is enforcing."""
    if sys.platform != "win32" or winreg is None:
        return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\CI\Policy",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "VerifiedAndReputablePolicyState")
        return int(val) == 1
    except Exception:
        return False


def stamp_windows_exe_identity(*args: Any, **kwargs: Any) -> bool:
    """Disabled to preserve Smart App Control / Authenticode / Avast binary integrity."""
    _ = (args, kwargs)
    return False


def ensure_branded_launcher(
    *,
    plugin_id: str,
    display_name: str,
    venv_dir: Path,
    logo_png_path: Path | None = None,
    version: str = "0.1.0",
) -> tuple[Path, dict[str, str]]:
    """Return a safe Python launcher `(exe_path, extra_env)` without mutating PE binaries.

    - Windows: returns the signed venv/base `python.exe` untouched (zero PE cloning/patching).
    - POSIX (Linux/macOS): creates/verifies `<venv>/bin/<plugin_id>` symlink to `python`.
    """
    _ = (display_name, logo_png_path, version)
    slug = _safe_exe_slug(plugin_id)
    if sys.platform != "win32":
        bin_dir = venv_dir / "bin"
        py = bin_dir / "python"
        if not py.exists():
            py = Path(sys.executable)
        branded = bin_dir / slug
        if bin_dir.exists() and py.exists():
            try:
                if branded.is_symlink() or branded.exists():
                    if branded.resolve() != py.resolve():
                        branded.unlink()
                        branded.symlink_to(py)
                else:
                    branded.symlink_to(py)
                return (branded, {})
            except OSError:
                return (py, {})
        return (py, {})

    scripts_dir = venv_dir / "Scripts"
    fallback_py = scripts_dir / "python.exe"
    home_dir = _parse_pyvenv_home(venv_dir)
    base_py = (home_dir / "python.exe") if home_dir else Path(sys.executable)
    if not base_py.exists():
        base_py = Path(sys.executable)
        home_dir = base_py.parent

    extra_env: dict[str, str] = {}
    if home_dir and home_dir.exists():
        extra_env["ROSHI_PYTHON_HOME"] = str(home_dir)
        cur_path = os.environ.get("PATH", "")
        if str(home_dir).lower() not in cur_path.lower():
            extra_env["PATH"] = str(home_dir) + os.pathsep + cur_path

    return (fallback_py if fallback_py.exists() else base_py, extra_env)


def compact_launcher_env(plugin_dir: Path, venv_dir: Path) -> dict[str, str]:
    """Return compact env vars (`PYTHONPATH` + `ROSHI_PYTHON_HOME`) for Server Manager registration."""
    out: dict[str, str] = {"PYTHONPATH": str(plugin_dir)}
    if sys.platform == "win32":
        home_dir = _parse_pyvenv_home(venv_dir) or Path(sys.executable).parent
        if home_dir.exists():
            out["ROSHI_PYTHON_HOME"] = str(home_dir)
    return out


def apply_current_process_identity(plugin_id: str, display_name: str) -> dict[str, Any]:
    """Apply safe in-memory OS process identity (AppUserModelID, console title, prctl)."""
    applied: dict[str, Any] = {
        "plugin_id": plugin_id,
        "display_name": display_name,
        "os": sys.platform,
        "pe_mutation_disabled": True,
    }
    if sys.platform == "win32":
        try:
            ctypes.windll.kernel32.SetConsoleTitleW(display_name)
            applied["console_title"] = True
        except Exception:
            pass
        try:
            app_id = f"Roshi.{_safe_exe_slug(plugin_id)}"
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
            applied["app_user_model_id"] = app_id
        except Exception:
            pass
    elif sys.platform.startswith("linux"):
        try:
            libc = ctypes.CDLL("libc.so.6")
            short = _safe_exe_slug(plugin_id).encode("utf-8")[:15] + b"\x00"
            libc.prctl(15, ctypes.c_char_p(short), 0, 0, 0)  # PR_SET_NAME = 15
            applied["prctl_name"] = short.decode("utf-8", errors="ignore").rstrip("\x00")
        except Exception:
            pass
    try:
        import setproctitle  # type: ignore[import-not-found]

        setproctitle.setproctitle(f"{display_name} ({plugin_id})")
        applied["setproctitle"] = True
    except Exception:
        pass
    return applied
