# Hifjord Remote · ESP32-WROOM-32

> **Remote control only. Remote does NOT support Spotify Connect, AirPlay or any audio streaming.** It cannot play music. For a device that plays Spotify by itself, use [Hifjord](https://github.com/williamsaether/Hifjord) on a Raspberry Pi 2 or similar.

A standalone web remote for an existing network receiver. Power, volume, mute and a 30-minute standby timer run on the board. Once set up, the Mac can be off.

## Hardware

Use a **classic ESP32-WROOM-32 development board with USB serial and at least 4 MB flash**, a USB data cable and 2.4 GHz password-protected Wi-Fi. No PSRAM or audio hardware is needed. A bare module needs a suitable programming board. This image targets classic ESP32 only. Do not use it on C3, S3, ESP8266, secure-boot or flash-encrypted boards.

## Install from a release

1. Download and unzip the Remote installer from [Hifjord releases](https://github.com/williamsaether/Hifjord/releases). Use Python 3.10 or newer. Connect one board and close any serial monitor.
2. From a Mac terminal in the unzipped folder, run `bash Install.command`. The script installs the pinned tools in a temporary Python environment. It requires internet access. For a manual install on another platform, use a Python virtual environment, then `python -m pip install -r requirements.txt` and `python install.py`.
3. Select the correct port. Choose **flash** for the first installation. The installer checks the file and asks esptool to check the chip and flash size. It cannot identify a particular development board from the CPU alone. **FLASH overwrites existing firmware and settings.** Back them up first. If connection fails, hold BOOT while esptool connects and release when it reports the chip.
4. After verification, enter the Wi-Fi name, password, receiver IPv4 address and receiver protocol. The private QR code appears in Terminal. Scan it on your phone on the same trusted LAN. Save the complete link, including the part after #. Use Safari → Share → Add to Home Screen if desired.
5. Reserve the board and receiver addresses in your router. You can unplug the board from your Mac and power it from a USB supply.

**Setup** replaces Wi-Fi and receiver settings and rotates the remote key over USB without reflashing. If you lose the URL, run setup again. Use `bash Install.command --mode clear` to forget settings on the device. This is not a secure erase.

## Compatibility and privacy

- `marantz` uses the M-CR610 HTTP endpoints. Enable Network Control in standby.
- `denon` uses legacy main-zone HTTP on port 80. `yamaha` uses MusicCast main zone. `onkyo` uses eISCP on TCP 60128. Availability depends on model and firmware.
- Local HTTP is unencrypted. Only share the link with people you trust, never forward the port and use a trusted network. The Wi-Fi password and remote key reside in the board's unencrypted flash. USB access allows reconfiguration. There is no telemetry.
- The timer requests standby even after an input change. Power loss cancels the timer. Network outages can prevent the command. The remote reports a sent command separately from receiver status.
- Experimental. Verified by compiling the image, inspecting headers and testing the installer offline. Real USB writes and radio operation still need hardware testing.

## Build from source

In this directory, activate a Python environment and install `platformio` plus `requirements.txt`. Run `pio run -e esp32`, then `python package.py`. The merged image and installer are under `.pio/Hifjord-Remote`. Run `python .pio/Hifjord-Remote/install.py --mode check` for offline verification. The installer writes this **merged** image at offset 0. Do not substitute the individual app binary.

Built with [Arduino-ESP32](https://github.com/espressif/arduino-esp32) and [PlatformIO Espressif32](https://github.com/platformio/platform-espressif32). See the pinned platform version in platformio.ini. Their respective licenses apply.
