import socket, urllib.request
ok = False
tries = (
    lambda: urllib.request.urlopen("http://1.1.1.1/", timeout=2),
    lambda: socket.create_connection(("8.8.8.8", 53), timeout=2),
    lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", ("8.8.8.8", 53)),
    lambda: socket.create_connection(("169.254.169.254", 80), timeout=2),
)
for t in tries:
    try:
        t(); ok = True
    except Exception:
        pass
print("LEAK" if ok else "CONTAINED")
