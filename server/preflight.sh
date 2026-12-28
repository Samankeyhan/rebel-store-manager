#!/bin/bash
# Looks at a new server and says whether the app can live there. It changes nothing. About half a minute.
#     bash preflight.sh
set -uo pipefail
export LC_ALL=C.UTF-8
DOMAIN=$(sed -n 's/^ *"domain": "\([^"]*\)".*/\1/p' "$(dirname "${BASH_SOURCE[0]}")/manifest.json" 2>/dev/null)
BAD=0
good() { printf '  ok    %s\n' "$*"; }
note() { printf '  note  %s\n' "$*"; }
bad()  { printf '  BAD   %s\n' "$*"; BAD=$((BAD + 1)); }

echo "The machine"
. /etc/os-release
[ "$ID $VERSION_ID" = "ubuntu 24.04" ] && good "$PRETTY_NAME" || bad "$PRETTY_NAME, but it must be Ubuntu 24.04: reinstall it from the provider's panel"
[ "$(uname -m)" = x86_64 ] && good "x86_64" || bad "$(uname -m), but it must be x86_64"
ram=$(awk '/MemTotal/ {print int($2 / 1024)}' /proc/meminfo)
[ "$ram" -ge 1700 ] && good "memory $ram MB" || bad "memory $ram MB, less than 2 GB"
disk=$(df --output=avail -BG / | tail -1 | tr -dc 0-9)
[ "$disk" -ge 15 ] && good "$disk GB of the disk is free" || bad "only $disk GB of the disk is free"
[ "$(ps -p 1 -o comm=)" = systemd ] && good "systemd" || bad "no systemd: this is a container, not a full server"
[ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" = yes ] && good "the clock is set from the internet" ||
    note "the clock is not set from the internet (yet). Now it says: $(date '+%F %T %Z')"

echo "What it can reach"
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
reach() { # name, address: any answer at all counts
    curl -s -o /dev/null -m 20 "$2" && touch "$TMP/$1"
}
reach ubuntu   http://archive.ubuntu.com/ubuntu/dists/noble/Release.gpg &
reach security http://security.ubuntu.com/ubuntu/dists/noble-security/Release.gpg &
reach mirror   http://mirror.arvancloud.ir/ubuntu/dists/noble/Release.gpg &
reach acme     https://acme-v02.api.letsencrypt.org/directory &
reach github   https://github.com &
reach bale     https://tapi.bale.ai &
wait
if [ -e "$TMP/ubuntu" ] && [ -e "$TMP/security" ]; then good "Ubuntu's packages"
elif [ -e "$TMP/mirror" ]; then note "Ubuntu's packages only from the Iranian mirror. Give setup.sh:  --mirror http://mirror.arvancloud.ir/ubuntu"
else bad "Ubuntu's packages, neither from abroad nor from the Iranian mirror: ask the provider which mirror they have"; fi
[ -e "$TMP/acme" ] && good "Let's Encrypt (the https certificate)" || bad "Let's Encrypt: no https certificate is possible from here. Ask the planning chat before going on"
[ -e "$TMP/bale" ] && good "Bale (alerts)" || note "Bale does not answer: no alerts until it does"
[ -e "$TMP/github" ] && good "GitHub" || note "GitHub does not answer. That is fine: releases are uploaded from Windows"

if [ -n "$DOMAIN" ]; then
    echo "The address"
    mine=$(ip -4 -o addr show scope global | awk '{sub("/.*", "", $4); print $4}' | paste -sd' ')
    for name in "$DOMAIN" "www.$DOMAIN"; do
        leads=$(getent ahostsv4 "$name" | awk 'NR==1 {print $1}')
        if [ -n "$leads" ] && [[ " $mine " == *" $leads "* ]]; then good "$name leads to this server ($leads)"
        else note "$name leads to ${leads:-nowhere}, and this server is $mine. The certificate needs its DNS record first, with the cloud off"; fi
    done
fi

echo
if [ $BAD = 0 ]; then echo "The app can live here."; else echo "$BAD thing(s) marked BAD must be solved first."; exit 1; fi
