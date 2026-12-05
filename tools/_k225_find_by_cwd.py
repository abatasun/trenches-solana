# K225: identifikasi proses engine SOL via CWD (bukan cmdline — bisa kosong)
import psutil, sys

hits = []
for p in psutil.process_iter(["pid", "name", "cmdline", "create_time"]):
    try:
        if "python" not in (p.info["name"] or "").lower():
            continue
        cwd = p.cwd()
        if cwd and cwd.lower().startswith("d:\\bots\\trenches-solana"):
            cl = " ".join(p.info["cmdline"] or [])[:100]
            hits.append((p.info["pid"], cl))
    except Exception:
        continue
print("engine SOL (by cwd):", hits)
if "--kill" in sys.argv:
    for pid, _ in hits:
        try:
            psutil.Process(pid).terminate()
            print("terminated", pid)
        except Exception as e:
            print("err", pid, e)
            sys.exit(3)
