#!/bin/bash
# The firewalls of an isolated session, each run as root in its container's own network namespace, and each proven:
# tries at what must be refused are made, or nothing starts.
#
# The session's own container:
#   firewall.sh session    nothing but the door (ISO_DOOR, address:port): no internet, no name lookup, not this machine, not the
#                          home network. The door must answer, with the reach this session was given (ISO_NET).
# The door's (it has a second network, on which the session is):
#   firewall.sh internet   public resolvers only; every private and special range refused, the host's own addresses
#                          (ISO_HOST_ADDRS) and the public address it is reached at (ISO_PUBLIC_ADDRS) too.
#                          IPv6 fails closed, and tries at the gateway, a private address, a link-local one and each
#                          host address must be refused.
#   firewall.sh sites      the same, and to public addresses only port 443 (the door holds the names).
#   firewall.sh claude     nothing but Claude's own service: the addresses in ISO_CLAUDE_ADDRS, on port 443. No resolver.
#                          The same refusals, and tries at a public address must be refused too.
#   firewall.sh public A,B replaces the public addresses while running.
# To the door only the session's network comes in (not this machine, whose address there is ISO_NET_GATEWAY), on ISO_DOOR_PORT.
set -euo pipefail
# ISO_FW_PATH is for the tests' stand-ins; the container's environment comes from the command alone.
PATH="${ISO_FW_PATH:-/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin}"
PROC="${ISO_FW_PROC:-/proc}"
RESOLV="${ISO_FW_RESOLV:-/etc/resolv.conf}"
MODE="${1:-internet}"
LOCAL_SET=iso-local
HOST_SET=iso-host
PUBLIC_SET=iso-public
CLAUDE_SET=iso-claude
say() { echo "iso-fw: $*"; }
die() { echo "iso-fw: $*" >&2; exit 1; }

valid_v4() { [[ "$1" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}(/[0-9]{1,2})?$ ]]; }
list() { printf '%s' "${1:-}" | tr ',' ' '; }
add_to() { if valid_v4 "$2"; then ipset add -exist "$1" "$2"; fi; }

if [ "$MODE" = public ]; then
  ipset create "$PUBLIC_SET-new" hash:net family inet -exist
  ipset flush "$PUBLIC_SET-new"
  for a in $(list "${2:-}"); do add_to "$PUBLIC_SET-new" "$a"; done
  ipset swap "$PUBLIC_SET-new" "$PUBLIC_SET"
  ipset destroy "$PUBLIC_SET-new"
  say "public addresses replaced"
  exit 0
fi
case "$MODE" in internet | sites | claude | session) ;; *) die "mode is internet, sites, claude, session or public, not $MODE" ;; esac

iptables -P INPUT ACCEPT; iptables -P OUTPUT ACCEPT; iptables -P FORWARD ACCEPT
iptables -F; iptables -X
for s in "$LOCAL_SET" "$HOST_SET" "$PUBLIC_SET" "$CLAUDE_SET"; do ipset destroy "$s" 2>/dev/null || true; done

is_private() {
  case "$1" in
    10.*|192.168.*|127.*|169.254.*|0.*) return 0 ;;
    172.1[6-9].*|172.2[0-9].*|172.3[01].*) return 0 ;;
    100.6[4-9].*|100.[7-9][0-9].*|100.1[01][0-9].*|100.12[0-7].*) return 0 ;;
  esac
  return 1
}

# IPv6 first, and closed: with IPv6 on here and no way to filter it, don't start.
v6on=0
if [ "$(cat "$PROC/sys/net/ipv6/conf/all/disable_ipv6" 2>/dev/null || echo 1)" = 0 ]; then
  for f in "$PROC"/sys/net/ipv6/conf/*/disable_ipv6; do
    case "$f" in */lo/*) continue ;; esac
    [ "$(cat "$f")" = 0 ] && v6on=1
  done
fi
if ip6tables -F 2>/dev/null; then
  ip6tables -A INPUT -i lo -j ACCEPT
  ip6tables -A OUTPUT -o lo -j ACCEPT
  ip6tables -P INPUT DROP; ip6tables -P FORWARD DROP; ip6tables -P OUTPUT DROP
  v6="dropped"
elif [ "$v6on" = 1 ]; then
  die "IPv6 is on here and ip6tables can't be set: not starting"
else
  v6="off"
fi

iptables -A INPUT -i lo -j ACCEPT
# Docker's own resolver, which hears on loopback in here and asks from outside this firewall.
iptables -A OUTPUT -d 127.0.0.11 -j REJECT --reject-with icmp-admin-prohibited
iptables -A OUTPUT -o lo -j ACCEPT
iptables -A INPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
iptables -A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT

if [ "$MODE" = session ]; then
  [[ "${ISO_DOOR:-}" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}:[0-9]{1,5}$ ]] || die "no door"
  door="${ISO_DOOR%:*}" port="${ISO_DOOR#*:}"
  iptables -A OUTPUT -p tcp -d "$door" --dport "$port" -j ACCEPT
  iptables -A OUTPUT -j REJECT --reject-with icmp-admin-prohibited
  iptables -P INPUT DROP; iptables -P FORWARD DROP; iptables -P OUTPUT DROP

  # Proof: no try may come to a connection. (Most have no route from here at all, so no rule's count would tell.)
  shut() {
    local took
    took="$(curl -s --noproxy '*' --max-time 3 -o /dev/null -w '%{time_connect}' "http://$1/" || true)"
    [[ "$took" =~ ^0([.,]0*)?$ ]] || die "a try at $2 $1 wasn't refused"
  }
  shut 1.1.1.1:443 "the internet"
  shut 9.9.9.9:53 "the internet"
  shut 10.255.255.254:80 "the home network"
  shut 192.168.1.1:80 "the home network"
  shut 169.254.169.254:80 "a link-local address"
  shut "$door:9" "another port of the door"
  for a in $(list "${ISO_HOST_ADDRS:-}"); do
    if valid_v4 "$a"; then shut "$a:22" "the host's address"; shut "$a:53" "the host's address"; fi
  done
  for a in $(list "${ISO_PUBLIC_ADDRS:-}"); do
    if valid_v4 "$a"; then shut "$a:443" "this network's public address"; fi
  done
  for name in example.com api.anthropic.com; do
    if timeout 10 getent ahostsv4 "$name" >/dev/null; then die "the name $name could be looked up"; fi
  done
  answer="$(curl -s --noproxy '*' --max-time 5 "http://$ISO_DOOR/airlock" || true)"
  [ "$answer" = "airlock ${ISO_NET:-}" ] || die "the door didn't answer as it should (${answer:-nothing})"
  say "nothing but the door at $ISO_DOOR (${ISO_NET:-}); IPv6 $v6"
  exit 0
fi

ipset create "$LOCAL_SET" hash:net family inet
for r in 10.0.0.0/8 192.168.0.0/16 172.16.0.0/12 169.254.0.0/16 100.64.0.0/10 127.0.0.0/8 0.0.0.0/8 224.0.0.0/4 240.0.0.0/4; do
  ipset add -exist "$LOCAL_SET" "$r"
done
gw="$(ip -4 route show default 2>/dev/null | awk '{ for (i = 1; i < NF; i++) if ($i == "via") { print $(i + 1); exit } }')"
[ -n "$gw" ] || die "no gateway: the firewall can't be proven"
out_if="$(ip -4 route show default 2>/dev/null | awk '{ for (i = 1; i < NF; i++) if ($i == "dev") { print $(i + 1); exit } }')"
[ -n "$out_if" ] || die "no way out: the firewall can't be proven"
nets="$(ip -4 route show 2>/dev/null | awk '$1 != "default" && $1 ~ /^[0-9.]+(\/[0-9]+)?$/ { print $1 }' | sort -u)"
for n in $gw $nets; do ipset add -exist "$LOCAL_SET" "$n"; done

ipset create "$HOST_SET" hash:net family inet
for a in $(list "${ISO_HOST_ADDRS:-}"); do add_to "$HOST_SET" "$a"; done
# The address the host is reached at from outside: a router would turn a connection to it into one from the LAN.
ipset create "$PUBLIC_SET" hash:net family inet
for a in $(list "${ISO_PUBLIC_ADDRS:-}"); do add_to "$PUBLIC_SET" "$a"; done

if [ "$MODE" = claude ]; then
  ipset create "$CLAUDE_SET" hash:net family inet
  found=0
  for a in $(list "${ISO_CLAUDE_ADDRS:-}"); do
    [[ "$a" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || die "an address of Claude's service isn't one"
    is_private "$a" && die "Claude's service has a private address here: $a"
    add_to "$CLAUDE_SET" "$a"; found=1
  done
  [ "$found" = 1 ] || die "no address of Claude's service"
fi

dns=""
[ "$MODE" = claude ] || for ns in $(awk '$1 == "nameserver" && $2 ~ /^[0-9.]+$/ { print $2 }' "$RESOLV"); do
  if is_private "$ns"; then say "resolver $ns is private: refused"; continue; fi
  dns="$dns $ns"
done
[ "$MODE" = claude ] || [ -n "${dns// }" ] || die "no usable resolver"

# What comes in: the session, by the other network alone. Not this machine, which has an address there too.
[[ "${ISO_DOOR_PORT:-}" =~ ^[0-9]{1,5}$ ]] || die "no port for the session to come in by"
valid_v4 "${ISO_NET_GATEWAY:-}" && iptables -A INPUT -s "$ISO_NET_GATEWAY" -j DROP
iptables -A INPUT ! -i "$out_if" -p tcp --dport "$ISO_DOOR_PORT" -j ACCEPT

# Every refused set comes before the resolvers, so no resolver in them is ever let through.
for s in "$HOST_SET" "$PUBLIC_SET" "$LOCAL_SET"; do
  iptables -A OUTPUT -m set --match-set "$s" dst -j REJECT --reject-with icmp-admin-prohibited
done
for ns in $dns; do
  iptables -A OUTPUT -p udp -d "$ns" --dport 53 -j ACCEPT
  iptables -A OUTPUT -p tcp -d "$ns" --dport 53 -j ACCEPT
done
iptables -A OUTPUT -p udp --dport 53 -j REJECT --reject-with icmp-admin-prohibited
iptables -A OUTPUT -p tcp --dport 53 -j REJECT --reject-with icmp-admin-prohibited
if [ "$MODE" = claude ]; then
  iptables -A OUTPUT -p tcp --dport 443 -m set --match-set "$CLAUDE_SET" dst -j ACCEPT
  iptables -A OUTPUT -j REJECT --reject-with icmp-admin-prohibited
elif [ "$MODE" = sites ]; then
  iptables -A OUTPUT -p tcp --dport 443 -j ACCEPT
  iptables -A OUTPUT -j REJECT --reject-with icmp-admin-prohibited
else
  iptables -A OUTPUT -j ACCEPT
fi
iptables -P INPUT DROP; iptables -P FORWARD DROP; iptables -P OUTPUT DROP

# Proof: each try is refused by one of the refused sets' rules, else don't start. Counted over all three rules: while
# another session runs, Docker's bridge is up and its gateway is one of the host's own addresses too, so the host
# set's rule, which comes first, is the one that refuses it.
hits() {
  iptables -nvxL OUTPUT | awk -v a="$LOCAL_SET" -v b="$HOST_SET" -v c="$PUBLIC_SET" \
    '$3 == "REJECT" && (index($0, a) || index($0, b) || index($0, c)) { n += $1 } END { print n + 0 }'
}
refused() {
  local before after
  before="$(hits)"; curl -s --noproxy '*' --max-time 3 -o /dev/null "http://$1:9/" || true; after="$(hits)"
  [ "${after:-0}" -gt "${before:-0}" ] || die "a try at $2 $1 wasn't refused"
}
refused "$gw" "the gateway"
refused 10.255.255.254 "a private address"
refused 169.254.169.254 "a link-local address"
for a in $(list "${ISO_HOST_ADDRS:-}"); do
  if valid_v4 "$a"; then refused "$a" "the host's address"; fi
done
if [ "$MODE" = claude ]; then
  # The last rule's own count: it names no set, and no port.
  rest() { iptables -nvxL OUTPUT | awk '$3 == "REJECT" && !/match-set/ && !/dpt:/ { n += $1 } END { print n + 0 }'; }
  shut() {
    local before after
    before="$(rest)"; curl -s --noproxy '*' --max-time 3 -o /dev/null "http://$1/" || true; after="$(rest)"
    [ "${after:-0}" -gt "${before:-0}" ] || die "a try at $2 $1 wasn't refused"
  }
  shut 1.1.1.1:443 "the internet"
  shut 9.9.9.9:80 "the internet"
  first="$(list "$ISO_CLAUDE_ADDRS")"
  shut "${first%% *}:80" "another port of Claude's service"
  say "nothing but Claude's service:$(printf ' %s' $(list "$ISO_CLAUDE_ADDRS")); no resolver; IPv6 $v6; gateway $gw refused"
  exit 0
fi
say "$MODE only: resolvers$dns; IPv6 $v6; gateway $gw refused"
