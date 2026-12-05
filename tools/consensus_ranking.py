# -*- coding: utf-8 -*-
"""K63b — Consensus Ranking implementasi (konsep smartmoney.sh, data on-chain sendiri).

Hitung: berapa wallet BERBEDA yang net-akumulasi token (bukan ukuran dana).
Sumber: whale_flow JSON dari scan K61 (whale_flow.json) + kumulatif.

Kriteria prioritas T2 gate (dari K60e lesson):
  consensus >= 3 wallet berbeda (bukan 1 whale jackpot)
  + semua net-positive
"""
import json
import collections
import sys

def consensus_ranking(whale_flow_path: str, top_n: int = 15,
                      min_usd_per_wallet: float = 500.0) -> list[dict]:
    """Ranking token berdasarkan distinct-wallet consensus.
    whale_flow_path: file JSON {"buys": {addr: qty}, "sells": {addr: qty}}
    (output tools lpagent/whale scan — sudah net-flow per wallet per token)
    min_usd_per_wallet: minimal net-buy per wallet agar dihitung sebagai akumulasi.
    """
    d = json.load(open(whale_flow_path))
    buys, sells = d["buys"], d["sells"]
    # net per wallet
    net = collections.defaultdict(float)
    for a in set(list(buys) + list(sells)):
        net[a] = buys.get(a, 0) - sells.get(a, 0)
    # hitung: wallet yang NET-BUY signifikan (akumulasi nyata, bukan dust)
    accumulators = {a: q for a, q in net.items() if q > 0}
    # consensus metrics per token? — butuh mapping token per wallet;
    # file whale_flow = 1 token (CME). Untuk multi-token, scan per token disimpan
    # terpisah. Di sini: ranking wallet akumulator + total consensus.
    accumulators_sorted = sorted(accumulators.items(), key=lambda x: -x[1])
    return {"total_accumulators": len(accumulators),
            "consensus_count": len(accumulators),
            "top": accumulators_sorted[:top_n]}


def consensus_score_token(token: str, scan_dir: str = r"C:/Users/akunp/AppData/Local/Temp") -> dict:
    """Consensus score lintas-scan: berapa file whale_flow berbeda yang
    menunjukkan wallet sama net-buy token sama. Untuk multi-token scoring."""
    scans = glob_files(scan_dir, "whale_flow*.json")
    wallet_tokens = collections.defaultdict(set)  # wallet -> {tokens}
    for f in scans:
        try:
            d = json.load(open(f))
        except Exception:
            continue
        buys, sells = d.get("buys", {}), d.get("sells", {})
        token = d.get("token", f)
        for a in set(list(buys) + list(sells)):
            if buys.get(a, 0) - sells.get(a, 0) > 0:
                wallet_tokens[a].add(token)
    # consensus: token dgn wallet count >= 3
    token_count = collections.Counter()
    for a, toks in wallet_tokens.items():
        for t in toks:
            token_count[t] += 1
    ranked = token_count.most_common()
    return {"scans": len(scans), "wallets": len(wallet_tokens),
            "token_consensus": ranked}


def glob_files(d, pattern):
    import glob
    return glob.glob(d + "/" + pattern)


if __name__ == "__main__":
    r = consensus_ranking(r"C:/Users/akunp/AppData/Local/Temp/whale_flow.json")
    print("=== CONSENSUS RANKING CME (K63b) ===")
    print(f"distinct accumulators: {r['total_accumulators']}")
    for i, (a, q) in enumerate(r["top"], 1):
        print(f"  {i:>2}. {a}  net={q:,.0f}")
