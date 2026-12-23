"""Isolated, offline WebKit integration check. Optional --capture writes a UI-only PNG."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback

ROOT = Path(__file__).resolve().parent.parent
(ROOT / "scratch").mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT))


def isolated(capture, wayland=False, default_entrypoint=False, catalog_only=False):
    with tempfile.TemporaryDirectory(prefix="gv-rv2-", ignore_cleanup_errors=True) as tmp:
        base = Path(tmp)
        runtime = base / "runtime"
        runtime.mkdir(mode=0o700)
        fixture = base / "vídeo de prueba.mp4"
        fixture.write_bytes(b"offline fixture")
        env = {"PATH": "/usr/bin:/bin", "HOME": tmp, "LANG": "C.UTF-8",
               "GDK_BACKEND": "x11", "XDG_RUNTIME_DIR": str(runtime),
               "XDG_CONFIG_HOME": str(base / "config"), "XDG_CACHE_HOME": str(base / "cache"),
               "XDG_DATA_HOME": str(base / "data"), "GSETTINGS_BACKEND": "memory",
               "GIO_USE_VFS": "local", "NO_AT_BRIDGE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        inner = ["dbus-run-session", "--", sys.executable,
                 str(Path(__file__).resolve()), "--inside", str(fixture)]
        if capture:
            inner.append("--capture")
        if default_entrypoint:
            inner.append("--default-entrypoint")
        if catalog_only:
            inner.append("--catalog-only")
        if not wayland:
            return subprocess.run(["xvfb-run", "-a", *inner], cwd=ROOT, env=env, timeout=100).returncode
        config = base / "sway.conf"
        config.write_text('output * mode 1400x900\nfor_window [title="Gemini Video Playground"] floating enable\n')
        env.update(GDK_BACKEND="wayland", WLR_BACKENDS="headless", WLR_RENDERER="pixman",
                   WLR_LIBINPUT_NO_DEVICES="1")
        with (base / "sway.log").open("w") as log:
            compositor = subprocess.Popen(["sway", "--unsupported-gpu", "-c", str(config)],
                                          env=env, stdout=log, stderr=log)
            try:
                deadline = time.monotonic() + 12
                while time.monotonic() < deadline and compositor.poll() is None:
                    sockets = [p for p in runtime.glob("wayland-*") if not p.name.endswith(".lock")]
                    if sockets:
                        env["WAYLAND_DISPLAY"] = sockets[0].name
                        return subprocess.run(inner, cwd=ROOT, env=env, timeout=100).returncode
                    time.sleep(.1)
                print("Sway headless no inició.", (base / "sway.log").read_text()[-1500:])
                return 1
            finally:
                compositor.terminate()
                try:
                    compositor.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    compositor.kill()
                    compositor.wait()


def inside(fixture, capture, default_entrypoint=False, catalog_only=False):
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk
    from unittest.mock import patch
    from contextlib import nullcontext
    from gemini_video import __main__, webview_app
    from gemini_video.web_bridge import Bridge

    window = bridge = None
    outcome = {"ok": False}
    catalog_calls = []

    def synthetic_catalog(credential):
        assert credential is None
        catalog_calls.append(True)
        # Exercise the installed SDK and pager with an in-memory HTTP transport.
        if str(ROOT / "tests") not in sys.path:
            sys.path.insert(0, str(ROOT / "tests"))
        from sdk_catalog_transport import sdk_transport, page, SYNTHETIC_KEY
        from gemini_video.catalog import list_models
        from gemini_video.credentials import ProfileCredential
        responses = ([page("gemini-helium", token="next"), page("gemini-3.8-flash", "synthetic-text")]
                     if len(catalog_calls) == 1 else
                     [page("gemini-3.8-flash", "synthetic-text")] if len(catalog_calls) == 2 else
                     [{"status": 429, "body": {"error": {"message": "synthetic-sensitive-marker"}}}])
        with sdk_transport(responses):
            return list_models(ProfileCredential(SYNTHETIC_KEY))

    def wait_for(check, description, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = check()
            if value:
                return value
            time.sleep(.1)
        raise TimeoutError(description)

    def js(code):
        return window.evaluate_js(code)

    def automate_dialog(action, filename):
        def tick():
            for dialog in Gtk.Window.list_toplevels():
                if isinstance(dialog, Gtk.FileChooserDialog) and dialog.get_visible():
                    if action == "open":
                        dialog.set_filename(str(filename))
                        if dialog.get_filename() != str(filename):
                            return True
                    else:
                        dialog.set_current_folder(str(filename.parent))
                        dialog.set_current_name(filename.name)
                    dialog.response(Gtk.ResponseType.OK)
                    return False
            return True
        GLib.timeout_add(200, tick)

    def screenshot():
        from webview.platforms.gtk import BrowserView
        from threading import Event
        done = Event()
        error = []
        destination = ROOT / "scratch" / "rv2-playground.png"
        def start():
            try:
                view = BrowserView.instances[window.uid].webview
                def finish(obj, response):
                    try:
                        surface = obj.get_snapshot_finish(response)
                        surface.write_to_png(str(destination))
                        destination.chmod(0o644)
                    except Exception as exc:
                        error.append(exc)
                    finally:
                        done.set()
                from gi.repository import WebKit2
                view.get_snapshot(WebKit2.SnapshotRegion.VISIBLE, WebKit2.SnapshotOptions.NONE, None, finish)
            except Exception as exc:
                error.append(exc)
                done.set()
            return False
        GLib.idle_add(start)
        if not done.wait(15) or error:
            raise RuntimeError("WebKit snapshot unavailable")
        print("WebKit viewport snapshot: PASS", flush=True)

    def run_checks(test_window, test_bridge):
        nonlocal window, bridge
        window, bridge = test_window, test_bridge
        try:
            wait_for(lambda: window.events.loaded.is_set(), "load")
            wait_for(lambda: js("!!document.getElementById('mode').options.length"), "bridge")
            if catalog_only:
                for width, height in ((480, 540), (760, 640), (1180, 800)):
                    window.resize(width, height)
                    wait_for(lambda: js("Math.abs(innerWidth - " + str(width) + ") <= 24"), "resize")
                    assert js("document.documentElement.scrollWidth <= innerWidth")
                for name in ("Proyecto A ficticio", "Proyecto B ficticio"):
                    js("document.getElementById('settings').click(); document.getElementById('project-name').value=" +
                       repr(name) + "; document.getElementById('add-project').click(); true")
                    wait_for(lambda: len(bridge.state()["profiles"]) == (1 if " A " in name else 2), "add profile")
                    js("document.getElementById('close-settings').click(); true")
                a, b = [p["id"] for p in bridge.state()["profiles"]]
                def select_profile(ident):
                    wait_for(lambda: js("Array.from(document.getElementById('project').options).some(o => o.value === '" + ident + "')"), "profile rendered")
                    js("document.getElementById('project').value='" + ident + "'; document.getElementById('project').dispatchEvent(new Event('change')); true")
                    wait_for(lambda: bridge.state()["selected"] == ident, "profile selected")
                select_profile(a)
                assert not catalog_calls
                wait_for(lambda: js("current && current.selected === '" + a + "' && !document.getElementById('update-models').disabled"), "catalog button enabled")
                js("document.getElementById('update-models').click(); true")
                wait_for(lambda: bridge.state()["catalog"]["loaded"], "catalog A")
                assert len(catalog_calls) == 1
                wait_for(lambda: js("document.getElementById('model').options.length === 3"), "models rendered")
                js("document.getElementById('model').value='gemini-3.8-flash'; document.getElementById('model').dispatchEvent(new Event('change')); true")
                wait_for(lambda: bridge.state()["catalog"]["selected"] == "gemini-3.8-flash", "model A")
                wait_for(lambda: js("document.getElementById('thinking-field').hidden"), "generic controls")
                select_profile(b)
                assert not bridge.state()["catalog"]["loaded"] and len(catalog_calls) == 1
                wait_for(lambda: js("current && current.selected === '" + b + "' && !document.getElementById('update-models').disabled"), "project B rendered")
                js("document.getElementById('update-models').click(); true")
                wait_for(lambda: bridge.state()["catalog"]["loaded"], "catalog B")
                assert len(catalog_calls) == 2
                assert "gemini-helium" not in [m["model"] for m in bridge.state()["catalog"]["models"]]
                select_profile(a)
                wait_for(lambda: js("document.getElementById('model').value === 'gemini-3.8-flash'"), "restore A")
                assert len(catalog_calls) == 2
                wait_for(lambda: js("!document.getElementById('update-models').disabled"), "refresh enabled")
                js("document.getElementById('update-models').click(); true")
                wait_for(lambda: "[rate_limit]" in bridge.state()["catalog"]["status"], "sanitized failure")
                wait_for(lambda: js("document.getElementById('model-status').textContent.includes('[rate_limit]')"), "error rendered")
                assert bridge.state()["catalog"]["selected"] == "gemini-3.8-flash"
                assert "synthetic-sensitive-marker" not in bridge.state()["catalog"]["status"]
                assert len(catalog_calls) == 3
                wait_for(lambda: js("current && current.selected === '" + a + "'"), "project A rendered")
                js("document.getElementById('prompt').value='Texto ficticio'; document.getElementById('prompt').dispatchEvent(new Event('input')); document.getElementById('analyze').click(); true")
                wait_for(lambda: bridge._result and bridge._result.options.model == "gemini-3.8-flash", "selected model result")
                assert bridge._result.estimate.status == "unavailable"
                outcome["ok"] = True
                print("PASS: default entrypoint, WebKit three widths, manual catalog refresh and project switching", flush=True)
                return
            assert js("Object.keys(window.pywebview.api).sort().join(',') === 'analyze,analyze_clip,analyze_report,cancel_trim,choose_media,choose_report,choose_video,clip_result,compile_media,copy_result,media_state,open_saved_result,play_media,profile_action,remove_video,report_fixture,report_result,save_access,save_attempt,save_document,save_player_card,save_result,select_model,state,stop_media,trim_media,update_models,verify_media'")
            from webview.dom import _dnd_state
            wait_for(lambda: _dnd_state["num_listeners"] > 0, "native drop registration")
            assert js("document.getElementById('fps').disabled")
            js("document.getElementById('collapse').click(); true")
            assert js("document.getElementById('shell').classList.contains('collapsed')")
            js("document.getElementById('collapse').click(); document.getElementById('choose').focus(); true")
            assert js("document.activeElement.id === 'choose'")
            js("document.getElementById('mode').value='STATIC'; document.getElementById('mode').dispatchEvent(new Event('change')); document.getElementById('fps').value='2'; true")
            assert js("!document.getElementById('fps').disabled")
            js("document.getElementById('mode').value='AGENTIC'; document.getElementById('mode').dispatchEvent(new Event('change')); true")
            assert js("document.getElementById('fps').disabled && !document.getElementById('fps').value")
            js("document.getElementById('settings').click(); true")
            assert js("document.getElementById('settings-dialog').open")
            js("document.getElementById('project-name').value='Proyecto ficticio'; document.getElementById('add-project').click(); true")
            wait_for(lambda: len(bridge.state()['profiles']) == 1, "profile created")
            ident = bridge.state()['profiles'][0]['id']
            wait_for(lambda: js("document.getElementById('project').options.length === 2"), "profile rendered")
            js("document.getElementById('close-settings').click(); document.getElementById('project').value='" + ident + "'; document.getElementById('project').dispatchEvent(new Event('change')); true")
            wait_for(lambda: bridge.state()['selected'] == ident, "profile selected")
            assert js("['mode-field','resolution-field','fps-field','remove-video'].every(id => document.getElementById(id).hidden)")
            js("document.getElementById('prompt').value='Texto de prueba'; document.getElementById('prompt').dispatchEvent(new Event('input')); true")
            wait_for(lambda: js("!document.getElementById('analyze').disabled"), "text enabled")
            js("document.getElementById('analyze').click(); true")
            wait_for(lambda: bridge.state()["result"], "text result")
            assert bridge._result.input_type == 'text'
            wait_for(lambda: js("document.getElementById('metrics').textContent.includes('No aplicables')"), "text metrics")
            automate_dialog("open", fixture)
            js("document.getElementById('choose').click(); true")
            wait_for(lambda: bridge.state()["filename"] == fixture.name, "native open")
            wait_for(lambda: js("!document.getElementById('mode-field').hidden && !document.getElementById('remove-video').hidden"), "video controls")
            js("document.getElementById('prompt').value='Describe la escena'; document.getElementById('prompt').dispatchEvent(new Event('input')); true")
            wait_for(lambda: js("!document.getElementById('analyze').disabled"), "action enabled")
            js("document.getElementById('prompt').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',ctrlKey:true,bubbles:true})); true")
            wait_for(lambda: bridge._result and bridge._result.input_type == 'video', "video demo result")
            assert bridge._result.input_type == 'video'
            wait_for(lambda: js("!!document.querySelector('#output h2')"), "markdown")
            assert js("document.getElementById('metrics').textContent.includes('Estimación parcial')")
            # Exercise the actual renderer with hostile Markdown, then restore the demo result.
            js("renderMarkdown('<script>window.pwned=1</script>\\n<img src=x onerror=alert(1)>\\n![x](https://example.invalid/x)\\n[link](javascript:alert(1))'); true")
            assert js("!document.querySelector('#output script, #output img, #output a') && !window.pwned")
            js("renderMarkdown('## Prueba\\n| A | B |\\n| --- | --- |\\n| **uno** | dos |'); true")
            assert js("!!document.querySelector('#output table td strong')")
            js("apply({...current, revision: current.revision+10000, result: {...current.result, partial: true}}); true")
            assert js("!document.getElementById('warning').hidden && document.getElementById('warning').textContent.includes('MAX_TOKENS')")
            js("renderMarkdown(current.result.text); true")
            for width, height, columns in [(480, 540, 1), (1180, 800, 2), (760, 640, 1), (1180, 800, 2)]:
                window.resize(width, height)
                def measured():
                    data = js("({w:innerWidth,h:innerHeight,columns:getComputedStyle(document.getElementById('panes')).gridTemplateColumns.split(' ').length,scroll:document.documentElement.scrollWidth,workspace:document.querySelector('.workspace').scrollWidth,client:document.querySelector('.workspace').clientWidth})")
                    if data and abs(data["w"] - width) <= 24 and data["columns"] == columns:
                        assert data["scroll"] <= data["w"] + 1 and data["workspace"] <= data["client"] + 1, data
                        return data
                data = wait_for(measured, f"resize {width}")
                if width <= 1000:
                    assert js("document.getElementById('shell').classList.contains('collapsed')")
                print(f"Viewport {width}x{height}: PASS {data}", flush=True)
            js("document.getElementById('copy').click(); true")
            wait_for(lambda: bridge.state()["status"] == "Resultado copiado.", "copy")
            output = fixture.parent / "resultado.md"
            automate_dialog("save", output)
            js("document.getElementById('save').click(); true")
            wait_for(lambda: output.exists() and output.with_suffix(".json").exists(), "native save")
            assert "simulado" in output.read_text()
            assert '"schema_version": 1' in output.with_suffix(".json").read_text()
            js("document.getElementById('remove-video').click(); true")
            wait_for(lambda: bridge.state()['filename'] is None, "video removed")
            wait_for(lambda: js("document.getElementById('mode-field').hidden && document.getElementById('remove-video').hidden"), "text controls restored")
            if capture:
                screenshot()
            outcome["ok"] = True
            print("Webview offline: PASS (native dialogs, keyboard shortcut, safe Markdown, copy, export)", flush=True)
        except Exception:
            traceback.print_exc()
        finally:
            window.destroy()

    original_run = webview_app.run
    fixture_bridge = (patch.object(webview_app, "Bridge", side_effect=lambda **_: Bridge(
        demo=True, catalog_loader=synthetic_catalog if catalog_only else None))
                      if default_entrypoint or catalog_only else nullcontext())
    with fixture_bridge, patch.object(webview_app, "run", side_effect=lambda **kwargs: original_run(_test=run_checks, **kwargs)), \
            patch.object(sys, "argv", ["gemini_video"] if default_entrypoint else ["gemini_video", "--webview-demo"]):
        __main__.main()
    return 0 if outcome["ok"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--inside", type=Path)
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("--wayland", action="store_true")
    parser.add_argument("--default-entrypoint", action="store_true", help="Probar el inicio predeterminado con un puente sintético")
    parser.add_argument("--catalog-only", action="store_true", help="Probar el catálogo sin diálogos nativos")
    args = parser.parse_args()
    raise SystemExit(inside(args.inside, args.capture, args.default_entrypoint, args.catalog_only) if args.inside
                     else isolated(args.capture, args.wayland, args.default_entrypoint, args.catalog_only))
