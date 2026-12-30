#!/bin/bash
# Sets up a fresh Ubuntu 24.04 server for the app. Run it from an unpacked release (docs/RUNNING-server.md):
#
#     sudo bash setup.sh
#
# It can be run again at any time: it changes only what is not as it should be, and says at the end how much that was.
# It never touches the database, and never updates an installed app (that is rebel-update, which makes a backup first).
# When another version is installed than the one it came with, it hands over to the setup.sh of that version.
# Everything it installs comes from Ubuntu's own packages and from the release; GitHub, PyPI and npm are not needed.
# The address of the app comes with the release too (manifest.json, from frontend/branding/brand.json); www.<address> leads to it.
#
#   --mirror URL         take Ubuntu's packages from another mirror, e.g. http://mirror.arvancloud.ir/ubuntu
#   --no-certificate     do not ask Let's Encrypt now (the browser will warn until a later run gets the certificate)
#   --hsts SECONDS       how long browsers insist on a valid https (default 86400, one day; remembered)
#   --acme-server URL    another certificate server, for tests
set -euo pipefail
export LC_ALL=C.UTF-8 DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
HOME_DIR=/srv/rebel
APP=$HOME_DIR/app
RELEASES=$HOME_DIR/releases
CONF=/etc/rebel
TLS=$CONF/tls
WEBROOT=/var/www/rebel-acme
RENEW_DAYS=40   # Let's Encrypt is abroad: renewing early leaves weeks to act when it cannot be reached
PACKAGES=(nginx certbot python3-venv git ufw openssh-server unattended-upgrades curl ca-certificates tzdata openssl)

CHANGES=0
say()     { printf '%s\n' "$*"; }
step()    { printf '\n== %s\n' "$*"; }
ok()      { printf '   ok       %s\n' "$*"; }
changed() { CHANGES=$((CHANGES + 1)); printf '   changed  %s\n' "$*"; }
warn()    { WARNINGS+=("$*"); printf '   WARNING  %s\n' "$*"; }
die()     { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }
WARNINGS=()
trap 'printf "\nSTOPPED at line %s of setup.sh. What was done so far stays; fix the cause and run it again.\n" "$LINENO" >&2' ERR

# put_file PATH MODE OWNER:GROUP < content     returns 0 when the file changed, 1 when it was already right
put_file() {
    local path=$1 mode=$2 owner=$3 new
    new=$(mktemp)
    cat > "$new"
    if [ -f "$path" ] && cmp -s "$new" "$path" && [ "$(stat -c '%a %U:%G' "$path")" = "$mode $owner" ]; then
        rm -f "$new"; ok "$path"; return 1
    fi
    install -D -m "$mode" -o "${owner%:*}" -g "${owner#*:}" "$new" "$path.rebel-new"
    mv -f "$path.rebel-new" "$path"  # in one move, so a power cut never leaves half a file
    rm -f "$new"; changed "$path"
}

# put_dir PATH MODE OWNER:GROUP
put_dir() {
    if [ -d "$1" ] && [ "$(stat -c '%a %U:%G' "$1")" = "$2 $3" ]; then return; fi
    install -d -m "$2" -o "${3%:*}" -g "${3#*:}" "$1"; changed "folder $1"
}

as_rebel() { runuser -u rebel -- env HOME="$HOME_DIR" "$@"; }

# ---------------------------------------------------------------- what was asked

ARGS=("$@")
HSTS="" MIRROR="" ACME_SERVER="" CERTIFICATE=yes
while [ $# -gt 0 ]; do
    case $1 in
        --mirror)         MIRROR=${2:?}; shift 2 ;;
        --hsts)           HSTS=${2:?}; shift 2 ;;
        --acme-server)    ACME_SERVER=${2:?}; shift 2 ;;
        --no-certificate) CERTIFICATE=no; shift ;;
        -h|--help)        sed -n '2,/^set -e/{/^set -e/d;s/^# \{0,1\}//;p}' "${BASH_SOURCE[0]}"; exit 0 ;;
        *)                die "unknown option: $1 (see --help)" ;;
    esac
done

saved() { [ -f $CONF/setup.conf ] && sed -n "s/^$1=//p" $CONF/setup.conf || true; }

[ "$(id -u)" = 0 ] || die "run it as root:  sudo bash setup.sh ..."
DOMAIN=$(sed -n 's/^ *"domain": "\([^"]*\)".*/\1/p' "$HERE/manifest.json" 2>/dev/null || true)
WWW=www.$DOMAIN
HSTS=${HSTS:-$(saved HSTS)}
HSTS=${HSTS:-86400}
[[ $DOMAIN != www.* && $DOMAIN =~ ^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$ ]] || die "this release does not say the address of the app (manifest.json). Run setup.sh from an unpacked release (make-release.cmd makes it)."
[[ $HSTS =~ ^[0-9]+$ ]] || die "--hsts is a number of seconds"
[ -z "$MIRROR" ] || [[ $MIRROR =~ ^https?://[A-Za-z0-9./_-]+$ ]] || die "--mirror is an address like http://mirror.arvancloud.ir/ubuntu"

step "The server and the release"
. /etc/os-release
[ "$ID $VERSION_ID" = "ubuntu 24.04" ] || die "this is $PRETTY_NAME; the app needs Ubuntu 24.04 (22.04 has a Python that is too old)."
[ "$(uname -m)" = x86_64 ] || die "this is a $(uname -m) machine; the release is made for x86_64."
[ "$(df --output=avail -m / | tail -1)" -ge 3000 ] || die "less than 3 GB of the disk is free."
for f in SHA256SUMS repo.bundle screens.tar.gz requirements.lock wheels files; do
    [ -e "$HERE/$f" ] || die "$HERE/$f is missing. Run setup.sh from an unpacked release (make-release.cmd makes it)."
done
(cd "$HERE" && sha256sum --quiet --strict -c SHA256SUMS) || die "the release is damaged or incomplete. Upload it again."
RELEASE_COMMIT=$(sed -n 's/^ *"commit": "\([0-9a-f]\{40\}\)".*/\1/p' "$HERE/manifest.json")
[ -n "$RELEASE_COMMIT" ] || die "manifest.json does not say which version this is."
ok "$PRETTY_NAME, version ${RELEASE_COMMIT:0:10}"

if [ -z "${REBEL_UPDATE:-}" ]; then  # rebel-update runs this script at its end and holds the lock itself
    exec 9> /run/rebel-update.lock
    flock -n 9 || die "an update is running. See it with: sudo rebel-update --show"
fi
STATE=$APP/data/logs/update-state.json
if [ -e $STATE ] && ! grep -q '"restarted": true' $STATE; then
    die "an update did not finish. First run: sudo rebel-update --recover"
fi
installed=""
if [ -d $APP/.git ]; then
    installed=$(as_rebel git -C $APP rev-parse HEAD)
    if [ "$installed" != "$RELEASE_COMMIT" ]; then
        own=$RELEASES/$installed/setup.sh
        [ -f "$own" ] || die "version ${installed:0:10} is installed, and its release is not in $RELEASES. Run the setup.sh of that release."
        ok "version ${installed:0:10} is installed: going on with its own setup.sh (updating is rebel-update)"
        exec 9>&-
        exec bash "$own" "${ARGS[@]+"${ARGS[@]}"}"
    fi
fi

# ---------------------------------------------------------------- Ubuntu

step "Ubuntu packages"
SOURCES=/etc/apt/sources.list.d/ubuntu.sources
if [ -n "$MIRROR" ]; then
    [ -f $SOURCES ] || die "$SOURCES is missing, so --mirror does not know what to change. Ask before editing it by hand."
    if grep '^URIs:' $SOURCES | grep -vxF "URIs: $MIRROR" >/dev/null; then
        [ -f $CONF/ubuntu.sources.original ] || install -D -m 644 $SOURCES $CONF/ubuntu.sources.original
        sed -i "s#^URIs:.*#URIs: $MIRROR#" $SOURCES
        changed "Ubuntu's packages now come from $MIRROR (the original list: $CONF/ubuntu.sources.original)"
    else
        ok "mirror $MIRROR"
    fi
fi
missing=()
for p in "${PACKAGES[@]}"; do
    [ "$(dpkg-query -W -f '${db:Status-Status}' "$p" 2>/dev/null || true)" = installed ] || missing+=("$p")
done
if [ ${#missing[@]} -gt 0 ]; then
    say "   installing: ${missing[*]}"
    apt_failed="Ubuntu's packages could not be installed (see above). If the addresses do not answer, run again with
  --mirror http://mirror.arvancloud.ir/ubuntu"
    apt-get -q -o DPkg::Lock::Timeout=600 -o Acquire::Retries=3 -o APT::Update::Error-Mode=any update || die "$apt_failed"
    apt-get -q -y -o DPkg::Lock::Timeout=600 -o Acquire::Retries=3 install --no-install-recommends "${missing[@]}" || die "$apt_failed"
    changed "installed ${missing[*]}"
else
    ok "all ${#PACKAGES[@]} installed"
fi

step "Time, memory, logs, security updates"
if [ "$(timedatectl show -p Timezone --value)" = Asia/Tehran ]; then ok "time zone Asia/Tehran"
else timedatectl set-timezone Asia/Tehran; changed "time zone Asia/Tehran"; fi
[ "$(timedatectl show -p NTPSynchronized --value)" = yes ] ||
    warn "the clock is not set from the internet yet. Check 'date'; a wrong clock breaks certificates and dates backups wrongly."

if [ -n "$(swapon --show --noheadings)" ]; then ok "swap"
else
    if [ ! -f /swapfile ]; then
        fallocate -l 1G /swapfile.new && chmod 600 /swapfile.new && mkswap -q /swapfile.new && mv /swapfile.new /swapfile
    fi
    swapon /swapfile
    grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
    changed "1 GB of swap"
fi

if put_file /etc/systemd/journald.conf.d/rebel.conf 644 root:root <<< $'[Journal]\nSystemMaxUse=200M'; then
    systemctl restart systemd-journald
fi
put_file /etc/apt/apt.conf.d/20auto-upgrades 644 root:root <<'END' || true
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
END
put_file /etc/apt/apt.conf.d/52rebel 644 root:root <<'END' || true
// Security updates install themselves; when one needs a restart, the server restarts at night.
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-WithUsers "true";
Unattended-Upgrade::Automatic-Reboot-Time "04:30";
END

# ---------------------------------------------------------------- the app

step "The app"
if id rebel >/dev/null 2>&1; then ok "user rebel"
else
    useradd --system --user-group --home-dir $HOME_DIR --no-create-home --shell /usr/sbin/nologin rebel
    changed "user rebel (cannot log in)"
fi
put_dir $HOME_DIR 750 rebel:rebel
put_dir $RELEASES 750 root:rebel  # not the app's own: root runs setup.sh from here after an update
put_dir $HOME_DIR/venvs 750 rebel:rebel
put_dir $CONF 755 root:root

# The release is kept: going back to this version after a failed update takes its packages and screens from here.
KEPT=$RELEASES/$RELEASE_COMMIT
if [ "$HERE" != "$KEPT" ] && ! (cd "$KEPT" 2>/dev/null && sha256sum --quiet --strict -c SHA256SUMS >/dev/null 2>&1); then
    rm -rf $RELEASES/new.* "$KEPT"
    new=$(mktemp -d $RELEASES/new.XXXXXX)
    (cd "$HERE" && cut -c67- SHA256SUMS | tar -cf - SHA256SUMS -T -) | tar -xf - -C "$new" --no-same-owner
    chown -R root:rebel "$new"; chmod -R u=rwX,g=rX,o= "$new"
    mv "$new" "$KEPT"
    changed "the release, kept in $KEPT"
fi
if [ -n "$installed" ]; then ok "code, version ${installed:0:10}"
else
    [ ! -e $APP ] || die "$APP exists but is not the app. Look at what is in it before removing anything."
    rm -rf $HOME_DIR/app.new
    install -m 640 -o root -g rebel "$KEPT/repo.bundle" $RELEASES/repo.bundle
    as_rebel git clone -q --branch main $RELEASES/repo.bundle $HOME_DIR/app.new
    [ "$(as_rebel git -C $HOME_DIR/app.new rev-parse HEAD)" = "$RELEASE_COMMIT" ] || die "the code in the release is not the version it says."
    chmod 700 $HOME_DIR/app.new/data
    mv $HOME_DIR/app.new $APP
    changed "code, version ${RELEASE_COMMIT:0:10}"
fi
activated=$(cd $APP && as_rebel bash "$KEPT/activate.sh")
if [ -n "$activated" ]; then while read -r line; do changed "$line"; done <<< "$activated"
else ok "Python packages and screens"; fi

restart_app=no
github=$(sed -n 's/^ *"github": "\([A-Za-z0-9._-]*\/[A-Za-z0-9._-]*\)".*/\1/p' "$HERE/manifest.json")
put_file $CONF/setup.conf 644 root:root <<< $'DOMAIN='"$DOMAIN"$'\nHSTS='"$HSTS"$'\nGITHUB='"$github" || true
put_file /usr/local/lib/rebel/may-start 755 root:root < "$HERE/files/rebel-may-start" || true
visudo -cqf "$HERE/files/sudoers" || die "the release has a broken sudoers file."
put_file /etc/sudoers.d/rebel-update 440 root:root < "$HERE/files/sudoers" || true
OLD_SERVICE=$(cat /etc/systemd/system/rebel.service 2>/dev/null || true)
put_file $CONF/rebel.env 640 root:rebel <<END && restart_app=yes
REBEL_DB=$APP/data/shop.db
REBEL_PUBLIC_URL=https://$DOMAIN
PYTHONUTF8=1
PYTHONDONTWRITEBYTECODE=1
END
if put_file /etc/systemd/system/rebel.service 644 root:root < "$HERE/files/rebel.service"; then
    systemctl daemon-reload; restart_app=yes
fi
for f in rebel-users rebel-update rebel-backup rebel-restore rebel-close rebel-certificate rebel-watch rebel-status rebel-sazito; do
    put_file /usr/local/sbin/$f 755 root:root < "$HERE/files/$f" || true
done
put_file /usr/local/sbin/rebel-ssh 755 root:root < "$HERE/harden-ssh.sh" || true
if put_file /etc/systemd/system/rebel-recover.service 644 root:root < "$HERE/files/rebel-recover.service"; then systemctl daemon-reload; fi
systemctl is-enabled -q rebel-recover 2>/dev/null || { systemctl enable -q rebel-recover; changed "an interrupted update is undone when the server starts"; }
systemctl is-enabled -q rebel 2>/dev/null || { systemctl enable -q rebel; changed "the app starts with the server"; }
if [ $restart_app = yes ] || ! systemctl is-active -q rebel; then
    systemctl reset-failed rebel 2>/dev/null || true
    systemctl restart rebel; changed "the app was (re)started"
fi
answers() { curl -fsS -m 5 -o /dev/null http://127.0.0.1:8000/api/health 2>/dev/null; }
for _ in $(seq 30); do answers && break; sleep 1; done
if ! answers; then
    lines=$(journalctl -u rebel -n 20 --no-pager -o cat)
    if [ -n "$OLD_SERVICE" ] && [ "$OLD_SERVICE" != "$(cat /etc/systemd/system/rebel.service)" ]; then
        put_file /etc/systemd/system/rebel.service 644 root:root <<< "$OLD_SERVICE" || true
        systemctl daemon-reload; systemctl reset-failed rebel 2>/dev/null || true; systemctl restart rebel
        lines="(the settings of the service from before are back in place)
$lines"
    fi
    die "the app did not answer. Its last lines:
$lines"
fi
ok "the app answers"

# ---------------------------------------------------------------- backups and alerts

step "Backups and alerts"
getent group rebel-pull >/dev/null || { groupadd --system rebel-pull; changed "group rebel-pull"; }
getent group rebel-ssh >/dev/null || groupadd --system rebel-ssh
if ! id rebel-pull >/dev/null 2>&1; then
    useradd --system --gid rebel-pull --groups rebel-ssh --home-dir / --no-create-home --shell /usr/sbin/nologin rebel-pull
    changed "user rebel-pull (can only read the backups)"
fi
if ! id rebel-pulled >/dev/null 2>&1; then
    useradd --system --user-group --groups rebel-ssh --home-dir / --no-create-home --shell /usr/sbin/nologin rebel-pulled
    changed "user rebel-pulled (can do nothing: its logins say that a PC has all backups)"
fi
# sshd locks rebel-pull into the first of these, so it must belong to root all the way up. Only the app's user writes the backups.
put_dir /srv/rebel-backups 755 root:root
put_dir /srv/rebel-backups/database 2750 rebel:rebel-pull
put_dir /srv/rebel-backups/rebuild 750 root:rebel-pull
mkdir -p /run/sshd  # sshd wants it even to check its settings, and it is not there until the first login
PULL_CONF=/etc/ssh/sshd_config.d/01-rebel-pull.conf
if put_file $PULL_CONF 644 root:root < "$HERE/files/sshd-rebel-pull.conf"; then
    if ! sshd -t; then rm -f $PULL_CONF; die "sshd does not accept its settings (see above). They were taken back."; fi
    systemctl try-reload-or-restart ssh
fi
for user in rebel-pull rebel-pulled; do
    sshd -T -C user=$user,host=x,addr=203.0.113.1 | grep -x 'forcecommand internal-sftp -R' >/dev/null ||
        { rm -f $PULL_CONF; systemctl try-reload-or-restart ssh; die "another file in /etc/ssh overrules what $user may do. The login for the backups was taken back."; }
done
units=no
for f in rebel-backup.service rebel-backup.timer rebel-watch.service rebel-watch.timer; do
    if put_file /etc/systemd/system/$f 644 root:root < "$HERE/files/$f"; then units=yes; fi
done
if [ $units = yes ]; then systemctl daemon-reload; systemctl try-restart rebel-backup.timer rebel-watch.timer; fi
for f in rebel-backup.timer rebel-watch.timer; do
    { systemctl is-enabled -q $f && systemctl is-active -q $f; } 2>/dev/null || { systemctl enable -q --now $f; changed "$f runs"; }
done
# The first backup, and after an update the new release for a rebuild. It waits until an update has given the lock back.
[ -f /srv/rebel-backups/rebuild/rebel-release-"$(sed -n 's/^ *"made": "\(.*\)".*/\1/p' "$HERE/manifest.json")-${RELEASE_COMMIT:0:8}.tar.sha256" ] ||
    systemctl start --no-block rebel-backup.service

# ---------------------------------------------------------------- nginx and the certificate

step "nginx"
put_dir $TLS 700 root:root
put_dir $WEBROOT 755 root:root
# covers FILE NAME...: the certificate is good for these names
covers() { local f=$1 n; shift; [ -f "$f" ] || return 1; for n; do openssl x509 -in "$f" -noout -checkhost "$n" | grep 'does match' >/dev/null || return 1; done; }
if ! covers $TLS/placeholder/fullchain.pem "$DOMAIN" "$WWW"; then
    install -d -m 700 $TLS/placeholder
    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 3650 -subj "/CN=$DOMAIN" \
        -addext "subjectAltName=DNS:$DOMAIN,DNS:$WWW" -keyout $TLS/placeholder/privkey.pem -out $TLS/placeholder/fullchain.pem 2>/dev/null
    changed "a self-signed certificate for the first minutes"
fi
if [ "$(rebel-certificate --prepare)" = new ]; then
    changed "the trust file for emergencies, $CONF/emergency.crt (docs/RUNNING-server.md, section 14)"
fi
reload_nginx=no
# None yet, or one for the address of before.
covers $TLS/current/fullchain.pem "$DOMAIN" || { ln -sfn $TLS/placeholder $TLS/current; changed "$TLS/current"; reload_nginx=yes; }

put_file /etc/nginx/sites-available/rebel 644 root:root \
    < <(sed "s/@DOMAIN@/$DOMAIN/g; s/@HSTS@/$HSTS/g" "$HERE/files/nginx-site.conf") && reload_nginx=yes
if [ "$(readlink /etc/nginx/sites-enabled/rebel || true)" != /etc/nginx/sites-available/rebel ]; then
    ln -sfn /etc/nginx/sites-available/rebel /etc/nginx/sites-enabled/rebel; changed "site switched on"; reload_nginx=yes
fi
if [ -e /etc/nginx/sites-enabled/default ]; then
    rm /etc/nginx/sites-enabled/default; changed "nginx's own example site switched off"; reload_nginx=yes
fi
nginx -t -q || die "nginx does not accept its settings (see above)."
systemctl is-active -q nginx || { systemctl enable -q nginx; systemctl start nginx; changed "nginx started"; reload_nginx=no; }
[ $reload_nginx = no ] || systemctl reload nginx

step "Firewall"
# The port SSH really listens on, so a provider's own choice of port can never lock anyone out.
ssh_ports=$(sshd -T | awk '$1 == "port" {print $2}' | sort -u)
[ -n "$ssh_ports" ] || die "could not read which port SSH uses, so the firewall was not switched on."
rules=$(ufw show added)
for port in $ssh_ports 80 443; do
    if grep -qx "ufw allow $port/tcp" <<< "$rules"; then ok "port $port open"
    else ufw allow "$port/tcp" >/dev/null; changed "port $port open"; fi
done
if grep -qx 'ENABLED=yes' /etc/ufw/ufw.conf && ufw status verbose | grep '^Status: active' >/dev/null &&
    ufw status verbose | grep '^Default: deny (incoming)' >/dev/null; then ok "everything else closed"
else
    ufw default deny incoming >/dev/null; ufw default allow outgoing >/dev/null; ufw --force enable >/dev/null
    changed "everything else closed"
fi

step "Certificate"
live=/etc/letsencrypt/live/$DOMAIN
put_file /etc/letsencrypt/renewal-hooks/deploy/rebel-nginx 755 root:root <<< $'#!/bin/sh\nsystemctl reload nginx' || true
new_certificate=no
if covers "$live/fullchain.pem" "$DOMAIN" "$WWW" && openssl x509 -in "$live/fullchain.pem" -noout -checkend 0 >/dev/null; then
    ok "from Let's Encrypt, until $(openssl x509 -in "$live/fullchain.pem" -noout -enddate | cut -d= -f2)"
elif [ $CERTIFICATE = no ]; then
    warn "no certificate was asked for (--no-certificate): browsers will warn. Run setup.sh again without it."
else
    # Do both names lead here, from the server's own view? Asking Let's Encrypt when they do not only wastes its few tries.
    token=$(openssl rand -hex 16)
    install -d -m 755 $WEBROOT/.well-known/acme-challenge
    echo "$token" > "$WEBROOT/.well-known/acme-challenge/$token"
    elsewhere=()
    for name in "$DOMAIN" "$WWW"; do
        [ "$(curl -s -m 15 "http://$name/.well-known/acme-challenge/$token" || true)" = "$token" ] ||
            elsewhere+=("$name (it leads to: $(getent ahostsv4 "$name" | awk 'NR==1 {print $1}'))")
    done
    rm -f "$WEBROOT/.well-known/acme-challenge/$token"
    if [ ${#elsewhere[@]} -gt 0 ]; then
        warn "does not lead to this server yet: $(printf '%s ' "${elsewhere[@]}")
            Browsers will warn until both names do. When both DNS records are there (cloud off), run setup.sh again."
    elif certbot certonly --non-interactive --agree-tos --register-unsafely-without-email --webroot -w $WEBROOT \
            --cert-name "$DOMAIN" --renew-with-new-domains -d "$DOMAIN" -d "$WWW" --key-type ecdsa ${ACME_SERVER:+--server "$ACME_SERVER"}; then
        changed "a certificate from Let's Encrypt, for $DOMAIN and $WWW"; new_certificate=yes
    else
        warn "Let's Encrypt gave no certificate (see above). Browsers will warn; run setup.sh again later. If it cannot be reached
            for long: sudo rebel-certificate --emergency"
    fi
fi
renewal=/etc/letsencrypt/renewal/$DOMAIN.conf
if [ -f "$renewal" ] && ! grep -q "^renew_before_expiry = $RENEW_DAYS days" "$renewal"; then
    sed -i '/^ *#* *renew_before_expiry/d' "$renewal"
    sed -i "1i renew_before_expiry = $RENEW_DAYS days" "$renewal"
    changed "renews $RENEW_DAYS days before the end"
fi
# Only the self-signed one is replaced: an emergency certificate that was switched on by hand stays.
if [ -f "$live/fullchain.pem" ] && [ "$(readlink $TLS/current)" = $TLS/placeholder ]; then
    ln -sfn "$live" $TLS/current; systemctl reload nginx; changed "nginx uses the certificate of Let's Encrypt"
elif [ $new_certificate = yes ]; then systemctl reload nginx; fi
systemctl is-enabled -q certbot.timer || { systemctl enable -q --now certbot.timer; changed "automatic renewal"; }

# ---------------------------------------------------------------- the end

step "Last check, through nginx"
through_nginx() { [ "$(curl -ks -m 10 -o /dev/null -w '%{http_code}' --resolve "$DOMAIN:443:127.0.0.1" "https://$DOMAIN/api/health")" = 200 ]; }
for _ in 1 2 3 4 5; do through_nginx && break; sleep 3; done
through_nginx || die "the app runs, but nginx does not reach it."
ok "https://$DOMAIN/ answers on this server"
leads_to=$(curl -ks -m 10 -o /dev/null -w '%{redirect_url}' --resolve "$WWW:443:127.0.0.1" "https://$WWW/" || true)
[ "$leads_to" = "https://$DOMAIN/" ] || die "https://$WWW/ does not lead to https://$DOMAIN/ (but to: ${leads_to:-nothing})."
ok "https://$WWW/ leads to it"

say ""
say "DONE. Changes made: $CHANGES. Warnings: ${#WARNINGS[@]}."
for w in "${WARNINGS[@]+"${WARNINGS[@]}"}"; do say " - $w"; done
if sshd -T -C user=root,host=x,addr=203.0.113.1 2>/dev/null | grep -x 'passwordauthentication yes' >/dev/null; then
    say " - SSH still accepts passwords. Next: harden-ssh.sh (docs/RUNNING-server.md)."
fi
[ -f $CONF/alerts.conf ] || say " - Nobody gets alerts yet: sudo rebel-watch --setup"
[ -s $CONF/pull_keys ] || say " - No PC fetches the backups yet: pull-backups.cmd (docs/RUNNING-server.md)"
[ -f $CONF/sazito.conf ] || say " - The web shop is not connected: sudo rebel-sazito --setup"
say "The first user: sudo rebel-users create      How it all is: sudo rebel-status"
