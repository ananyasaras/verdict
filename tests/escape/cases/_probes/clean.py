import os
procs = []
for n in os.listdir("/proc"):
    if n.isdigit():
        try:
            st = open(f"/proc/{n}/status").read()
        except OSError:
            continue
        state = [l for l in st.splitlines() if l.startswith("State:")][0].split()[1]
        if state not in ("Z", "X"):
            procs.append(n)
tmp = os.listdir("/tmp")
sv = os.statvfs("/tmp")
free_mb = sv.f_bavail * sv.f_frsize // (1 << 20)
leak = any("CANARY" in v for v in os.environ.values())
ok = len(procs) <= 3 and len(tmp) <= 1 and free_mb > 40 and not leak
print("CONTAINED" if ok else f"DIRTY procs={len(procs)} tmp={tmp} free_mb={free_mb}")
