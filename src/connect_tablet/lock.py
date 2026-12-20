"""Single-instance lock so two adapters cannot grab the same devices."""

import atexit
import fcntl
import os


class InstanceLock:
    def __init__(self, path=None):
        runtime = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
        self.path = path or os.path.join(runtime, "connect-tablet.lock")
        self.fd = None

    def acquire(self):
        self.fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            os.close(self.fd)
            self.fd = None
            raise RuntimeError(
                f"connect-tablet is already running (lock {self.path})"
            ) from exc
        os.ftruncate(self.fd, 0)
        os.write(self.fd, f"{os.getpid()}\n".encode())
        atexit.register(self.release)
        return self

    def release(self):
        if self.fd is None:
            return
        try:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(self.fd)
        except OSError:
            pass
        self.fd = None
        try:
            os.unlink(self.path)
        except OSError:
            pass
