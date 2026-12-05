# -*- coding: utf-8 -*-
"""rpc.py — klien JSON-RPC 4663 (C2): rotasi hop, health-cache, chain guard, block pinning.

Aturan keras (diuji di tests/test_rpc_hops.py, tests/test_block_pin.py):
  1. URL RPC TIDAK PERNAH muncul di pesan error / snapshot / log. Hanya label `hop<i>`.
  2. Hop yang gagal `fail_threshold` kali diberi cooldown (tick-loop tidak menabraknya
     terus), tapi dicoba lagi setelah cooldown — jadi 4/5 hop mati tidak membuat lane
     buta permanen.
  3. Semua kegagalan = exception bertipe. Pemanggil DILARANG menafsirkan
     "tidak ada data" sebagai "harga sama" (fail-closed).

Transport disuntikkan (`transport(url, payload, timeout) -> dict`) supaya tes berjalan
tanpa jaringan.
"""
import json
import os
import time
import urllib.request

CHAIN_ID = 4663
UA = "trenches-regime-c2/1.0 (paper, read-only)"
ENV_VAR = "RPC_4663"
DEFAULT_ENV_FILES = (r"D:/unicrit-copy-farming-v5/unicrit-copy-farming-v5/.env",)
DEFAULT_TIMEOUT = 20.0


class RpcError(RuntimeError):
    """Kegagalan RPC generik (balasan rusak / tidak sesuai bentuk)."""


class NoHopAvailable(RpcError):
    """Semua hop gagal atau sedang cooldown."""


class WrongChainError(RpcError):
    """chainId bukan 4663."""


class BlockMismatchError(RpcError):
    """Hash block berubah (reorg) / hash hilang -> fail-closed."""


class ContractRevertError(RpcError):
    """EVM revert (code 3 / 'execution reverted') — kontraknya yang menolak.

    Bukan kerusakan hop: hop diperlakukan SEHAT, tidak memutar hop, tidak cooldown.
    Pemanggil memperlakukannya sebagai "pool ini tidak terbaca" (fail-closed
    per-pool), bukan "RPC mati".
    """


def load_rpc_urls(env_var=ENV_VAR, env_file=None, files=DEFAULT_ENV_FILES):
    """Daftar URL hop, dari ENV dulu lalu file .env. TIDAK pernah di-log pemanggil."""
    v = os.environ.get(env_var)
    if v:
        return [u.strip() for u in v.split(",") if u.strip()]
    paths = [env_file] if env_file else list(files)
    for p in paths:
        if not p or not os.path.exists(p):
            continue
        try:
            with open(p, encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    s = line.strip()
                    if not s.startswith(env_var):
                        continue
                    raw = s.split("=", 1)[1].strip().strip('"').strip("'")
                    return [u.strip().strip('"').strip("'")
                            for u in raw.split(",") if u.strip()]
        except OSError:
            continue
    return []


def _http_transport(url, payload, timeout):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


class HopHealth:
    """Status satu hop: jumlah gagal berurutan + cooldown."""

    def __init__(self, n, fail_threshold=2, cooldown_s=60.0, clock=time.monotonic):
        self.n = n
        self.fail_threshold = int(fail_threshold)
        self.cooldown_s = float(cooldown_s)
        self.clock = clock
        self.fails = 0
        self.ok_count = 0
        self.dead_until = 0.0

    def is_available(self):
        return self.clock() >= self.dead_until

    def ok(self):
        self.fails = 0
        self.dead_until = 0.0
        self.ok_count += 1

    def fail(self):
        self.fails += 1
        if self.fails >= self.fail_threshold:
            self.dead_until = self.clock() + self.cooldown_s

    def snapshot(self):
        return {"hop": f"hop{self.n}", "available": self.is_available(),
                "fails": self.fails, "ok_count": self.ok_count}


class RpcClient:
    def __init__(self, urls, timeout=DEFAULT_TIMEOUT, transport=None,
                 clock=time.monotonic, fail_threshold=2, cooldown_s=60.0):
        self._urls = [u for u in (urls or []) if u]
        self.timeout = float(timeout)
        self._transport = transport or _http_transport
        self.clock = clock
        self._health = [HopHealth(i, fail_threshold, cooldown_s, clock)
                        for i in range(len(self._urls))]

    @classmethod
    def from_env(cls, **kw):
        return cls(load_rpc_urls(), **kw)

    @property
    def hop_count(self):
        return len(self._urls)

    @property
    def labels(self):
        return [f"hop{i}" for i in range(len(self._urls))]

    def health(self):
        return [h.snapshot() for h in self._health]

    def call(self, method, params=None, null_ok=False):
        """Panggil `method`; rotasi hop sesuai health. Angkat NoHopAvailable bila gagal semua.

        `null_ok=True` hanya untuk pembacaan yang memang boleh bernilai null
        (mis. `eth_getBlockByNumber` saat block sudah hilang) — pemanggilnya
        WAJIB menangani `None` sebagai fail-closed.
        """
        params = [] if params is None else params
        if not self._urls:
            raise NoHopAvailable(f"{method}: tidak ada hop RPC terkonfigurasi")
        errs = []
        for i, url in enumerate(self._urls):
            h = self._health[i]
            if not h.is_available():
                continue
            payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
            try:
                resp = self._transport(url, payload, self.timeout)
            except Exception as e:                                  # noqa: BLE001
                h.fail()
                errs.append(f"hop{i}:{type(e).__name__}")
                continue
            if not isinstance(resp, dict):
                h.fail()
                errs.append(f"hop{i}:bad-json")
                continue
            if resp.get("result") is not None:
                h.ok()
                return resp["result"]
            if null_ok:
                h.ok()
                return None
            err = resp.get("error") or {}
            msg = str(err.get("message") or "result-null")
            code = err.get("code")
            # EVM revert = JAWABAN SAH dari node (kontraknya menolak), BUKAN hop rusak.
            # Temuan live 10/10: pool v3-fork TasQ revert di slot0(); versi awal
            # menandainya gagal -> 2 pool rusak sudah cukup mematikan SEMUA hop.
            if code == 3 or "revert" in msg.lower():
                h.ok()
                raise ContractRevertError(f"{method}: {msg[:80]}")
            h.fail()
            errs.append(f"hop{i}:{msg[:48]}")
        if not errs:
            errs.append("semua hop sedang cooldown")
        raise NoHopAvailable(f"{method} gagal ({len(self._urls)} hop): " + "; ".join(errs))

    def chain_guard(self):
        """Pastikan endpoint benar-benar chain 4663 sebelum dipakai menghitung harga."""
        cid = self.call("eth_chainId", [])
        got = int(cid, 16) if isinstance(cid, str) else int(cid)
        if got != CHAIN_ID:
            raise WrongChainError(f"chainId {got} != {CHAIN_ID} (wajib 4663)")
        return got

    def block_pin(self, tag="latest"):
        """Satu siklus = satu block. Tanpa hash -> fail-closed (tidak bisa dideteksi reorg)."""
        b = self.call("eth_getBlockByNumber", [tag, False])
        if not isinstance(b, dict) or not b.get("hash") or b.get("number") is None:
            raise RpcError("block pin tanpa hash/number -> fail-closed")
        return {"number": int(b["number"], 16), "hash": b["hash"],
                "ts": int(b.get("timestamp") or "0x0", 16)}

    def pin(self):
        return PinnedView(self, self.block_pin())


class PinnedView:
    """Semua pembacaan dalam satu siklus memakai SATU blockTag (pin).

    Menghindari bug klasik: harga/impact dihitung dari dua keadaan pool berbeda.
    """

    def __init__(self, client, pin):
        if not isinstance(pin, dict) or pin.get("hash") is None or pin.get("number") is None:
            raise RpcError("pin tidak sah (hash/number hilang) -> fail-closed")
        self.client = client
        self.pin = dict(pin)

    @property
    def block_number(self):
        return self.pin["number"]

    @property
    def block_hash(self):
        return self.pin["hash"]

    @property
    def block_tag(self):
        return hex(self.pin["number"])

    def eth_call(self, to, data):
        return self.client.call("eth_call", [{"to": to, "data": data}, self.block_tag])

    def verify_hash(self, number=None):
        """Baca ulang hash block yang dipin; beda = reorg = fail-closed."""
        n = self.block_number if number is None else int(number)
        b = self.client.call("eth_getBlockByNumber", [hex(n), False], null_ok=True)
        h = (b or {}).get("hash") if isinstance(b, dict) else None
        if not h or h.lower() != str(self.pin["hash"]).lower():
            raise BlockMismatchError(
                f"block {n} hash berubah/missing (reorg?) -> fail-closed")
        return h

    def health(self):
        return self.client.health()
