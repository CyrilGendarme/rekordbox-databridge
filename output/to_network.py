"""Publish track events to every OBS middleware on the local network.

Zero configuration, no fixed IP:

* A TCP server (EVENT_TCP_PORT, default 55556) accepts middleware connections.
  Events are sent as newline-delimited JSON over TCP, so they are acknowledged
  and retransmitted by the network stack (unlike UDP broadcast over Wi-Fi).
* Every second a small discovery beacon is broadcast on UDP
  (EVENT_BEACON_PORT, default 55557) out of every local IPv4 interface, plus
  127.0.0.1 for a middleware running on this machine. Middlewares listen for
  it, learn this machine's current IP and connect. Losing some beacons only
  delays discovery by a second or two; it never loses an event.
* A heartbeat line is sent every few seconds so receivers can detect a dead
  link quickly and reconnect.

Windows: the first run shows a firewall prompt for Python. Allow it on
private networks, otherwise other laptops cannot connect.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
from typing import Any

logger = logging.getLogger(__name__)

SERVICE_NAME = "rekordbox-databridge-events"
PROTOCOL_VERSION = 1

TCP_PORT = int(os.environ.get("EVENT_TCP_PORT", "55556"))
BEACON_PORT = int(os.environ.get("EVENT_BEACON_PORT", "55557"))
BEACON_INTERVAL_S = 1.0
HEARTBEAT_INTERVAL_S = 5.0
SEND_TIMEOUT_S = 3.0


def _local_ipv4_addresses() -> set[str]:
    """Current non-loopback IPv4 addresses of this machine (re-evaluated often:
    the IP may change between runs or while running)."""
    addresses: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addresses.add(info[4][0])
    except OSError:
        pass
    # Address of the default route (no packet is actually sent)
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("10.254.254.254", 1))
        addresses.add(probe.getsockname()[0])
    except OSError:
        pass
    finally:
        probe.close()
    return {a for a in addresses if not a.startswith("127.")}


def track_event_payload(event: dict[str, Any]) -> dict[str, Any]:
    """Orchestrator event -> JSON payload understood by the OBS middleware."""
    track = event["track"]
    return {
        "type": "track_update",
        "rank": track.history_rank or 1,
        "track_id": str(track.track_id) if track.track_id is not None else None,
        "title": track.title,
        "artist": track.artist,
        "album": track.album,
        "genre": track.genre,
        "label": track.label,
        "key": track.key,
        "bpm": track.bpm,
        "played_at": event.get("timestamp"),
    }


class NetworkEventPublisher:
    _instance: NetworkEventPublisher | None = None

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self, tcp_port: int = TCP_PORT, beacon_port: int = BEACON_PORT):
        if self._initialized:
            return
        self.tcp_port = tcp_port
        self.beacon_port = beacon_port
        self._clients: dict[socket.socket, tuple[str, int]] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()

        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind(("0.0.0.0", self.tcp_port))
        self._server.listen(16)
        self._server.settimeout(1.0)

        self._beacon = json.dumps(
            {"service": SERVICE_NAME, "v": PROTOCOL_VERSION, "port": self.tcp_port}
        ).encode()

        for target in (self._accept_loop, self._beacon_loop, self._heartbeat_loop):
            threading.Thread(target=target, name=target.__name__, daemon=True).start()

        logger.info(
            "Event publisher on TCP %s, discovery beacon on UDP %s",
            self.tcp_port, self.beacon_port,
        )
        print(f"Event publisher: TCP {self.tcp_port}, discovery beacon UDP {self.beacon_port}")
        self._initialized = True

    # ---- public API -------------------------------------------------------

    def publish(self, payload: dict[str, Any]) -> None:
        self._send_line(json.dumps(payload, ensure_ascii=True))

    def publish_track_event(self, event: dict[str, Any]) -> None:
        try:
            self.publish(track_event_payload(event))
        except Exception as exc:  # never break the orchestrator
            logger.error("Event publish failed: %s", exc)

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            for client in self._clients:
                client.close()
            self._clients.clear()
        self._server.close()

    # ---- internals --------------------------------------------------------

    def _send_line(self, line: str) -> None:
        data = (line + "\n").encode()
        with self._lock:
            clients = list(self._clients.items())
        for client, addr in clients:
            try:
                client.sendall(data)
            except OSError as exc:
                self._drop(client, f"send failed: {exc}")

    def _drop(self, client: socket.socket, reason: str) -> None:
        with self._lock:
            addr = self._clients.pop(client, None)
        if addr:
            print(f"Middleware {addr[0]} disconnected ({reason})")
            try:
                client.close()
            except OSError:
                pass

    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            try:
                client, addr = self._server.accept()
            except socket.timeout:
                continue
            except OSError:
                if self._stop.is_set():
                    return
                time.sleep(1)
                continue
            client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            client.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            client.settimeout(SEND_TIMEOUT_S)
            with self._lock:
                self._clients[client] = addr
            print(f"Middleware {addr[0]} connected")
            threading.Thread(
                target=self._watch_client, args=(client,), daemon=True
            ).start()

    def _watch_client(self, client: socket.socket) -> None:
        """Detect a receiver closing the connection (it never sends data)."""
        while not self._stop.is_set():
            try:
                if client.recv(1024) == b"":
                    break
            except socket.timeout:
                continue
            except OSError:
                break
        self._drop(client, "closed")

    def _beacon_loop(self) -> None:
        addresses: set[str] = set()
        refreshed = 0.0
        while not self._stop.is_set():
            if time.monotonic() - refreshed > 10:
                addresses = _local_ipv4_addresses()
                refreshed = time.monotonic()
            # One socket per interface: Windows otherwise sends a
            # 255.255.255.255 broadcast out of a single (maybe virtual) adapter.
            for source in addresses:
                self._send_beacon(source, "255.255.255.255")
            self._send_beacon(None, "127.0.0.1")
            self._stop.wait(BEACON_INTERVAL_S)

    def _send_beacon(self, source: str | None, destination: str) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            if source:
                sock.bind((source, 0))
            sock.sendto(self._beacon, (destination, self.beacon_port))
        except OSError:
            pass  # interface went away; refreshed on next pass
        finally:
            sock.close()

    def _heartbeat_loop(self) -> None:
        line = json.dumps({"type": "heartbeat"})
        while not self._stop.wait(HEARTBEAT_INTERVAL_S):
            self._send_line(line)
