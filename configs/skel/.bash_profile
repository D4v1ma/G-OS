[[ -f ~/.bashrc ]] && . ~/.bashrc
# Live ISO: tty1 autologin starts the desktop directly
if [[ -d /run/archiso && -z $WAYLAND_DISPLAY && $(tty) == /dev/tty1 ]]; then
    exec niri-session
fi
