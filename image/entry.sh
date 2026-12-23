#!/bin/sh
# An isolated session's container starts here, as root, only to: set the firewall (and prove it), give the home to the
# session user, arm the hard stop, then run inside.py as that user with no capabilities and no_new_privs.
#
# Env (from the command): ISO_UID, ISO_GID, ISO_CWD, ISO_FOLDERS, ISO_BASE, ISO_END, ISO_WARN, ISO_HARD (seconds
# since the epoch), ISO_HOST_ADDRS, ISO_PUBLIC_ADDRS; ISO_NET=claude (no internet, only Claude's service at
# ISO_CLAUDE_ADDRS), ISO_CLEAN=1 (none of the folder's own instructions). The sign-in token is never in the environment.
set -eu
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH
umask 022
HOME_DIR=/iso-home

[ -n "${ISO_UID:-}" ] && [ -n "${ISO_GID:-}" ] && [ -n "${ISO_CWD:-}" ] && [ -n "${ISO_HARD:-}" ] || { echo "iso: missing settings" >&2; exit 1; }
[ "$ISO_UID" != 0 ] || { echo "iso: the session's user can't be root" >&2; exit 1; }

# The session's folder for what comes out belongs to the session user: write the mark as that user.
mark() {
  printf '%s\n' "$1" | setpriv --reuid="$ISO_UID" --regid="$ISO_GID" --clear-groups --inh-caps=-all \
    --bounding-set=-all --no-new-privs sh -c 'cat > /iso-out/ready'
}
fail() {
  mark "fail: $*"
  exit 1
}

case "${ISO_NET:-internet}" in internet | claude) ;; *) fail "network: not one it knows" ;; esac
/iso-image/firewall.sh "${ISO_NET:-internet}" > /tmp/.iso-firewall 2>&1 || fail "firewall: $(tail -n 1 /tmp/.iso-firewall)"

# Docker made the home (a tmpfs) as root.
chmod 0755 "$HOME_DIR"
chown "$ISO_UID:$ISO_GID" "$HOME_DIR"

# The hard stop, held by root where the session can't signal it. When this shell dies the container's first process
# ends with it, and the kernel kills everything left. Docker's health check does the same from outside.
mkdir -p /run/iso
echo "$$" > /run/iso/pid
( while [ "$(date +%s)" -lt "$ISO_HARD" ]; do sleep 5; done; kill -KILL "$$" ) &

mark ok
cd /
status=0
setpriv --reuid="$ISO_UID" --regid="$ISO_GID" --clear-groups --inh-caps=-all --bounding-set=-all --no-new-privs \
  env -i HOME="$HOME_DIR" USER=iso LOGNAME=iso SHELL=/bin/bash LANG=C.UTF-8 PATH=/usr/local/bin:/usr/bin:/bin \
  ISO_CWD="$ISO_CWD" ISO_FOLDERS="${ISO_FOLDERS:-[]}" ISO_BASE="${ISO_BASE:-}" ISO_END="${ISO_END:-}" \
  ISO_WARN="${ISO_WARN:-}" ISO_NET="${ISO_NET:-internet}" ISO_CLEAN="${ISO_CLEAN:-}" ISO_KILL_ALL=1 \
  python3 -I /iso-image/inside.py run || status=$?
exit "$status"
