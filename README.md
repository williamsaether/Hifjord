![SoundJetty — Your audio outputs, one menu away](Brand/header.svg)

**SoundJetty** puts Mac audio outputs, nearby AirPlay speakers and playback controls in the menu bar. Use it with Spotify or Apple Music, or just switch outputs. No special receiver required.

No Mac running all day? [SoundJetty Lite](Lite/README.md) puts receiver controls and a phone remote on an ESP32-WROOM-32 board. It does not play audio.

## Try it

Build with Xcode Command Line Tools on a recent Mac. Developed on Apple silicon with Swift 6.4.

```sh
git clone https://github.com/williamsaether/SoundJetty.git
cd SoundJetty
./build.sh
open .build/SoundJetty.app
```

1. Click **SJ → Choose output**. Select a Mac output or a nearby AirPlay destination. Switching affects **all Mac audio** unless you use player-only routing below. Start at a low volume.
2. Choose **Pin this output** to move it to the top. Use **Return to** to switch back after a successful change.
3. Under **Player**, choose Spotify or Music. Open the player, allow Automation when prompted, then try the transport controls or adjust player volume in five-point steps.
4. Choose **Sleep timer** to pause the selected app after 15, 30, 45, 60 or 90 minutes. Changing players or quitting cancels the timer. If the Mac sleeps, the timer runs when it wakes.

## Route only the player

**Route only Spotify to** (or Music) sends that player to the chosen output while other apps keep the normal Mac output. Open the player first and allow System Audio Recording when prompted. SoundJetty passes the audio through and does not save it. This works with outputs the Mac lists as audio devices. AirPlay speakers work here only with Apple Music. Spotify over AirPlay still has to use the Mac-wide output.

## Output profiles

Each output keeps its own profile under **Output profile**:

- **Player volume on connect** sets a starting level.
- **Connect at launch** selects the output when SoundJetty opens.
- **Reconnect if lost** retries after 2, 5, 12 and 30 seconds, then stops. Choosing another output cancels it, and **Pause on output change** takes priority.
- **Receiver** adds power, mute and volume for Denon or Marantz (legacy HTTP), Yamaha MusicCast or Onkyo eISCP receivers. Support varies by model. **Wake on connect** powers the receiver on first.

## Phone remote

Choose **Phone remote → Start on** your Mac's address and scan the QR code on the same Wi-Fi. No phone app is needed. It is off until you start it, and stopping it invalidates the link. The link uses unencrypted local HTTP, and anyone who has it can control playback, volume and receiver power, so use it only on a trusted network.

## When a speaker goes quiet

**Check connection…** compares the selected destination with the Mac’s actual output and reads the player’s state and volume. It also checks power, input, mute and the AirPlay display for the optional receiver. These are status checks. No microphone, recording or test sound is involved.

**Pause on output change** is optional. Turn it on with the player open and the desired output connected, or connect through SoundJetty afterwards. Once armed, leaving that output outside SoundJetty pauses the selected player and stops automatic routing. This includes manual changes in Control Center. It reacts after macOS reports the change, so a brief sound can escape. Reconnect through SoundJetty to rearm. The preference persists across launches.

## Follow playback

**Follow Spotify** or **Follow Music** switches to your selected destination when playback starts. The menu shows the current track and artist while following. The dot beside SJ means automation is on. It checks the selected player every three seconds and prevents idle system sleep. Keep a laptop lid open. Switching players or destinations turns off following.

For phone control, sign in to Spotify on the Mac and select **the Mac’s name** in Spotify on your phone. The official Mac app handles streaming. SoundJetty has no Spotify credentials or independent Connect endpoint. The start of a track can play through the previous output while a speaker wakes. Connect before pressing play for a quiet start.

| Destination | How it works |
| --- | --- |
| Built-in speakers, USB, HDMI, connected Bluetooth devices | Selects the default output through Core Audio. Pair Bluetooth speakers in macOS first. |
| AirPlay speakers and receivers | Finds local AirPlay and RAOP advertisements with Bonjour. Pin Sound in the Mac menu bar and allow Accessibility for automatic selection. If the exact name is missing, use Control Center → Sound. Some advertised devices may be unavailable to macOS. |
| Marantz M-CR610 | Optional direct power, mute, receiver volume and idle standby using the local network. Choose the dedicated entry for these controls. |

## Optional receiver integration

Choose **Set up Marantz controls** and enter the private IPv4 address from Setup → Network → Network Information. Enable Network Control on the receiver for standby wake. See the [receiver manual](https://manuals.marantz.com/MCR610/EU/EN/download.php?filename=/MCR610/EU/EN/pdf/MCR610_EU_EN.pdf#page=87).

Only a receiver woken by automatic routing is eligible for standby after 15 minutes of idle playback. The app checks the network input, AirPlay display and Mac output. Losing status or changing input cancels ownership. Other apps sharing that same output can be interrupted, so disable following for shared listening. A manual wake leaves power management to you. Quitting leaves the output selected.

## Privacy and verification

Settings and favorites live in macOS preferences. Local Network access supports speaker discovery and receiver control. The optional receiver protocol uses unencrypted HTTP on your trusted LAN. Accessibility is only used for the Sound menu. No telemetry or cloud backend. Builds are locally signed and rebuilding can require granting permissions again.

- `./build.sh` runs offline checks, builds the app and verifies the signature.
- `bash Tests/remote.sh` checks the phone remote on loopback, including rejected and expired links.
- `bash Tests/scripts.sh` compiles the player commands without executing them. Requires both players installed.
- `.build/check <receiver-ip>` is an optional read-only Marantz status probe.
- To check Bonjour and Core Audio discovery, run `xcrun swiftc Sources/{Outputs,Route}.swift Tests/Discovery.swift -o .build/discover && .build/discover` in zsh or bash after building.

Experimental release. Discovery and Marantz status have been verified on a Mac. Automatic AirPlay selection depends on the macOS menu layout and still needs end-to-end testing. Player-only routing and the Denon, Yamaha and Onkyo controls pass offline checks but have not been tested with real playback or hardware. No affiliation with the device or player vendors.
