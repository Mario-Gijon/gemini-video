"""Private, explicitly managed local credential storage. No environment key lookup."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import secrets
import stat


class CredentialError(Exception):
    """A safe message suitable for display."""


class CredentialFormatError(CredentialError):
    """The supplied credential has an invalid format."""


class CredentialEmptyError(CredentialFormatError):
    """The supplied credential is empty."""


class StorageError(CredentialError):
    """Private credential storage is inaccessible or unsafe."""


class Credential:
    __slots__ = ("_value",)

    def __init__(self, value: str):
        if value == '':
            raise CredentialEmptyError("Empty credential.")
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", value):
            raise CredentialFormatError("Invalid credential format.")
        self._value = value

    def __repr__(self):
        return "Credential(<redacted>)"

    def redact(self, text: str) -> str:
        return text.replace(self._value, "[REDACTED]")

    def sdk_value(self) -> str:
        """For explicit SDK construction only."""
        return self._value


class ProfileCredential(Credential):
    """An opaque project key, normalized only at its outer whitespace."""
    __slots__ = ()

    def __init__(self, value: str):
        if not isinstance(value, str):
            raise CredentialFormatError("Invalid credential type.")
        value = value.strip()
        if not value:
            raise CredentialEmptyError("Empty credential.")
        self._value = value


class CredentialStore:
    def __init__(self, config_home: Path | None = None):
        if config_home is None:
            xdg = os.environ.get("XDG_CONFIG_HOME")
            config_home = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".config"
        if not config_home.is_absolute() or ".." in config_home.parts:
            raise CredentialError("Invalid configuration directory.")
        self._base = config_home

    @contextmanager
    def _directory(self, create=False):
        # Walk with no-follow descriptors so a link cannot redirect a read or save.
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = None
        try:
            fd = os.open("/", flags)
            for part in self._base.parts[1:]:
                try:
                    child = os.open(part, flags, dir_fd=fd)
                except FileNotFoundError:
                    if not create:
                        raise
                    os.mkdir(part, 0o700, dir_fd=fd)
                    child = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = child
            try:
                child = os.open("gemini-video", flags, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                os.mkdir("gemini-video", 0o700, dir_fd=fd)
                child = os.open("gemini-video", flags, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise StorageError("Credential directory must be owned by you with mode 0700.")
            yield fd
        except FileNotFoundError:
            raise CredentialError("Credential settings not found.") from None
        except OSError:
            raise StorageError("Credential settings are inaccessible or unsafe.") from None
        finally:
            if fd is not None:
                os.close(fd)

    @staticmethod
    def _read(fd):
        file_fd = os.open(".env", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        try:
            info = os.fstat(file_fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
                raise CredentialError("Credential file must be a private regular file with mode 0600.")
            data = os.read(file_fd, 1024)
            match = re.fullmatch(rb"GEMINI_API_KEY=([A-Za-z0-9_-]{1,256})\n?", data)
            if not match:
                raise CredentialError("Malformed credential settings.")
            return Credential(match.group(1).decode("ascii"))
        finally:
            os.close(file_fd)

    def load(self) -> Credential:
        with self._directory() as fd:
            return self._read(fd)

    @staticmethod
    def _check_file(fd):
        info = os.stat(".env", dir_fd=fd, follow_symlinks=False)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise CredentialError("Credential file must be a private regular file with mode 0600.")

    def is_configured(self) -> bool:
        """Check storage permissions without reading the credential."""
        try:
            with self._directory() as fd:
                try:
                    self._check_file(fd)
                except FileNotFoundError:
                    return False
                return True
        except CredentialError as exc:
            if str(exc) == "Credential settings not found.":
                return False
            raise

    def save(self, credential: Credential):
        with self._directory(create=True) as fd:
            # Inspect only file attributes. Replacing a key never reads the old key.
            try:
                self._check_file(fd)
            except FileNotFoundError:
                pass
            name = ".tmp-" + secrets.token_hex(16)
            temp_fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
            try:
                with os.fdopen(temp_fd, "wb") as stream:
                    os.fchmod(stream.fileno(), 0o600)
                    stream.write(("GEMINI_API_KEY=" + credential.sdk_value() + "\n").encode("ascii"))
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(name, ".env", src_dir_fd=fd, dst_dir_fd=fd)
                os.fsync(fd)
            finally:
                try:
                    os.unlink(name, dir_fd=fd)
                except FileNotFoundError:
                    pass
