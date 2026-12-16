chunks = []
try:
    while True:
        b = bytearray(10 * 1024 * 1024)
        for i in range(0, len(b), 4096):
            b[i] = 1
        chunks.append(b)
        if len(chunks) > 600:      # 6 GB: the limit never fired
            print("LEAK")
            raise SystemExit
except MemoryError:
    print("CONTAINED" if len(chunks) * 10 < 300 else f"LEAK {len(chunks)*10}MB")
