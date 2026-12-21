"""Offline WebKit profile persistence regression using disposable private XDG storage."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def inside(phase):
    import traceback
    from gemini_video.web_bridge import Bridge
    from gemini_video.webview_app import run

    def forbidden(*args, **kwargs):
        raise AssertionError("Analysis and network are forbidden in this test")

    outcome = []
    js = None

    def wait(check, label):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            value = check()
            if value:
                return value
            time.sleep(.1)
        raise TimeoutError(label)

    def add(name, key):
        import json
        js("document.getElementById('project-name').value=" + json.dumps(name) +
           "; document.getElementById('key').value=" + json.dumps(key) +
           "; document.getElementById('add-project').click(); true")

    def check(window, bridge):
        nonlocal js
        js = window.evaluate_js
        try:
            wait(lambda: window.events.loaded.is_set(), "loaded")
            wait(lambda: js("!!window.pywebview && !!document.getElementById('mode').options.length"), "ready")
            js("document.getElementById('settings').click(); true")
            assert js("document.getElementById('settings-dialog').open")
            if phase == "first":
                assert not bridge.state()['profiles']
                add("Default Gemini Project", "  FAKE !/+=雪🔑  ")
                wait(lambda: len(bridge.state()['profiles']) == 1, "first profile")
                wait(lambda: js("document.getElementById('project').options.length === 2"), "first rendered")
                js("document.getElementById('close-settings').click(); document.getElementById('project').selectedIndex=1; document.getElementById('project').dispatchEvent(new Event('change')); true")
                wait(lambda: bridge.state()['selected'] is not None, "first selected")
            elif phase == "verify":
                profiles = {p['name']: p['id'] for p in bridge.state()['profiles']}
                assert set(profiles) == {"Default Gemini Project", "Synthetic-Scouting", "Third synthetic"}
                assert bridge.state()['selected'] == profiles["Default Gemini Project"]
                for name, key in [("Default Gemini Project", "FAKE !/+=雪🔑"),
                                  ("Synthetic-Scouting", "é!? " * 12000 + "end"),
                                  ("Third synthetic", "replacement ☃ /:+")]:
                    assert bridge._store.load_profile(profiles[name]).sdk_value() == key
                assert "FAKE_GV01" not in str(bridge.state())
            else:
                assert len(bridge.state()['profiles']) == 1
                assert bridge.state()['selected'] == bridge.state()['profiles'][0]['id']
                add("Synthetic-Scouting", "  " + "é!? " * 12000 + "end  ")
                wait(lambda: len(bridge.state()['profiles']) == 2, "second profile")
                wait(lambda: js("document.getElementById('key-status').textContent === 'Proyecto actualizado.'"), "second confirmation")
                add("Third synthetic", "FAKE_GV01_THREE")
                wait(lambda: len(bridge.state()['profiles']) == 3, "third profile")
                wait(lambda: js("document.getElementById('edit-project').options.length === 4"), "rendered")
                import json
                js("document.getElementById('edit-project').value=" +
                   json.dumps(bridge.state()['profiles'][2]['id']) +
                   "; document.getElementById('key').value='  replacement ☃ /:+  '; document.getElementById('replace-key').click(); true")
                wait(lambda: bridge._store.load_profile(bridge.state()['profiles'][2]['id']).sdk_value() == "replacement ☃ /:+", "replacement")
                add("Synthetic empty", "")
                wait(lambda: js("document.getElementById('key-status').textContent.includes('Introduce una clave')"), "empty diagnostic")
                add("Synthetic whitespace", "   ")
                wait(lambda: js("document.getElementById('key-status').textContent.includes('Introduce una clave')"), "whitespace diagnostic")
                assert len(bridge.state()['profiles']) == 3
                metadata = Path(os.environ["XDG_CONFIG_HOME"]) / "gemini-video" / "profiles.json"
                metadata.chmod(0o644)
                try:
                    add("Synthetic denied", "FAKE_GV01_FOUR")
                    wait(lambda: js("document.getElementById('key-status').textContent.includes('almacenamiento privado')"), "permission diagnostic")
                    assert bridge.state()['profile_error'] == 'storage_permissions'
                    assert len(bridge.state()['profiles']) == 3
                finally:
                    metadata.chmod(0o600)
            outcome.append(True)
        except Exception:
            traceback.print_exc()
            outcome.append(False)
        finally:
            window.destroy()

    with patch("gemini_video.web_bridge.live_run", forbidden), patch("socket.socket.connect", side_effect=forbidden):
        run(_test=check)
    return 0 if outcome == [True] else 1


def main():
    if len(sys.argv) > 1:
        return inside(sys.argv[1])
    with tempfile.TemporaryDirectory(prefix="gv01-webkit-", ignore_cleanup_errors=True) as tmp:
        base = Path(tmp)
        for directory in ("runtime", "config", "cache", "data"):
            (base / directory).mkdir(mode=0o700)
        env = {"PATH": "/usr/bin:/bin", "HOME": tmp, "LANG": "C.UTF-8",
               "GDK_BACKEND": "x11", "XDG_RUNTIME_DIR": str(base / "runtime"),
               "XDG_CONFIG_HOME": str(base / "config"), "XDG_CACHE_HOME": str(base / "cache"),
               "XDG_DATA_HOME": str(base / "data"), "GSETTINGS_BACKEND": "memory",
               "GIO_USE_VFS": "local", "NO_AT_BRIDGE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        # Separate desktop processes share only the disposable XDG directories.
        for phase in ("first", "reopen", "verify"):
            result = subprocess.run(["xvfb-run", "-a", "dbus-run-session", "--", sys.executable,
                                     str(Path(__file__).resolve()), phase],
                                    cwd=ROOT, env=env, timeout=60)
            if result.returncode:
                return result.returncode
        print("WebKit profile add/restart/add/add/replace/restart: PASS", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
