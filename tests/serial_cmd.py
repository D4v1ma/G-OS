#!/usr/bin/env python3
"""tests/serial_cmd.py SOCKET LOG 'command' [timeout] — run a command on a VM serial
console (a root debug shell, or a getty where root has no password) and print its output."""
import os, re, socket, sys, time, uuid

sock_path, log, cmd = sys.argv[1], sys.argv[2], sys.argv[3]
timeout = float(sys.argv[4]) if len(sys.argv) > 4 else 120
s = socket.socket(socket.AF_UNIX)
s.connect(sock_path)


def size():
    return os.path.getsize(log)


def wait_for(pattern, start, t):
    end = time.time() + t
    while time.time() < end:
        with open(log, "rb") as f:
            f.seek(start)
            data = f.read().decode(errors="replace")
        m = re.search(pattern, data)
        if m:
            return data, m
        time.sleep(0.5)
    return None, None


start = size()
s.send(b"\r")
data, m = wait_for(r"login:|# $|#\s*$", start, 20)
if data and "login:" in data:
    s.send(b"root\r")
    wait_for(r"#", start, 30)
    s.send(b"exec bash --norc\r")
    time.sleep(2)
tag = uuid.uuid4().hex[:8]
start = size()
s.send(f"stty cols 300 -echo; export SYSTEMD_COLORS=0 PAGER=cat; {cmd} 2>&1; echo __E{tag}__ $?\r".encode())
data, m = wait_for(rf"\n[^\n]*__E{tag}__ (\d+)", start, timeout)
if not m:
    print("[timeout]")
    sys.exit(1)
body = data[:m.start()].split(f"__E{tag}__ $?", 1)[-1]
print(re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\\]*(\x07|\\)|\r", "", body).strip("\n"))
