#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
app=".build/SoundJetty.app"
mkdir -p "$app/Contents/"{MacOS,Resources}
export CLANG_MODULE_CACHE_PATH="$PWD/.build/cache"
# xcrun avoids older toolchains earlier in PATH, such as swiftly.
xcrun swiftc Sources/{Receiver,Outputs,Route,ProfilesCore,Hardware,Isolation,Remote}.swift Tests/Check.swift Tests/Features.swift -o .build/check
.build/check
xcrun swift Brand/render.swift
cp Resources/remote.html "$app/Contents/Resources/"
cp Info.plist "$app/Contents/"
xcrun swiftc -O Sources/*.swift -o "$app/Contents/MacOS/SoundJetty"
codesign --force --sign - "$app"
codesign --verify --strict "$app"
