#!/bin/bash
# tests/nested-test.sh — run inside an Arch Linux container. Checks that the G-OS
# software-rendering fallback (niri nested in cage) starts, using cage's headless
# backend so no display or GPU is needed. Prints every variant's logs.
set -u
pacman -Syu --noconfirm --needed cage niri mesa xwayland-satellite python >/dev/null 2>&1 || exit 1
useradd -m t 2>/dev/null
export XDG_RUNTIME_DIR=/run/user/1000-t; mkdir -p "$XDG_RUNTIME_DIR"; chown t "$XDG_RUNTIME_DIR"; chmod 700 "$XDG_RUNTIME_DIR"
mkdir -p /home/t/.config/niri
PYTHONPATH=$PWD/src python3 -c "from gos.niri import model; print(model.render(model.default_config()))" > /home/t/.config/niri/config.kdl
chown -R t /home/t
rc_all=0
try() {
    local name=$1; shift
    echo "================ $name"
    runuser -u t -- env XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" HOME=/home/t "$@" > "/tmp/$name.log" 2>&1 &
    local pid=$!
    sleep 25
    if kill -0 $pid 2>/dev/null; then
        echo "RESULT $name: still running after 25s (good)"
        runuser -u t -- env XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" sh -c 'for s in $XDG_RUNTIME_DIR/niri.*.sock; do NIRI_SOCKET=$s niri msg outputs; done' 2>&1 | head -12
        kill $pid; sleep 2; pkill -u t; sleep 1
    else
        wait $pid; echo "RESULT $name: exited with $?"; rc_all=1
    fi
    grep -v "output offset" "/tmp/$name.log" | tail -25
}
base=(env WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_NO_HARDWARE_CURSORS=1)
try cage-swrast-session "${base[@]}" cage -s -- env LIBGL_ALWAYS_SOFTWARE=1 niri --session
try cage-swrast "${base[@]}" cage -s -- env LIBGL_ALWAYS_SOFTWARE=1 niri
try cage-plain "${base[@]}" cage -s -- niri
exit $rc_all
