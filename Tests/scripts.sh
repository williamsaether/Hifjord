#!/bin/bash
# Compile only. No events are sent to either player.
set -eu
mkdir -p .build
for bundle in com.spotify.client com.apple.Music; do
  osacompile -o ".build/$bundle.scpt" -e "tell application id \"$bundle\"" \
    -e 'previous track' -e 'playpause' -e 'next track' -e 'pause' \
    -e 'set sound volume to sound volume' -e 'set activeState to player state is playing' \
    -e 'return name of current track & " · " & artist of current track' -e 'end tell'
done
