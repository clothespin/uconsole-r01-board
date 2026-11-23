# Print the hardware panel on an interactive login (the console, or the USB console).
# Kept short and bounded: uconsole-status times out every query it makes.
case $- in *i*) ;; *) return 0 ;; esac
[ -t 1 ] || return 0
[ "$(id -u)" = 0 ] || return 0
[ -n "${UCONSOLE_STATUS_SHOWN:-}" ] && return 0
UCONSOLE_STATUS_SHOWN=1
export UCONSOLE_STATUS_SHOWN
[ -x /usr/local/bin/uconsole-status ] && /usr/local/bin/uconsole-status
