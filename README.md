<p align="center">
  <img src="branding/logo-tile.svg" width="120" alt="G-OS logo">
</p>

<h1 align="center">G-OS</h1>

<p align="center">
  A Linux distribution built on <b>Bedrock Linux</b> (an Arch base plus an Ubuntu stratum), with the
  <b>Niri</b> scrolling-tiling compositor and visual editors for everything.
</p>

![Live ISO wallpaper](docs/screenshots/live-wallpaper.png)

## What you get

| Area | G-OS |
|---|---|
| Base | Arch Linux, converted to **Bedrock Linux** on first boot. An **Ubuntu** stratum is fetched so `apt`/`.deb` software runs alongside pacman software |
| Desktop | **Niri** + Waybar + fuzzel + mako, with a purple G theme throughout |
| Packages | `pacman` · **paru** for the AUR · **gemerge**, which compiles Arch/AUR PKGBUILDs from source with your own `CFLAGS`, Gentoo-style. `gpkg` is one front-end that uses the mode you picked |
| Installer | `installgos`: an archinstall-style menu that runs in the terminal. It can open the **visual Niri editor** and **Waybar settings** before you install |
| Settings | **G-OS Settings** for the system, plus a **separate Waybar settings app** and the **Niri Desktop Editor** |
| Apps | LazyVim, Zen Browser, Claude, GitHub, Netflix, mpv, VLC, Steam, Vesktop, Dolphin, Spotify, and kitty **or** foot (you choose during install) |
| Branding | A stylised purple **G**: logo, icons, wallpapers, boot menu, and a truecolor ANSI G each time you open a terminal |

## Screenshots

| Installer (`installgos`) | Niri Desktop Editor |
|---|---|
| ![installer](docs/screenshots/installer.png) | ![niri editor](docs/screenshots/niri-editor.png) |
| **G-OS Settings** | **Waybar Settings** |
| ![settings](docs/screenshots/settings.png) | ![waybar](docs/screenshots/waybar-settings.png) |

## Using the live ISO

1. Boot the ISO. It logs in automatically and starts Niri. The wallpaper says *“Type installgos in the terminal to start the G-OS install”*, and a terminal opens showing the purple G.
2. If you need Wi-Fi, connect with `nmtui` first.
3. Type `installgos`.
4. Go through the menu. The **Desktop (Niri) — visual editor** entry opens the GUI editor on top of the installer. Whatever you save there becomes your desktop after the install.
5. Choose **Install G-OS**, then reboot.
6. On first boot, `gos-bedrock-hijack.service` turns the system into Bedrock and reboots once. After that, `gos-bedrock-strata.service` fetches the Ubuntu stratum in the background.

Useful shortcuts: `Super+T` terminal · `Super+D` launcher · `Super+,` settings · `Super+O` overview · `Super+Shift+/` all shortcuts.

## Kernel and gaming

* **linux-gos** is the default kernel. It is Arch's `linux-zen` packaging with G-OS settings on top
  (`packages/linux-gos/`): full preemption, 1000 Hz, `ntsync` for Wine/Proton, BBR, THP on request, `-O3`,
  no debug info. CI builds it (1–2 h, then cached) and publishes it with `gos-tools` to the online `[gos]`
  repository, so installed systems get kernel updates with `gpkg update`. The stock Arch `linux` kernel is
  installed alongside as a fallback boot entry.
* **Steam + gaming tools:** Steam, GameMode, Gamescope, MangoHud (with a G-OS theme), 32-bit Vulkan drivers,
  gaming sysctls (`vm.max_map_count`, no split-lock penalty), `/dev/ntsync` access, and Niri window rules
  that open Steam games fullscreen with variable refresh rate. **Settings → Gaming** sets MangoHud/Proton
  options for every game and installs Proton-GE.
* Games need a real GPU: in a VM without 3D acceleration G-OS falls back to software rendering, which works for
  the desktop but not for games.

## Packages: `gpkg`, `paru` and `gemerge`

```bash
gpkg install htop          # binary mode: pacman/paru · source mode: gemerge compiles it
gpkg update                # repo + AUR + Bedrock + `apt upgrade` in the Ubuntu stratum
gpkg apt install cowsay    # apt inside the Ubuntu stratum
gpkg mode source           # switch the default install mode (also in Settings → Software)

gemerge -av mpv            # emerge-style: show the plan, ask, compile, install
gemerge -uDv @world        # rebuild everything that has updates, deps from source too
gemerge --sync             # refresh pacman DBs + cached PKGBUILD trees
```

`gemerge` reads these files:

* `/etc/gos/make.conf`: `CFLAGS` (`-march=native` by default), `MAKEFLAGS`, LTO, `GEMERGE_CHECK`
* `/etc/gos/package.env/<pkg>`: per-package overrides
* `/etc/gos/patches/<pkg>/*.patch`: your own patches, applied to the package's PKGBUILD tree
* `/etc/gos/package.mask`: packages that are always installed as binaries (firmware, `*-bin`, toolchains and other very large builds)

Builds run as the unprivileged `gemerge` user, and the logs go to `/var/lib/gemerge/logs`. Arch has no USE flags. The closest equivalent is `package.env` together with patches. If you want real Portage, run `brl fetch gentoo` (Settings → Bedrock strata).

## Building the ISO

You need an Arch Linux machine (or the **Build ISO** GitHub Action, which runs in an `archlinux` container):

```bash
sudo pacman -S --needed archiso base-devel git librsvg
```

```bash
sudo ./build.sh
```

Use `sudo ./build.sh --no-aur` to skip pre-building the AUR apps.

`build.sh` does the following:

1. Builds the `gos-tools` package from this repo.
2. Builds the AUR apps listed in `iso/aur-packages.txt`.
3. Puts all of them in a local `[gos]` repo on the ISO, so installing needs no AUR compiling.
4. Takes archiso's official `releng` profile and adds `iso/` on top of it (the live user, autologin into Niri, NetworkManager, G-OS boot-menu branding).
5. Runs `mkarchiso`. The ISO ends up in `out/`.

To try it in a VM:

```bash
qemu-system-x86_64 -enable-kvm -m 8G -smp 4 -bios /usr/share/edk2/x64/OVMF.4m.fd \
  -cdrom out/g-os-*.iso -drive file=disk.qcow2,if=virtio -device virtio-vga-gl -display gtk,gl=on
```

The installer also runs without touching a disk:

```bash
gos-installer --dry-run
```

## Repository layout

```
branding/            logo.svg (the G), app icons, wallpapers, ANSI logo generator
src/gos/
  niri/model.py      Niri config model → KDL renderer (no GUI deps)
  niri/editor.py     gos-niri-editor (GTK4/libadwaita) with live layout preview + key recorder
  waybar/            gos-waybar-settings: model + editor with live bar preview and presets
  settings/app.py    gos-settings: network, bluetooth, sound, displays, appearance, terminal,
                     default apps, region, power, software/updates, Bedrock strata, users
  installer/         installgos: Textual TUI, install config and backend
src/bin/             installgos, gpkg, gemerge, gos-greet, gos-webapp, gos-power-menu, launchers
src/lib/             bedrock-setup (hijack + strata), live-setup
src/systemd/         first-boot Bedrock units, live user unit
configs/             skel dotfiles (bashrc with greeting, kitty/foot/fuzzel/mako themes),
                     /etc/gos defaults, pacman.conf, desktop entries, fastfetch config
packages/gos-tools/  PKGBUILD for all of the above
iso/                 archiso overlay, extra live packages, AUR list
tests/run.py         unit tests; also checks the generated KDL with niri's real config parser
```

## How the pieces fit

* **Niri config.** The editors save a JSON model to `~/.config/gos/niri.json` and render a full `~/.config/niri/config.kdl` from it. Niri reloads it live. Anything the visual pages don't cover goes in **Extra KDL**. CI checks the generated config with niri's own `niri-config` parser.
* **Waybar.** Its settings work the same way: `~/.config/gos/waybar.json` becomes `config.jsonc` and `style.css`, and Waybar is reloaded with `SIGUSR2`.
* **Netflix and Claude.** Neither has an official Linux desktop app, so they are web apps (`gos-webapp`). Each gets its own Zen profile with Widevine DRM turned on. The **Claude Code** CLI (`claude`) is installed from the AUR.
* **GitHub.** You get GitHub Desktop (`github-desktop-bin`) and the `gh` CLI.

## Status and caveats

This is a first, working foundation, not a finished distribution.

* **Checked:** the unit tests, a dry run of the installer, the GUI apps (rendered headless), shellcheck on every script, and the generated Niri configs against niri's own parser.
* **Also checked:** full ISO builds in CI with a QEMU boot test, and a real install in VirtualBox.
* AUR package names (`zen-browser-bin`, `vesktop-bin`, `github-desktop-bin`, `claude-code`, `spotify`) and `vlc-plugins-all` can change upstream. The installer skips any repo package that no longer exists instead of failing.
* After the Bedrock hijack, G-OS writes its own `/bedrock/etc/os-release` (and again after each `brl update`), so `fastfetch`, `hostnamectl` and others report **G-OS**. Bedrock's init-selection menu is skipped: the bootloader passes `bedrock_init=gos:/sbin/init`.

## License

GPL-3.0-or-later.
