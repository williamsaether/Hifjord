![Hifjord — Spotify Connect for the receiver you already own](Brand/header.svg)

**Hifjord** makes an old network receiver show up in Spotify. It runs on a computer in your home, such as a Raspberry Pi 2, a home server or an Apple Silicon Mac. Anyone on your Wi-Fi can then pick the receiver in the Spotify app and press play.

```
Spotify on your phone  →  Hifjord on your network  →  AirPlay  →  old receiver
```

It is made for receivers like the Marantz M-CR610, which still work well but lost their streaming support. No cable to the receiver is needed. Hifjord uses [Spotify Soloist](https://developer.spotify.com/documentation/soloist), Spotify's own player for home-built devices. You need **Spotify Premium** to create the personal key it runs on.

## Made together

Hifjord is a shared project, not a product. There are far too many old receivers for one person to own, so it gets better when people who use it add what they know. **Anyone is welcome to open issues, send pull requests and help decide where it goes.**

- **Got a receiver?** [Add it to the list](https://github.com/williamsaether/Hifjord/issues/new?title=Receiver%20test%3A%20&body=%2A%2AReceiver%20%28brand%20and%20model%29%3A%2A%2A%0A%2A%2AHifjord%20runs%20on%20%28for%20example%20Raspberry%20Pi%204%2C%20Mac%29%3A%2A%2A%0A%2A%2AHifjord%20version%3A%2A%2A%200.5.2%0A%0AWrite%20yes%2C%20no%20or%20not%20tried%3A%0A-%20Shows%20up%20in%20Spotify%3A%0A-%20Plays%20music%3A%0A-%20Turns%20on%20by%20itself%3A%0A-%20Volume%20follows%20Spotify%3A%0A-%20Shows%20the%20song%20on%20its%20display%3A%0A%0A%2A%2AAnything%20that%20went%20wrong%3A%2A%2A%0A%0APlease%20leave%20out%20your%20Spotify%20name%2C%20your%20Spotify%20key%20and%20your%20private%20phone%20link.%20Logs%20can%20contain%20them.%0A), whether it worked or not.
- **Found a bug or have an idea?** [Open an issue](https://github.com/williamsaether/Hifjord/issues).
- **Want to change something?** Fork it and send a pull request. [CONTRIBUTING.md](CONTRIBUTING.md) shows where things are and how to run the tests.

## What runs where

| Device | Spotify Connect | Sends music to an AirPlay receiver | Receiver power and phone remote |
| --- | --- | --- | --- |
| Raspberry Pi 2 or newer, Linux server | Yes | Yes | Yes |
| Mac with Apple Silicon, macOS 14.2 or newer | Yes | Yes | Yes |
| Windows PC | Yes | No, plays through the PC | Yes |
| Raspberry Pi 1 / Zero, Intel Mac | No, Spotify has no player for them | No | No |
| [ESP32-WROOM-32](ESP32/README.md) | **No** | **No audio at all** | Yes |
| Arduino Uno and similar | No, far too little memory | No | No |

## Install

You need Python 3.8 or newer. There are no Python packages to install.

First [create your Spotify Soloist key](https://developer.spotify.com/dashboard/soloist) with a Premium account. Setup asks for it. Keep it private: everyone who installs Hifjord needs their own.

**Raspberry Pi and Linux**

```sh
sudo apt install git python3 libatomic1 pulseaudio pulseaudio-utils
git clone https://github.com/williamsaether/Hifjord.git
cd Hifjord/Server
python3 hifjord.py setup
python3 hifjord.py
```

If the computer already uses PipeWire, as newer desktops do, leave out `pulseaudio` and install `pipewire-pulse` instead.

**Mac:** run `xcode-select --install` once, then the same commands from `git clone`. The first time music plays, macOS asks whether **Hifjord Audio** may record system audio. Choose Allow. It takes only the Spotify player's sound and saves nothing.

**Windows**

Install Python from python.org, download this repository and open a terminal in `Server`. Then run `py hifjord.py setup` and `py hifjord.py`.

**More than one receiver:** run setup once for each, then restart Hifjord. Each gets its own name in Spotify and its own phone link. They can play at the same time, but one Spotify account plays on one device at a time, so different music in two rooms takes two accounts. The same song in perfect sync across rooms is not supported. Use `python3 hifjord.py remove NAME` to take one away.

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

- **Keeps the start of the song.** Spotify pauses while the receiver powers on and connects, then plays from where it began. This takes a few seconds, or about half a minute for a Marantz M-CR610 that was switched off moments ago.
- **Turns the receiver on and off.** This works with the Marantz M-CR610, older Denon and Marantz models, Yamaha MusicCast and Onkyo eISCP. Standby comes 15 minutes after the music stops, only if Hifjord turned the receiver on and nobody has changed its input.
- **Reconnects when you choose it again in Spotify.** If someone switches the receiver off or picks another input, Spotify pauses instead of taking it back.
- **Lets go when you are done.** After 20 seconds of silence the AirPlay connection closes, so others can use the receiver.
- **Volume control.** By default the Spotify slider changes the receiver's volume. Start low. Full slider means full receiver volume unless you add a limit such as `"max": 30` to the receiver in `config.json`. Zero mutes playback. Soloist was silent below 12% in testing, so low nonzero settings normally move to 12%. One volume step down from the minimum mutes playback.
- **Shows the song, artist and time** on receivers with a display.
- **Phone remote.** Setup prints a private link with playback, volume, power and a sleep timer. Show it again with `python3 hifjord.py link`. Install `python3-segno` to get a QR code too.

### Keep the receiver knob independent

Add `"volume": "spotify"` to the receiver in `~/.config/hifjord/config.json` (Docker uses `/data/config.json`) and restart Hifjord. Set the physical volume low first. Spotify now adjusts the audio stream. The receiver's knob sets the loudest level you can reach, and the receiver control setting `max` does not apply. This mode uses a shorter AirPlay buffer, which may be less reliable on busy networks.

Some Marantz M-CR610 units reset to zero when AirPlay connects. Optionally add `"restore_volume_up_to": 3` alongside `"volume": "spotify"` with the Marantz driver. Hifjord restores the previous knob level only if it was between 1 and 3 and the receiver now reports zero. A previous level above 3 is left unrestored. Remove both settings to return to receiver control.

## Good to know

- Pausing and skipping take a couple of seconds to reach the receiver, because AirPlay buffers audio.
- Each version of Spotify's player stops working after 90 days. Hifjord downloads the current one every 30 days, while nothing is playing.
- Replace the Spotify key with `python3 hifjord.py key`.
- Receivers that need an AirPlay password or Apple TV pairing are not supported.
- The phone remote uses unencrypted HTTP on port 8090. Use it on a network you trust and never forward the port. Settings and the saved Spotify login are in `~/.config/hifjord`, readable only by your user. There is no telemetry.

## Tested so far

On 64-bit ARM Linux, two virtual receivers have played different sound at the same time, using a stand-in for the Spotify player. Automated tests start Hifjord on Windows, macOS and Linux. Spotify plays on a physical Marantz M-CR610 from a Mac, including waking it.

| Receiver | Runs on | Result |
| --- | --- | --- |
| Marantz M-CR610 | Mac | Plays, wakes up, shows the song and follows Spotify's volume |
| **Yours?** | | **[Add it](#made-together)** |

Not tried on real equipment yet: any other receiver, two receivers at once, a Raspberry Pi, and receivers that refuse volume commands.

## Also here

- [Hifjord for Mac](Mac/README.md): an optional menu bar app for switching Mac audio outputs.
- [Hifjord Remote for ESP32](ESP32/README.md): receiver power and volume from a tiny board. **It cannot play music and has no Spotify Connect.**

## Credits

Hifjord downloads and runs [Spotify Soloist](https://github.com/spotify/soloist), under Spotify's own terms, and [libraop](https://github.com/philippe44/libraop) (MIT) for AirPlay, with [small additions](Server/sender). It is not affiliated with Spotify, Apple or any receiver maker.

## License

Hifjord is free software under the [GNU General Public License v3.0](LICENSE). You may use, change and share it. If you share a changed version, share its source code under the same license. The additions to libraop in [Server/sender](Server/sender) are under libraop's own MIT license instead. Spotify Soloist is not part of Hifjord and has its own terms.
