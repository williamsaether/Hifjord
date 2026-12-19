#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
app=".build/SoundJetty.app"
mkdir -p "$app/Contents/"{MacOS,Resources}
export CLANG_MODULE_CACHE_PATH="$PWD/.build/cache"
swiftc Sources/{Receiver,Outputs,Route}.swift Tests/Check.swift -o .build/check
.build/check
swift Brand/render.swift
cp Info.plist "$app/Contents/"
swiftc -O Sources/*.swift -o "$app/Contents/MacOS/SoundJetty"
codesign --force --sign - "$app"
codesign --verify --strict "$app"
