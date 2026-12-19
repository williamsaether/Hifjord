![SoundJetty — Marantz controls for the Mac menu bar](Brand/header.svg)

**An experimental macOS remote for the Marantz M-CR610.** Use Spotify on your phone to control the official Spotify desktop player. SoundJetty watches the Mac player, wakes the receiver and helps route Mac audio over AirPlay. You can also use power, mute and volume on their own.

```
Phone → Spotify Connect → Spotify on Mac → macOS AirPlay → Marantz
                               ↓
                          SoundJetty → receiver controls over LAN
```

## Build on your Mac

Use a recent macOS release with Xcode Command Line Tools. Developed on Apple silicon with Swift 6.4. No third-party packages, Spotify keys or account passwords.

```sh
git clone https://github.com/williamsaether/SoundJetty.git
cd SoundJetty
./build.sh
open .build/SoundJetty.app
```

The build runs the tests, renders the icon and signs locally. This is an ad-hoc build. Rebuilding can require granting permissions again.

## First listen

1. Connect the Mac and receiver to the same trusted LAN. Set **Setup → Network → Network Control → On** for wake from standby. Find the IPv4 address under **Network Information**. A DHCP reservation helps.
2. Enter the address when prompted. Allow Local Network access. Open **SJ** in the menu bar and check that the receiver name and volume look right.
3. Start with low volume. Choose **Wake and route Mac audio**. If needed, select the receiver manually in **Control Center → Sound**. This changes the Mac’s default output, including other apps. Check the output again when you finish.
4. Choose **Enable Spotify automation**. Allow Automation access to Spotify. Sign into the official desktop player and select **the Mac's name** from Spotify on your phone. The Mac needs to stay awake, connected and logged in. Keep a laptop lid open.
5. For optional automatic routing, pin **Sound** to the menu bar and grant SoundJetty Accessibility access in Privacy & Security. The app looks for an exact receiver name in the Sound menu. Menu layouts, languages and device names vary. Manual selection remains available.

## What to expect

- Automation starts disabled each launch. The dot beside SJ means it is enabled. The app asks Spotify for its player state every three seconds. The start of a song can play through the previous output while the receiver wakes. For quiet starts, route before pressing play.
- The Spotify slider controls the Mac player. Use SJ for direct receiver volume. Avoid large jumps when changing output devices.
- After a wake initiated by automation, 15 minutes of continuous idle can trigger standby. The app checks the network input, AirPlay display, Mac output name and Spotify state. Changing input or losing status cancels ownership. A manual wake leaves standby to you. Other apps using that same AirPlay output are indistinguishable, so disable automation for shared listening.
- Disabling or quitting leaves the current sound output selected. After automatic standby the app tries to restore the previous output. Use Control Center if needed.
- The app stores the receiver address in macOS preferences. Receiver control uses unencrypted local HTTP. Keep it on a trusted LAN. It has no cloud backend or telemetry.

## Verification and limits

The M-CR610 status endpoint and one-step receiver volume changes have been checked on hardware. Automatic routing and full Spotify-to-speaker playback still need listening tests. This is a Mac companion, with no independent Spotify endpoint or audio decoder. No affiliation with Spotify, Apple or Marantz.

Run `./build.sh` for local checks. The optional read-only probe `.build/check <receiver-ip>` prints receiver identity, status and the AirPlay display flag. See the [M-CR610 manual](https://manuals.marantz.com/MCR610/EU/EN/download.php?filename=/MCR610/EU/EN/pdf/MCR610_EU_EN.pdf#page=87) for network settings.
