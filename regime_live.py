"""Regime engine v2 entry point — wrapper utk RUN_REGIME.bat."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

# stdout di-redirect ke file oleh .bat → paksa line-buffered agar log/window live
# (lesson: scheduled bot tanpa tee = output hilang di buffer berjam-jam)
class _Tee:
    """stdout → console + file sekaligus (window hidup + log tersimpan).

    [K164 11/11] Rotasi otomatis: saat log > _ROTATE_BYTES, handle ditutup,
    file di-rename ke regime_live.log.<N> (N=1,2,3 rotasi), dibuka baru.
    Penyebab: regime_live.log 8,2MB sejak 31/08 tanpa rotasi (celah K162).
    """
    _ROTATE_BYTES = 20 * 1024 * 1024   # 20 MB
    _ROTATE_KEEP = 3                   # simpan 3 generasi

    def __init__(self, path):
        self.path = Path(path)
        self.file = open(self.path, "a", buffering=1, encoding="utf-8", errors="ignore")
        self._n = 0

    def _maybe_rotate(self):
        try:
            if self.path.stat().st_size < self._ROTATE_BYTES:
                return
            self.file.close()
            # shift .3 -> hilang, .2 -> .3, .1 -> .2, current -> .1
            for i in range(self._ROTATE_KEEP - 1, 0, -1):
                src = self.path.with_suffix(self.path.suffix + f".{i}")
                dst = self.path.with_suffix(self.path.suffix + f".{i + 1}")
                if src.exists():
                    if dst.exists():
                        dst.unlink()
                    src.rename(dst)
            first = self.path.with_suffix(self.path.suffix + ".1")
            if first.exists():
                first.unlink()
            self.path.rename(first)
        except Exception:
            # rotasi gagal → buka lagi file lama (fail-open, jangan bunuh engine)
            pass
        finally:
            try:
                self.file = open(self.path, "a", buffering=1, encoding="utf-8", errors="ignore")
            except Exception:
                self.file = None

    def write(self, s):
        try:
            sys.__stdout__.write(s)
        except Exception:
            pass
        try:
            if self.file is None:
                self.file = open(self.path, "a", buffering=1, encoding="utf-8", errors="ignore")
            self.file.write(s)
            self.file.flush()
            self._n += 1
            if self._n >= 300:          # cek tiap 300 tulisan (murah)
                self._n = 0
                self._maybe_rotate()
        except Exception:
            pass

    def flush(self):
        try:
            sys.__stdout__.flush()
        except Exception:
            pass
        try:
            if self.file:
                self.file.flush()
        except Exception:
            pass


_log_path = Path(__file__).resolve().parent / "logs" / "regime_live.log"
_log_path.parent.mkdir(parents=True, exist_ok=True)
sys.stdout = _Tee(_log_path)
sys.stderr = _Tee(_log_path)

from regime.engine import run_forever

if __name__ == "__main__":
    # [K189b 27/11] Guard mutex atomik: sebelumnya RH bisa jalan dobel
    # (dua instance lahir 3 detik selisih, konsumsi Gecko 2x, jurnal dobel).
    from trenches.instancelock import acquire
    acquire("regime_rh", "regime RH")
    raise SystemExit(run_forever())
