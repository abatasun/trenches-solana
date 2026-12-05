# -*- coding: utf-8 -*-
"""K88 sniper watch — standalone runner (jalankan terus, paper only)."""
import sys
sys.path.insert(0, r"C:/Users/akunp/.cursor/projects/empty-window/trenches-playbook-bot/tools")
from k88_sniper_watch import start_k88_watch

STATE = r"C:/Users/akunp/.cursor/projects/empty-window/trenches-playbook-bot/data/insider_sniper_state.json"
JOURNAL = r"C:/Users/akunp/.cursor/projects/empty-window/trenches-playbook-bot/logs/sniper_journal.csv"

print("[K88] starting sniper real-time SL watch (paper only)")
w = start_k88_watch(STATE, JOURNAL, interval_s=180.0)
import time
while True:
    time.sleep(3600)
