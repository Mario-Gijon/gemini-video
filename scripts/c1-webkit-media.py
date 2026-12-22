"""Offline GTK WebKit custom-scheme feasibility check, using a generated MP4."""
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
    with tempfile.TemporaryDirectory(prefix='gv-c1-', ignore_cleanup_errors=True) as tmp:
        base = Path(tmp); (base/'runtime').mkdir(mode=0o700)
        env = {'PATH':'/usr/bin:/bin', 'HOME':tmp, 'LANG':'C.UTF-8', 'GDK_BACKEND':'x11',
               'XDG_RUNTIME_DIR':str(base/'runtime'), 'XDG_CONFIG_HOME':str(base/'config'),
               'XDG_CACHE_HOME':str(base/'cache'), 'XDG_DATA_HOME':str(base/'data'),
               'GSETTINGS_BACKEND':'memory', 'GIO_USE_VFS':'local', 'NO_AT_BRIDGE':'1',
               'SDL_AUDIODRIVER':'dummy', 'PYTHONDONTWRITEBYTECODE':'1'}
        raise SystemExit(subprocess.run(['xvfb-run','-a','dbus-run-session','--',
            sys.executable,__file__,'--inside', *[a for a in sys.argv[1:] if a != '--inside']],cwd=ROOT,env=env,timeout=75).returncode)

if '--debug-gst' in sys.argv:
    os.environ['GST_DEBUG'] = '2'

import gi
gi.require_version('Gtk','3.0')
gi.require_version('WebKit2','4.1')
gi.require_version('Soup','3.0')
from gi.repository import Gtk, WebKit2, Soup, Gio, GLib
from scripts.c1_media_scheme import Selection, SCHEME, CHUNK

folder = tempfile.TemporaryDirectory(prefix='fixture-', dir=os.environ['HOME'])
source = Path(folder.name)/'synthetic.mp4'
seek_early = '--seek-early' in sys.argv
duration, target = (45, 35) if seek_early else (12, 8)
subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=640x360:rate=24:duration=%d' % duration,
                '-c:v','libx264','-preset','ultrafast','-g','24','-pix_fmt','yuv420p',
                '-movflags','+faststart','-y',str(source)], check=True)
replacement = Path(folder.name)/'replacement.mp4'
if '--verify-revoke' in sys.argv:
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=blue:s=160x90:r=15:d=2',
                    '-c:v','libx264','-pix_fmt','yuv420p','-movflags','+faststart','-y',str(replacement)], check=True)
fd = os.open(source, os.O_RDONLY)
context = WebKit2.WebContext.new_ephemeral()
context.set_sandbox_enabled(True)
security = context.get_security_manager()
security.register_uri_scheme_as_secure(SCHEME)
security.register_uri_scheme_as_cors_enabled(SCHEME)
view = WebKit2.WebView.new_with_context(context)
window = Gtk.Window()
window.set_default_size(700, 450)
window.add(view)
stats, result = [], []
start = time.monotonic()
stage = 0
server = thread = None
replacement_token = None
revocation_done = False
if '--loopback' in sys.argv:
    import threading
    from scripts.c1_loopback_stream import StreamSelection, Server
    selection = StreamSelection()
    token = selection.select(fd)
    server = Server(selection)
    if seek_early: server.delay = .04
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    index_uri = server.origin + '/' + token + '/index'
else:
    selection = Selection()
    token = selection.select(fd)
    index_uri = SCHEME + '://' + token + '/index'
os.close(fd)


def handle(request, _data):
    try:
        if request.get_web_view() != view:
            status, headers, body = 403, {}, b''
        else:
            h = request.get_http_headers()
            origin = h.get_one('Origin') if h else None
            rg = h.get_one('Range') if h else None
            status, headers, body = selection.response(request.get_uri(), request.get_http_method(), origin, rg)
            stats.append((request.get_path(), rg, status, len(body)))
        stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(body))
        response = WebKit2.URISchemeResponse.new(stream, len(body))
        response.set_status(status, None)
        response.set_content_type(headers.get('Content-Type', 'application/octet-stream'))
        hs = Soup.MessageHeaders.new(Soup.MessageHeadersType.RESPONSE)
        for key, value in headers.items(): hs.append(key, value)
        response.set_http_headers(hs)
        request.finish_with_response(response)
    except Exception:
        traceback.print_exc()
        request.finish_error(GLib.Error.new_literal(Gio.io_error_quark(), 'Denied', Gio.IOErrorEnum.FAILED))


if server is None:
    context.register_uri_scheme(SCHEME, handle, None)


def policy(_view, decision, kind):
    if kind == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
        uri = decision.get_navigation_action().get_request().get_uri()
        if uri != index_uri:
            decision.ignore(); return True
    return False


view.connect('decide-policy', policy)


def evaluate(script, callback):
    def done(webview, task, _):
        try:
            value = webview.evaluate_javascript_finish(task)
            callback(value.to_string())
        except Exception as exc:
            result.append('FAIL evaluation ' + str(exc)); Gtk.main_quit()
    view.evaluate_javascript(script, -1, None, None, None, done, None)


def poll():
    global stage
    if time.monotonic() - start > 35:
        result.append('FAIL timeout at stage %d' % stage); Gtk.main_quit(); return False
    if stage not in (1, 3, 5, 7, 11, 12, 14, 15, 17):
        stage += 1
        evaluate("""JSON.stringify((()=>{let v=document.querySelector('video');return v ? {
            ready:v.readyState, time:v.currentTime, duration:v.duration, paused:v.paused,
            error:v.error ? [v.error.code,v.error.message] : null, support:v.canPlayType('video/mp4'), ended:v.ended} : {};})())""", inspect)
    return True


def inspect(value):
    global stage, index_uri, revocation_done
    import json
    state = json.loads(value)
    if stage == 14:
        if state.get('error'):
            if not server.denials: result.append('FAIL stale token was not denied'); Gtk.main_quit(); return
            stage = 15
            revocation_done = True
            index_uri = server.origin + '/' + replacement_token + '/index'
            view.load_uri(index_uri)
            stage = 16
        else: stage = 13
        return
    if stage == 17 and state.get('error'):
        stage = 16; return
    if state.get('error'):
        result.append('FAIL media error %s at stage %d' % (state['error'], stage)); Gtk.main_quit(); return
    if stage == 1:
        if state.get('ready', 0) >= 2:
            stage = 3
            evaluate("document.querySelector('video').play(); 'play requested'", lambda _: globals().update(stage=4))
        else: stage = 0
    elif stage == 5:
        if state.get('time', 0) > .3 and not state.get('paused', True):
            stage = 7
            evaluate("document.querySelector('video').currentTime=%d; 'seek requested'" % target, lambda _: globals().update(stage=8))
        else: stage = 4
    elif stage == 9:
        if state.get('time', 0) >= target and state.get('ready', 0) >= 2:
            stage = 11
            evaluate("document.querySelector('video').pause(); 'paused'", lambda _: finish(state))
        else: stage = 8
    elif stage == 17:
        if state.get('ready', 0) >= 2 and state.get('duration') == 2:
            stage = 11
            finish({'reselected_duration': state['duration'], 'denials': server.denials})
        else: stage = 16


def finish(state):
    global stage, replacement_token
    if '--verify-revoke' in sys.argv and not revocation_done:
        import json
        assert server is not None
        stage = 12
        fd = os.open(replacement, os.O_RDONLY)
        # Revoke the old capability before trying the old URL.
        replacement_token = selection.select(fd); os.close(fd)
        stale = server.origin + '/' + token + '/video'
        evaluate("(()=>{let v=document.querySelector('video');v.src=%s;v.load();return 'stale requested'})()" % json.dumps(stale),
                 lambda _: globals().update(stage=13))
        return
    result.append('PASS native playback and seek ' + str(state))
    Gtk.main_quit()


window.show_all()
print('WebKit %d.%d.%d sandbox=%s fixture_bytes=%d chunk=%d transport=%s' % (
    WebKit2.get_major_version(), WebKit2.get_minor_version(), WebKit2.get_micro_version(),
    context.get_sandbox_enabled(), source.stat().st_size, CHUNK, 'loopback' if server else 'scheme'), flush=True)
view.load_uri(index_uri)
GLib.timeout_add(200, poll)
Gtk.main()
selection.close()
if server:
    server.shutdown(); server.server_close(); thread.join()
    stats = server.stats
window.destroy()
folder.cleanup()
print('RESULT', result, 'REQUESTS', stats, flush=True)
raise SystemExit(0 if result and result[0].startswith('PASS') else 1)
