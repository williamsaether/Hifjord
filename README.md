![Hifjord — Spotify Connect for the receiver you already own](Brand/header.svg)

**Hifjord** makes an old network receiver show up in Spotify. It runs on a computer in your home, such as a Raspberry Pi 2, a home server or a Mac. Anyone on your Wi-Fi can then pick the receiver in the Spotify app and press play.

```
Spotify on your phone  →  Hifjord on your network  →  AirPlay  →  old receiver
```

It is made for receivers like the Marantz M-CR610, which still work well but lost their streaming support. No cable to the receiver is needed. You need **Spotify Premium**.

## What runs where

| Device | Spotify Connect | Sends music to an AirPlay receiver | Receiver power and phone remote |
| --- | --- | --- | --- |
| Raspberry Pi 2 or newer, Linux server | Yes | Yes | Yes |
| Mac | Yes | Yes | Yes |
| Windows PC | Yes | No, plays through the PC | Yes |
| Raspberry Pi 1 / Zero | Yes | No, plays through the Pi | Yes |
| [ESP32-WROOM-32](ESP32/README.md) | **No** | **No audio at all** | Yes |
| Arduino Uno and similar | No, far too little memory | No | No |

## Install

You need Python 3.8 or newer. There are no Python packages to install.

**Raspberry Pi and Linux**

```sh
sudo apt install git python3 libasound2 libatomic1
git clone https://github.com/williamsaether/Hifjord.git
cd Hifjord/Server
python3 hifjord.py setup
python3 hifjord.py
```

On newer Debian and Ubuntu releases the sound library is called `libasound2t64`.

**Mac:** run `brew install go-librespot` first, then the same commands from `git clone`.

**Windows**

1. Install Python from python.org and [MSYS2](https://www.msys2.org) in its default folder. The Spotify player needs audio libraries from MSYS2.
2. Open MSYS2 and run `pacman -S mingw-w64-x86_64-libvorbis mingw-w64-x86_64-flac mingw-w64-x86_64-mpg123`.
3. Download this repository, open a terminal in `Server`, then run `py hifjord.py setup` and `py hifjord.py`.

Setup lists the AirPlay receivers it finds and asks for a starting volume. **Start low.** Then open Spotify on your phone, tap the devices button and choose the receiver.

**Docker on Linux**

```sh
docker build -t hifjord Server
docker run --rm -it --network host -v hifjord:/data hifjord setup
docker run -d --name hifjord --restart unless-stopped --network host -v hifjord:/data hifjord
```

### Start automatically on Linux

Save this as `~/.config/systemd/user/hifjord.service`, with the path to your copy:

```ini
[Service]
ExecStart=/usr/bin/python3 %h/Hifjord/Server/hifjord.py
Restart=on-failure
RestartSec=15

[Install]
WantedBy=default.target
```

Then run `systemctl --user enable --now hifjord` and `sudo loginctl enable-linger $USER`.

## What it does

- **Keeps the start of the song.** Music waits while the receiver powers on.
- **Turns the receiver on and off.** This works with the Marantz M-CR610, older Denon and Marantz models, Yamaha MusicCast and Onkyo eISCP. Standby comes 15 minutes after the music stops, only if Hifjord turned the receiver on and nobody has changed its input.
- **Lets go when you are done.** After 20 seconds of silence the AirPlay connection closes, so others can use the receiver.
- **Phone remote.** Setup prints a private link with playback, volume, power and a sleep timer. Show it again with `python3 hifjord.py link`. Install `python3-segno` to get a QR code too.

## Good to know

- Pausing and skipping take a couple of seconds to reach the receiver, because AirPlay buffers audio.
- Spotify can refuse some tracks or accounts in unofficial players. Those tracks are skipped.
- Receivers that need an AirPlay password or Apple TV pairing are not supported.
- The phone remote uses unencrypted HTTP on port 8090. Use it on a network you trust and never forward the port. Settings and the saved Spotify login are in `~/.config/hifjord`, readable only by your user. There is no telemetry.

## Tested so far

The whole path from audio pipe to AirPlay has been tested on 32-bit and 64-bit ARM Linux against a virtual receiver. Automated tests start Hifjord on Windows, macOS and Linux. Spotify playback to a physical receiver, and running on a physical Raspberry Pi, still need testing. Please [open an issue](https://github.com/williamsaether/Hifjord/issues) with your receiver model and what happened.

## Also here

- [Hifjord for Mac](Mac/README.md): an optional menu bar app for switching Mac audio outputs.
- [Hifjord Remote for ESP32](ESP32/README.md): receiver power and volume from a tiny board. **It cannot play music and has no Spotify Connect.**

## Credits

Hifjord downloads and runs [go-librespot](https://github.com/devgianlu/go-librespot) (GPL-3.0) for Spotify and [libraop](https://github.com/philippe44/libraop) (MIT) for AirPlay. It is not affiliated with Spotify, Apple or any receiver maker.
