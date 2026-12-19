#!/bin/sh
# Builds libraop's command-line sender with song information and volume control added. Usage: build.sh OUTPUT [macos|linux] [arm64|aarch64|arm|x86_64]
# CC and CXX select the compilers, also for cross builds.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
case $1 in /*) out=$1;; *) out=$PWD/$1;; esac
os=$2; arch=$3
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
git clone -q https://github.com/philippe44/libraop "$work/raop"
cd "$work/raop"
git checkout -q 3f3cda56d0c0293678009af8fc331c4eb0cee445
git submodule update -q --init --depth 1
git apply "$here/control.patch"
t=$os/$arch
flags="-O2 -DNDEBUG -D_GNU_SOURCE -DOPENSSL_SUPPRESS_DEPRECATED -DSSL_STATIC_LIB -w -ffunction-sections -fdata-sections
  -Icrosstools/src -Isrc -Ilibcodecs/targets/include/addons -Ilibmdns/targets/include/mdnssvc -Ilibmdns/targets/include/mdnssd
  -Ilibopenssl/targets/$t/include"
for f in crosstools/src/cross_log.c crosstools/src/cross_ssl.c crosstools/src/cross_util.c crosstools/src/cross_net.c \
  crosstools/src/platform.c src/cliraop.c; do ${CC:-cc} $flags -c "$f" -o "$work/$(basename "$f" .c).o"; done
if [ "$os" = macos ]; then end="-Wl,-dead_strip -framework CoreFoundation"; else end="-Wl,--gc-sections -static-libstdc++ -static-libgcc -latomic -s"; fi
${CXX:-c++} "$work"/*.o targets/$t/libraop.a libcodecs/targets/$t/libcodecs.a libmdns/targets/$t/libmdns.a \
  libopenssl/targets/$t/libopenssl.a -lpthread -ldl -lm $end -o "$out"
