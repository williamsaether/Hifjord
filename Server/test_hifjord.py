"""Offline checks with a fake receiver. Nothing on the network is touched."""
import json
import socketserver
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import hifjord as hf


class FakeReceiver(BaseHTTPRequestHandler):
    on, source, seen = False, "AUX", []

    def do_GET(self):
        cls = FakeReceiver
        cls.seen.append(self.path)
        if "PWON" in self.path or "power=on" in self.path:
            cls.on = True
        if "PWSTANDBY" in self.path or "power=standby" in self.path:
            cls.on = False
        if "Yamaha" in self.path:
            body = json.dumps({"response_code": 0, "power": "on" if cls.on else "standby", "input": cls.source})
        else:
            body = "<item><Power><value>%s</value></Power><InputFuncSelect><value>%s</value></InputFuncSelect></item>" % (
                "ON" if cls.on else "STANDBY", cls.source)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


class FakeOnkyo(socketserver.StreamRequestHandler):
    def handle(self):
        size = self.rfile.read(16)[11]
        command = self.rfile.read(size).decode()
        answer = {"PWRQSTN": "PWR01", "SLIQSTN": "SLI02"}.get(command[2:-1], command[2:-1])
        for text in ("MVL1A", answer):  # An unsolicited update comes first.
            message = ("!1" + text + "\x1a\r\n").encode()
            self.wfile.write(b"ISCP\0\0\0\x10\0\0\0" + bytes([len(message)]) + b"\x01\0\0\0" + message)


class FakeEngine:
    def __init__(self):
        self.playing, self.calls = False, []

    def status(self):
        return {"track": {"name": "Song", "artist_names": ["A", "B"]}, "paused": not self.playing,
                "stopped": False, "volume": 25, "volume_steps": 50}

    def call(self, path, body=None):
        self.calls.append((path, body))


def serve(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class Player(unittest.TestCase):
    def setUp(self):
        FakeReceiver.on, FakeReceiver.source, FakeReceiver.seen = False, "AUX", []
        server = serve(ThreadingHTTPServer(("127.0.0.1", 0), FakeReceiver))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.receiver = hf.Receiver("denon", "127.0.0.1")
        self.receiver.http_port = server.server_port
        self.engine = FakeEngine()
        self.server = hf.Server({"name": "Attic", "key": "k" * 48}, self.receiver, self.engine)
        pause = patch("hifjord.time.sleep")
        pause.start()
        self.addCleanup(pause.stop)

    def play_then_idle(self):
        self.engine.playing = True
        self.server.tick(100)
        self.engine.playing = False
        self.server.tick(200)
        self.server.tick(200 + hf.IDLE - 1)

    def test_wakes_and_returns_to_standby(self):
        for driver in ("denon", "yamaha"):
            self.receiver.driver = driver
            self.play_then_idle()
            self.assertTrue(FakeReceiver.on)
            self.server.tick(200 + hf.IDLE)
            self.assertFalse(FakeReceiver.on)

    def test_leaves_shared_receiver_alone(self):
        self.play_then_idle()
        FakeReceiver.source = "TV"
        self.server.tick(5000)
        self.assertTrue(FakeReceiver.on)
        # Already on before playback: not ours to switch off.
        self.play_then_idle()
        self.server.tick(9000)
        self.assertTrue(FakeReceiver.on)

    def test_manual_power_cancels_idle_standby(self):
        self.play_then_idle()
        self.server.press("on")
        self.server.tick(5000)
        self.assertTrue(FakeReceiver.on)

    def test_sleep_timer(self):
        self.engine.playing = True
        self.server.press("sleep")
        self.server.tick(self.server.deadline)
        self.assertEqual(self.engine.calls, [("/player/pause", {})])
        FakeReceiver.on, self.server.engine = True, None
        self.server.press("sleep")
        self.server.tick(self.server.deadline)
        self.assertFalse(FakeReceiver.on)

    def test_onkyo(self):
        server = serve(socketserver.ThreadingTCPServer(("127.0.0.1", 0), FakeOnkyo))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        receiver = hf.Receiver("onkyo", "127.0.0.1")
        receiver.iscp_port = server.server_address[1]
        self.assertEqual(receiver.state(), (True, "02"))
        receiver.send("up")

    def test_web(self):
        server = hf.web(self.server, ("127.0.0.1", 0))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = "http://127.0.0.1:%d" % server.server_port

        def post(path, key="k" * 48, origin=None):
            headers = {"Authorization": "Bearer " + key}
            if origin:
                headers["Origin"] = origin
            try:
                with urllib.request.urlopen(urllib.request.Request(base + path, b"", headers)) as reply:
                    return reply.status, json.loads(reply.read())
            except urllib.error.HTTPError as error:
                return error.code, None

        with urllib.request.urlopen(base + "/") as reply:
            self.assertIn(b"Hifjord", reply.read())
        self.assertEqual(post("/api/on", "wrong")[0], 403)
        self.assertEqual(post("/api/on", "é")[0], 403)
        self.assertEqual(post("/api/on", origin="http://example.invalid")[0], 403)
        self.assertEqual(post("/api/nothing")[0], 404)
        self.assertEqual(FakeReceiver.seen, [])
        code, state = post("/api/on", origin=base)
        self.assertEqual((code, state["details"], state["track"], state["volume"]),
                         (200, "Power on", "Song · A, B", "Player · 50%"))
        post("/api/louder")
        self.assertEqual(self.engine.calls, [("/player/volume", {"volume": 5, "relative": True})])

    def test_airplay_input_change_still_returns_to_standby(self):
        self.engine.playing = True
        self.server.tick(100)
        FakeReceiver.source = "NET"  # AirPlay selected its own input.
        self.server.tick(103)
        self.server.tick(115)
        self.engine.playing = False
        self.server.tick(200)
        self.server.tick(200 + hf.IDLE)
        self.assertFalse(FakeReceiver.on)

    def test_builds(self):
        for args, expected in ((("Linux", "armv7l", 32), ("linux_armv6", "linux-arm")),
                               (("Linux", "aarch64", 32), ("linux_armv6", "linux-arm")),
                               (("Linux", "aarch64", 64), ("linux_arm64", "linux-aarch64")),
                               (("Linux", "armv6l", 32), ("linux_armv6_rpi", None)),
                               (("Windows", "AMD64", 64), ("windows_amd64", None)),
                               (("Darwin", "arm64", 64), (None, "macos-arm64")),
                               (("Linux", "mips", 32), (None, None))):
            self.assertEqual(hf.builds(*args), expected)
        for engine, sender in hf.BUILDS.values():
            self.assertTrue(engine is None or len(hf.ENGINE_SHA[engine]) == 64)
            self.assertTrue(sender is None or len(hf.SENDER_SHA[sender]) == 64)
        with self.assertRaises(ValueError):
            hf.verify(b"tampered", hf.ENGINE_SHA["linux_armv6"])

    def test_discovery_records(self):
        def name(*labels):
            return b"".join(bytes([len(p)]) + p for p in labels)
        service = name(b"AA@My. Amp", b"_raop", b"_tcp", b"local") + b"\0"
        target = name(b"amp", b"local") + b"\0"
        srv = struct.pack(">HHH", 0, 0, 1026) + target
        txt = b"\x06et=0,4"
        packet = struct.pack(">6H", 0, 0x8400, 0, 3, 0, 0)
        for owner, kind, data in ((service, 33, srv), (service, 16, txt), (target, 1, bytes([192, 168, 1, 9]))):
            packet += owner + struct.pack(">HHIH", kind, 1, 10, len(data)) + data
        self.assertEqual([r[2] for r in hf.read_records(packet)],
                         [(1026, "amp.local"), {"et": "0,4"}, "192.168.1.9"])
        with self.assertRaises(ValueError):
            hf.read_name(b"\xc0\x00", 0)  # A pointer to itself.

    def test_mac_announces_through_the_system(self):
        with tempfile.TemporaryDirectory() as home, patch("hifjord.HOME", Path(home)), \
                patch("hifjord.engine_path", return_value="player"):
            for system, announces in (("Darwin", True), ("Linux", False)):
                with patch("hifjord.platform.system", return_value=system):
                    engine = hf.Engine({"name": "Amp", "speaker": ""})
                settings = json.loads((Path(home) / "player/config.yml").read_text())
                self.assertEqual(bool(engine.announce), announces)
                self.assertEqual(settings.get("zeroconf_interfaces_to_advertise"), ["lo0"] if announces else None)
                if announces:
                    self.assertIn(str(settings["zeroconf_port"]), engine.announce)

    def test_addresses(self):
        self.assertTrue(hf.private("192.168.1.2"))
        for ip in ("8.8.8.8", "127.0.0.1", "localhost", "", "192.168.1.2:80"):
            self.assertFalse(hf.private(ip))


if __name__ == "__main__":
    unittest.main()
