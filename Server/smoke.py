"""Install the real programs with default answers and start Hifjord without a Spotify key. Used by CI."""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
    env = dict(os.environ, HIFJORD_HOME=home)
    script = str(Path(__file__).with_name("hifjord.py"))
    subprocess.run([sys.executable, script, "setup"], input="\n" * 8, text=True, env=env, check=True,
                   stdout=subprocess.DEVNULL)  # The output contains the private link.
    key = json.loads((Path(home) / "config.json").read_text())["receivers"][0]["key"]
    server = subprocess.Popen([sys.executable, script], env=env)
    try:
        end = time.monotonic() + 90
        while time.monotonic() < end:
            if server.poll() is not None:
                sys.exit("Hifjord stopped early")
            try:
                request = urllib.request.Request("http://127.0.0.1:8090/api/status", b"", {"Authorization": "Bearer " + key})
                with urllib.request.urlopen(request, timeout=10) as reply:
                    state = json.loads(reply.read())
                if "key is missing" in state["track"]:
                    print("Ready:", state["track"], "| output:", state["output"])
                    break
            except OSError:
                pass
            time.sleep(0.5)
        else:
            sys.exit("Hifjord did not become ready")
    finally:
        server.terminate()
        server.wait()
