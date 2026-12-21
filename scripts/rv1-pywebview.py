"""Offline RV1 probe. Run without arguments to start an isolated X11 session."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import traceback


def isolated():
    root = Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory(prefix="rv1-") as directory:
        base = Path(directory)
        runtime = base / "runtime"
        runtime.mkdir(mode=0o700)
        fixture = base / "fixture de prueba.txt"
        fixture.write_text("RV1 offline fixture\n", encoding="utf-8")
        env = {
            "PATH": "/usr/bin:/bin", "HOME": str(base), "LANG": "C.UTF-8",
            "GDK_BACKEND": "x11", "XDG_RUNTIME_DIR": str(runtime),
            "XDG_CONFIG_HOME": str(base / "config"),
            "XDG_CACHE_HOME": str(base / "cache"),
            "XDG_DATA_HOME": str(base / "data"),
            "GSETTINGS_BACKEND": "memory", "GIO_USE_VFS": "local", "NO_AT_BRIDGE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        try:
            result = subprocess.run(
                ["xvfb-run", "-a", "dbus-run-session", "--", sys.executable,
                 str(Path(__file__).resolve()), "--inside", str(fixture)],
                cwd=root, env=env, timeout=60, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"RV1 isolation failed: {exc}", file=sys.stderr)
            return 1
        return result.returncode


HTML = """<!doctype html><html lang="es"><meta charset="utf-8">
<title>RV1 offline</title>
<style>
body { margin: 12px; font: 16px sans-serif; }
#drop { border: 2px dashed #567; padding: 18px; }
#layout { display: grid; grid-template-columns: 1fr; gap: 8px; }
@media (min-width: 700px) { #layout { grid-template-columns: 1fr 1fr; } }
</style>
<div id="layout"><div id="drop">Zona de archivos</div><div>RV1</div></div>
<script>
window.rv1 = {bridge: null, dropped: []};
window.addEventListener('pywebviewready', function () {
    window.pywebview.api.ping('fixture').then(function (value) {
        window.rv1.bridge = value;
    });
});
</script></html>"""


def probe(fixture):
    import importlib.metadata
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk
    import webview
    from webview.dom import DOMEventHandler
    from webview.platforms import gtk as backend

    print(f"Python {sys.version.split()[0]} | pywebview {importlib.metadata.version('pywebview')}"
          f" | renderer {backend.renderer} | WebKit {'.'.join(map(str, backend.webkit_ver))}"
          f" | GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}",
          flush=True)
    assert importlib.metadata.version("pywebview") == "6.2.1"
    assert backend.renderer == "gtkwebkit2"
    assert Gtk.get_major_version() == 3

    class Bridge:
        def ping(self, value):
            return "pong:" + value

    window = webview.create_window("RV1 offline", html=HTML, js_api=Bridge(),
                                   width=900, height=600, min_size=(300, 240))
    assert window is not None
    outcome = {"ok": False}
    drops = []

    def choose_fixture():
        # Use the GTK dialog API in the isolated main loop. No input events.
        for dialog in Gtk.Window.list_toplevels():
            if isinstance(dialog, Gtk.FileChooserDialog) and dialog.get_visible():
                if dialog.get_filename() == str(fixture):
                    dialog.response(Gtk.ResponseType.OK)
                    return GLib.SOURCE_REMOVE
                dialog.set_filename(str(fixture))
                return GLib.SOURCE_CONTINUE
        return GLib.SOURCE_CONTINUE

    def wait_for(check, description, seconds=12):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            value = check()
            if value:
                return value
            time.sleep(0.1)
        raise TimeoutError(description)

    def layout():
        return window.evaluate_js("""({
            width: window.innerWidth, height: window.innerHeight,
            columns: getComputedStyle(document.getElementById('layout')).gridTemplateColumns.split(' ').length
        })""")

    def run():
        try:
            wait_for(lambda: window.events.loaded.is_set(), "HTML load")
            wait_for(lambda: window.evaluate_js("window.rv1 && window.rv1.bridge === 'pong:fixture'"),
                     "bridge")
            print("Bridge: PASS (pong:fixture)", flush=True)
            element = window.dom.get_element("#drop")
            assert element is not None
            element.on("dragover", DOMEventHandler(lambda event: None, prevent_default=True))
            element.on("drop", DOMEventHandler(drops.append, prevent_default=True))
            print("DOM dragover/drop registration: PASS (no native drop exercised)", flush=True)
            for width, height, columns in [(480, 360, 1), (960, 640, 2)]:
                window.resize(width, height)
                def matches():
                    measured = layout()
                    if (measured and measured["columns"] == columns
                            and abs(measured["width"] - width) <= 24
                            and abs(measured["height"] - height) <= 48):
                        return measured
                    return None
                measured = wait_for(matches, f"resize {width}x{height}")
                print(f"Resize {width}x{height}: PASS (viewport {measured})", flush=True)
            GLib.timeout_add(200, choose_fixture)
            selected = window.create_file_dialog(webview.FileDialog.OPEN, directory=str(fixture.parent),
                                                 file_types=("Text (*.txt)",))
            assert selected and Path(selected[0]).resolve() == fixture.resolve(), selected
            print("Native GTK file dialog: PASS (fixture selected via GTK API)", flush=True)
            outcome["ok"] = True
        except Exception:
            traceback.print_exc()
        finally:
            window.destroy()

    webview.start(run, gui="gtk", http_server=False, debug=False, private_mode=True)
    return 0 if outcome["ok"] else 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--inside":
        raise SystemExit(probe(Path(sys.argv[2])))
    if len(sys.argv) != 1:
        raise SystemExit("Usage: .venv/bin/python scripts/rv1-pywebview.py")
    raise SystemExit(isolated())
