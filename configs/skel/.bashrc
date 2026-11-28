# G-OS ~/.bashrc
[[ $- != *i* ]] && return

alias ls='ls --color=auto' ll='ls -lah --color=auto' grep='grep --color=auto'
alias vim='nvim' vi='nvim'
alias update='gpkg update' install='gpkg install'
export EDITOR=nvim VISUAL=nvim

# purple prompt:  user@host ~/dir ❯
PS1='\[\e[38;2;192;132;252m\]\u@\h\[\e[0m\] \[\e[2m\]\w\[\e[0m\] \[\e[38;2;168;85;247m\]❯\[\e[0m\] '

# the G greeting when a terminal opens (toggle in Settings → Terminal)
if [[ -z $GOS_GREETED && -n $WAYLAND_DISPLAY ]] && command -v gos-greet >/dev/null; then
    export GOS_GREETED=1
    gos-greet
fi
[[ -d /run/archiso ]] && printf '\n  Type \e[1;38;2;192;132;252minstallgos\e[0m to start the G-OS install.\n\n'
