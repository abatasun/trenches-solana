# -*- coding: utf-8 -*-
"""[K189e] Lock single-instance: byte-range lock OS (bukan PID).

PID tidak dipakai: launcher venv mati lebih dulu -> PID basi -> lock palsu.
Byte-range lock dilepas kernel saat proses berhenti (lintas sesi).
"""
import os
import sys

LOCK_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA") or os.environ.get("TEMP", "."),
    "trenches", "locks",
)
_HELD = {}
def _lock_path(name):
    os.makedirs(LOCK_DIR, exist_ok=True)
    return os.path.join(LOCK_DIR, "%s.lock" % name)


def acquire(name, label="instance"):
    path = _lock_path(name)
    fh = open(path, "a+b")
    try:
        import msvcrt
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        fh.close()
        print("[guard] %s lain masih jalan (%s) -> exit 3" % (label, path))
        sys.exit(3)
    _HELD[name] = fh
    return fh

