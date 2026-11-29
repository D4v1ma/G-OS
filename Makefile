# G-OS tooling install layout (used by packages/gos-tools/PKGBUILD).
#   make install DESTDIR=/some/root
PREFIX  ?= /usr
DESTDIR ?=
SHARE   := $(DESTDIR)$(PREFIX)/share
LIBGOS  := $(DESTDIR)$(PREFIX)/lib/gos

BIN := gos-settings gos-niri-editor gos-waybar-settings gos-installer installgos gos-greet \
       gos-sysconf gos-power-menu gos-webapp gpkg gemerge gos-session

.PHONY: install check test assets
install:
	install -d $(DESTDIR)$(PREFIX)/bin $(LIBGOS)/python
	cp -r src/gos $(LIBGOS)/python/
	find $(LIBGOS)/python -name '__pycache__' -prune -exec rm -rf {} +
	for b in $(BIN); do install -m755 src/bin/$$b $(DESTDIR)$(PREFIX)/bin/$$b; done
	install -m755 src/lib/bedrock-setup src/lib/live-setup src/lib/diag src/lib/bootloader-update $(LIBGOS)/
	install -Dm644 configs/hooks/95-gos-bootloader.hook $(SHARE)/libalpm/hooks/95-gos-bootloader.hook
	# gaming: sysctl, ntsync module + device access
	install -Dm644 configs/gaming/99-gos-gaming.conf $(DESTDIR)$(PREFIX)/lib/sysctl.d/99-gos-gaming.conf
	install -Dm644 configs/gaming/gos-ntsync.conf $(DESTDIR)$(PREFIX)/lib/modules-load.d/gos-ntsync.conf
	install -Dm644 configs/gaming/70-gos-ntsync.rules $(DESTDIR)$(PREFIX)/lib/udev/rules.d/70-gos-ntsync.rules
	# system-wide fastfetch config (plain `fastfetch` shows G-OS, not the Bedrock/Arch defaults)
	install -Dm644 configs/share/fastfetch/fastfetch.jsonc $(DESTDIR)/etc/xdg/fastfetch/config.jsonc
	install -Dm644 -t $(DESTDIR)$(PREFIX)/lib/systemd/system src/systemd/*.service
	install -Dm644 packages/gos-tools/gemerge.sysusers $(DESTDIR)$(PREFIX)/lib/sysusers.d/gemerge.conf
	install -Dm644 packages/gos-tools/gemerge.tmpfiles $(DESTDIR)$(PREFIX)/lib/tmpfiles.d/gemerge.conf
	# branding
	install -Dm644 -t $(SHARE)/gos branding/logo.svg branding/logo-tile.svg branding/logo.ansi \
		branding/wallpaper.png branding/wallpaper-live.png configs/share/fastfetch/fastfetch.jsonc
	install -Dm644 branding/wallpaper.png $(SHARE)/gos/wallpapers/g-os-purple.png
	install -Dm644 -t $(SHARE)/icons/hicolor/scalable/apps branding/icons/*.svg
	install -Dm644 -t $(SHARE)/applications configs/share/applications/*.desktop
	install -Dm644 configs/pacman.conf $(SHARE)/gos/pacman.conf
	install -d $(SHARE)/gos/skel
	cp -rT configs/skel $(SHARE)/gos/skel
	# system configuration (marked as backup=() in the PKGBUILD)
	install -Dm644 -t $(DESTDIR)/etc/gos configs/etc/gos/gos.conf configs/etc/gos/make.conf configs/etc/gos/package.mask
	install -Dm644 configs/etc/gos/package.env/README $(DESTDIR)/etc/gos/package.env/README
	install -d $(DESTDIR)/etc/gos/patches
	install -Dm644 configs/os-release $(DESTDIR)$(PREFIX)/lib/gos/os-release

check:
	python3 -m compileall -q src/gos
	for f in src/bin/* src/lib/*; do head -1 $$f | grep -q bash && bash -n $$f; done; true
	python3 tests/run.py

assets:
	python3 branding/gen-ansi-logo.py 30 > branding/logo.ansi
	rsvg-convert -w 3840 branding/wallpaper.svg -o branding/wallpaper.png
	rsvg-convert -w 3840 branding/wallpaper-live.svg -o branding/wallpaper-live.png
