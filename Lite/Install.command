#!/bin/bash
set -eu
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null; then
  echo "Install Python 3.10 or newer from python.org first."
  exit 1
fi
# Use a fresh private directory on shared machines.
envdir="$(mktemp -d "${TMPDIR:-/tmp}/soundjetty.XXXXXXXX")"
trap 'rm -rf -- "$envdir"' EXIT
python3 -m venv "$envdir"
"$envdir/bin/python" -m pip install --disable-pip-version-check -q -r requirements.txt
"$envdir/bin/python" install.py "$@"
