[[ -f ~/.bashrc ]] && . ~/.bashrc
# Live ISO: tty1 autologin starts the desktop. If niri can't start (e.g. a VM
# without 3D acceleration), fall back to this shell with a hint instead of hanging.
if [[ -d /run/archiso && -z $WAYLAND_DISPLAY && $(tty) == /dev/tty1 && ! -e /tmp/gos-niri-tried ]]; then
    touch /tmp/gos-niri-tried
    niri --session > /tmp/niri.log 2>&1
    rc=$?
    clear
    if [[ $rc -ne 0 ]]; then
        printf '\e[1;38;2;251;191;36mThe Niri desktop could not start\e[0m (exit %s). Last lines of /tmp/niri.log:\n\n' "$rc"
        tail -n 8 /tmp/niri.log
        printf '\nIn VirtualBox: Settings → Display → VMSVGA + "Enable 3D Acceleration".\n'
        printf 'You can still install from here: type \e[1;38;2;192;132;252minstallgos\e[0m\n\n'
    fi
fi
