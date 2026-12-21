"""Run the GTK smoke in a disposable X11 and D-Bus session."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory() as home:
    base = Path(home)
    runtime = base / "runtime"
    runtime.mkdir(mode=0o700)
    env = {
        "PATH": "/usr/bin:/bin", "HOME": home, "GDK_BACKEND": "x11",
        "XDG_CONFIG_HOME": str(base / "config"), "XDG_CACHE_HOME": str(base / "cache"),
        "XDG_DATA_HOME": str(base / "data"), "XDG_RUNTIME_DIR": str(runtime),
        "GSETTINGS_BACKEND": "memory", "NO_AT_BRIDGE": "1",
    }
    try:
        completed = subprocess.run(
            ["dbus-run-session", "--", "xvfb-run", "-a", str(root / ".venv/bin/python"),
             "-m", "gemini_video", "--offline-smoke"],
            cwd=root, env=env, timeout=30, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        print("GTK offline smoke: environment unavailable or timed out")
        raise SystemExit(1) from None
    raise SystemExit(completed.returncode)
