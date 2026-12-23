#!/bin/sh
# Both containers of an isolated session start here, as root, only to: set the firewall (and prove it), arm the hard stop,
# then run their program as the session's user with no capabilities and no_new_privs.
#
#   entry.sh session   Claude Code, under inside.py
#   entry.sh fetch     fetch.py, which fills the store of packages (with a door of its own, and no sign-in anywhere)
#   entry.sh door      the door beside it (door.py), the session's one way out
#
# Env (from the command): ISO_UID, ISO_GID, ISO_HARD, ISO_GRACE, ISO_MOST (the hard stop: see until.sh), ISO_HOST_ADDRS, ISO_PUBLIC_ADDRS,
# ISO_NET (the reach: internet, sites, none).
#   session: ISO_CWD, ISO_FOLDERS, ISO_BASE, ISO_END, ISO_WARN, ISO_LINGER (minutes), ISO_DOOR (address:port), ISO_CLEAN=1 (none of the folder's own instructions),
#            ISO_SITES (the approved websites, in words for the agent), ISO_PACKAGES (how to use the store of packages: see inside.py),
#            ISO_BROWSER=1 (the image has a browser: give Claude Code its MCP server)
#   door:    ISO_DOOR_PORT, ISO_NET_GATEWAY, ISO_CLAUDE_ADDRS (with no internet: all it may reach)
# The sign-in is never in the environment here: inside.py reads it from a file, and the door never has it.
set -eu
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH
umask 022
HOME_DIR=/iso-home
ROLE="${1:-}"

[ -n "${ISO_UID:-}" ] && [ -n "${ISO_GID:-}" ] && [ -n "${ISO_HARD:-}" ] && [ -n "${ISO_GRACE:-}" ] && [ -n "${ISO_MOST:-}" ] || { echo "iso: missing settings" >&2; exit 1; }
[ "$ISO_UID" != 0 ] || { echo "iso: the session's user can't be root" >&2; exit 1; }

as_user() {
  setpriv --reuid="$ISO_UID" --regid="$ISO_GID" --clear-groups --inh-caps=-all --bounding-set=-all --no-new-privs "$@"
}
# The folder for what comes out belongs to the session's user: write the mark as that user.
mark() {
  printf '%s\n' "$1" | as_user sh -c 'cat > /iso-out/ready'
}
fail() {
  mark "fail: $*"
  exit 1
}

case "$ROLE:${ISO_NET:-}" in
  session:internet | session:sites | session:none | fetch:sites) mode=session ;;
  door:internet | door:sites) mode="$ISO_NET" ;;
  door:none) mode=claude ;;
  *) fail "network: not one it knows" ;;
esac
/iso-image/firewall.sh "$mode" > /tmp/.iso-firewall 2>&1 || fail "firewall: $(tail -n 1 /tmp/.iso-firewall)"

# The hard stop, held by root where the session can't signal it. When this shell dies the container's first process
# ends with it, and the kernel kills everything left. Docker's health check does the same from outside.
mkdir -p /run/iso
echo "$$" > /run/iso/pid
(
  while
    hard="$(/iso-image/until.sh)" || hard=
    [ "$(date +%s)" -lt "${hard:-$ISO_HARD}" ]
  do sleep 5; done
  kill -KILL "$$"
) &

if [ "$ROLE" = door ]; then
  mark ok
  cd /
  # In place of this shell, so that a stop reaches it and the hard stop still names it.
  exec setpriv --reuid="$ISO_UID" --regid="$ISO_GID" --clear-groups --inh-caps=-all --bounding-set=-all --no-new-privs \
    env -i LANG=C.UTF-8 PATH=/usr/local/bin:/usr/bin:/bin python3 -I /iso-image/door.py 0.0.0.0 "$ISO_DOOR_PORT"
fi

if [ "$ROLE" = fetch ]; then
  mark ok
  cd /
  exec setpriv --reuid="$ISO_UID" --regid="$ISO_GID" --clear-groups --inh-caps=-all --bounding-set=-all --no-new-privs \
    env -i HOME=/tmp LANG=C.UTF-8 PATH=/usr/bin:/bin HTTPS_PROXY="http://$ISO_DOOR" python3 -I /iso-image/fetch.py
fi

# Docker made the home (a tmpfs) as root.
chmod 0755 "$HOME_DIR"
chown "$ISO_UID:$ISO_GID" "$HOME_DIR"

mark ok
cd /
status=0
as_user \
  env -i HOME="$HOME_DIR" USER=iso LOGNAME=iso SHELL=/bin/bash LANG=C.UTF-8 PATH=/usr/local/bin:/usr/bin:/bin \
  ISO_CWD="$ISO_CWD" ISO_FOLDERS="${ISO_FOLDERS:-[]}" ISO_BASE="${ISO_BASE:-}" ISO_END="${ISO_END:-}" \
  ISO_WARN="${ISO_WARN:-}" ISO_LINGER="${ISO_LINGER:-0}" ISO_NET="$ISO_NET" ISO_DOOR="$ISO_DOOR" ISO_CLEAN="${ISO_CLEAN:-}" ISO_SITES="${ISO_SITES:-}" ISO_PACKAGES="${ISO_PACKAGES:-}" \
  ISO_BROWSER="${ISO_BROWSER:-}" ISO_KILL_ALL=1 \
  python3 -I /iso-image/inside.py run || status=$?
exit "$status"
