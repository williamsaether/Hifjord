#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .build/loopback
xcrun swiftc -module-cache-path .build/cache Sources/{Remote,Receiver}.swift Tests/RemoteCheck.swift -o .build/loopback/probe
cp ../Server/remote.html .build/loopback/
.build/loopback/probe
