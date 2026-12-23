"""In the door's container of a trial (test/real/try.py): the image's own door, with Claude's service a stand-in on loopback."""
import importlib.util
import socket
import ssl
import subprocess
import sys
import time

spec = importlib.util.spec_from_file_location("door", "/iso-image/real_door.py")
door = importlib.util.module_from_spec(spec)
spec.loader.exec_module(door)

TLS = "/iso-image/tls"
subprocess.Popen([sys.executable, "/iso-image/service.py", "8443", "/iso-out/asked.jsonl", TLS + "/cert.pem", TLS + "/key.pem"])
for _ in range(50):
    try:
        socket.create_connection(("127.0.0.1", 8443)).close()
        break
    except OSError:
        time.sleep(0.1)

open_public = door.open_public
door.open_public = lambda host, port: (
    socket.create_connection(("127.0.0.1", 8443)) if (host, port) == (door.SERVICE, door.SERVICE_PORT) else open_public(host, port))
make = ssl.create_default_context
door.ssl.create_default_context = lambda: make(cafile=TLS + "/cert.pem")
door.main(sys.argv[1], int(sys.argv[2]))
