#!/usr/bin/env python3
"""Hifjord: makes an older network receiver appear in Spotify Connect.

Spotify app -> this computer -> AirPlay -> receiver. Runs on Linux, Raspberry Pi and macOS.
On Windows it plays through the computer's own output.

  python3 hifjord.py setup    choose settings, fetch the player, create a private link
  python3 hifjord.py          run
  python3 hifjord.py link     show the private link again
"""
import hashlib
import hmac
import io
import ipaddress
import json
import os
import platform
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
ENGINE = "https://github.com/devgianlu/go-librespot/releases/download/v0.10.8/go-librespot_%s.tar.gz"
ENGINE_SHA = {
    "linux_arm64": "eb479598e2fc42654c10541621bb4762d20f3af751d9fe528836b63faa0a6444",
    "linux_armv6": "ad373b8a3d20692c423ba9270af7584c4d643ba15efe357a8367210bdba2e455",
    "linux_armv6_rpi": "78b5ce590013c8823390bd00b8cc3bafd1346fc672768a95e04afdcfdc4c1b66",
    "linux_x86_64": "e6998d8b8f37d759f649677f67559988e6a1bef858b7ed16a1efb9cb2e6c817e",
    "windows_amd64": "3ba53d18bc9bdd629dda06713956e7b9f034ac9f041ea0e45f17e40ca907d03d",
}
SENDER = "https://raw.githubusercontent.com/philippe44/libraop/3f3cda56d0c0293678009af8fc331c4eb0cee445/bin/cliraop-"
SENDER_SHA = {
    "linux-aarch64": "f40fe13c024905943d1fd64154589ba7725accad164bcf5c06e3a05946eaf3e9",
    "linux-arm": "71fd4092f4114243087672ffce0f1d30bb65ccddafc846c02b0f7478b4e63acd",
    "linux-x86_64": "81f9801a0627229b80b8dd362a39df367496cf07bbfcca11743c4da5fa852d10",
    "macos-arm64": "96fbd4f28e694a7231ca73b177fc6330cdd105cdb523431347e00615fae2e0a0",
    "macos-x86_64": "39b963868d0bddac56a48ba90bcad6d7c8d38fbba262472cef7dc6cb097e7cd5",
}
# (system, machine, bits): player build, AirPlay sender build.
BUILDS = {
    ("Linux", "arm64", 64): ("linux_arm64", "linux-aarch64"),
    ("Linux", "armv7", 32): ("linux_armv6", "linux-arm"),
    ("Linux", "armv6", 32): ("linux_armv6_rpi", None),  # The sender build needs a Pi 2 or newer.
    ("Linux", "x86_64", 64): ("linux_x86_64", "linux-x86_64"),
    ("Darwin", "arm64", 64): (None, "macos-arm64"),  # The player comes from Homebrew.
    ("Darwin", "x86_64", 64): (None, "macos-x86_64"),
    ("Windows", "x86_64", 64): ("windows_amd64", None),  # Its player cannot hand audio to a sender.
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


def discover(seconds=3):
    """Find AirPlay receivers. Returns {name: {ip, port, txt}}."""
    found, end = {}, time.monotonic() + seconds
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(lan_address()))
        sock.settimeout(0.3)
        asked = 0
        while time.monotonic() < end:
            if not asked or time.monotonic() - asked > 0.9:
                asked = time.monotonic()
                wanted = [(RAOP, 12)]
                for (name, kind), value in found.items():
                    if kind == 12:
                        wanted += [(value, k) for k in (33, 16) if (value, k) not in found]
                    elif kind == 33 and (value[1], 1) not in found:
                        wanted.append((value[1], 1))
                for name, kind in wanted:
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
    speakers = {}
    for (name, kind), value in found.items():
        if kind == 33 and name.endswith("." + RAOP) and private(found.get((value[1], 1), "")):
            label = name[:-len(RAOP) - 1].split("@", 1)[-1]
            speakers[label] = {"ip": found[(value[1], 1)], "port": value[0], "txt": found.get((name, 16), {})}
    return speakers


class Speaker:
    """Reads audio from the player and sends it to one AirPlay receiver.

    Audio waits in the pipe while the receiver wakes, so the start of a song is kept.
    """
    GAP = 20  # Seconds of silence before the receiver is released for other uses.

    def __init__(self, config, prepare=lambda: None, report=lambda text: None):
        self.name, self.level = config["speaker"], config["level"]
        self.prepare, self.report = prepare, report
        self.pipe = HOME / "player/audio"
        self.process, self.address, self.stopping = None, None, False
        if not self.pipe.exists():
            os.mkfifo(str(self.pipe), 0o600)
        # Holding both ends means the player can come and go without an end-of-file.
        self.source = os.open(str(self.pipe), os.O_RDWR)
        self.thread = threading.Thread(target=self.run, daemon=True)

    def connect(self):
        self.prepare()
        self.address = discover().get(self.name) or self.address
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
        self.process = subprocess.Popen(command + [self.address["ip"], "-"], stdin=subprocess.PIPE)
        self.report("")
        return True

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

    def run(self):
        heard = 0
        while not self.stopping:
            if not select.select([self.source], [], [], 0.5)[0]:
                if self.process and time.monotonic() - heard > self.GAP:
                    self.release()
                continue
            if self.process and self.process.poll() is not None:
                self.process = None
                self.report("Lost " + self.name + ", reconnecting")
                time.sleep(3)
            if not self.process and not self.connect():
                time.sleep(5)
                continue
            try:
                self.process.stdin.write(os.read(self.source, 16384))
                self.process.stdin.flush()
            except OSError:
                pass  # The next pass sees that the sender stopped.
            heard = time.monotonic()

    def stop(self):
        self.stopping = True
        if self.process:
            self.process.terminate()


class Engine:
    """go-librespot, run as a separate process and controlled over loopback."""
    url = "http://127.0.0.1:3678"

    def __init__(self, config):
        self.path = engine_path()
        self.process, self.retry = None, 0
        folder = HOME / "player"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        settings = {  # JSON is valid YAML.
            "device_name": config["name"], "device_type": "speaker", "bitrate": 160,
            "zeroconf_enabled": True,
            "zeroconf_backend": "avahi" if os.path.exists("/run/avahi-daemon/socket") else "builtin",
            "credentials": {"type": "zeroconf", "zeroconf": {"persist_credentials": True}},
            "server": {"enabled": True, "address": "127.0.0.1", "port": 3678},
        }
        if config["speaker"]:
            settings.update(audio_backend="pipe", audio_output_pipe=str(folder / "audio"),
                            audio_output_pipe_format="s16le", audio_output_pipe_wait_for_reader=True)
        self.announcer, self.announce = None, None
        if platform.system() == "Darwin":
            # The player announces "name.local.local" on a Mac, which phones cannot look up.
            # Keep that on loopback and let macOS announce the right address. Spotify shows
            # the player's own name, not this one.
            settings.update(zeroconf_port=8091, zeroconf_interfaces_to_advertise=["lo0"])
            self.announce = ["/usr/bin/dns-sd", "-R", "Hifjord", "_spotify-connect._tcp", "local", "8091",
                             "CPath=/", "VERSION=1.0", "Stack=SP"]
        save(folder / "config.yml", settings)
        self.command = [self.path, "--config_dir", str(folder)]

    def supervise(self, now):
        if self.announce and (self.announcer is None or self.announcer.poll() is not None):
            self.announcer = subprocess.Popen(self.announce, stdout=subprocess.DEVNULL)
        if (self.process is None or self.process.poll() is not None) and now >= self.retry:
            if self.process:
                print("Hifjord: the Spotify player stopped, code", self.process.returncode, flush=True)
            self.retry = now + 15
            self.process = subprocess.Popen(self.command)

    def stop(self):
        if self.announcer:
            self.announcer.terminate()
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(5)
            except subprocess.TimeoutExpired:
                self.process.kill()

    def call(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data, {"Content-Type": "application/json"})
        with LOCAL.open(request, timeout=3) as reply:
            return json.loads(reply.read() or b"null")

    def status(self):
        """Return the session, {} when nobody is connected, or None when unavailable."""
        try:
            return self.call("/status") or {}
        except (OSError, ValueError):
            return None


class Server:
    def __init__(self, config, receiver=None, engine=None):
        self.config, self.receiver, self.engine = config, receiver, engine
        self.lock = threading.Lock()
        self.was_playing, self.idle_since = False, None
        self.owned = False  # True after we woke the receiver.
        self.input = self.input_at = None  # Its input once playback settled.
        self.deadline = None
        self.feedback, self.details, self.checked = "", "", 0

    def wake(self):
        if self.receiver.state()[0]:
            return
        self.receiver.send("on")
        for _ in range(10):
            time.sleep(1)
            try:
                on = self.receiver.state()[0]
            except OSError:  # Some receivers drop the network while starting.
                continue
            if on:
                self.owned, self.input, self.input_at = True, None, None
                self.feedback = "Receiver woken"
                return
        self.feedback = "Receiver did not wake"

    def tick(self, now):
        status = self.engine.status() if self.engine else None
        playing = is_playing(status)
        started, self.was_playing = playing and not self.was_playing, playing
        if self.deadline and now >= self.deadline:
            self.deadline = None
            with self.lock:
                self.sleep_now(playing)
        if not self.receiver:
            return
        if started:
            self.prepare()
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
                self.attempt(lambda: self.engine.call("/player/pause", {}))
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
        player = {"toggle": ("/player/playpause", {}), "next": ("/player/next", {}),
                  "previous": ("/player/prev", {}),
                  "louder": ("/player/volume", {"volume": 5, "relative": True}),
                  "quieter": ("/player/volume", {"volume": -5, "relative": True})}
        if button == "status":
            return True
        if button in ("sleep", "cancel") and (self.engine or self.receiver):
            self.deadline = time.monotonic() + 1800 if button == "sleep" else None
            self.feedback = ""
            return True
        if button in player and self.engine:
            action = lambda: self.engine.call(*player[button])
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
        status = self.engine.status() if self.engine else None
        if self.receiver and time.monotonic() - self.checked > 4 and self.lock.acquire(blocking=False):
            try:
                self.details = "Power on" if self.receiver.state()[0] else "Standby"
            except (OSError, ValueError, KeyError):
                self.details = "No response"
            finally:
                self.checked = time.monotonic()
                self.lock.release()
        track = (status or {}).get("track")
        if status is None:
            title = "Player is not ready"
        elif track:
            title = track["name"] + " · " + ", ".join(track["artist_names"])
        else:
            title = "Choose " + self.config["name"] + " in Spotify"
        volume = "Player"
        if status and status.get("volume_steps"):
            volume += " · %d%%" % round(100 * status["volume"] / status["volume_steps"])
        return {"player": "Spotify Connect" if self.engine else "", "playing": is_playing(status), "track": title,
                "volume": volume, "output": self.config.get("speaker") or "This computer", "selected": False, "busy": self.lock.locked(),
                "driver": DRIVERS[self.receiver.driver] if self.receiver else "", "details": self.details,
                "timer": self.deadline is not None, "feedback": self.feedback}


def is_playing(status):
    return bool(status and status.get("track") and not status["paused"] and not status["stopped"])


def web(server, address=("0.0.0.0", PORT)):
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
            if not hmac.compare_digest(given, ("Bearer " + server.config["key"]).encode()) or (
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
    for name in ("go-librespot", "go-librespot.exe"):
        if (HOME / name).exists():
            return str(HOME / name)
    return shutil.which("go-librespot")


def download(url, checksum):
    with urllib.request.urlopen(url, timeout=60) as reply:
        return verify(reply.read(), checksum)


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
        raise ValueError("Install the Spotify player first, then run setup again. On a Mac: brew install go-librespot")
    print("Downloading the Spotify player (go-librespot)...")
    name = "go-librespot.exe" if build.startswith("windows") else "go-librespot"
    with tarfile.open(fileobj=io.BytesIO(download(ENGINE % build, ENGINE_SHA[build]))) as tar:
        install(name, tar.extractfile(name).read())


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
    print("Phone remote (keep this link private):\n" + link, flush=True)


def ask(question, default):
    return input("%s [%s]: " % (question, default)).strip() or default


def check_starts(program):
    """Catch missing system libraries during setup instead of at the first song."""
    code = subprocess.run([str(program), "--help"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
    if code == 127:
        raise ValueError("A system library is missing. Run: sudo apt install libatomic1 libasound2, then run setup again.")
    if code & 0xFFFFFFFF == 0xC0000135:  # Windows could not find a DLL.
        raise ValueError("Audio libraries are missing. Install MSYS2 from msys2.org in its default folder, open it and run:\n"
                         "  pacman -S mingw-w64-x86_64-libvorbis mingw-w64-x86_64-flac mingw-w64-x86_64-mpg123\n"
                         "Then run setup again.")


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
    if not engine_path():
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
    config = {"name": name, "speaker": speaker, "level": level, "driver": driver, "ip": ip,
              "key": secrets.token_hex(24)}
    save(HOME / "config.json", config)
    show_link(config)
    print("Saved. Start with: python3 hifjord.py")


def load():
    try:
        return json.loads((HOME / "config.json").read_text())
    except FileNotFoundError:
        raise ValueError("Run setup first: python3 hifjord.py setup")


def run():
    config = load()
    if not engine_path():
        raise ValueError("The Spotify player is missing. Run setup again.")
    receiver = Receiver(config["driver"], config["ip"]) if config["driver"] != "none" else None
    engine = Engine(config)
    server = Server(config, receiver, engine)

    def report(text):
        server.feedback = text
        if text:
            print("Hifjord:", text, flush=True)

    speaker = Speaker(config, server.prepare, report) if config["speaker"] else None
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    web(server)
    print("Hifjord is running. Choose " + config["name"] + " in Spotify.", flush=True)
    try:
        if speaker:
            speaker.thread.start()
        while True:
            now = time.monotonic()
            engine.supervise(now)
            server.tick(now)
            time.sleep(3)
    finally:
        engine.stop()
        if speaker:
            speaker.stop()


if __name__ == "__main__":
    if os.name == "nt":  # The Windows player loads its audio libraries from MSYS2.
        os.environ["PATH"] += r";C:\msys64\mingw64\bin"
    actions = {"setup": setup, "link": lambda: show_link(load()), "run": run}
    try:
        action = actions.get(sys.argv[1] if len(sys.argv) > 1 else "run")
        sys.exit(__doc__) if action is None else action()
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError, EOFError) as error:
        sys.exit("Hifjord: " + str(error))
