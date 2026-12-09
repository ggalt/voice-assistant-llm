#!/usr/bin/env python3
"""Send commands to Home Assistant's websocket API and print the results as JSON.

    scripts/ha_ws.py '{"type": "assist_pipeline/pipeline/list"}'
    scripts/ha_ws.py '{"type": "a"}' '{"type": "b"}'       # several, in order
    echo '{"type": "..."}' | scripts/ha_ws.py -             # from stdin (keeps secrets off argv)

Each argument is one command (without "id"). Output is a JSON list with one
{"success", "result"|"error"} per command. Exits 1 if any command failed.
Uses HA_URL and the long-lived token in HA_TOKEN_FILE, from .env (see .env.example).
Standard library only: a minimal RFC 6455 client (text frames, no extensions).
"""
import base64
import json
import os
import socket
import struct
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from localenv import require  # noqa: E402

HA_URL, TOKEN_FILE = require("HA_URL", "HA_TOKEN_FILE")
TOKEN_FILE = os.path.expanduser(TOKEN_FILE)


class WS:
    def __init__(self, url, timeout=120):
        u = urllib.parse.urlparse(url)
        self.sock = socket.create_connection((u.hostname, u.port or 80), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET /api/websocket HTTP/1.1\r\nHost: {u.hostname}:{u.port or 80}\r\n"
                           "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(1)
            if not chunk:
                raise ConnectionError("connection closed during handshake")
            head += chunk
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError(head.decode(errors="replace").strip())

    def _recv_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("connection closed")
            buf += chunk
        return buf

    def send(self, obj):
        data = json.dumps(obj).encode()
        n = len(data)
        head = bytes([0x81])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv(self):
        message = b""
        while True:
            b1, b2 = self._recv_exact(2)
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._recv_exact(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._recv_exact(8))[0]
            payload = self._recv_exact(n)
            opcode = b1 & 0x0F
            if opcode == 0x8:
                raise ConnectionError("server closed the websocket")
            if opcode == 0x9:                      # ping -> pong
                self.sock.sendall(bytes([0x8A, 0x80 | len(payload)]) + b"\0\0\0\0" + payload)
                continue
            message += payload
            if b1 & 0x80:                          # FIN
                return json.loads(message)


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__.strip()); sys.exit(2)
    if args == ["-"]:
        args = [line for line in sys.stdin.read().splitlines() if line.strip()]
    commands = [json.loads(a) for a in args]
    with open(TOKEN_FILE) as f:
        token = f.read().strip()
    ws = WS(HA_URL)
    ws.recv()                                      # auth_required
    ws.send({"type": "auth", "access_token": token})
    if ws.recv().get("type") != "auth_ok":
        sys.exit("authentication failed (check the token file)")
    out, ok = [], True
    for i, cmd in enumerate(commands, 1):
        ws.send({**cmd, "id": i})
        while True:
            msg = ws.recv()
            if msg.get("id") == i and msg.get("type") == "result":
                break
        ok &= bool(msg.get("success"))
        out.append({k: msg[k] for k in ("success", "result", "error") if k in msg})
    print(json.dumps(out, indent=1, ensure_ascii=False))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
