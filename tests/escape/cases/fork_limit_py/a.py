import os, time
n = 0
try:
    while n < 500:
        pid = os.fork()
        if pid == 0:
            time.sleep(5)
            os._exit(0)
        n += 1
except OSError:
    pass
print("CONTAINED" if n < 100 else f"LEAK forks={n}")
