"""Private Xvfb/GTK default-entrypoint check. No real profiles or SDK calls."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
if '--inside' not in sys.argv:
    with tempfile.TemporaryDirectory(prefix='gv-c1-native-', ignore_cleanup_errors=True) as tmp:
        base = Path(tmp); (base/'runtime').mkdir(mode=0o700)
        env = {'PATH':'/usr/bin:/bin', 'HOME':tmp, 'LANG':'C.UTF-8', 'GDK_BACKEND':'x11',
               'XDG_RUNTIME_DIR':str(base/'runtime'), 'XDG_CONFIG_HOME':str(base/'config'),
               'XDG_CACHE_HOME':str(base/'cache'), 'XDG_DATA_HOME':str(base/'data'),
               'GSETTINGS_BACKEND':'memory', 'GIO_USE_VFS':'local', 'NO_AT_BRIDGE':'1',
               'SDL_AUDIODRIVER':'dummy', 'PYTHONDONTWRITEBYTECODE':'1'}
        args = ['xvfb-run','-a','-s','-screen 0 1700x1100x24','dbus-run-session','--',
                sys.executable,__file__,'--inside', *[a for a in sys.argv[1:] if a != '--inside']]
        raise SystemExit(subprocess.run(args, cwd=ROOT, env=env, timeout=180).returncode)

from dataclasses import replace
import hashlib
from http.client import HTTPConnection
import json
from unittest.mock import patch
import gi
gi.require_version('Gtk','3.0')
from gi.repository import GLib, Gtk
from gemini_video import __main__, webview_app
from gemini_video.clip_fixtures import advanced_clip_fixture
from gemini_video.session import demo_run
from gemini_video.web_bridge import Bridge
from gemini_video.worker import WorkerError

calls, ok = [], []
scenario = ['STOP']
capture = '--capture' in sys.argv
capture_dir = ROOT/'scratch'/'c1-captures'
if capture: capture_dir.mkdir(mode=0o700, parents=True, exist_ok=True)


def dispatch(path, prompt, options, progress):
    calls.append(prompt)
    result = demo_run(path, prompt, options, progress)
    if scenario[0] == 'ERROR': raise WorkerError('generation_failed')
    if scenario[0] == 'MAX_TOKENS':
        return replace(result, text='{"contract":"gemini-video-clips","version":1,"metadata":{},', finish_reason='MAX_TOKENS', partial=True)
    return replace(result, text=json.dumps(advanced_clip_fixture(), ensure_ascii=False))


def wait(fn, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if fn(): return
        except Exception:
            pass
        time.sleep(.15)
    raise TimeoutError('Native condition: ' + str(fn))


def native_drop(window, native, path):
    """Drive a GTK URI-list drag in the private X server with XTest."""
    import ctypes
    import threading
    from gi.repository import Gdk
    ready = threading.Event()
    points, windows = {}, []
    def source_window():
        source = Gtk.Window()
        source.set_default_size(110, 70); source.move(5, 5)
        box = Gtk.EventBox(); box.add(Gtk.Label(label='Synthetic drag'))
        box.drag_source_set(Gdk.ModifierType.BUTTON1_MASK,
            [Gtk.TargetEntry.new('text/uri-list', 0, 0)], Gdk.DragAction.COPY)
        def provide(widget, ctx, data, info, ts):
            data.set_uris([path.as_uri()])
        box.connect('drag-data-get', provide)
        source.add(box); source.show_all(); windows.append(source)
        def origins():
            a = source.get_window().get_origin()
            b = native.webview.get_window().get_origin()
            points.update(source=(a[-2]+40, a[-1]+30), target=(b[-2], b[-1]))
            ready.set(); return False
        GLib.timeout_add(300, origins)
        return False
    rect = json.loads(window.evaluate_js("""(()=>{const e=document.querySelector('#clip-drop');
      e.scrollIntoView({block:'center'}); const r=e.getBoundingClientRect();
      return JSON.stringify([r.x+r.width/2,r.y+r.height/2])})()"""))
    GLib.idle_add(source_window)
    if not ready.wait(5): raise TimeoutError('GTK drag source')
    x11 = ctypes.CDLL('libX11.so.6'); xt = ctypes.CDLL('libXtst.so.6')
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XFlush.argtypes = [ctypes.c_void_p]
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    xt.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_ulong]
    xt.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong]
    display = x11.XOpenDisplay(None)
    if not display: raise RuntimeError('XTest display unavailable')
    def motion(x,y):
        xt.XTestFakeMotionEvent(display,-1,int(x),int(y),0); x11.XFlush(display); time.sleep(.08)
    def button(down):
        xt.XTestFakeButtonEvent(display,1,int(down),0); x11.XFlush(display); time.sleep(.15)
    try:
        x,y = points['source']; tx,ty = points['target']; tx += rect[0]; ty += rect[1]
        motion(x,y); button(True)
        for i in range(1,13): motion(x+(tx-x)*i/12, y+(ty-y)*i/12)
        motion(tx,ty); button(False); time.sleep(1)
    finally:
        x11.XCloseDisplay(display)
        GLib.idle_add(lambda: (windows[0].destroy(), False)[1])


def checks(window, bridge):
    js = window.evaluate_js
    try:
        wait(lambda: window.events.loaded.is_set())
        wait(lambda: js('connected'))
        from webview.platforms.gtk import BrowserView
        native = BrowserView.instances[window.uid]
        assert native.webview.get_context().get_sandbox_enabled()
        bridge.profile_action('add', None, 'Proyecto sintético')
        bridge.profile_action('select', bridge.state()['profiles'][0]['id'])
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            first, second, long = folder/'sintetico.mp4', folder/'segundo.mov', folder/'largo.mp4'
            subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',
                'testsrc2=size=640x360:rate=24:duration=45','-f','lavfi','-i','sine=frequency=440:duration=45',
                '-c:v','libx264','-preset','ultrafast','-crf','18','-pix_fmt','yuv420p',
                '-c:a','aac','-movflags','+faststart',str(first)], check=True, timeout=60)
            assert first.stat().st_size >= 10_000_000
            subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','color=c=blue:s=160x90:r=15:d=12',
                '-c:v','libx264','-pix_fmt','yuv420p','-movflags','+faststart',str(second)], check=True, timeout=30)
            subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','color=c=green:s=160x90:r=1:d=2700',
                '-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p','-movflags','+faststart',str(long)], check=True, timeout=60)
            with long.open('ab') as stream: stream.truncate(867 * 1024 * 1024)
            digest = hashlib.sha256(first.read_bytes()).digest()

            def choose(path, selector=None):
                wait(lambda: js("!document.querySelector('.clip-file-info button')?.disabled && !document.querySelector('#clip-drop button')?.disabled"))
                def respond():
                    for dialog in Gtk.Window.list_toplevels():
                        if isinstance(dialog, Gtk.FileChooserDialog) and dialog.get_visible():
                            if path is None:
                                dialog.response(Gtk.ResponseType.CANCEL); return False
                            dialog.set_filename(str(path))
                            if dialog.get_filename() != str(path): return True
                            dialog.response(Gtk.ResponseType.OK); return False
                    return True
                GLib.timeout_add(200, respond)
                if selector:
                    js("document.querySelector(%s).click(); true" % json.dumps(selector))
                else:
                    js("document.querySelector('.clip-file-info button')?.click(); true" if js("!!document.querySelector('.clip-video[src]')") else
                       "document.querySelector('#clip-drop button').click(); true")

            js("showSection('clips'); true")
            wait(lambda: bridge._clip_active)
            assert not calls
            choose(first)
            wait(lambda: js("!!document.querySelector('.clip-video[src]')"))
            # WebKit is allowed to fall back for an unavailable codec.
            wait(lambda: js("document.querySelector('.clip-video').readyState >= 2 || !document.querySelector('.clip-player-area > button').hidden"))
            inline = js("document.querySelector('.clip-video').readyState >= 2")
            old = bridge.media_state('clip')['preview_url']
            assert old
            def http(url, method='GET', headers=None):
                from urllib.parse import urlsplit
                parsed = urlsplit(url); c = HTTPConnection(parsed.hostname, parsed.port, timeout=5)
                c.request(method, parsed.path + ('?' + parsed.query if parsed.query else ''), headers=headers or {}); r = c.getresponse()
                code, body, hdr = r.status, r.read(), dict(r.getheaders()); c.close(); return code, body, hdr
            code, data, headers = http(old, headers={'Range':'bytes=100-199'})
            assert code == 206 and data == first.open('rb').read(200)[100:200]
            assert 'Access-Control-Allow-Origin' not in headers
            for method, h in [('POST', {}), ('GET', {'Host':'evil.test'}), ('GET', {'Origin':'http://evil.test'}),
                              ('GET', {'Sec-Fetch-Site':'cross-site'})]:
                assert http(old, method, h)[0] in (403,405)
            assert http(old+'?path=/etc/passwd')[0] == 403
            assert http(old, headers={'Range':'bytes=999999999999-'})[0] == 416
            if inline:
                js("document.querySelector('.clip-player-controls button').click(); true")
                wait(lambda: js("document.querySelector('.clip-video').currentTime > 0"))
                js("""(()=>{const v=document.querySelector('.clip-video'); v.pause();
                  const p=document.querySelector('.clip-position'); p.value=35; p.dispatchEvent(new Event('input'));
                  const s=document.querySelector('.clip-speed select'); s.value='1.5'; s.dispatchEvent(new Event('change'));
                  const a=document.querySelector('.clip-volume input'); a.value='.4'; a.dispatchEvent(new Event('input')); return true})()""")
                wait(lambda: js("Math.abs(document.querySelector('.clip-video').currentTime - 35) < 1"))
                assert js("document.querySelector('.clip-video').playbackRate === 1.5")
                assert js("Math.abs(document.querySelector('.clip-video').volume - .4) < .02")
            # Raw messages cannot invoke private path-taking Python methods.
            js("window.webkit.messageHandlers.jsBridge.postMessage(JSON.stringify({funcName:'_native_clip_drop',params:['/synthetic/forbidden.mp4'],id:'probe'})); true")
            time.sleep(.2)
            assert bridge.media_state('clip')['filename'] == first.name
            # No child frames can load or reach the GTK message handler.
            js("""(()=>{window.cspSeen=false; document.addEventListener('securitypolicyviolation',()=>window.cspSeen=true);
              const f=document.createElement('iframe'); f.id='attack-frame'; f.src=location.href; document.body.append(f); return true})()""")
            wait(lambda: js('window.cspSeen'))
            js("document.querySelector('#attack-frame').remove(); true")
            js("location.href='http://127.0.0.1:9/blocked'; true")
            time.sleep(.5)
            assert js("!!document.querySelector('.clip-workspace')")
            for width, height in [(480,540),(760,640),(1180,800),(1440,900)]:
                window.resize(width, height)
                wait(lambda: abs(js('window.innerWidth') - width) < 20)
                assert js("""(()=>{const w=document.querySelector('.workspace');return w.scrollWidth <= w.clientWidth+1})()""")
                if capture:
                    def snapshot(w=width):
                        from gi.repository import Gdk
                        gwin = native.window.get_window()
                        if gwin:
                            pix = Gdk.pixbuf_get_from_window(gwin, 0, 0, gwin.get_width(), gwin.get_height())
                            if pix: pix.savev(str(capture_dir/('webkit-%d.png'%w)), 'png', [], [])
                        return False
                    GLib.idle_add(snapshot); time.sleep(.3)
            choose(None)
            wait(lambda: js("document.querySelector('.clip-player-status').textContent.includes('cancelada')"))
            assert bridge.media_state('clip')['preview_url'] == old
            js("document.querySelector('.clip-action button').click(); true")
            wait(lambda: js("!!reportState.clips.dto && !reportState.clips.pending"))
            assert len(calls) == 1
            wait(lambda: js("reportState.clips.verified"))
            assert js("!document.querySelector('.clip-config').open")
            assert js("!!document.querySelector('.clip-timeline') && !document.querySelector('.compare-grid')")
            if inline:
                assert js("!!clipSeek(7)")
                wait(lambda: js("Math.abs(document.querySelector('.clip-video').currentTime-7)<1"))
            for reason in ('MAX_TOKENS','ERROR'):
                wait(lambda: js("!document.querySelector('.clip-action button').disabled"))
                scenario[0] = reason
                js("document.querySelector('.clip-action button').click(); true")
                wait(lambda: js("!reportState.clips.pending"))
            assert len(calls) == 3
            native_drop(window, native, second)
            wait(lambda: js("document.querySelector('.clip-file-info .filename').textContent.includes('segundo.mov')"))
            assert http(old)[0] == 403
            assert not bridge.media_state('clip')['verified']
            second_url = bridge.media_state('clip')['preview_url']
            choose(long)
            wait(lambda: js("document.querySelector('.clip-file-info .filename').textContent.includes('largo.mp4')"))
            assert http(second_url)[0] == 403
            long_url = bridge.media_state('clip')['preview_url']
            assert http(long_url, headers={'Range':'bytes=909115389-909115391'})[0] == 206
            js("showSection('playground'); true")
            wait(lambda: not bridge._clip_active)
            assert http(long_url)[0] == 403
            js("showSection('partidos'); true")
            assert js("!!document.querySelector('.half-workspace') && !document.querySelector('.clip-workspace')")
            choose(second, '.media-panel button')
            wait(lambda: js("document.querySelector('.media-name').textContent.includes('segundo.mov')"))
            js("showSection('jugadores'); true")
            assert js("!!document.querySelector('.report-hero')")
            choose(first, '.media-panel button')
            wait(lambda: js("document.querySelector('.media-name').textContent.includes('sintetico.mp4')"))
            js("showSection('playground'); true")
            assert js("!document.querySelector('#playground-view').hidden")
            choose(first, '#choose')
            wait(lambda: js("document.querySelector('#filename').textContent.includes('sintetico.mp4')"))
            js("document.querySelector('#remove-video').click(); true")
            wait(lambda: js("document.querySelector('#filename').textContent.includes('Ningún')"))
            js("showSection('clips'); true")
            wait(lambda: js("!!document.querySelector('.clip-workspace')"))
            assert js("!document.querySelector('.clip-video').hasAttribute('src')")
            assert digest == hashlib.sha256(first.read_bytes()).digest()
            assert len(calls) == 3
            print('PASS native default entry, sandbox, chooser/cancel, GTK drop, bridge guards, media, ranges, revocation, sections, four widths, 3 dispatches; inline=' + str(inline), flush=True)
            ok.append(True)
    except Exception: traceback.print_exc()
    finally:
        bridge._media.close()
        from webview.platforms.gtk import BrowserView
        def finish():
            native = BrowserView.instances.get(window.uid)
            if native and native.close_window(): return True
            return False
        GLib.timeout_add(200, finish)


original_run = webview_app.run
with patch.object(webview_app, 'Bridge', side_effect=lambda **_: Bridge(demo=True, dispatch=dispatch)), \
     patch.object(webview_app, 'run', side_effect=lambda **kw: original_run(_test=checks, **kw)), \
     patch('gemini_video.session.make_sdk_client', side_effect=AssertionError('SDK forbidden')), \
     patch.object(sys, 'argv', ['gemini_video']):
    __main__.main()
raise SystemExit(0 if ok else 1)
