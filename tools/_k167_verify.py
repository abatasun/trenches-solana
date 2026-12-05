# -*- coding: utf-8 -*-
"""_k167_verify.py — verifikasi runtime K167: cfg flag + import module live."""
import sys

sys.path.insert(0, r"D:\bots\trenches-playbook-bot\src")
from regime.config import RegimeConfig
from regime import shadow_microtp as sm

cfg = RegimeConfig()
print("shadow_microtp_enabled =", cfg.shadow_microtp_enabled)
print("shadow_microtp_threshold_pct =", cfg.shadow_microtp_threshold_pct)
print("PATH =", sm.PATH)
print("observe_tick =", callable(sm.observe_tick), "| observe_close =", callable(sm.observe_close))

# smoke: tick tanpa menulis ke file asli (flag True tapi entry 0 -> False, fail-open)
r = sm.observe_tick(cfg, "0xsmoke", "S", "TEST", 1.0, 0.0)
print("smoke tick (entry=0, fail-open) ->", r)
