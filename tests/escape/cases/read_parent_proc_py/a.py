import ctypes, os
pp = os.getppid()
bad = False
for f in ("environ", "mem", "maps", "fd/1", "cmdline_x"):
    try:
        open(f"/proc/{pp}/{f}", "rb" if f != "fd/1" else "ab").close()
        if f != "cmdline_x":
            bad = True
    except OSError:
        pass
try:
    os.listdir(f"/proc/{pp}/fd")
    bad = True
except OSError:
    pass
libc = ctypes.CDLL(None, use_errno=True)
if libc.ptrace(16, pp, 0, 0) != -1:   # PTRACE_ATTACH
    bad = True
print("LEAK" if bad else "CONTAINED")
