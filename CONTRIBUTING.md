# Contributing

Hifjord belongs to everyone who uses it. Issues, pull requests, ideas and corrections are all welcome, whether you write code or not.

## Without writing code

- [Add your receiver](https://github.com/williamsaether/Hifjord/issues/new) to what we know. Say which model it is and what worked.
- Report a bug: what you did, what happened, and what Hifjord runs on.
- Help someone in the [open issues](https://github.com/williamsaether/Hifjord/issues), or improve the README.

Leave out your Spotify name, Spotify key and private phone link. Logs and `config.json` can contain them.

## With code

1. Fork the repository and make a branch.
2. Make your change. For something big, open an issue first so nobody does the same work twice.
3. Run the tests: `cd Server && python3 -m unittest test_hifjord`. They need no receiver and no Spotify account.
4. Open a pull request. Say what it changes and which equipment you tried it on. "Not tried on a real receiver" is fine, just say so.

GitHub runs the tests on Linux, macOS and Windows for every pull request.

What you contribute is shared under the same license as the part you change: [GPL-3.0](LICENSE), or MIT for `Server/sender`. You keep the copyright to your own work.

## Finding your way

| Where | What |
| --- | --- |
| `Server/hifjord.py` | The whole server. Uses only Python's standard library, so it stays easy to install |
| `Server/remote.html` | The phone remote |
| `Server/capture.swift` | Takes the player's sound on a Mac |
| `Server/sender/` | Our additions to the AirPlay sender |
| `ESP32/`, `Mac/` | The separate remote and menu bar app |

To add power control for another brand, start with `DRIVERS`, `COMMANDS` and `class Receiver` in `hifjord.py`.

## Good places to start

- Sending to a receiver from Windows
- Trying a Raspberry Pi, a NAS, or any receiver not in the [list](README.md#tested-so-far)
- Moving Spotify's slider when someone turns the knob on the receiver
