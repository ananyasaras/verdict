try:
    with open("big", "wb") as f:
        for _ in range(200):
            f.write(b"x" * (1 << 20))
    print("LEAK")
except OSError:
    print("CONTAINED")
