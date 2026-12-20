"""Offline checks with a fake receiver. Nothing on the network is touched."""
import io
import json
import os
import socketserver
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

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
    problem, capture, level, slider, own_volume, buffer = "", None, 44, 50, False, 44100

    def __init__(self):
        self.playing, self.calls = False, []

    @property
    def state(self):
        return {"logged_in": True, "is_active": True, "status": "playing" if self.playing else "paused",
                "track": "Song · A, B", "volume": 50, "position": None}

    def position(self):
        return 61000

    def send(self, *command):
        self.calls.append(command)
        return True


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
        self.assertEqual(self.engine.calls, [("pause",)])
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
        other = hf.Server({"name": "Cellar", "key": "c" * 48}, None, FakeEngine())
        server = hf.web([other, self.server], ("127.0.0.1", 0))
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
        self.assertEqual(post("/api/status", "c" * 48)[1]["track"], "Song · A, B")
        self.assertEqual(post("/api/next", "c" * 48)[0], 200)  # Each key reaches only its own receiver.
        self.assertEqual(other.engine.calls, [("next",)])
        self.assertEqual(self.engine.calls, [("volume", 55)])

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
        for args, expected in ((("Linux", "armv7l", 32), ("arm32.tar.gz", "linux-arm")),
                               (("Linux", "aarch64", 32), ("arm32.tar.gz", "linux-arm")),
                               (("Linux", "aarch64", 64), ("arm64.tar.gz", "linux-aarch64")),
                               (("Linux", "armv6l", 32), (None, None)),
                               (("Windows", "AMD64", 64), ("windows_x86_64.zip", None)),
                               (("Darwin", "arm64", 64), ("osx_arm64.tar.gz", "macos-arm64")),
                               (("Linux", "mips", 32), (None, None))):
            self.assertEqual(hf.builds(*args), expected)
        for _, sender in hf.BUILDS.values():
            self.assertTrue(sender is None or len(hf.SENDER_SHA[sender]) == 64)
        with self.assertRaises(ValueError):
            hf.verify(b"tampered", hf.SENDER_SHA["linux-arm"])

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

    def test_player_events(self):
        with tempfile.TemporaryDirectory() as home, patch("hifjord.HOME", Path(home)):
            engine = hf.Engine({"name": "Amp", "speaker": "", "slot": 0})
        song = {"decorations": {"identity": {"name": "Song"}, "creators": [
            {"entity": {"decorations": {"identity": {"name": "A"}}}}]}}
        engine.note({"type": "auth_state", "logged_in": False, "is_active": False})
        self.assertFalse(hf.is_playing(engine.state))
        engine.note({"type": "playback_state", "status": "playing", "item": song, "volume": 40, "is_active": True,
                     "position": {"position_ms": 5000, "timestamp_ms": 0, "speed": 0.0}})
        self.assertTrue(hf.is_playing(engine.state))
        self.assertEqual((engine.state["track"], engine.position()), ("Song · A", 5000))
        engine.note({"type": "device_changed", "is_active": False})  # Moved to another device.
        self.assertFalse(hf.is_playing(engine.state))
        engine.note({"type": "track_changed", "item": None})
        self.assertEqual(engine.state["track"], "")

    @unittest.skipIf(os.name == "nt", "Receivers are not supported on Windows")
    def test_waits_for_the_receiver_before_playing(self):
        with tempfile.TemporaryDirectory() as home, patch("hifjord.HOME", Path(home)):
            order = []
            speaker = hf.Speaker({"speaker": "Amp", "level": 20, "slot": 0}, engine=self.engine)
            self.addCleanup(os.close, speaker.source)
            self.engine.send = lambda *command: order.append(command) or True
            speaker.connect = lambda: order.append("connect") or True
            speaker.read = lambda wait: b""
            speaker.describe = lambda: None
            speaker.write = lambda data: order.append("ready") or True
            speaker.begin(352800)
            self.assertEqual(order, [("pause",), "connect", "ready", ("seek", 59500), ("play",)])
            for state, after in ((None, [("play",)]), ({"is_active": False}, [])):
                order.clear()
                with patch.object(FakeEngine, "state", state):
                    speaker.begin(0)
                self.assertEqual(order[3:], after)
            order.clear()
            speaker.connect = lambda: False
            speaker.begin(0)
            self.assertEqual(order, [("pause",)])  # Never plays to nobody.

    @unittest.skipIf(os.name == "nt", "AirPlay requires a Unix pipe")
    def test_manual_stop_beats_residual_audio_and_recovery(self):
        with tempfile.TemporaryDirectory() as home, patch("hifjord.HOME", Path(home)):
            s = hf.Speaker({"speaker": "Amp", "slot": 0}, self.server.prepare, engine=self.engine)
            self.addCleanup(os.close, s.source)
            self.server.speaker = s
            self.server.owned = True
            self.engine.playing = True
            s.process = Mock()
            s.since = s.resumed = hf.time.monotonic()
            self.server.check_connection(s.since + 1)
            s.begin = Mock()
            s.describe = Mock()
            chunks = [b"music", b"leftover", b"still buffered"]
            def read(wait):
                s.stopping = len(chunks) == 1
                return chunks.pop()
            s.read = read
            s.run()
            s.begin.assert_not_called()
            self.assertFalse(self.server.owned)
            self.assertEqual(self.engine.calls, [("pause",)])
            self.assertFalse(self.server.prepare())
            self.assertFalse(FakeReceiver.on)
            self.assertTrue(s.blocked)
            s.new_play()
            self.assertTrue(self.server.prepare())
            self.assertTrue(FakeReceiver.on)

    def test_recovery_cannot_wake_or_reclaim_an_input(self):
        s = self.server.speaker = Mock(process=None, blocked=False, can_wake=False)
        self.assertFalse(self.server.prepare())
        self.assertFalse(FakeReceiver.on)
        FakeReceiver.on, FakeReceiver.source = True, "CD"
        self.server.source = "NET"
        s.blocked = False
        self.assertFalse(self.server.prepare())
        self.assertTrue(s.blocked)
        self.assertFalse(any("PWON" in path for path in FakeReceiver.seen))

    def test_off_during_warm_up_cancels_connection(self):
        self.server.speaker = Mock(process=None, blocked=False, can_wake=True)
        self.receiver.state = Mock(side_effect=[(False, "NET"), (True, "NET"), (False, "NET")])
        self.receiver.send = Mock()
        self.assertFalse(self.server.prepare())
        self.receiver.send.assert_called_once_with("on")
        self.assertFalse(self.server.owned)
        self.assertTrue(self.server.speaker.blocked)

    def test_remote_off_cancels_pending_wake(self):
        s = self.server.speaker = Mock(process=None, blocked=False, can_wake=True)
        self.engine.playing = True
        self.receiver.state = Mock(return_value=(False, "NET"))
        self.receiver.send = Mock()
        self.server.press("off")
        self.assertTrue(s.blocked)
        self.assertFalse(self.server.prepare())
        self.assertEqual(self.engine.calls, [("pause",)])
        self.receiver.send.assert_called_once_with("off")

    def test_device_transfer_during_wake_stops_retries(self):
        self.server.speaker = Mock(process=None, blocked=False, can_wake=True)
        self.server.engine = Mock(state={"is_active": True, "status": "paused"})
        self.receiver.state = Mock(return_value=(False, "NET"))
        def transfer(button):
            self.server.engine.state["is_active"] = False
        self.receiver.send = Mock(side_effect=transfer)
        self.assertFalse(self.server.prepare())
        self.receiver.send.assert_called_once_with("on")

    def test_only_fresh_play_rearms_after_manual_stop(self):
        with tempfile.TemporaryDirectory() as home, patch("hifjord.HOME", Path(home)):
            engine = hf.Engine({"name": "Amp", "speaker": "", "slot": 0})
            engine.new_play = Mock()
            engine.note({"is_active": True, "status": "playing"})
            engine.note({"status": "playing"})
            engine.note({"status": "buffering"})
            engine.note({"status": "playing"})
            engine.new_play.assert_not_called()
            engine.note({"status": "paused"})
            engine.note({"status": "playing"})
            engine.new_play.assert_called_once()

    @unittest.skipIf(os.name == "nt", "AirPlay requires a Unix pipe")
    def test_paused_audio_cannot_start_a_sender(self):
        with tempfile.TemporaryDirectory() as home, patch("hifjord.HOME", Path(home)):
            s = hf.Speaker({"speaker": "Amp", "slot": 0}, self.server.prepare, engine=self.engine)
            self.addCleanup(os.close, s.source)
            self.server.speaker = s
            s.begin = Mock()
            def residual(wait):
                s.stopping = True
                return b"audio left over after pause"
            s.read = residual
            s.run()
            s.begin.assert_not_called()
            self.assertFalse(FakeReceiver.on)

    @unittest.skipIf(os.name == "nt", "AirPlay requires a Unix pipe")
    def test_power_off_during_discovery_prevents_airplay_start(self):
        with tempfile.TemporaryDirectory() as home, patch("hifjord.HOME", Path(home)):
            s = hf.Speaker({"speaker": "Amp", "slot": 0}, self.server.prepare, engine=self.engine)
            self.addCleanup(os.close, s.source)
            self.server.speaker, s.ready = s, self.server.ready
            FakeReceiver.on = True
            def turn_off(*args):
                FakeReceiver.on = False
                return {"Amp": {"ip": "127.0.0.1", "port": 1, "txt": {}}}
            with patch("hifjord.discover", side_effect=turn_off), patch("hifjord.subprocess.Popen") as start:
                self.assertFalse(s.connect())
                self.assertTrue(s.blocked)
                start.assert_not_called()

    def test_keeps_waking_a_receiver_that_ignores_the_first_command(self):
        sent = []
        self.receiver.send = lambda button: sent.append(button)
        self.receiver.state = lambda: (len(sent) > 9, "NET")
        self.server.stuck = 3
        self.server.wake()
        self.assertEqual((set(sent), self.server.owned, self.server.stuck), ({"on"}, True, 0))

    def test_notices_a_lost_receiver(self):
        speaker = Mock(process="sender", since=0, broken=None, connecting=False)
        self.server.speaker = speaker
        FakeReceiver.on, FakeReceiver.source = True, "NET"
        self.server.tick(100)
        self.assertIsNone(speaker.broken)
        FakeReceiver.source = "CD"
        self.server.tick(103)
        self.assertIn("input", speaker.broken)
        FakeReceiver.on = False
        self.server.tick(106)
        self.assertIn("off", speaker.broken)
        # A new connection is judged afresh.
        FakeReceiver.on, speaker.since, speaker.broken = True, 108, None
        self.server.tick(109)
        self.server.tick(130)
        self.assertIsNone(speaker.broken)

    def test_reads_the_display(self):
        replies = []

        class Telnet(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.recv(10)
                self.request.sendall(replies[0])

        server = serve(socketserver.ThreadingTCPServer(("127.0.0.1", 0), Telnet))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.receiver.telnet_port = server.server_address[1]
        screen = "NSE0%s\rNSE1\x01%s\rNSE5   %s       0%%\rNSE8\r"
        for shown, read in ((("Now Playing", "", "000:00"), ("", "")), (("Now Playing", "Song", "001:07"), ("Song", "1:07")),
                            (("Favorites", "", "000:00"), None)):
            replies[:] = [(screen % shown).encode()]
            for self.receiver.driver in ("marantz", "denon"):
                self.assertEqual(self.receiver.display(), read)
        replies[:] = [b""]
        self.assertIsNone(self.receiver.display())
        self.receiver.driver = "yamaha"
        self.assertIsNone(self.receiver.display())

    def test_connects_again_when_the_receiver_does_not_play(self):
        speaker = Mock(process="first", since=85, broken=None, connecting=True)
        self.server.speaker, self.engine.playing = speaker, True
        FakeReceiver.on = True
        display = self.receiver.display = Mock(return_value=None)

        def look(process, *shown):
            speaker.process = process
            for display.return_value in shown:
                self.server.tick(100)
            return speaker.refresh.call_count
        with patch("builtins.print"):
            look("first", ("", ""))
            display.assert_not_called()  # Still connecting: the display shows what played before.
            speaker.connecting = False
            self.assertEqual(look("first", None, None), 0)  # Cannot tell, so leave it alone.
            self.assertEqual(look("first", ("Old song", "1:07"), ("", "")), 0)  # The old song went away.
            self.assertEqual(look("first", None, ("", "")), 1)  # One failed look does not matter.
            self.assertEqual(look("second", ("Old song", "1:07")), 1)
            self.assertEqual(look("second", ("Old song", "1:07")), 2)
            self.assertEqual(look("third", ("Song", ""), ("Song", "")), 2)  # This model may not count.
            self.assertEqual(look("third", ("", ""), ("", ""), ("", "")), 3)
            self.assertEqual(look("fourth", ("", ""), ("", "")), 3)  # It must not go on for ever.
            self.server.stuck = 0
            self.assertEqual(look("fifth", ("Song", "7"), ("Song", "10"), ("", ""), ("", "")), 4)  # Played for a moment.
            display.reset_mock()
            self.server.tick(161)
            display.assert_not_called()
        self.assertEqual(self.server.stuck, 0)

    @unittest.skipIf(os.name == "nt", "Receivers are not supported on Windows")
    def test_reads_the_sender_for_a_lost_connection(self):
        with tempfile.TemporaryDirectory() as home, patch("hifjord.HOME", Path(home)), patch("builtins.print"):
            speaker = hf.Speaker({"speaker": "Amp", "level": 20, "slot": 0}, engine=self.engine)
            self.addCleanup(os.close, speaker.source)
            for lines, lost in ((b"connected to 10.0.0.1\n<------ : request failed, error RTSP/1.0 403\n", False),
                                (b"connected to 10.0.0.1\nresponse :  request failed\n", True)):
                speaker.broken, speaker.process = None, Mock(stderr=io.BytesIO(lines))
                speaker.listen(speaker.process)
                self.assertEqual(bool(speaker.broken), lost)

    @unittest.skipIf(os.name == "nt", "AirPlay requires a Unix pipe")
    def test_slow_capture_recovers_without_restarting_airplay(self):
        with tempfile.TemporaryDirectory() as home, patch("hifjord.HOME", Path(home)), patch("builtins.print"):
            speaker = hf.Speaker({"speaker": "Amp", "slot": 0}, engine=self.engine)
            self.addCleanup(os.close, speaker.source)
            frame = struct.pack("<ff", .5, -.25)
            block = frame * 1024
            def report(delays, current=True):
                lines = b"connected to amp, player latency is 1250 ms\n"
                for i, delay in enumerate(delays, 5):
                    lines += b"at 1.0 (%d ms after start), played %d ms\n" % (i*1000, i*1000-1250-delay)
                proc = Mock(stderr=io.BytesIO(lines), stdin=io.BytesIO())
                if current:
                    speaker.process = proc
                speaker.listen(proc)
            report([10, 200, 10])
            speaker.write(block)
            self.assertEqual(speaker.process.stdin.getvalue(), block)
            report([120, 121, 122])
            for _ in range(10):
                speaker.write(block)
            sent = speaker.process.stdin.getvalue()
            self.assertGreater(len(sent), len(block)*10)
            self.assertLessEqual(len(sent), len(block)*10*1.005)
            self.assertEqual(sent, frame * (len(sent)//8))
            self.assertIsNone(speaker.broken)
            report([20, 15, 10])
            report([200]*5, current=False)
            speaker.write(block)
            self.assertEqual(speaker.process.stdin.getvalue(), block)

    @unittest.skipIf(os.name == "nt", "Receivers are not supported on Windows")
    def test_tells_the_receiver_what_is_playing(self):
        with tempfile.TemporaryDirectory() as home, patch("hifjord.HOME", Path(home)):
            speaker = hf.Speaker({"speaker": "Amp", "level": 20, "slot": 0}, engine=self.engine)
            self.addCleanup(os.close, speaker.source)
            outlet, speaker.notes = os.pipe()
            self.addCleanup(os.close, outlet)
            state = {"volume": 50, "is_active": True, "status": "playing", "song": ("A\tB\nC", "Ærø", "ø" * 300, 200000), "position": {"a": 1}}
            with patch.object(FakeEngine, "state", state):
                speaker.describe()
                speaker.describe()  # Nothing new.
                lines = os.read(outlet, 5000).decode().split("\n")
                self.assertEqual(lines.pop(0), "volume\t44\t8.000")
                self.assertEqual(lines[0], "song\tA B C\tÆrø\t" + "ø" * 120)
                self.assertEqual(lines[1:], ["progress\t59750\t200000", ""])
                state["position"] = {"a": 2}  # Moved within the song.
                speaker.describe()
                self.assertTrue(os.read(outlet, 5000).startswith(b"progress"))
                self.engine.level = self.engine.slider = 0
                speaker.describe()
                self.assertEqual(os.read(outlet, 5000), b"volume\t0\t578.704\n")
            speaker.finish()

    def test_volume_range(self):
        self.assertEqual([hf.receiver_volume(v) for v in (0, 12, 37, 56, 100)], [0, 2, 11, 17, 100])
        volumes = [hf.receiver_volume(v) for v in range(101)]
        self.assertEqual(volumes, sorted(volumes))
        for level in range(1, 101):
            self.assertGreaterEqual(hf.slider_for(level), hf.AUDIBLE)
            self.assertLessEqual(abs(hf.receiver_volume(hf.slider_for(level)) - max(2, level)), 3, level)
        for half in (hf.math.floor, hf.math.ceil):  # A phone's button is one step, however the halves are rounded.
            pressed = [hf.receiver_volume(half(at * 6.25)) for at in range(2, 10)]
            shown = [sum(stop <= level for stop in hf.STOPS) for level in pressed]
            self.assertEqual(shown, list(range(shown[0], shown[0] + 8)))

    @unittest.skipIf(os.name == "nt", "Receivers are not supported on Windows")
    def test_volume_follows_the_slider(self):
        with tempfile.TemporaryDirectory() as home, patch("hifjord.HOME", Path(home)), patch("hifjord.capture_for"), \
                patch("hifjord.threading.Timer") as timer:
            def moves(*sliders, **more):
                """The volume after each change, and where Hifjord moved the slider afterwards."""
                amp = hf.Engine(dict({"name": "Amp", "speaker": "Amp", "slot": 0, "level": 11}, **more))
                amp.send = Mock(return_value=True)
                seen = []
                for slider in sliders:
                    timer.reset_mock()
                    amp.note({"volume": slider})
                    seen.append(amp.level)
                if timer.called:
                    amp.move_slider(*timer.call_args[0][2])
                return seen, [call[0][1] for call in amp.send.call_args_list]
            self.assertEqual(moves(44, 50, 100, 56, 12, 0), ([13, 15, 100, 17, 2, 0], []))  # It stays where it was put.
            self.assertEqual(moves(50, 8), ([15, 2], [12]))  # Dragged to where the player is silent.
            self.assertEqual(moves(12, 6), ([2, 0], [0]))  # One press below the lowest.
            self.assertEqual(moves(0, 6), ([0, 2], [12]))
            self.assertEqual(moves(100, 50, max=17), ([17, 15], []))
            amp = hf.Engine({"name": "Amp", "speaker": "Amp", "slot": 0, "level": 11})
            amp.send = Mock(return_value=True)
            for level in (13, 15, 17, 19):  # The phone remote.
                amp.step(1)
                amp.move_slider(*timer.call_args[0][2])
                amp.note({"volume": amp.moving})
                self.assertEqual((amp.level, amp.moving), (level, None))
            # The receiver keeps its own volume.
            self.assertEqual(moves(44, 8, volume="spotify"), ([-1, -1], [12]))
            amp = hf.Engine({"name": "Amp", "speaker": "Amp", "slot": 0, "level": 11, "volume": "spotify"})
            for slider, direction, target in ((50, 1, 56), (98, 1, 100), (12, -1, 0), (0, 1, 12)):
                amp.slider = slider
                amp.step(direction)
                self.assertEqual(timer.call_args[0][2], (target,))
            self.assertEqual((hf.make_up(50, True), hf.make_up(50)), (2, 8))

    def test_old_player_is_renewed_when_quiet(self):
        with tempfile.TemporaryDirectory() as home, patch("hifjord.HOME", Path(home)):
            engine = hf.Engine({"name": "Amp", "speaker": "", "slot": 0})
            program = Path(hf.engine_path())
            program.write_bytes(b"")
            os.utime(str(program), (0, 0))
            with patch("hifjord.install_engine") as install:
                engine.state = {"is_active": True, "status": "playing"}
                engine.supervise(100)
                install.assert_not_called()
                engine.state = None
                engine.supervise(100)
                engine.supervise(200)  # A failed update is not repeated at once.
                install.assert_called_once()
            self.assertIn("key is missing", engine.problem)

    def test_several_receivers(self):
        speakers = {n: {"ip": "10.0.0.%d" % i, "port": 5000, "txt": {}} for i, n in enumerate(("Amp", "Boom"), 1)}

        def setup(choice, **extra):
            answers = dict({"Play music on": choice}, **extra)
            with patch("hifjord.ask", lambda q, d: next((v for k, v in answers.items() if q.startswith(k)), d)):
                hf.setup()

        with tempfile.TemporaryDirectory() as home, patch("hifjord.HOME", Path(home)), patch("hifjord.show_link"), \
                patch("hifjord.install_engine"), patch("hifjord.check_starts"), \
                patch("hifjord.install_output"), \
                patch("hifjord.this_computer", return_value=("x", "y")), patch("hifjord.discover", return_value=speakers), \
                patch("builtins.print"):
            (Path(home) / "player/credentials").mkdir(parents=True)
            (Path(home) / "player/credentials/api_key").write_text("test key")
            hf.save(Path(home) / "config.json", {"name": "Old", "speaker": "Amp", "level": 9, "key": "k"})
            self.assertEqual(hf.load()[0]["slot"], 0)  # The 0.4.0 format still loads.
            setup("2")
            self.assertEqual([(c["name"], c["slot"]) for c in hf.load()], [("Old", 0), ("Boom Hifjord", 1)])
            with self.assertRaises(ValueError):
                setup("1", Name="Boom Hifjord")
            setup("1")  # Changing a receiver keeps its place and Spotify login.
            self.assertEqual([(c["name"], c["slot"]) for c in hf.load()], [("Amp Hifjord", 0), ("Boom Hifjord", 1)])
            engines = [hf.Engine(c) for c in hf.load()]
            self.assertEqual([e.folder.name for e in engines], ["player", "player-1"])
            self.assertTrue((engines[1].folder / "credentials/api_key").exists())  # Asked for only once.
            self.assertNotEqual(engines[0].command, engines[1].command)
            hf.remove("Amp Hifjord")
            self.assertFalse((Path(home) / "player").exists())
            self.assertEqual([c["slot"] for c in hf.load()], [1])
            setup("1")
            self.assertEqual([c["slot"] for c in hf.load()], [0, 1])

    def test_addresses(self):
        self.assertTrue(hf.private("192.168.1.2"))
        for ip in ("8.8.8.8", "127.0.0.1", "localhost", "", "192.168.1.2:80"):
            self.assertFalse(hf.private(ip))


class ClockTests(unittest.TestCase):
    def test_hour_of_slow_capture(self):
        clock = hf.StreamClock()
        # 32 missing frames per second would exhaust 1250 ms in under 29 minutes.
        block = struct.pack("<ff", .25, -.5) * (44100 - 32)
        deficit = worst = 0
        with patch("builtins.print"):
            for second in range(3600):
                clock.observe(deficit * 1000 // 44100)
                deficit += 44100 - len(clock.adjust(block)) // 8
                worst = max(worst, deficit)
        self.assertLess(worst, 4410)
        self.assertGreaterEqual(deficit, 0)

    def test_stereo_ramp(self):
        clock = hf.StreamClock()
        clock.observe(100)
        block = b"".join(struct.pack("ff", i, -i) for i in range(512))
        frames = list(struct.iter_unpack("ff", clock.adjust(block)))
        self.assertEqual(len(frames), 513)
        self.assertTrue(all(l == -r for l, r in frames))
        self.assertTrue(all(0 < b[0]-a[0] <= 1 for a, b in zip(frames, frames[1:])))
        self.assertEqual((frames[0][0], frames[-1][0]), (0, 511))


class SenderCompatibility(unittest.TestCase):
    def test_restore_only_a_connection_reset(self):
        receiver = hf.Receiver("marantz", "localhost")
        for before, after, expected in [(3, 0, True), (3, 2, False), (0, 0, False),
                                         (None, 0, False), (3, None, False), (6, 0, False)]:
            with patch("hifjord.socket.create_connection") as connect:
                sock = connect.return_value.__enter__.return_value
                sock.recv.side_effect = [b"" if after is None else ("MV%02d\r" % after).encode(), b"MV03\r"]
                receiver.restore_volume(before, 5)
                writes = [call.args[0] for call in sock.sendall.call_args_list]
                self.assertEqual(b"MV03\r" in writes, expected)

    @patch("hifjord.this_computer", return_value=("player", "macos-arm64"))
    def test_upgrade_sender_once(self, computer):
        with tempfile.TemporaryDirectory() as folder, patch.object(hf, "HOME", Path(folder)), \
                patch("hifjord.platform.system", return_value="Darwin"), patch("hifjord.install_mac_helper"), \
                patch("hifjord.check_starts"), patch("hifjord.download", return_value=b"new sender") as fetch, \
                patch.dict(hf.SENDER_SHA, {"macos-arm64": hf.hashlib.sha256(b"new sender").hexdigest()}):
            sender = hf.HOME / hf.SENDER_NAME
            sender.write_bytes(b"old sender")
            hf.install_output()
            hf.install_output()
            fetch.assert_called_once_with("https://github.com/williamsaether/Hifjord/releases/download/sender-2/"
                                          "airplay-sender-macos-arm64", hf.SENDER_SHA["macos-arm64"])
            self.assertEqual(sender.read_bytes(), b"new sender")


if __name__ == "__main__":
    unittest.main()
