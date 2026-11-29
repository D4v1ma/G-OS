#!/bin/bash
# build.sh — build the G-OS live ISO on an Arch Linux machine.
#
#   sudo ./build.sh            full build: gos-tools + AUR apps -> local repo -> ISO in ./out
#   sudo ./build.sh --no-aur   skip pre-building AUR apps (the installer builds them with paru)
#
# Needs: archiso, base-devel, git, librsvg (and ~20 GB free). Run with sudo from a normal
# user account: packages are built as that user (makepkg refuses to run as root).
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
ROOT=$PWD
OUT=$ROOT/out
WORK=$ROOT/work
PROFILE=$WORK/profile
REPO=$WORK/repo
NO_AUR=0
[[ ${1:-} == --no-aur ]] && NO_AUR=1

P=$'\e[1;38;2;168;85;247m'; N=$'\e[0m'
step() { printf '\n%s==> %s%s\n' "$P" "$*" "$N"; }
die()  { printf '\e[1;31merror:\e[0m %s\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "run with sudo"
[[ -n ${SUDO_USER:-} && $SUDO_USER != root ]] || die "run via sudo from a normal user (needed for makepkg)"
command -v mkarchiso >/dev/null || die "install archiso first: pacman -S archiso"
[[ -d /usr/share/archiso/configs/releng ]] || die "archiso releng profile not found"
BUILDER=$SUDO_USER
# no -debug split packages (they would only bloat the ISO's local repo)
as_builder() { sudo -u "$BUILDER" -H "$@"; }
MKCONF=$WORK/makepkg.conf

step "Preparing work directory"
rm -rf "$PROFILE" "$WORK/archiso"
mkdir -p "$WORK" "$REPO" "$OUT"
chown "$BUILDER": "$WORK" "$REPO"
cp -r /usr/share/archiso/configs/releng "$PROFILE"
{ cat /etc/makepkg.conf; for f in /etc/makepkg.conf.d/*.conf; do [[ -r $f ]] && cat "$f"; done
  echo 'OPTIONS=(!debug "${OPTIONS[@]}")'; } > "$MKCONF"
chmod 644 "$MKCONF"

step "Regenerating branding assets"
if command -v rsvg-convert >/dev/null; then as_builder make -s assets; fi

step "Building gos-tools"
as_builder rm -f packages/gos-tools/*.pkg.tar.zst
(cd packages/gos-tools && as_builder makepkg --config "$MKCONF" -f --nodeps --noconfirm)
rm -f "$REPO"/gos-tools-*.pkg.tar.zst "$REPO"/linux-gos-*.pkg.tar.zst
cp packages/gos-tools/*.pkg.tar.zst "$REPO/"

# packages built elsewhere (the G-OS kernel, built by CI or packages/linux-gos/build.sh)
if compgen -G "packages/prebuilt/*.pkg.tar.zst" >/dev/null; then
    step "Adding pre-built packages: $(cd packages/prebuilt && echo *.pkg.tar.zst)"
    cp packages/prebuilt/*.pkg.tar.zst "$REPO/"
else
    echo "  (no packages/prebuilt — the ISO will offer the stock Arch kernels only)"
fi

# the online [gos] repo only carries what G-OS itself builds; AUR apps update through paru
rm -rf "$OUT/repo"; mkdir -p "$OUT/repo"
cp "$REPO"/gos-tools-*.pkg.tar.zst "$OUT/repo/"
compgen -G "$REPO/linux-gos-*.pkg.tar.zst" >/dev/null && cp "$REPO"/linux-gos-*.pkg.tar.zst "$OUT/repo/"
repo-add -q "$OUT/repo/gos.db.tar.gz" "$OUT/repo"/*.pkg.tar.zst
# release assets cannot be symlinks: store the databases under the names pacman requests
for f in gos.db gos.files; do rm -f "$OUT/repo/$f"; cp "$OUT/repo/$f.tar.gz" "$OUT/repo/$f"; done

if [[ $NO_AUR -eq 0 ]]; then
    step "Building AUR packages"
    mkdir -p "$WORK/aur"; chown "$BUILDER": "$WORK/aur"
    grep -v '^\s*#' iso/aur-packages.txt | sed '/^\s*$/d' | while read -r pkg; do
        d="$WORK/aur/$pkg"
        if [[ -d $d/.git ]]; then as_builder git -C "$d" pull -q --ff-only || true
        else as_builder git clone -q "https://aur.archlinux.org/$pkg.git" "$d"; fi
        for k in $(cd "$d" && as_builder makepkg --printsrcinfo | awk -F' = ' '/validpgpkeys/{print $2}'); do
            as_builder gpg --batch --recv-keys "$k" >/dev/null 2>&1 || true
        done
        if (cd "$d" && as_builder makepkg --config "$MKCONF" -s --noconfirm --needed -f); then
            find "$d" -maxdepth 1 -name '*.pkg.tar.zst' ! -name '*-debug-*' -exec cp {} "$REPO/" \;
        else
            echo "  !! $pkg failed to build — it will be built by paru at install time"
        fi
    done
fi

step "Creating the local [gos] repository"
rm -f "$REPO"/gos.db* "$REPO"/gos.files*
repo-add -q "$REPO/gos.db.tar.gz" "$REPO"/*.pkg.tar.zst
mkdir -p "$PROFILE/airootfs/opt/gos-repo"
cp "$REPO"/*.pkg.tar.zst "$REPO"/gos.db* "$REPO"/gos.files* "$PROFILE/airootfs/opt/gos-repo/"

step "Customising the archiso profile"
# overlay our live files
cp -rT iso/airootfs "$PROFILE/airootfs"
# packages
{ cat "$PROFILE/packages.x86_64"; grep -v '^\s*#' iso/packages.x86_64; } | sed '/^\s*$/d' | sort -u > "$PROFILE/packages.tmp"
mv "$PROFILE/packages.tmp" "$PROFILE/packages.x86_64"
# pacman.conf used by mkarchiso: enable multilib + our local repo
sed -i '/^#\[multilib\]/,/^#Include/ s/^#//' "$PROFILE/pacman.conf"
printf '\n[gos]\nSigLevel = Optional TrustAll\nServer = file://%s\n' "$REPO" >> "$PROFILE/pacman.conf"
# NetworkManager instead of releng's iwd + systemd-networkd
wants=$PROFILE/airootfs/etc/systemd/system
rm -f "$wants"/multi-user.target.wants/{iwd,systemd-networkd}.service \
      "$wants"/sockets.target.wants/systemd-networkd.socket \
      "$wants"/network-online.target.wants/systemd-networkd-wait-online.service \
      "$wants"/systemd-networkd-wait-online.service.wants/* 2>/dev/null || true
mkdir -p "$wants/multi-user.target.wants"
ln -sf /usr/lib/systemd/system/NetworkManager.service "$wants/multi-user.target.wants/NetworkManager.service"
ln -sf /usr/lib/systemd/system/bluetooth.service "$wants/multi-user.target.wants/bluetooth.service"
ln -sf /usr/lib/systemd/system/gos-live-setup.service "$wants/multi-user.target.wants/gos-live-setup.service"
ln -sf /usr/lib/systemd/system/gos-diag.service "$wants/multi-user.target.wants/gos-diag.service"
# identity + boot menu branding
sed -i -e 's/^iso_name=.*/iso_name="g-os"/' \
       -e 's/^iso_label=.*/iso_label="GOS_$(date --date="@${SOURCE_DATE_EPOCH:-$(date +%s)}" +%Y%m)"/' \
       -e 's|^iso_publisher=.*|iso_publisher="G-OS <https://github.com/D4v1ma/G-OS>"|' \
       -e 's/^iso_application=.*/iso_application="G-OS Live\/Install Medium"/' "$PROFILE/profiledef.sh"
grep -rlZ 'Arch Linux' "$PROFILE"/{syslinux,efiboot,grub} 2>/dev/null | xargs -0 -r sed -i 's/Arch Linux/G-OS/g'

step "Building the ISO (mkarchiso)"
mkarchiso -v -w "$WORK/archiso" -o "$OUT" "$PROFILE"
chown -R "$BUILDER": "$OUT"
step "Done: $(ls -1 "$OUT"/*.iso | tail -1)"
