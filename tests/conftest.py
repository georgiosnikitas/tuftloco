"""Fakes shared by the unit tests.

``loco`` is importable because pyproject.toml puts ``tuftloco/`` on the
pytest path; the device entry module (``tuftloco/__init__.py``) is never
imported here because it needs the badge firmware.
"""

import io

import pytest


class Clock:
    """A millisecond clock the test moves by hand: ``clock()`` reads it."""

    def __init__(self, t=1000):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, ms):
        self.t += ms
        return self.t


class _File(io.StringIO):
    def __init__(self, fs, path, text=""):
        super().__init__(text)
        self._fs = fs
        self._path = path

    def close(self):
        if not self.closed:
            self._fs.files[self._path] = self.getvalue()
        super().close()


class MemFS:
    """An in-memory flash file system with the ``os`` calls the app uses
    (``stat``, ``mkdir``, ``rename``, ``remove``) and ``open`` as ``opener``.

    ``fat=True`` refuses to rename over an existing file, as FAT does;
    ``fail`` names operations ("open_r", "open_w", "rename", "mkdir",
    "remove") that raise OSError.
    """

    def __init__(self, files=None, dirs=(), fat=False):
        self.files = dict(files or {})
        self.dirs = set(dirs)
        self.fat = fat
        self.fail = set()

    def _check(self, op):
        if op in self.fail:
            raise OSError(5, op)

    def stat(self, path):
        if path in self.dirs:
            return (0x4000,)
        if path in self.files:
            return (0x8000,)
        raise OSError(2, path)

    def mkdir(self, path):
        self._check("mkdir")
        if path in self.dirs or path in self.files:
            raise OSError(17, path)
        self.dirs.add(path)

    def rename(self, old, new):
        self._check("rename")
        if old not in self.files:
            raise OSError(2, old)
        if self.fat and new in self.files:
            raise OSError(17, new)
        self.files[new] = self.files.pop(old)

    def remove(self, path):
        self._check("remove")
        if path not in self.files:
            raise OSError(2, path)
        del self.files[path]

    def open(self, path, mode="r"):
        if "w" in mode:
            self._check("open_w")
            folder = path[: path.rfind("/")]
            if folder and folder not in self.dirs:
                raise OSError(2, path)
            return _File(self, path)
        self._check("open_r")
        if path not in self.files:
            raise OSError(2, path)
        return io.StringIO(self.files[path])


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def memfs():
    return MemFS()
