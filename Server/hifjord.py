#!/usr/bin/env python3
"""Hifjord: makes an older network receiver appear in Spotify Connect.

Spotify app -> Spotify Soloist on this computer -> AirPlay -> receiver. Runs on Linux, Raspberry
Pi and macOS.
On Windows it plays through the computer's own output.

  python3 hifjord.py setup          add a receiver, or change one you already added
  python3 hifjord.py                run all receivers
  python3 hifjord.py link           show the private phone links again
  python3 hifjord.py key            replace the Spotify key
  python3 hifjord.py remove NAME    forget a receiver and its Spotify login
"""
import hashlib
import getpass
import hmac
import io
import ipaddress
import json
import os
import platform
import plistlib
import re
import secrets
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOME = Path(os.environ.get("HIFJORD_HOME", Path.home() / ".config/hifjord"))
PORT = 8090
IDLE = 900
DRIVERS = {"none": "", "marantz": "Marantz M-CR610", "denon": "Denon / Marantz",
           "yamaha": "Yamaha MusicCast", "onkyo": "Onkyo eISCP"}
COMMANDS = {  # button: Denon/Marantz, MusicCast, eISCP
    "on": ("PWON", "setPower?power=on", "PWR01"),
    "off": ("PWSTANDBY", "setPower?power=standby", "PWR00"),
    "up": ("MVUP", "setVolume?volume=up&step=1", "MVLUP"),
    "down": ("MVDOWN", "setVolume?volume=down&step=1", "MVLDOWN"),
    "mute": ("MUON", "setMute?enable=true", "AMT01"),
    "unmute": ("MUOFF", "setMute?enable=false", "AMT00"),
}
# Spotify's own player. It may not be redistributed, stops working 90 days after its build date
# and has no published checksums, so every computer fetches the current build over HTTPS.
ENGINE = "https://soloist-builds.spotifycdn.com/soloist_release_"
KEY_PAGE = "https://developer.spotify.com/dashboard/soloist"
REFRESH = 30 * 86400
EXPIRED = 10  # The player's exit code for a build that is too old.
SENDER = "https://raw.githubusercontent.com/philippe44/libraop/3f3cda56d0c0293678009af8fc331c4eb0cee445/bin/cliraop-"
SENDER_SHA = {
    "linux-aarch64": "f40fe13c024905943d1fd64154589ba7725accad164bcf5c06e3a05946eaf3e9",
    "linux-arm": "71fd4092f4114243087672ffce0f1d30bb65ccddafc846c02b0f7478b4e63acd",
    "linux-x86_64": "81f9801a0627229b80b8dd362a39df367496cf07bbfcca11743c4da5fa852d10",
    "macos-arm64": "96fbd4f28e694a7231ca73b177fc6330cdd105cdb523431347e00615fae2e0a0",
}
# (system, machine, bits): player build, AirPlay sender build.
BUILDS = {
    ("Linux", "arm64", 64): ("arm64.tar.gz", "linux-aarch64"),
    ("Linux", "armv7", 32): ("arm32.tar.gz", "linux-arm"),
    ("Linux", "x86_64", 64): ("x86_64.tar.gz", "linux-x86_64"),
    ("Darwin", "arm64", 64): ("osx_arm64.tar.gz", "macos-arm64"),
    ("Windows", "x86_64", 64): ("windows_x86_64.zip", None),  # Sound capture is not built for Windows.
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


# Local traffic only: no proxies, no redirects to other hosts.
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)


def private(ip):
    try:
        address = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    return any(address in ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def player_folder(config):
    return HOME / ("player-%d" % config["slot"] if config["slot"] else "player")


class Receiver:
    http_port, iscp_port = 80, 60128

    def __init__(self, driver, ip):
        self.driver, self.ip = driver, ip

    def get(self, path):
        with LOCAL.open("http://%s:%d/%s" % (self.ip, self.http_port, path), timeout=2) as reply:
            return reply.read(100000).decode("utf-8", "replace")

    def musiccast(self, path):
        data = json.loads(self.get("YamahaExtendedControl/v1/main/" + path))
        if data.get("response_code") != 0:
            raise OSError("Receiver refused the command")
        return data

    def iscp(self, command):
        message = ("!1" + command + "\r").encode()
        with socket.create_connection((self.ip, self.iscp_port), timeout=2) as sock:
            sock.sendall(struct.pack(">4sIIB3x", b"ISCP", 16, len(message), 1) + message)
            stream = sock.makefile("rb")
            for _ in range(20):  # Skip unsolicited updates.
                header = stream.read(16)
                if len(header) != 16 or header[:4] != b"ISCP":
                    break
                size = struct.unpack(">I", header[8:12])[0]
                if not 0 < size <= 65536:
                    break
                text = stream.read(size).decode("ascii", "replace")
                if text.startswith("!1" + command[:3]):
                    return re.match(r"\w*", text[5:]).group()
        raise OSError("No reply from receiver")

    def state(self):
        """Return (is on, selected input)."""
        if self.driver == "onkyo":
            return self.iscp("PWRQSTN") == "01", self.iscp("SLIQSTN")
        if self.driver == "yamaha":
            data = self.musiccast("getStatus")
            return data["power"] == "on", data.get("input")
        xml = self.get("goform/formMainZone_MainZoneXmlStatus.xml")
        power = re.search(r"<(?:Zone)?Power>\s*<value>(\w+)", xml)
        source = re.search(r"<InputFuncSelect>\s*<value>([^<]*)", xml)
        if not power:
            raise OSError("Unexpected receiver reply")
        return power.group(1) == "ON", source and source.group(1)

    def send(self, button):
        direct, musiccast, iscp = COMMANDS[button]
        if self.driver == "onkyo":
            self.iscp(iscp)
        elif self.driver == "yamaha":
            self.musiccast(musiccast)
        else:
            self.get("goform/formiPhoneAppDirect.xml?" + direct)


def read_name(data, at):
    parts, after = [], None
    for _ in range(128):  # Bounds malicious pointer loops.
        size = data[at]
        if size >= 0xC0:
            after = after or at + 2
            at = struct.unpack_from(">H", data, at)[0] & 0x3FFF
        elif size:
            parts.append(data[at + 1:at + 1 + size].decode("utf-8", "replace"))
            at += 1 + size
        else:
            return ".".join(parts), after or at + 1
    raise ValueError("Bad DNS name")


def read_records(data):
    _, _, questions, *counts = struct.unpack_from(">6H", data)
    at = 12
    for _ in range(questions):
        at = read_name(data, at)[1] + 4
    for _ in range(sum(counts)):
        name, at = read_name(data, at)
        kind, _, _, size = struct.unpack_from(">HHIH", data, at)
        at += 10
        if kind == 1:
            yield name, kind, socket.inet_ntoa(data[at:at + 4])
        elif kind == 12:
            yield name, kind, read_name(data, at)[0]
        elif kind == 33:
            yield name, kind, (struct.unpack_from(">H", data, at + 4)[0], read_name(data, at + 6)[0])
        elif kind == 16:
            texts, end, i = {}, at + size, at
            while i < end:
                key, _, value = data[i + 1:i + 1 + data[i]].decode("utf-8", "replace").partition("=")
                texts[key] = value
                i += 1 + data[i]
            yield name, kind, texts
        at += size


RAOP = "_raop._tcp.local"


def speakers_in(found):
    speakers = {}
    for (name, kind), value in found.items():
        if kind == 33 and name.endswith("." + RAOP) and private(found.get((value[1], 1), "")):
            label = name[:-len(RAOP) - 1].split("@", 1)[-1]
            speakers[label] = {"ip": found[(value[1], 1)], "port": value[0], "txt": found.get((name, 16), {})}
    return speakers


def discover(seconds=3, wanted=None):
    """Find AirPlay receivers. Returns {name: {ip, port, txt}}. Stops early once the wanted one is complete."""
    found, end = {}, time.monotonic() + seconds
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(lan_address()))
        sock.settimeout(0.3)
        asked = 0
        while time.monotonic() < end:
            if not asked or time.monotonic() - asked > 0.9:
                asked = time.monotonic()
                asks = [(RAOP, 12)]
                for (name, kind), value in found.items():
                    if kind == 12:
                        asks += [(value, k) for k in (33, 16) if (value, k) not in found]
                    elif kind == 33 and (value[1], 1) not in found:
                        asks.append((value[1], 1))
                for name, kind in asks:
                    labels = [name[:-len(RAOP) - 1]] + RAOP.split(".") if name.endswith("." + RAOP) else name.split(".")
                    question = b"".join(bytes([len(p)]) + p for p in (label.encode()[:63] for label in labels))
                    packet = struct.pack(">6H", 0, 0, 1, 0, 0, 0) + question + struct.pack(">BHH", 0, kind, 0x8001)
                    try:
                        sock.sendto(packet, ("224.0.0.251", 5353))
                    except OSError as error:  # No network, or macOS has not allowed local network access.
                        print("Cannot search the network:", error)
                        return {}
            try:
                for name, kind, value in read_records(sock.recv(9000)):
                    found[(name, kind) if kind != 12 else (value, 12)] = value
            except (socket.timeout, ValueError, IndexError, struct.error):
                continue
            if wanted and speakers_in(found).get(wanted, {}).get("txt"):
                break
    return speakers_in(found)


class Speaker:
    """Reads audio from the player and sends it to one AirPlay receiver.

    The player cannot wait by itself, so it is paused while the receiver wakes and connects.
    """
    GAP = 20  # Seconds of silence before the receiver is released for other uses.

    def __init__(self, config, prepare=lambda: None, report=lambda text: None, engine=None):
        self.name, self.level = config["speaker"], config["level"]
        self.prepare, self.report, self.engine = prepare, report, engine
        self.pipe = player_folder(config) / "audio"
        self.process, self.address, self.stopping = None, None, False
        self.since = self.heard = self.resumed = 0
        self.connecting = False
        self.broken = None  # Why the current connection can no longer be used.
        self.pipe.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not self.pipe.exists():
            os.mkfifo(str(self.pipe), 0o600)
        # Holding both ends means the player can come and go without an end-of-file.
        self.source = os.open(str(self.pipe), os.O_RDWR)
        self.thread = threading.Thread(target=self.run, daemon=True)

    def connect(self):
        self.prepare()
        self.address = discover(3, self.name).get(self.name) or self.address
        if not self.address:
            self.report("Cannot find " + self.name)
            return False
        txt = self.address["txt"]
        command = [str(HOME / "cliraop"), "-p", str(self.address["port"]), "-v", str(self.level)]
        for flag, key in (("-t", "et"), ("-m", "md"), ("-o", "am")):
            if txt.get(key):
                command += [flag, txt[key]]
        if "0" not in txt.get("et", "0").split(","):
            command.append("-e")
        self.process = subprocess.Popen(command + [self.address["ip"], "-"], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        self.broken = None
        threading.Thread(target=self.listen, args=(self.process,), daemon=True).start()
        self.report("")
        return True

    def listen(self, process):
        """The sender keeps running after the receiver drops it, and only says so here."""
        connected = False
        for line in process.stderr:
            if b"ms after start), played" in line:  # Every second.
                continue
            print(line.decode("utf-8", "replace").rstrip(), flush=True)
            connected = connected or b"connected to" in line
            # Receivers may refuse an optional step while connecting. That is harmless.
            if connected and b"request failed" in line and process is self.process:
                self.broken = "Lost " + self.name
        process.stderr.close()

    def refresh(self):
        """Someone chose this player in Spotify. An old connection may be dead, so start a new one."""
        if self.process and time.monotonic() - self.since > 5:
            self.resumed = time.monotonic()
            self.broken = "Connecting again"

    def drop(self):
        if self.process:
            self.process.kill()
            self.process.wait()
            self.process = None

    def release(self):
        if self.process:
            try:
                self.process.stdin.close()  # The sender plays what it has, then disconnects.
            except OSError:
                pass
            try:
                self.process.wait(5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.process = None

    def read(self, wait):
        return os.read(self.source, 16384) if select.select([self.source], [], [], wait)[0] else b""

    def settle(self, size):
        """Pause the player and return the position where the sound began."""
        self.engine.send("pause")
        end = time.monotonic() + 3
        quiet = time.monotonic() + 0.3
        while time.monotonic() < min(quiet, end):
            data = self.read(0.1)
            if any(data):
                size += len(data)
                quiet = time.monotonic() + 0.3
        # The player counts up to half a second that it had not yet played. Nobody has heard any of it.
        return max(0, self.engine.position() - size * 1000 // 176400 - 500)

    def begin(self, size):
        position = self.settle(size)
        for _ in range(2):  # A receiver that just woke can refuse the first attempt.
            if not self.connect():
                return
            # More than a pipe holds, so this returns once the receiver is connected and accepts sound.
            if self.write(bytes(90000)):
                break
        else:
            return self.report("Cannot connect to " + self.name)
        while self.read(0):  # Sound from before the connection.
            pass
        self.since = self.heard = self.resumed = time.monotonic()
        state = self.engine.state  # None just after a start: the position is unknown, but it was playing here.
        if state and state["is_active"]:
            self.engine.send("seek", position)
        if state is None or state["is_active"]:  # Not if playback moved elsewhere meanwhile.
            self.engine.send("play")

    def write(self, data):
        try:
            self.process.stdin.write(data)
            self.process.stdin.flush()
            return True
        except OSError:  # The sender stopped.
            self.drop()
            return False

    def run(self):
        while not self.stopping:
            data = self.read(0.5)
            now = time.monotonic()
            sound = any(data)  # A paused player can keep sending silence.
            if sound:
                if now - self.heard > 1:
                    self.resumed = now
                self.heard = now
            if self.process:
                if self.broken:
                    self.drop()
                    print("Hifjord:", self.broken, flush=True)
                    # Just pressed play: connect again. Otherwise someone took the receiver, so leave it to them.
                    if now - self.resumed > 10:
                        self.engine.send("pause")
                        self.report(self.broken + ". Press play to connect again")
                elif now - self.heard > self.GAP:
                    self.release()
                elif data and not self.write(data):
                    if now - self.since < 10:  # Do not keep retrying a receiver that refuses the sound.
                        self.engine.send("pause")
                        self.report("Cannot play to " + self.name)
                    else:
                        self.report("Lost " + self.name + ", reconnecting")
            elif sound:
                self.connecting = True
                self.begin(len(data))
                self.connecting = False

    def stop(self):
        self.stopping = True
        if self.process:
            self.process.terminate()


class Engine:
    """Spotify Soloist, run as a separate process and controlled with its own ctl command."""

    def __init__(self, config):
        self.folder = player_folder(config)
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.capture = capture_for(self.folder / "audio", "hifjord%d" % config["slot"]) if config["speaker"] else None
        self.process, self.watcher, self.built = None, None, 0
        self.retry, self.update = 0, 0
        self.state, self.problem, self.chosen = None, "", lambda: None
        self.command = [engine_path(), "-n", config["name"], "-D", str(self.folder), "-C", str(self.folder / "cache"),
                        "-z", "200", "-i", "100", "-w", "127.0.0.1:0"]
        if not config["speaker"]:
            self.command = self.command[:-4] + self.command[-2:]  # Leave this computer's volume alone.

    def supervise(self, now):
        code = self.process.poll() if self.process else None
        if not is_playing(self.state):
            if now >= self.update and (code == EXPIRED or outdated()):
                self.update = now + 3600
                self.halt()
                self.renew(code == EXPIRED)
            elif self.process and code is None and self.built != os.path.getmtime(engine_path()):
                self.halt()  # Another receiver's engine fetched a new build.
        if (self.process is None or self.process.poll() is not None) and now >= self.retry:
            if self.process:
                print("Hifjord: the Spotify player stopped, code", self.process.returncode, flush=True)
            self.halt()
            self.retry = now + 15
            if not (self.folder / "credentials/api_key").exists():
                self.problem = "Spotify key is missing. Run setup again"
                return
            self.problem = ""
            for name in ("ws.port", "ws.addr"):  # Left behind by a crash.
                if (self.folder / name).exists():
                    (self.folder / name).unlink()
            self.built = os.path.getmtime(engine_path())
            env = self.capture.environment() if self.capture else None
            self.process = subprocess.Popen(self.command, env=env)
        if self.capture and self.process:
            self.capture.supervise(self.process.pid)
        if (self.watcher is None or self.watcher.poll() is not None) and (self.folder / "ws.port").exists():
            self.watcher = subprocess.Popen(self.control("trace"), stdout=subprocess.PIPE)
            threading.Thread(target=self.watch, args=(self.watcher,), daemon=True).start()

    def renew(self, expired):
        with RENEWING:
            if expired and time.time() - os.path.getmtime(engine_path()) < 3600:
                return  # Just fetched for another receiver.
            try:
                install_engine()
            except (OSError, ValueError, KeyError) as error:
                print("Hifjord: could not update the Spotify player:", error, flush=True)

    def watch(self, watcher):
        for line in watcher.stdout:
            try:
                self.note(json.loads(line[line.index(b"{"):]))
            except (ValueError, KeyError, TypeError) as error:
                if b"{" in line:
                    print("Hifjord: unexpected player event:", type(error).__name__, flush=True)
        watcher.wait()
        if self.watcher is watcher:
            self.state = None

    def note(self, event):
        """Keep the latest of each value the player reports."""
        before = self.state
        state = dict(before or {"logged_in": False, "is_active": False, "status": "idle", "track": "",
                                    "volume": None, "position": None})
        for key in ("logged_in", "is_active", "status", "volume", "position"):
            if key in event:
                state[key] = event[key]
        if "item" in event:
            about = (event["item"] or {}).get("decorations") or {}
            makers = [c["entity"]["decorations"]["identity"]["name"] for c in about.get("creators") or []]
            state["track"] = " · ".join(filter(None, [(about.get("identity") or {}).get("name"), ", ".join(makers)]))
        self.state = state
        if before and state["is_active"] and not before["is_active"]:
            self.chosen()

    def position(self):
        at = (self.state or {}).get("position")
        if not at:
            return 0
        return int(at["position_ms"] + at["speed"] * max(0, time.time() * 1000 - at["timestamp_ms"]))

    def control(self, *command):
        return [engine_path(), "ctl"] + [str(c) for c in command] + ["-D", str(self.folder)]

    def send(self, *command):
        """Run play, pause, next, prev, seek MS or volume PERCENT."""
        try:
            done = subprocess.run(self.control(*command), stdout=subprocess.DEVNULL, timeout=5).returncode == 0
        except subprocess.TimeoutExpired:
            done = False
        if not done:
            print("Hifjord: the Spotify player refused", command[0], flush=True)
        return done

    def halt(self):
        for process in (self.watcher, self.process):
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        self.process = self.state = None

    def stop(self):
        self.halt()
        if self.capture:
            self.capture.stop()


RENEWING = threading.Lock()


class MacCapture:
    """Takes only the player's sound and silences it on this Mac. See capture.swift."""

    def __init__(self, pipe, sink):
        self.pipe, self.process, self.player = pipe, None, None

    def environment(self):
        return None

    def supervise(self, player):
        # Started as an app, so macOS asks for audio permission in its name. It ends with the player.
        if player != self.player or self.process.poll() is not None:
            self.player = player
            self.process = subprocess.Popen(["/usr/bin/open", "-W", "-n", "-g", "--stderr", str(HOME / "audio.log"), str(HOME / MAC_HELPER),
                                             "--args", str(player), str(self.pipe)])

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()


class PulseCapture:
    """Gives the player a silent output of its own and records it. PipeWire accepts the same commands."""
    server, lock = None, threading.Lock()

    def __init__(self, pipe, sink):
        self.pipe, self.sink, self.process = pipe, sink, None

    def environment(self):
        self.ensure()
        # The player prefers PipeWire, where only a device option would work. Point it at PulseAudio's interface.
        return dict(os.environ, PULSE_SINK=self.sink, PIPEWIRE_REMOTE="hifjord-none")

    def ensure(self):
        with self.lock:
            for _ in range(50):
                found = subprocess.run(["pactl", "list", "short", "sinks"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                if found.returncode == 0:
                    break
                if PulseCapture.server is None or PulseCapture.server.poll() is not None:  # A computer without a desktop.
                    PulseCapture.server = subprocess.Popen(
                        ["pulseaudio", "-n", "--daemonize=no", "--exit-idle-time=-1", "-L", "module-native-protocol-unix"])
                time.sleep(0.2)
            else:
                raise OSError("No sound server. Run: sudo apt install pulseaudio pulseaudio-utils")
            if self.sink.encode() not in found.stdout.split():
                subprocess.run(["pactl", "load-module", "module-null-sink", "sink_name=" + self.sink, "rate=44100",
                                "channels=2", "format=s16le"], stdout=subprocess.DEVNULL, check=True)

    def supervise(self, player):
        if self.process is None or self.process.poll() is not None:
            self.ensure()
            with open(str(self.pipe), "r+b", buffering=0) as pipe:
                self.process = subprocess.Popen(["parec", "--device=" + self.sink + ".monitor", "--format=s16le", "--rate=44100",
                                                 "--channels=2", "--latency-msec=50"], stdout=pipe)

    def stop(self):
        for process in (self.process, PulseCapture.server):
            if process and process.poll() is None:
                process.terminate()


MAC_HELPER = "Hifjord Audio.app"


def capture_for(pipe, sink):
    return (MacCapture if platform.system() == "Darwin" else PulseCapture)(pipe, sink)


class Server:
    def __init__(self, config, receiver=None, engine=None):
        self.config, self.receiver, self.engine = config, receiver, engine
        self.speaker, self.source = None, None
        self.lock = threading.Lock()
        self.was_playing, self.idle_since = False, None
        self.owned = False  # True after we woke the receiver.
        self.input = self.input_at = None  # Its input once playback settled.
        self.deadline = None
        self.feedback, self.details, self.checked = "", "", 0

    def wake(self):
        if self.receiver.state()[0]:
            return
        for attempt in range(45):  # An M-CR610 ignores commands for about 20 seconds after it was switched off.
            try:
                if attempt % 2 == 0:
                    self.receiver.send("on")
                time.sleep(1)
                on = self.receiver.state()[0]
            except OSError:  # Some receivers drop the network while starting.
                time.sleep(1)
                continue
            if on:
                self.owned, self.input, self.input_at = True, None, None
                self.feedback = "Receiver woken"
                return
        self.feedback = "Receiver did not wake"

    def tick(self, now):
        status = self.engine.state if self.engine else None
        playing = is_playing(status)
        started, self.was_playing = playing and not self.was_playing, playing
        if self.deadline and now >= self.deadline:
            self.deadline = None
            with self.lock:
                self.sleep_now(playing)
        if not self.receiver:
            return
        if started and not self.speaker:  # Otherwise the speaker does this before it connects.
            self.prepare()
        if self.speaker:
            self.attempt(lambda: self.check_connection(now))
        if self.owned and self.input is None:
            self.input_at = self.input_at or now + 10  # AirPlay changes the input when it connects.
            if now >= self.input_at:
                with self.lock:
                    self.attempt(self.note_input)
        if playing:
            self.idle_since = None
        elif self.owned:
            self.idle_since = self.idle_since or now
            if now - self.idle_since >= IDLE:
                with self.lock:
                    self.attempt(self.standby)

    def check_connection(self, now):
        """Notice when someone switches the receiver off or chooses another input."""
        process = self.speaker.process
        if not process or now - self.speaker.since < 10:  # Still connecting, or the input is settling.
            self.source = None
            return
        on, source = self.receiver.state()
        if process is not self.speaker.process:
            return
        self.source = self.source or source
        if not on:
            self.speaker.broken = "The receiver was switched off"
        elif source != self.source:
            self.speaker.broken = "Someone chose another input"

    def prepare(self):
        if self.receiver:
            with self.lock:
                self.attempt(self.wake)

    def note_input(self):
        self.input = self.receiver.state()[1]

    def standby(self):
        # Leave the receiver alone if someone changed its input since playback.
        self.owned, self.idle_since = False, None
        on, source = self.receiver.state()
        if on and source and source == self.input:
            self.receiver.send("off")
            self.feedback = "Idle standby"

    def sleep_now(self, playing):
        if self.engine:
            if playing:
                self.attempt(lambda: self.engine.send("pause"))
        else:
            self.attempt(lambda: self.receiver.send("off"))

    def attempt(self, action):
        try:
            action()
            return True
        except (OSError, ValueError, KeyError) as error:
            print("Hifjord:", error, flush=True)
            self.feedback = "No confirmation. Check the device."
            return False

    def press(self, button):
        """Run a command. Returns False when it is unknown here."""
        state = (self.engine.state if self.engine else None) or {}
        volume = state.get("volume")
        player = {"toggle": ("pause" if is_playing(state) else "play",), "next": ("next",), "previous": ("prev",)}
        if volume is not None:
            player.update(louder=("volume", min(100, volume + 5)), quieter=("volume", max(0, volume - 5)))
        if button == "status":
            return True
        if button in ("sleep", "cancel") and (self.engine or self.receiver):
            self.deadline = time.monotonic() + 1800 if button == "sleep" else None
            self.feedback = ""
            return True
        if button in player and self.engine:
            action = lambda: self.engine.send(*player[button])
        elif button in COMMANDS and self.receiver:
            action = lambda: self.receiver.send(button)
        else:
            return False
        if not self.lock.acquire(blocking=False):
            self.feedback = "Busy, try again"
            return True
        try:
            if button in ("on", "off"):
                self.owned = False  # A manual choice leaves power to the person.
            if self.attempt(action):
                self.feedback = ""
            self.checked = 0
        finally:
            self.lock.release()
        return True

    def snapshot(self):
        status = self.engine.state if self.engine else None
        if self.receiver and time.monotonic() - self.checked > 4 and self.lock.acquire(blocking=False):
            try:
                self.details = "Power on" if self.receiver.state()[0] else "Standby"
            except (OSError, ValueError, KeyError):
                self.details = "No response"
            finally:
                self.checked = time.monotonic()
                self.lock.release()
        if status is None:
            title = (self.engine and self.engine.problem) or "Player is not ready"
        else:
            title = status["track"] or "Choose " + self.config["name"] + " in Spotify"
        volume = "Player"
        if status and status["volume"] is not None:
            volume += " · %d%%" % status["volume"]
        return {"player": "Spotify Connect" if self.engine else "", "playing": is_playing(status), "track": title,
                "volume": volume, "output": self.config.get("speaker") or "This computer", "selected": False, "busy": self.lock.locked(),
                "driver": DRIVERS[self.receiver.driver] if self.receiver else "", "details": self.details,
                "timer": self.deadline is not None, "feedback": self.feedback}


def is_playing(status):
    return bool(status and status["is_active"] and status["status"] in ("playing", "buffering"))


def web(servers, address=("0.0.0.0", PORT)):
    """Serve every receiver on one port. The key in the private link selects the receiver."""
    here = Path(__file__).resolve().parent
    page = next(p for p in (here / "remote.html", here.parent / "Resources/remote.html") if p.exists()).read_bytes()

    class Handler(BaseHTTPRequestHandler):
        timeout = 6

        def reply(self, code, body=b"", kind="application/json"):
            self.send_response(code)
            for name, value in (
                    ("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                    ("Referrer-Policy", "no-referrer"), ("X-Content-Type-Options", "nosniff"),
                    ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src "
                     "'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")):
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/":
                self.reply(200, page, "text/html; charset=utf-8")
            else:
                self.reply(404)

        def do_POST(self):
            given = self.headers.get("Authorization", "").encode("utf-8", "replace")
            origin = self.headers.get("Origin")
            server = next((s for s in servers if hmac.compare_digest(given, ("Bearer " + s.config["key"]).encode())), None)
            if not server or (
                    origin and origin != "http://" + self.headers.get("Host", "")):
                return self.reply(403)
            if not self.path.startswith("/api/") or not server.press(self.path[5:]):
                return self.reply(404)
            self.reply(200, json.dumps(server.snapshot()).encode())

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(address, Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def builds(system, machine, bits):
    """Pick downloads. A 64-bit kernel can run a 32-bit system, so check both."""
    machine = {"aarch64": "arm64", "AMD64": "x86_64", "armv7l": "armv7", "armv8l": "armv7", "armv6l": "armv6"}.get(
        machine, machine)
    if machine == "arm64" and bits == 32:
        machine = "armv7"
    return BUILDS.get((system, machine, bits), (None, None))


def this_computer():
    return builds(platform.system(), platform.machine(), struct.calcsize("P") * 8)


def engine_path():
    return str(HOME / ("soloist.exe" if os.name == "nt" else "soloist"))


def outdated():
    return time.time() - os.path.getmtime(engine_path()) > REFRESH


def fetch(url):
    with urllib.request.urlopen(url, timeout=60) as reply:
        return reply.read()


def download(url, checksum):
    return verify(fetch(url), checksum)


def verify(data, checksum):
    if hashlib.sha256(data).hexdigest() != checksum:
        raise ValueError("A download did not match its checksum. Nothing installed.")
    return data


def install(name, program):
    part = HOME / (name + ".part")
    part.write_bytes(program)
    part.chmod(0o755)
    part.replace(HOME / name)


def install_engine():
    build = this_computer()[0]
    if not build:
        raise ValueError("Spotify has no player for this computer. It needs an Apple Silicon Mac, 64-bit Windows, "
                         "or Linux on ARMv7 (Raspberry Pi 2), ARM64 or x86_64.")
    print("Downloading Spotify Soloist...", flush=True)
    data = io.BytesIO(fetch(ENGINE + build))
    if build.endswith(".zip"):
        with zipfile.ZipFile(data) as files:
            program = files.read("soloist.exe")
    else:
        with tarfile.open(fileobj=data) as files:
            program = files.extractfile("soloist").read()
    install(Path(engine_path()).name, program)


def install_mac_helper():
    """Build the sound helper here. macOS ties the audio permission to this exact copy, so keep it if unchanged."""
    source = Path(__file__).resolve().with_name("capture.swift")
    app = HOME / MAC_HELPER
    mark = hashlib.sha256(source.read_bytes()).hexdigest()
    if (app / "Contents/Resources/source").exists() and (app / "Contents/Resources/source").read_text() == mark:
        return
    if tuple(int(n) for n in platform.mac_ver()[0].split(".")[:2]) < (14, 2):
        raise ValueError("Sending Spotify to a receiver needs macOS 14.2 or newer.")
    print("Building the sound helper...", flush=True)
    for folder in ("MacOS", "Resources"):
        (app / "Contents" / folder).mkdir(parents=True, exist_ok=True)
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": "com.bysaether.hifjord.audio", "CFBundleName": "Hifjord Audio", "CFBundleExecutable": "capture",
        "CFBundlePackageType": "APPL", "LSUIElement": True,
        "NSAudioCaptureUsageDescription": "Hifjord sends the Spotify player's sound to your receiver. It does not save it."}))
    (app / "Contents/Resources/source").write_text(mark)
    try:
        subprocess.run(["xcrun", "swiftc", "-O", "-target", "arm64-apple-macos14.2", "-o", str(app / "Contents/MacOS/capture"),
                        str(source)], check=True)
        subprocess.run(["codesign", "--force", "--sign", "-", str(app)], check=True, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError):
        shutil.rmtree(str(app), ignore_errors=True)
        raise ValueError("Could not build the sound helper. Run: xcode-select --install, then run setup again.")


def set_key(folder):
    """Give the player its Spotify key. Only the player stores it."""
    target = folder / "credentials/api_key"
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    known = next(iter(sorted(HOME.glob("player*/credentials/api_key"))), None)
    if known:
        shutil.copy(str(known), str(target))
    else:
        print("Spotify needs a personal key. Create one with your Premium account, then paste it here:\n" + KEY_PAGE)
        # On Windows a hidden prompt ignores piped input and waits for the keyboard.
        key = (getpass.getpass if sys.stdin.isatty() else input)("Spotify Soloist key (hidden): ").strip()
        if not key:
            print("No key saved. Run setup again when you have it.")
            return
        if subprocess.run([engine_path(), "setup-api-key", "-D", str(folder)], input=(key + "\n").encode(),
                          stdout=subprocess.DEVNULL).returncode:
            raise ValueError("The Spotify player did not accept that key.")
    target.chmod(0o600)


def save(path, value):
    part = path.with_name(path.name + ".part")
    with os.fdopen(os.open(str(part), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
        json.dump(value, file, indent=2)
    part.replace(path)


def lan_address():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("10.255.255.255", 9))  # UDP connect picks a route and sends nothing.
            return sock.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def show_link(config):
    link = "http://%s:%d/#%s" % (lan_address(), PORT, config["key"])
    try:
        import segno
        segno.make(link, micro=False).terminal(compact=True)
    except ImportError:
        pass
    print("Phone remote for " + config["name"] + " (keep this link private):\n" + link, flush=True)


def ask(question, default):
    return input("%s [%s]: " % (question, default)).strip() or default


def check_starts(program):
    """Catch missing system libraries during setup instead of at the first song."""
    if subprocess.run([str(program), "--help"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 127:
        raise ValueError("A system library is missing. Run: sudo apt install libatomic1, then run setup again.")


def choose_speaker():
    """Return (name, address), or ("", None) for this computer's own output."""
    if not this_computer()[1]:
        print("AirPlay output is not available on this system. Music will play through this computer.")
        return "", None
    print("Looking for AirPlay receivers...")
    speakers = sorted(discover(5).items())
    print("  0  This computer's own audio output")
    for number, (name, _) in enumerate(speakers, 1):
        print("  %d  %s" % (number, name))
    choice = int(ask("Play music on", "1" if speakers else "0"))
    if not 0 <= choice <= len(speakers):
        raise ValueError("Choose a number from the list.")
    return speakers[choice - 1] if choice else ("", None)


def setup():
    HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not os.path.exists(engine_path()) or outdated():
        install_engine()
    check_starts(engine_path())
    speaker, address = choose_speaker()
    level = 0
    if speaker:
        level = int(ask("Receiver volume when music starts, 1-100. Start low", "20"))
        if not 1 <= level <= 100:
            raise ValueError("Use a volume from 1 to 100.")
        if not (HOME / "cliraop").exists():
            build = this_computer()[1]
            print("Downloading the AirPlay sender (libraop)...")
            install("cliraop", download(SENDER + build, SENDER_SHA[build]))
        check_starts(HOME / "cliraop")
        if platform.system() == "Darwin":
            install_mac_helper()
        elif not shutil.which("pactl") or not shutil.which("parec"):
            raise ValueError("Sound tools are missing. Run: sudo apt install pulseaudio pulseaudio-utils, then run setup again.")
    # Old receivers can still list their own retired Spotify entry, so never reuse their exact name.
    name = ask("Name shown in Spotify", speaker + " Hifjord" if speaker else "Hifjord")
    if name == speaker:
        raise ValueError("Use a different name than the receiver. Spotify may already list that one as unsupported.")
    known = "marantz" if address and address["txt"].get("am") == "M-CR610" else "none"
    driver = ask("Power control: " + " / ".join(DRIVERS), known).lower()
    if driver not in DRIVERS:
        raise ValueError("Unknown receiver type.")
    ip = ""
    if driver != "none":
        ip = ask("Receiver IPv4 address", address["ip"] if address else "")
        if not private(ip):
            raise ValueError("Use the receiver's private IPv4 address.")
    configs = load(required=False)
    old = next((c for c in configs if c["speaker"] == speaker), None)
    configs = [c for c in configs if c is not old]
    if any(c["name"] == name for c in configs):
        raise ValueError("Another receiver already uses that name.")
    slot = old["slot"] if old else next(n for n in range(100) if n not in [c["slot"] for c in configs])
    config = {"slot": slot, "name": name, "speaker": speaker, "level": level, "driver": driver, "ip": ip,
              "key": secrets.token_hex(24)}
    set_key(player_folder(config))
    save(HOME / "config.json", {"receivers": sorted(configs + [config], key=lambda c: c["slot"])})
    show_link(config)
    print("Saved. Run setup again to add another receiver. Start, or restart, with: python3 hifjord.py")


def replace_key():
    folders = [player_folder(config) for config in load()]
    for folder in folders:
        if (folder / "credentials/api_key").exists():
            (folder / "credentials/api_key").unlink()
    for folder in folders:
        set_key(folder)
    print("Restart Hifjord to apply.")


def remove(name):
    configs = load()
    gone = next((c for c in configs if c["name"] == name), None)
    if not gone:
        raise ValueError("Choose one of: " + ", ".join(c["name"] for c in configs))
    save(HOME / "config.json", {"receivers": [c for c in configs if c is not gone]})
    shutil.rmtree(str(player_folder(gone)), ignore_errors=True)
    print("Removed " + name + ". Restart Hifjord to apply.")


def load(required=True):
    try:
        data = json.loads((HOME / "config.json").read_text())
    except FileNotFoundError:
        data = {"receivers": []}
    # Version 0.4.0 stored a single receiver without a list.
    configs = data["receivers"] if "receivers" in data else [dict(data, slot=0)]
    if required and not configs:
        raise ValueError("Run setup first: python3 hifjord.py setup")
    return configs


class Unit:
    """One receiver with its own Spotify device."""

    def __init__(self, config):
        receiver = Receiver(config["driver"], config["ip"]) if config["driver"] != "none" else None
        self.engine = Engine(config)
        self.server = Server(config, receiver, self.engine)
        self.speaker = Speaker(config, self.server.prepare, self.report, self.engine) if config["speaker"] else None
        if self.speaker:
            self.server.speaker, self.engine.chosen = self.speaker, self.speaker.refresh
        self.silent_since = None
        self.thread = threading.Thread(target=self.run, daemon=True)

    def report(self, text):
        self.server.feedback = text
        if text:
            print("Hifjord:", text, flush=True)

    def run(self):
        if self.speaker:
            self.speaker.thread.start()
        while True:
            now = time.monotonic()
            try:
                self.engine.supervise(now)
            except (OSError, subprocess.SubprocessError) as error:
                self.report(str(error))
            self.server.tick(now)
            if self.speaker:
                self.check_sound(now)
            time.sleep(3)

    def check_sound(self, now):
        if self.speaker.connecting or not is_playing(self.engine.state):
            self.silent_since = None
        elif now - self.speaker.heard < 15:
            self.silent_since = now
        elif now - (self.silent_since or now) > 15:
            self.report("Spotify plays, but no sound arrives." + (
                " Allow Hifjord Audio in System Settings > Privacy & Security > Screen & System Audio Recording"
                if platform.system() == "Darwin" else ""))
            self.silent_since = now
        else:
            self.silent_since = self.silent_since or now

    def stop(self):
        self.engine.stop()
        if self.speaker:
            self.speaker.stop()


def run():
    configs = load()
    if not os.path.exists(engine_path()):
        raise ValueError("The Spotify player is missing. Run setup again.")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    units = [Unit(config) for config in configs]
    web([unit.server for unit in units])
    print("Hifjord is running. Choose " + " or ".join(c["name"] for c in configs) + " in Spotify.", flush=True)
    try:
        for unit in units:
            unit.thread.start()
        while all(unit.thread.is_alive() for unit in units):
            time.sleep(1)
        sys.exit("Hifjord stopped after an unexpected error")  # The service manager restarts it.
    finally:
        for unit in units:
            unit.stop()


if __name__ == "__main__":
    actions = {"setup": setup, "link": lambda: [show_link(c) for c in load()], "run": run, "key": replace_key,
               "remove": lambda: remove(" ".join(sys.argv[2:]))}
    try:
        action = actions.get(sys.argv[1] if len(sys.argv) > 1 else "run")
        sys.exit(__doc__) if action is None else action()
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError, EOFError) as error:
        sys.exit("Hifjord: " + str(error))
