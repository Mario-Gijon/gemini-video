"""Exercise the GTK fallback with synthetic profiles in isolated XDG directories."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def inside(base):
    import faulthandler
    faulthandler.enable()
    import gi
    gi.require_version('Gtk', '4.0')
    from gi.repository import Gtk
    from gemini_video.profiles import ProfileStore
    from gemini_video.credentials import Credential
    from gemini_video.ui import Playground
    store = ProfileStore(base / 'config')
    a = store.add('Ficticio uno', Credential('FAKE_ONE'))
    b = store.add('Ficticio dos', Credential('FAKE_TWO'))
    store.select(a)
    app = Gtk.Application(application_id='org.geminivideo.ProfileCheck')
    app.register(None)
    window = Playground(app, store=store)
    assert window.configured and window.project.get_selected() == 1
    window.project.set_selected(2)
    assert store.list()['selected'] == b
    window.project.set_selected(0)
    assert store.list()['selected'] is None and not window.configured
    window.destroy()
    print('GTK profile selection: PASS', flush=True)


if __name__ == '__main__':
    if len(sys.argv) > 1:
        inside(Path(sys.argv[1]))
    else:
        with TemporaryDirectory(prefix='gv-gtk-profiles-') as tmp:
            base = Path(tmp)
            (base / 'runtime').mkdir(mode=0o700)
            env = {'PATH': '/usr/bin:/bin', 'HOME': tmp, 'LANG': 'C.UTF-8',
                   'GDK_BACKEND': 'x11', 'XDG_RUNTIME_DIR': str(base / 'runtime'),
                   'XDG_CONFIG_HOME': str(base / 'config'), 'XDG_CACHE_HOME': str(base / 'cache'),
                   'XDG_DATA_HOME': str(base / 'data'), 'GSETTINGS_BACKEND': 'memory',
                   'GIO_USE_VFS': 'local', 'NO_AT_BRIDGE': '1', 'PYTHONDONTWRITEBYTECODE': '1'}
            sys.exit(subprocess.run(['xvfb-run', '-a', 'dbus-run-session', '--', sys.executable,
                                     __file__, tmp], cwd=ROOT, env=env, timeout=60).returncode)
