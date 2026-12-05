"""bubblemaps_enrich.py — enrichment distribusi/kluster holder via Bubblemaps REST.

Log-only (opsi a, K-terbaru): TIDAK mengubah keputusan entry/exit/skor.
Sumber data = REST v2 bubblemaps yang sama dipakai UI v2.bubblemaps.io.
Auth recipe terbukti 2026-11-13 (skill: bubblemaps-rest-filter):
  1) Firebase anon sign-in -> idToken (gratis, tanpa akun)
  2) X-Validation = JWT HS256 {data: <path>, exp} pakai secret dari bundle UI
  3) Bearer idToken ke api.bubblemaps.io (POST, body JSON)

FAIL-OPEN WAJIB: secret/FBKEY tertanam di bundle frontend bisa dirotasi kapan
saja. Semua kegagalan -> None (bukan exception), pemanggil wajib memperlakukan
None = "tidak dinilai", bukan "aman".

Endpoint:
  POST /addresses/token-top-holders?count=250&nocache=false
       body {"chain": "robinhood", "address": "<ca lowercase>"}
  POST /relationships/subgraph?whitelist_token_address=<ca>&whitelist_token_chain=<chain>
       body = LIST alamat wallet -> list edge {from_address, to_address, ...}
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.request

# --- Kredensial bundle UI (bisa rotasi; guard fail-open menangkap 401/422) ---
_FBKEY_DEFAULT = "AIzaSyBSIpdHCZbVZyq1Fh7r9qwRsfVdBOBbALo"
_SECRET_DEFAULT = "LTJBO6Dsb5dEJ9pS"
FBKEY = os.environ.get("BM_FIREBASE_KEY", _FBKEY_DEFAULT)
SECRET = os.environ.get("BM_VALIDATION_SECRET", _SECRET_DEFAULT)
API = "https://api.bubblemaps.io"
ORIGIN = "https://v2.bubblemaps.io"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36")

COUNT = 250            # top holder yang ditarik
TIMEOUT = 30
CACHE_TTL_S = 6 * 3600  # hasil per CA dianggap fresh 6 jam (kuota hemat)

_CACHE: dict[str, tuple[float, dict | None]] = {}


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _xvalidation(path: str) -> str:
    """JWT HS256 {data: path, exp: now+300} — path TANPA query string."""
    now = int(time.time())
    hdr = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"},
                             separators=(",", ":")).encode())
    pl = _b64url(json.dumps({"data": path, "exp": now + 300},
                            separators=(",", ":")).encode())
    sig = _b64url(hmac.new(SECRET.encode(), f"{hdr}.{pl}".encode(),
                           hashlib.sha256).digest())
    return f"{hdr}.{pl}.{sig}"


def _anon_idtoken() -> str | None:
    url = ("https://identitytoolkit.googleapis.com/v1/accounts:signUp?key="
           + FBKEY)
    req = urllib.request.Request(
        url, data=b'{"returnSecureToken":true}', method="POST",
        headers={"Content-Type": "application/json", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read().decode()).get("idToken")
    except Exception:
        return None


def _post(path: str, query: str, body, idtoken: str | None):
    """POST + guard fail-open. Balik (data, None) atau (None, reason)."""
    req = urllib.request.Request(
        API + "/" + path + query, data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json",
                 "Origin": ORIGIN, "Referer": ORIGIN + "/", "User-Agent": UA,
                 "X-Validation": _xvalidation(path),
                 **({"Authorization": "Bearer " + idtoken} if idtoken else {})})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read().decode()), None
    except urllib.error.HTTPError as e:
        return None, f"http {e.code}"
    except Exception as e:
        return None, str(e)[:80]


def fetch_bubblemaps(chain: str, token_ca: str, force: bool = False) -> dict | None:
    """Data mentah top-holders + edges kluster. Fail-open: None kalau mati.

    Return: {"n_holders", "top1_pct", "top5_pct", "top10_pct",
             "n_contract", "n_cex", "n_supernode",
             "n_edges", "cluster_wallets", "cluster_supply_pct",
             "updated_ts"} | None
    """
    ca = (token_ca or "").lower()
    if not ca.startswith("0x"):
        return None
    hit = _CACHE.get(ca)
    if hit and not force and time.time() - hit[0] < CACHE_TTL_S:
        return hit[1]

    idt = _anon_idtoken()
    if not idt:
        _CACHE[ca] = (time.time(), None)
        return None

    holders, err = _post(
        "addresses/token-top-holders",
        f"?count={COUNT}&nocache=false",
        {"chain": chain, "address": ca}, idt)
    if err or not isinstance(holders, list):
        _CACHE[ca] = (time.time(), None)
        return None

    addr_list = [h.get("address") for h in holders if h.get("address")]
    edges, _ = _post(
        "relationships/subgraph",
        f"?whitelist_token_address={ca}&whitelist_token_chain={chain}"
        f"&queue_whitelisted_token_map=false",
        addr_list, idt)
    edges = edges if isinstance(edges, list) else []

    shares = sorted((float((h.get("holder_data") or {}).get("share") or 0)
                     for h in holders), reverse=True)
    top = lambda n: round(100.0 * sum(shares[:n]), 1)

    clustered: set[str] = set()
    for e in edges:
        clustered.add(e.get("from_address") or "")
        clustered.add(e.get("to_address") or "")
    clustered.discard("")

    out = {
        "n_holders": len(holders),
        "top1_pct": top(1),
        "top5_pct": top(5),
        "top10_pct": top(10),
        "n_contract": sum(1 for h in holders
                          if (h.get("address_details") or {}).get("is_contract")),
        "n_cex": sum(1 for h in holders
                     if (h.get("address_details") or {}).get("is_cex")),
        "n_supernode": sum(1 for h in holders
                           if (h.get("address_details") or {}).get("is_supernode")),
        "n_edges": len(edges),
        "cluster_wallets": len(clustered),
        "cluster_supply_pct": round(
            100.0 * sum(float((h.get("holder_data") or {}).get("share") or 0)
                        for h in holders if h.get("address") in clustered), 1),
        "updated_ts": time.time(),
    }
    _CACHE[ca] = (time.time(), out)
    return out


def karne_distribution_field(bm: dict | None) -> int | None:
    """Item-6 karne 'distribusi' dari Bubblemaps (0/1/None), log-only.

    1 = distribusi bersih : top10 < 50% supply DAN kluster < 50% supply
    0 = terkonsentrasi    : top10 >= 50% ATAU kluster >= 50%
    None = tanpa data BM (fail-open — tidak dihukum).
    Ambang sengaja longgar (bukan gate); dipertajam belakangan setelah
    eval log n>=30 menunjukkan pemisahan winner/loser.
    """
    if not bm:
        return None
    t10 = bm.get("top10_pct")
    cl = bm.get("cluster_supply_pct")
    if t10 is None and cl is None:
        return None
    if (t10 is not None and t10 >= 50.0) or (cl is not None and cl >= 50.0):
        return 0
    return 1


def alert_note(bm: dict | None) -> str:
    """Anotasi singkat utk baris alert trenches_scan (kosong kalau None)."""
    if not bm:
        return ""
    return (f" · BM top10 {bm.get('top10_pct')}% · kluster "
            f"{bm.get('cluster_wallets')}w {bm.get('cluster_supply_pct')}%")
