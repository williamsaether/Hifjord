"""Interactive USB installer for an original ESP32 with 4 MB or more of flash."""
import argparse
import getpass
import hashlib
import ipaddress
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
IMAGE = HERE / "hifjord-wroom32.bin"
DRIVERS = ("marantz", "denon", "yamaha", "onkyo")


def check_image(image):
    content = image.read_bytes()
    if hashlib.sha256(content).hexdigest() != image.with_suffix(".sha256").read_text().strip():
        raise ValueError("Firmware checksum mismatch. Download the release again.")
    if not 65536 + 24 < len(content) <= 0x310000 or content[0x8000:0x8002] != b"\xaa\x50":
        raise ValueError("Unexpected partition layout.")
    for offset in (0x1000, 0x10000):
        if content[offset] != 0xe9 or content[offset+12:offset+14] != b"\0\0":
            raise ValueError("Expected classic ESP32 boot and app images.")
    print("Firmware checksum, partition header and ESP32 image IDs verified.")


def compatible(report):
    match = re.search(r"Detected flash size:\s*(\d+)\s*MB", report, re.I)
    return bool(match and int(match[1]) >= 4)


def setup_line(ssid, password, ip, brand, token):
    if not 1 <= len(ssid.encode()) <= 32 or not 8 <= len(password.encode()) <= 63:
        raise ValueError("Use a 1–32 byte SSID and 8–63 byte Wi-Fi password.")
    addr = ipaddress.IPv4Address(ip)
    if not any(addr in ipaddress.ip_network(net) for net in ("192.168.0.0/16","10.0.0.0/8","172.16.0.0/12")):
        raise ValueError("Use the receiver's private IPv4 address.")
    if brand not in DRIVERS or not re.fullmatch("[a-f0-9]{48}",token):
        raise ValueError("Invalid protocol or pairing code.")
    return f"HIFJORD-SET {ssid.encode().hex()} {password.encode().hex()} {ip} {brand} {token}\n".encode()


def read_until(port, prefix, seconds, probe=False):
    end = time.monotonic() + seconds
    next_probe = 0
    while time.monotonic() < end:
        if probe and time.monotonic() >= next_probe:
            port.write(b"HIFJORD?\n")
            next_probe = time.monotonic() + 1
        line = port.readline().strip()
        if line.startswith(prefix):
            return line
        if line == b"INVALID":
            raise ValueError("The board rejected the settings.")
    raise TimeoutError("No reply. Check USB, 115200 baud and 2.4 GHz Wi-Fi, then rerun setup.")


def configure(port):
    import serial
    import segno
    with serial.Serial(port, 115200, timeout=.4,write_timeout=3) as dev:
        read_until(dev,b"HIFJORD-REMOTE 1",12,True)
        print("Wi-Fi settings go to this board over USB and are stored in its flash.")
        ssid = input("2.4 GHz Wi-Fi name: ")
        password = getpass.getpass("Wi-Fi password: ")
        ip = input("Receiver IPv4 address: ").strip()
        brand = input("Protocol [marantz / denon / yamaha / onkyo, default marantz]: ").strip().lower() or "marantz"
        key = secrets.token_hex(24)
        dev.write(setup_line(ssid,password,ip,brand,key))
        read_until(dev,b"SAVED",6)
        addr = read_until(dev,b"IP ",50,True).decode().split()[1]
        link = f"http://{ipaddress.IPv4Address(addr)}/#{key}"
        print("Scan from the same trusted network. Keep this link private.")
        segno.make(link,micro=False).terminal(compact=True)
        print(link)
        print("Rerun setup to replace the key. Reserve this IP in your router.")


def flash(port):
    check_image(IMAGE)
    cmd = [sys.executable,"-m","esptool","--chip","esp32","--port",port]
    probe = subprocess.run(cmd+["flash-id"],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                           text=True,env=dict(os.environ,NO_COLOR="1"))
    print(probe.stdout)
    if probe.returncode or not compatible(probe.stdout):
        raise ValueError("Stopped. Could not verify a classic ESP32 with at least 4 MB flash.")
    print(f"Writing {port} replaces the bootloader, partition table, settings and existing firmware.")
    print("Back up anything you need first. Other flash areas are not securely erased.")
    if input("Type FLASH to continue: ") != "FLASH":
        raise SystemExit("Cancelled. Nothing written.")
    subprocess.run(cmd+["write-flash","0x0",str(IMAGE)],check=True)
    subprocess.run(cmd+["verify-flash","0x0",str(IMAGE)],check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port")
    parser.add_argument("--mode",choices=["setup","flash","check","list","clear"])
    args = parser.parse_args()
    if args.mode=="check":
        return check_image(IMAGE)
    from serial.tools import list_ports
    choices = [p for p in list_ports.comports() if p.vid is not None]
    for i,p in enumerate(choices,1):
        print(i,p.device,p.description)
    if args.mode=="list":
        return
    if not args.port and not choices:
        raise ValueError("No USB serial board detected. Use a data cable or specify --port.")
    port = args.port
    if not port:
        i=int(input("Choose USB port number: "))
        if not 1<=i<=len(choices):
            raise ValueError("Unknown port.")
        port = choices[i-1].device
    mode = args.mode or input("Type flash for first install or setup to change settings: ").strip()
    if mode=="clear" and args.mode=="clear":
        import serial
        with serial.Serial(port,115200,timeout=.4) as dev:
            read_until(dev,b"HIFJORD-REMOTE 1",12,True)
            if input("Type CLEAR to forget the saved settings: ")=="CLEAR":
                dev.write(b"HIFJORD-CLEAR\n")
                read_until(dev,b"CLEARED",5)
        return
    if mode=="flash":
        flash(port)
        time.sleep(1)
    if mode in ("flash","setup"):
        configure(port)
    else:
        raise ValueError("Choose flash or setup.")


if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError,subprocess.CalledProcessError,EOFError,KeyboardInterrupt) as error:
        sys.exit(str(error) or "Cancelled.")
