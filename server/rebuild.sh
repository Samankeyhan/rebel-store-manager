#!/bin/bash
# The app on an empty server again, from what a PC keeps in its folder of backups (docs/RUNNING-server.md):
#
#     sudo bash rebuild.sh --domain panel.example.ir FOLDER
#
# FOLDER holds the newest daily-....db and its .sha256, and certificate.tar if there is one. It runs setup.sh and rebel-restore of this
# release, so everything they check is checked here too. All other options go to setup.sh (--mirror, --no-certificate ...).
# It can be run again after a failure. On a server where the app already is, it asks before it replaces the database.
set -euo pipefail
export LC_ALL=C.UTF-8

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
die() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "run it as root:  sudo bash rebuild.sh ..."
FOLDER="" OPTIONS=()
while [ $# -gt 0 ]; do
    case $1 in
        --no-certificate) OPTIONS+=("$1"); shift ;;
        -h|--help)        sed -n '2,/^set -e/{/^set -e/d;s/^# \{0,1\}//;p}' "${BASH_SOURCE[0]}"; exit 0 ;;
        --*)              OPTIONS+=("$1" "${2:?}"); shift 2 ;;
        *)                FOLDER=$(cd "$1" && pwd) || exit 1; shift ;;
    esac
done
[ -n "$FOLDER" ] || die "say the folder with the backup:  sudo bash rebuild.sh --domain panel.example.ir ."
START=$SECONDS
backup=$(cd "$FOLDER" && ls daily-*.db 2>/dev/null | sort | tail -n 1)
[ -n "$backup" ] || die "there is no daily-....db in $FOLDER."
echo "Backup: $backup"
(cd "$FOLDER" && for f in "$backup" certificate.tar; do [ ! -f "$f.sha256" ] || sha256sum --quiet --strict -c "$f.sha256" || exit 1; done) ||
    die "a file is damaged. Copy it again, or take an older backup."

if [ -f "$FOLDER/certificate.tar" ] && [ ! -d /etc/letsencrypt/live ]; then
    ! tar -tf "$FOLDER/certificate.tar" | grep -vqE '^etc/(letsencrypt|rebel/emergency)/' || die "certificate.tar holds other things than the certificate."
    tar -C / -xpf "$FOLDER/certificate.tar" --no-same-owner
    echo "The https certificate is back."
fi
answer=()
[ -d /srv/rebel/app ] || answer=(--yes)   # an empty server: there is nothing to lose
bash "$HERE/setup.sh" "${OPTIONS[@]+"${OPTIONS[@]}"}"
echo
rebel-restore "${answer[@]+"${answer[@]}"}" "$FOLDER/$backup"
echo
rebel-status
echo
echo "REBUILT in $(((SECONDS - START) / 60)) min $(((SECONDS - START) % 60)) s."
echo "Next: compare the figures, set up the alerts (sudo rebel-watch --setup), the keys of the PCs (sudo rebel-ssh add-backup-key)."
