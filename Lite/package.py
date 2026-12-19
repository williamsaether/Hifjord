"""Build a portable installer folder from PlatformIO output."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

here = Path(__file__).resolve().parent
build = here / ".pio/build/esp32"
dist = here / ".pio/SoundJetty-Lite"
dist.mkdir(exist_ok=True, parents=True)
binary = dist / "soundjetty-wroom32.bin"
packages = Path(os.environ.get("PLATFORMIO_PACKAGES_DIR", Path.home()/".platformio/packages"))
ota = packages/"framework-arduinoespressif32/tools/partitions/boot_app0.bin"
for name in ("bootloader.bin", "firmware.bin"):
    subprocess.run([sys.executable, "-m", "esptool", "--chip", "esp32", "image-info", build/name],check=True)
subprocess.run([sys.executable, "-m", "esptool", "--chip", "esp32", "merge-bin",
                "-o", binary, "0x1000", build/"bootloader.bin", "0x8000", build/"partitions.bin",
                "0xe000", ota, "0x10000", build/"firmware.bin"],check=True)
binary.with_suffix(".sha256").write_text(hashlib.sha256(binary.read_bytes()).hexdigest()+"\n")
for name in ("Install.command","install.py","requirements.txt","README.md"):
    shutil.copy2(here/name,dist/name)
print(shutil.make_archive(str(dist),"zip",dist.parent,dist.name))
