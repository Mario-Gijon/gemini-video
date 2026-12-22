"""Private GTK WebKit C2 check through the default desktop entry point."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'scripts'))
if '--inside' not in sys.argv:
    with tempfile.TemporaryDirectory(prefix='gv-c2-native-',ignore_cleanup_errors=True) as tmp:
        base=Path(tmp);(base/'runtime').mkdir(mode=0o700)
        env={'PATH':'/usr/bin:/bin','HOME':tmp,'LANG':'C.UTF-8','GDK_BACKEND':'x11',
             'XDG_RUNTIME_DIR':str(base/'runtime'),'XDG_CONFIG_HOME':str(base/'config'),
             'XDG_CACHE_HOME':str(base/'cache'),'XDG_DATA_HOME':str(base/'data'),
             'GSETTINGS_BACKEND':'memory','GIO_USE_VFS':'local','NO_AT_BRIDGE':'1',
             'SDL_AUDIODRIVER':'dummy','PYTHONDONTWRITEBYTECODE':'1'}
        args=['xvfb-run','-a','-s','-screen 0 1700x1100x24','dbus-run-session','--',
              sys.executable,__file__,'--inside',*[a for a in sys.argv[1:] if a!='--inside']]
        raise SystemExit(subprocess.run(args,env=env,cwd=ROOT,timeout=240).returncode)

import gi
gi.require_version('Gtk','3.0')
from gi.repository import GLib, Gtk, Gdk
from gemini_video import __main__, webview_app
from gemini_video.clip_fixtures import advanced_clip_fixture
from gemini_video.session import demo_run
from gemini_video.web_bridge import Bridge
from dataclasses import replace
from c2_browser_helpers import KEYS, CHECK_SVG, SCROLL_CHART, select_chart, inject_dto, fixtures, fractional_dto

calls=[];ok=[]
capture='--capture' in sys.argv
folder=ROOT/'scratch'/'c2-captures'/'webkit'
if capture: folder.mkdir(mode=0o700,parents=True,exist_ok=True)


def dispatch(path,prompt,options,progress):
    calls.append(prompt)
    return replace(demo_run(path,prompt,options,progress),
                   text=json.dumps(advanced_clip_fixture(),ensure_ascii=False))


def wait(fn, seconds=20):
    end=time.monotonic()+seconds
    last=None
    while time.monotonic()<end:
        try:
            if fn():return
        except Exception as e:last=e
        time.sleep(.1)
    raise TimeoutError(str(fn)+' '+str(last))


def checks(window,bridge):
    js=window.evaluate_js
    try:
        wait(lambda:window.events.loaded.is_set())
        wait(lambda:js('connected'))
        from webview.platforms.gtk import BrowserView
        native=BrowserView.instances[window.uid]
        assert native.webview.get_context().get_sandbox_enabled()
        bridge.profile_action('add',None,'Proyecto sintético')
        bridge.profile_action('select',bridge.state()['profiles'][0]['id'])
        with tempfile.TemporaryDirectory() as tmp:
            video=Path(tmp)/'sintetico.mp4'
            subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',
                'testsrc2=size=320x180:rate=15:duration=12','-c:v','libx264','-preset','ultrafast',
                '-pix_fmt','yuv420p','-movflags','+faststart',str(video)],check=True,timeout=45)
            js("showSection('clips'); true")
            wait(lambda:bridge._clip_active)
            def respond():
                for dialog in Gtk.Window.list_toplevels():
                    if isinstance(dialog,Gtk.FileChooserDialog) and dialog.get_visible():
                        dialog.set_filename(str(video))
                        if dialog.get_filename()!=str(video):return True
                        dialog.response(Gtk.ResponseType.OK);return False
                return True
            GLib.timeout_add(200,respond)
            js("document.querySelector('#clip-drop button').click(); true")
            wait(lambda:js("!!document.querySelector('.clip-video[src]')"))
            wait(lambda:js("document.querySelector('.clip-video').readyState>=2"))
            js("document.querySelector('.clip-action button').click(); true")
            wait(lambda:js("!!document.querySelector('.tac-workspace') && !reportState.clips.pending"))
            wait(lambda:js("reportState.clips.verified"))
            assert len(calls)==1
            def snapshot(width,key):
                done=threading.Event()
                def take():
                    try:
                        win=native.window.get_window()
                        pix=Gdk.pixbuf_get_from_window(win,0,0,win.get_width(),win.get_height())
                        if pix:pix.savev(str(folder/('%d-%s.png'%(width,key))),'png',[],[])
                    finally:done.set()
                    return False
                GLib.idle_add(take)
                if not done.wait(5):raise TimeoutError('GTK capture')
            for width,height in [(480,540),(760,640),(1180,800),(1440,900)]:
                window.resize(width,height)
                wait(lambda:abs(js('window.innerWidth')-width)<20)
                for key in KEYS:
                    assert js(select_chart(key)),(width,key,'select')
                    assert js(CHECK_SVG),(width,key,'svg')
                    if capture and width in (480,1440):
                        js(SCROLL_CHART);time.sleep(.12);snapshot(width,key)
                if width==480:
                    js("document.querySelector('.tac-filter-panel summary').click(); true")
                    assert js("document.querySelector('.tac-filter-panel').open")
                    js("document.querySelector('.tac-filter-panel summary').click(); true")
            assert js(select_chart('V02'))
            js("""(()=>{const e=document.querySelector('.tac-filters input');e.value='8';
              e.dispatchEvent(new Event('change'));return true})()""")
            assert js("!!document.querySelector('.tac-empty')")
            js("document.querySelector('.tac-filters button').click(); true")
            assert js(select_chart('V05'))
            js("""(()=>{const s=document.querySelector('.tac-filters select');s.value='tb';
              s.dispatchEvent(new Event('change'));return true})()""")
            assert js("document.querySelector('.tac-stage').textContent.includes('#4')")
            assert js(select_chart('V16'))
            js("document.querySelector('.tac-actions button').click(); true")
            wait(lambda:abs(js("document.querySelector('.clip-video').currentTime")-2)<.08)
            js("document.querySelectorAll('.tac-actions button')[1].click(); true")
            wait(lambda:js("document.querySelector('[data-clip-start]').value==='2'"))
            js("document.querySelector('.tac-chart-head button').click(); true")
            assert js("!!document.querySelector('dialog.tac-dialog[open]')")
            js("document.querySelector('.tac-chart-head button').click(); true")
            assert js("!document.querySelector('dialog.tac-dialog')")
            assert js(select_chart('V01'))
            js("document.querySelector('.tac-sample-bar button').click(); true")
            wait(lambda:js("document.querySelector('.tac-selection').textContent.includes('0:03')"),5)
            js("""(()=>{const s=document.querySelector('.tac-sample-bar select');s.value='0';
              s.dispatchEvent(new Event('change'));const p=document.querySelector('.clip-position');
              p.value='3.1';p.dispatchEvent(new Event('input'));return true})()""")
            wait(lambda:js("document.querySelector('.tac-selection').textContent.includes('0:03')"))
            js("document.querySelector('.clip-verify input').click(); true")
            wait(lambda:js("!reportState.clips.verified"))
            assert js("clipSeek(2)===false")
            js(inject_dto(fractional_dto()))
            js("document.querySelector('.clip-verify input').click(); true")
            wait(lambda:js("reportState.clips.verified"))
            assert js(select_chart('V16'))
            js("document.querySelector('.tac-actions button').click(); true")
            wait(lambda:abs(js("document.querySelector('.clip-video').currentTime")-2.375)<.08)
            js("document.querySelectorAll('.tac-actions button')[1].click(); true")
            wait(lambda:js("document.querySelector('[data-clip-start]').value==='2.375' && document.querySelector('[data-clip-end]').value==='3.125'"))
            js("document.querySelector('.clip-verify input').click(); true")
            wait(lambda:js("!reportState.clips.verified"))
            partial,sparse,hostile=fixtures()
            js(inject_dto(partial))
            for key in KEYS:
                assert js(select_chart(key)),('partial',key)
                assert js(CHECK_SVG),('partial',key)
            assert js("document.querySelector('.tac-actions button').disabled")
            js(inject_dto(sparse))
            assert js("document.querySelector('.tac-count').textContent==='2 / 18 disponibles'")
            assert js(select_chart('V07')) and js(CHECK_SVG)
            js(inject_dto(hostile))
            for key in ('V02','V03','V15'):
                assert js(select_chart(key)) and js(CHECK_SVG),('hostile',key)
            assert js("window.__attack===undefined")
            js("showSection('partidos'); true")
            assert js("!document.querySelector('.tac-workspace') && !!document.querySelector('.half-workspace')")
            js("showSection('jugadores'); true")
            js("showSection('playground'); true")
            assert js("!document.querySelector('#playground-view').hidden")
            assert len(calls)==1
            print('PASS GTK WebKit 18 charts at 480/760/1180/1440, partial, safety, filters, fractional seek, cut, expand, navigation',flush=True)
            ok.append(True)
    except Exception:traceback.print_exc()
    finally:
        bridge._media.close()
        from webview.platforms.gtk import BrowserView
        def finish():
            native=BrowserView.instances.get(window.uid)
            if native and native.close_window():return True
            return False
        GLib.timeout_add(200,finish)


original_run=webview_app.run
with patch.object(webview_app,'Bridge',side_effect=lambda **_:Bridge(demo=True,dispatch=dispatch)), \
     patch.object(webview_app,'run',side_effect=lambda **kw:original_run(_test=checks,**kw)), \
     patch('gemini_video.session.make_sdk_client',side_effect=AssertionError('SDK forbidden')), \
     patch.object(sys,'argv',['gemini_video']):
    __main__.main()
raise SystemExit(0 if ok else 1)
