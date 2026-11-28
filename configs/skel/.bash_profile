[[ -f ~/.bashrc ]] && . ~/.bashrc

# Live ISO: tty1 autologin starts the desktop. GOS_SESSION stops niri-session's own
# login shell from starting it again, and if the desktop exits we stay in this shell.
if [[ -d /run/archiso && -z $WAYLAND_DISPLAY && -z $GOS_SESSION && $(tty) == /dev/tty1 \
      && ! -e /tmp/gos-session-ran ]]; then
    touch /tmp/gos-session-ran
    gos-session
    rc=$?
    clear
    if [[ $rc -ne 0 ]]; then
        printf '\e[1;38;2;251;191;36mThe desktop could not start\e[0m (exit %s). Details:\n\n' "$rc"
        tail -n 5 "${XDG_RUNTIME_DIR:-/tmp}/gos-session.log" 2>/dev/null
        journalctl --user -b -u niri --no-pager -n 8 -o cat 2>/dev/null
        printf '\n'
    fi
    printf 'Type \e[1;38;2;192;132;252mgos-session\e[0m to start the desktop again, or '
    printf '\e[1;38;2;192;132;252minstallgos\e[0m to install G-OS from here.\n\n'
fi
