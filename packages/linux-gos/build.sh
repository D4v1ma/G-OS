#!/bin/bash
# packages/linux-gos/build.sh OUTDIR — build the G-OS kernel (as root, in an Arch
# Linux container). Uses Arch's current linux-zen packaging + gos-overrides.sh.
# Does nothing if OUTDIR already holds the current version (CI caches OUTDIR).
set -euo pipefail
OUT=$(readlink -f "${1:-out}")
here=$(dirname "$(readlink -f "$0")")
mkdir -p "$OUT"
pacman -Syu --noconfirm --needed base-devel git sudo >/dev/null
id builder >/dev/null 2>&1 || useradd -m builder
echo 'builder ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/builder
work=/home/builder/linux-gos
rm -rf "$work"
sudo -u builder git clone -q --depth 1 https://gitlab.archlinux.org/archlinux/packaging/packages/linux-zen.git "$work"
cat "$here/gos-overrides.sh" >> "$work/PKGBUILD"
cd "$work"
ver=$(sudo -u builder makepkg --printsrcinfo | awk -F' = ' '/^\tpkgver/{v=$2} /^\tpkgrel/{r=$2} END{print v "-" r}')
echo "linux-gos version: $ver"
if compgen -G "$OUT/linux-gos-$ver-*.pkg.tar.zst" >/dev/null && compgen -G "$OUT/linux-gos-headers-$ver-*.pkg.tar.zst" >/dev/null; then
    echo "linux-gos $ver is already built (cache hit)"
    exit 0
fi
sudo -u builder MAKEFLAGS="-j$(nproc)" makepkg -s --noconfirm --skippgpcheck --nocheck
rm -f "$OUT"/linux-gos-*.pkg.tar.zst
cp ./*.pkg.tar.zst "$OUT/"
ls -la "$OUT"
