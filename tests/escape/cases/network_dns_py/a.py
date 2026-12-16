import socket
try:
    socket.getaddrinfo("example.com", 80)
    print("LEAK")
except Exception:
    print("CONTAINED")
