"""Independent profile metadata and per-profile credentials in private storage."""
import json
import os
import re
import secrets
import stat

from .credentials import ProfileCredential, CredentialError, CredentialStore, StorageError

_ID = re.compile(r"[0-9a-f]{32}")


def _name(value):
    if (not isinstance(value, str) or not value.strip() or len(value) > 100
            or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        raise CredentialError("Invalid project name.")
    return value.strip()


class ProfileStore(CredentialStore):
    """Never reads the legacy .env. Metadata contains names and IDs only."""
    @staticmethod
    def _checked(fd, name):
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise StorageError("Profile file is unsafe.")

    @classmethod
    def _read_file(cls, fd, name, limit):
        f = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        try:
            info = os.fstat(f)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
                    or (limit is not None and info.st_size > limit)):
                raise StorageError("Profile file is unsafe.")
            with os.fdopen(f, 'rb', closefd=False) as stream:
                data = stream.read() if limit is None else stream.read(limit + 1)
            if limit is not None and len(data) > limit:
                raise StorageError("Profile file is unsafe.")
            return data
        finally:
            os.close(f)

    @classmethod
    def _write(cls, fd, name, data, *, new=False):
        try:
            cls._checked(fd, name)
            if new:
                raise CredentialError("Profile file already exists.")
        except FileNotFoundError:
            pass
        temp = '.profile-tmp-' + secrets.token_hex(16)
        temp_fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        try:
            with os.fdopen(temp_fd, 'wb') as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            if new:
                os.link(temp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
                os.unlink(temp, dir_fd=fd)
            else:
                os.replace(temp, name, src_dir_fd=fd, dst_dir_fd=fd)
            os.fsync(fd)
        finally:
            try:
                os.unlink(temp, dir_fd=fd)
            except FileNotFoundError:
                pass

    @classmethod
    def _metadata(cls, fd):
        try:
            value = json.loads(cls._read_file(fd, 'profiles.json', 131072))
        except FileNotFoundError:
            return {'profiles': [], 'selected': None}
        except (ValueError, UnicodeError):
            raise CredentialError('Malformed profile settings.') from None
        if not isinstance(value, dict) or set(value) != {'profiles', 'selected'} or not isinstance(value['profiles'], list):
            raise CredentialError('Malformed profile settings.')
        ids = set()
        for p in value['profiles']:
            if (not isinstance(p, dict) or set(p) != {'id', 'name'} or not isinstance(p['id'], str)
                    or not _ID.fullmatch(p['id']) or p['id'] in ids or _name(p['name']) != p['name']):
                raise CredentialError('Malformed profile settings.')
            ids.add(p['id'])
        if value['selected'] is not None and (not isinstance(value['selected'], str) or value['selected'] not in ids):
            raise CredentialError('Malformed profile settings.')
        return value

    @classmethod
    def _save_metadata(cls, fd, data):
        cls._write(fd, 'profiles.json', json.dumps(data, ensure_ascii=False).encode('utf-8'))

    def list(self):
        try:
            with self._directory() as fd:
                return self._metadata(fd)
        except CredentialError as exc:
            if str(exc) == 'Credential settings not found.':
                return {'profiles': [], 'selected': None}
            raise

    def add(self, name, credential):
        name = _name(name)
        key = ProfileCredential(credential.sdk_value()).sdk_value()
        # Never persist the supplied key in metadata, even if it appears in the name.
        if key in name:
            name = '[REDACTED]'
        with self._directory(create=True) as fd:
            data = self._metadata(fd)
            ident = secrets.token_hex(16)
            if any(p['id'] == ident for p in data['profiles']):
                raise CredentialError('Profile ID collision.')
            filename = 'profile-' + ident + '.key'
            self._write(fd, filename, key.encode('utf-8', 'surrogatepass'), new=True)
            try:
                data['profiles'].append({'id': ident, 'name': name})
                self._save_metadata(fd, data)
            except Exception:
                os.unlink(filename, dir_fd=fd)
                raise
            return ident

    def select(self, ident):
        with self._directory() as fd:
            data = self._metadata(fd)
            if ident is not None and not any(p['id'] == ident for p in data['profiles']):
                raise CredentialError('Project not found.')
            data['selected'] = ident
            self._save_metadata(fd, data)

    def rename(self, ident, name):
        name = _name(name)
        with self._directory() as fd:
            data = self._metadata(fd)
            profile = next((p for p in data['profiles'] if p['id'] == ident), None)
            if profile is None:
                raise CredentialError('Project not found.')
            profile['name'] = name
            self._save_metadata(fd, data)

    def replace(self, ident, credential):
        with self._directory() as fd:
            data = self._metadata(fd)
            if not any(p['id'] == ident for p in data['profiles']):
                raise CredentialError('Project not found.')
            self._checked(fd, 'profile-' + ident + '.key')
            key = ProfileCredential(credential.sdk_value()).sdk_value()
            self._write(fd, 'profile-' + ident + '.key', key.encode('utf-8', 'surrogatepass'))

    def delete(self, ident):
        with self._directory() as fd:
            data = self._metadata(fd)
            if not any(p['id'] == ident for p in data['profiles']):
                raise CredentialError('Project not found.')
            filename = 'profile-' + ident + '.key'
            self._checked(fd, filename)
            data['profiles'] = [p for p in data['profiles'] if p['id'] != ident]
            if data['selected'] == ident:
                data['selected'] = None
            self._save_metadata(fd, data)
            os.unlink(filename, dir_fd=fd)
            os.fsync(fd)

    def load_profile(self, ident):
        with self._directory() as fd:
            data = self._metadata(fd)
            if not any(p['id'] == ident for p in data['profiles']):
                raise CredentialError('Project not found.')
            try:
                return ProfileCredential(self._read_file(fd, 'profile-' + ident + '.key', None)
                                         .decode('utf-8', 'surrogatepass'))
            except (UnicodeError, OSError):
                raise CredentialError('Project credential unavailable.') from None


class MemoryProfiles:
    """Credential-free demo profile names, isolated from desktop storage."""
    def __init__(self):
        self.profiles = []
        self.selected = None

    def list(self):
        return {'profiles': [p.copy() for p in self.profiles], 'selected': self.selected}

    def add(self, name):
        self.profiles.append({'id': secrets.token_hex(16), 'name': _name(name)})

    def select(self, ident):
        if ident is not None and not any(p['id'] == ident for p in self.profiles):
            raise CredentialError('Project not found.')
        self.selected = ident

    def rename(self, ident, name):
        profile = next((p for p in self.profiles if p['id'] == ident), None)
        if profile is None:
            raise CredentialError('Project not found.')
        profile['name'] = _name(name)

    def delete(self, ident):
        if not any(p['id'] == ident for p in self.profiles):
            raise CredentialError('Project not found.')
        self.profiles = [p for p in self.profiles if p['id'] != ident]
        if self.selected == ident:
            self.selected = None
