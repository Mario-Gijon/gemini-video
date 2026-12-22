"""Selected local MP4 input and non-overwriting, re-encoded local excerpts."""
import json
import hashlib
import math
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import threading
import time

MAX_DURATION = 86400
MAX_HASH_BYTES = 64 * 1024**3


def source_digest(fd, *, cancelled=lambda: False, timeout=300):
    """Hash the selected descriptor in bounded blocks, checking for concurrent changes."""
    def signature():
        s = os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or not 0 < s.st_size <= MAX_HASH_BYTES:
            raise ValueError('Invalid source size')
        return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns
    before = signature()
    digest, offset, deadline = hashlib.sha256(), 0, time.monotonic() + timeout
    while offset < before[2]:
        if cancelled() or time.monotonic() > deadline:
            raise ValueError('Source verification cancelled or timed out')
        chunk = os.pread(fd, min(1024 * 1024, before[2] - offset), offset)
        if not chunk: raise ValueError('Source changed')
        digest.update(chunk); offset += len(chunk)
    if signature() != before: raise ValueError('Source changed')
    return {'algorithm': 'sha256', 'sha256': digest.hexdigest(), 'size': offset, 'basis': 'captured'}


def valid_range(start, end, duration):
    return (all(type(v) in (int, float) and math.isfinite(v) for v in (start, end, duration))
            and 0 <= start < end <= duration <= MAX_DURATION)


def valid_compilation(ranges, duration):
    return (isinstance(ranges, list) and 1 <= len(ranges) <= 20
            and all(isinstance(r, list) and len(r) == 2 and valid_range(r[0], r[1], duration) for r in ranges)
            and sum(r[1]-r[0] for r in ranges) <= 3600)


class UploadSource(os.PathLike):
    """An owned duplicate of a selected source; never constructed from renderer paths."""
    def __init__(self, fd, name):
        self.fd = fd
        self.mime_type = {'.mp4': 'video/mp4', '.mov': 'video/quicktime',
                          '.m4v': 'video/x-m4v'}[Path(name).suffix.lower()]

    def __fspath__(self):
        return '/proc/self/fd/%d' % self.fd

    def __str__(self):
        return os.fspath(self)

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


class LocalMedia:
    def __init__(self):
        self.lock = threading.RLock()
        self.fd = None
        self.name = None
        self.duration = None
        self.mime_type = None
        self.identity = None
        self.process = None
        self.cancelled = False
        self.status = 'Selecciona un vídeo local MP4 o MOV.'
        self.progress = None
        self.busy = False
        self.player = None
        self.player_status = ''

    def select(self, path):
        if not isinstance(path, str) or not os.path.isabs(path) or Path(path).suffix.lower() not in ('.mp4', '.mov', '.m4v'):
            raise ValueError('Invalid source')
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, 'O_CLOEXEC', 0))
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError('Invalid source')
            result = subprocess.run(['ffprobe', '-v', 'error', '-protocol_whitelist', 'file,pipe', '-enable_drefs', '0', '-f', 'mov',
                '-select_streams', 'v:0', '-show_entries', 'format=duration:stream=codec_type', '-of', 'json', '/proc/self/fd/%d' % fd],
                pass_fds=(fd,), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15, check=True)
            if len(result.stdout) > 65536:
                raise ValueError('Invalid metadata')
            info = json.loads(result.stdout)
            duration = float(info['format']['duration'])
            if not math.isfinite(duration) or not 0 < duration <= MAX_DURATION or not any(s.get('codec_type') == 'video' for s in info['streams']):
                raise ValueError('Invalid duration')
            with self.lock:
                if self.busy:
                    raise ValueError('Busy')
                self._stop_player_locked()
                old = self.fd
                from .clip_stream import fingerprint
                self.identity = fingerprint(fd)
                self.mime_type = {'.mp4': 'video/mp4', '.mov': 'video/quicktime', '.m4v': 'video/x-m4v'}[Path(path).suffix.lower()]
                self.fd, self.name, self.duration = fd, Path(path).name, duration
                self.status, self.progress = 'Vídeo seleccionado. Verifica que corresponde al informe.', None
                fd = None
                if old is not None:
                    os.close(old)
        finally:
            if fd is not None:
                os.close(fd)

    def duplicate_for_upload(self):
        with self.lock:
            if self.fd is None or self.busy:
                raise ValueError('No available selected source')
            from .clip_stream import fingerprint
            if self.identity is not None and fingerprint(self.fd) != self.identity:
                raise ValueError('Selected source changed')
            return UploadSource(os.dup(self.fd), self.name)

    def unchanged(self):
        from .clip_stream import fingerprint
        with self.lock:
            try:
                return self.fd is not None and (self.identity is None or fingerprint(self.fd) == self.identity)
            except OSError:
                return False

    def state(self):
        with self.lock:
            return dict(filename=self.name, duration=self.duration, status=self.status, progress=self.progress, busy=self.busy, playing=self.player is not None, player_status=self.player_status)

    def _stop_player_locked(self):
        process = self.player
        self.player = None
        if process is not None:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            else:
                process.wait()
        self.player_status = 'Reproducción detenida.'

    def stop_player(self):
        with self.lock:
            self._stop_player_locked()

    def play(self, seconds):
        with self.lock:
            if (not self.unchanged() or type(seconds) not in (int, float) or not math.isfinite(seconds)
                    or not 0 <= seconds < self.duration):
                self.player_status = 'Tiempo de reproducción no válido.'
                return False
            self._stop_player_locked()
            source = os.dup(self.fd)
            try:
                # No path or command arguments originate in the renderer.
                cmd = ['/usr/bin/ffplay', '-loglevel', 'error', '-nostats', '-autoexit',
                       '-window_title', 'Gemini Video - reproduccion local',
                       '-protocol_whitelist', 'file,pipe', '-enable_drefs', '0', '-f', 'mov',
                       '-ss', str(seconds), '-i', '/proc/self/fd/%d' % source]
                process = subprocess.Popen(cmd, pass_fds=(source,), stdin=subprocess.DEVNULL,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.player = process
                self.player_status = 'Reproductor externo abierto. Usa sus controles para pausar y avanzar.'
                def watch():
                    code = process.wait()
                    with self.lock:
                        if self.player is process:
                            self.player = None
                            self.player_status = ('Reproductor cerrado.' if code == 0 else
                                                  'No se pudo reproducir el vídeo con FFplay.')
                threading.Thread(target=watch, daemon=True).start()
                return True
            except (OSError, RuntimeError):
                if self.player is not None:
                    self._stop_player_locked()
                self.player_status = 'No se pudo iniciar FFplay.'
                return False
            finally:
                os.close(source)

    def start(self, output, start, end):
        with self.lock:
            if self.busy or not self.unchanged() or not valid_range(start, end, self.duration):
                return False
            if not isinstance(output, str) or not os.path.isabs(output) or Path(output).suffix.lower() != '.mp4':
                return False
            self.busy, self.cancelled, self.progress = True, False, 0
            self.status = 'Preparando recorte…'
            source = os.dup(self.fd)
            try:
                threading.Thread(target=self._run, args=(source, output, start, end), daemon=True).start()
            except Exception:
                os.close(source)
                self.busy = False
                self.status = 'No se pudo iniciar el recorte.'
                return False
            return True

    def start_compilation(self, output, ranges):
        """Re-encode ordered ranges from one selected descriptor. Overlap is allowed."""
        with self.lock:
            if (self.busy or not self.unchanged() or not valid_compilation(ranges, self.duration)
                or not isinstance(output, str) or not os.path.isabs(output) or Path(output).suffix.lower() != '.mp4'):
                return False
            self.busy, self.cancelled, self.progress = True, False, 0
            self.status = 'Preparando compilación…'
            source = os.dup(self.fd)
            try:
                threading.Thread(target=self._compile, args=(source, output, [tuple(r) for r in ranges]), daemon=True).start()
            except Exception:
                os.close(source); self.busy = False; self.status = 'No se pudo iniciar la compilación.'
                return False
            return True

    def _compile(self, source, output, ranges):
        temp = None; outfd = None; process = None
        try:
            # Detect the optional first audio stream on the same descriptor, without network.
            probe = subprocess.run(['ffprobe', '-v', 'error', '-protocol_whitelist', 'file,pipe', '-enable_drefs', '0', '-f', 'mov', '-select_streams', 'a:0', '-show_entries', 'stream=index', '-of', 'json', '/proc/self/fd/%d' % source], pass_fds=(source,), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15, check=True)
            if len(probe.stdout) > 65536: raise ValueError('Invalid probe')
            info = json.loads(probe.stdout); audio = bool(info.get('streams'))
            outfd, temp = tempfile.mkstemp(prefix='.gemini-video-', suffix='.mp4', dir=Path(output).parent)
            filters = []
            for i, (start, end) in enumerate(ranges):
                length = end - start
                filters.append('[%d:v:0]trim=duration=%s,setpts=PTS-STARTPTS[v%d]' % (i, length, i))
                if audio: filters.append('[%d:a:0]atrim=duration=%s,asetpts=PTS-STARTPTS[a%d]' % (i, length, i))
            inputs = ''.join('[v%d]%s' % (i, '[a%d]' % i if audio else '') for i in range(len(ranges)))
            filters.append(inputs + 'concat=n=%d:v=1:a=%d[vout]%s' % (len(ranges), int(audio), '[aout]' if audio else ''))
            with self.lock:
                if self.cancelled: return
                # Each input independently opens the authorized descriptor and decodes only
                # its seek-bounded interval. Keep the graph limit as a fail-closed guard.
                cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-filter_buffered_frames', '128', '-filter_complex_threads', '2']
                for start, end in ranges:
                    cmd += ['-threads', '1', '-protocol_whitelist', 'file,pipe', '-enable_drefs', '0', '-f', 'mov', '-ss', str(start), '-t', str(end-start), '-i', '/proc/self/fd/%d' % source]
                cmd += ['-filter_complex', ';'.join(filters), '-map', '[vout]']
                if audio: cmd += ['-map', '[aout]', '-c:a', 'aac']
                cmd += ['-c:v', 'libx264', '-threads', '2', '-f', 'mp4', '-y', '-progress', 'pipe:1', '/proc/self/fd/%d' % outfd]
                self.process = subprocess.Popen(cmd, pass_fds=(source,outfd), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
                process = self.process; self.status = 'Creando compilación…'
            total = sum(end-start for start,end in ranges)
            for line in process.stdout:
                if line.startswith('out_time_us='):
                    try:
                        value = int(line.partition('=')[2]) / 1_000_000 / total
                        with self.lock: self.progress = min(.99, max(0, value))
                    except ValueError: pass
            process.stdout.close(); code = process.wait()
            with self.lock:
                self.process = None
                if self.cancelled: return
                if code: raise RuntimeError('ffmpeg failed')
                os.fsync(outfd)
                os.link(temp, output, follow_symlinks=False)
                self.progress, self.status = 1, 'Compilación guardada.'
        except FileExistsError:
            with self.lock: self.status = 'El archivo de destino ya existe. Elige otro nombre.'
        except Exception:
            with self.lock: self.status = 'No se pudo crear la compilación. Comprueba FFmpeg, el vídeo y el destino.'
        finally:
            if process is not None and process.poll() is None:
                process.terminate()
                try: process.wait(timeout=2)
                except subprocess.TimeoutExpired: process.kill(); process.wait()
            if outfd is not None: os.close(outfd)
            if temp is not None:
                try: os.unlink(temp)
                except FileNotFoundError: pass
            os.close(source)
            with self.lock:
                if self.cancelled: self.status = 'Compilación cancelada.'
                self.process = None; self.busy = False

    def cancel(self):
        with self.lock:
            if not self.busy:
                return False
            self.cancelled = True
            self.status = 'Cancelando…'
            if self.process is not None:
                self.process.terminate()
            return True

    def _run(self, source, output, start, end):
        temp = None
        outfd = None
        try:
            dest = Path(output)
            # Reserve a private temporary inode in the destination directory. Publish via
            # link(), which fails atomically if the requested name already exists.
            outfd, temp = tempfile.mkstemp(prefix='.gemini-video-', suffix='.mp4', dir=dest.parent)
            with self.lock:
                if self.cancelled:
                    return
                cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-protocol_whitelist', 'file,pipe', '-enable_drefs', '0', '-f', 'mov',
                       '-ss', str(start), '-i', '/proc/self/fd/%d' % source, '-t', str(end-start),
                       '-map', '0:v:0', '-map', '0:a:0?', '-c:v', 'libx264', '-c:a', 'aac',
                       '-f', 'mp4', '-y', '-progress', 'pipe:1', '/proc/self/fd/%d' % outfd]
                self.process = subprocess.Popen(cmd, pass_fds=(source, outfd), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
                process = self.process
                self.status = 'Recortando…'
            for line in process.stdout:
                if line.startswith('out_time_us='):
                    try:
                        value = int(line.partition('=')[2]) / 1_000_000 / (end-start)
                        with self.lock: self.progress = min(0.99, max(0, value))
                    except ValueError:
                        pass
            process.stdout.close()
            code = process.wait()
            with self.lock:
                self.process = None
                if self.cancelled:
                    return
                if code:
                    raise RuntimeError('ffmpeg failed')
                os.link(temp, output, follow_symlinks=False)
                self.progress, self.status = 1, 'Recorte guardado.'
        except FileExistsError:
            with self.lock: self.status = 'El archivo de destino ya existe. Elige otro nombre.'
        except Exception:
            with self.lock: self.status = 'No se pudo crear el recorte. Comprueba FFmpeg, el vídeo y el destino.'
        finally:
            if outfd is not None: os.close(outfd)
            if temp is not None:
                try: os.unlink(temp)
                except FileNotFoundError: pass
            os.close(source)
            with self.lock:
                if self.cancelled: self.status = 'Recorte cancelado.'
                self.process = None
                self.busy = False

    def clear(self):
        with self.lock:
            if self.busy:
                self.cancel()
            self.close()
            self.name = self.duration = self.mime_type = self.identity = None
            self.status = 'Selecciona un vídeo local MP4 o MOV.'
            self.progress = None

    def close(self):
        with self.lock:
            self._stop_player_locked()
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None
