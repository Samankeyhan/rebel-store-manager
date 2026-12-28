#!/bin/bash
# Who can log in to the server: people with a key, and nobody else (docs/RUNNING-server.md). After setup.sh it is also the command rebel-ssh.
#
#   sudo bash harden-ssh.sh add-key FILE.pub ["name"]   let the person with this key log in as rebeladmin
#   sudo bash harden-ssh.sh list                        the keys that can log in now
#   sudo bash harden-ssh.sh remove-key "name"           this key can no longer log in (never the last one)
#   sudo bash harden-ssh.sh lock                        only keys from now on: no passwords, and no root at all
#   sudo bash harden-ssh.sh undo                        back to how the provider delivered it (from the web console)
#   sudo rebel-ssh add-backup-key FILE.pub NAME         let this PC fetch the backups: read them, and nothing else
#   sudo rebel-ssh remove-backup-key NAME               this PC no longer may
#
# `lock` refuses until the server has really seen a login with a key, so it cannot shut out the person who runs it.
set -euo pipefail
export LC_ALL=C.UTF-8

ADMIN=rebeladmin
GROUP=rebel-ssh
# sshd keeps the FIRST value it reads, and Ubuntu's cloud image has a 50-cloud-init.conf that allows passwords: so 00-.
CONFIG=/etc/ssh/sshd_config.d/00-rebel.conf
KEYS=/home/$ADMIN/.ssh/authorized_keys
PULL_KEYS=/etc/rebel/pull_keys   # of the PCs that fetch backups; what these may do: files/sshd-rebel-pull.conf

die() { printf 'STOPPED: %s\n' "$*" >&2; exit 1; }
effective() { sshd -T -C "user=$1,host=x,addr=203.0.113.1"; }
reload_ssh() { systemctl try-reload-or-restart ssh; }
key_lines() { local file=${1:-$KEYS}; if [ -f "$file" ]; then grep -E '^(ssh|ecdsa|sk)-' "$file" || true; fi; }

[ "$(id -u)" = 0 ] || die "run it as root:  sudo bash harden-ssh.sh ..."
mkdir -p /run/sshd  # sshd wants it even to check its settings, and it is not there until the first login

read_key() {   # FILE NAME: checks both and sets KEY and NAME
    local file=${1:?the file with the public key} name=${2:-} key
    [ -f "$file" ] || die "there is no file $file"
    ! grep -q 'PRIVATE KEY' "$file" || die "this is the PRIVATE key. It must never leave your computer: delete it here, and send the file that ends in .pub"
    key=$(tr -d '\r' < "$file" | grep -v '^ *$' || true)
    [ "$(wc -l <<< "$key")" = 1 ] && [[ $key =~ ^(ssh-ed25519|sk-ssh-ed25519@openssh.com|ecdsa-sha2-nistp[0-9]+|ssh-rsa)\ [A-Za-z0-9+/=]+(\ .*)?$ ]] ||
        die "$file is not one public key (one line that starts with ssh-ed25519)"
    ssh-keygen -l -f <(echo "$key") >/dev/null || die "$file is damaged; copy the .pub file again"
    name=${name:-$(cut -s -d' ' -f3- <<< "$key")}
    [[ $name =~ ^[A-Za-z0-9._@\ -]+$ ]] || die "give the key a name in plain letters, for example: add-key FILE.pub \"owner laptop\""
    KEY=$(cut -d' ' -f1,2 <<< "$key") NAME=$name
}

append_key() {   # FILE: writes KEY and NAME down, once
    if key_lines "$1" | cut -d' ' -f2 | grep -xF "$(cut -d' ' -f2 <<< "$KEY")" >/dev/null; then echo "This key can already log in."; return; fi
    ! key_lines "$1" | cut -d' ' -f3- | grep -xF "$NAME" >/dev/null || die "another key is already called \"$NAME\"; choose another name"
    echo "$KEY $NAME" >> "$1"
    echo "Added \"$NAME\"."
}

without() {   # FILE NAME: the lines of all other keys
    key_lines "$1" | cut -d' ' -f3- | grep -xF "$2" >/dev/null || die "no key is called \"$2\" (see: list)"
    key_lines "$1" | awk -v name="$2" '{line = $0; sub(/^[^ ]+ [^ ]+ /, ""); if ($0 != name) print line}'
}

add_key() {
    read_key "$@"
    getent group $GROUP >/dev/null || groupadd --system $GROUP
    if ! id $ADMIN >/dev/null 2>&1; then
        useradd --create-home --shell /bin/bash $ADMIN  # no password: this user exists only through a key
        echo "Made the user $ADMIN."
    fi
    usermod -aG $GROUP $ADMIN
    echo "$ADMIN ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/rebeladmin.new
    chmod 440 /etc/sudoers.d/rebeladmin.new
    visudo -cqf /etc/sudoers.d/rebeladmin.new && mv /etc/sudoers.d/rebeladmin.new /etc/sudoers.d/rebeladmin
    install -d -m 700 -o $ADMIN -g $ADMIN /home/$ADMIN/.ssh
    [ -f $KEYS ] || install -m 600 -o $ADMIN -g $ADMIN /dev/null $KEYS
    append_key $KEYS
    echo "It logs in as $ADMIN."
}

add_backup_key() {
    id rebel-pull >/dev/null 2>&1 || die "first run setup.sh"
    [ $# = 2 ] || die "give the PC a name without spaces:  add-backup-key FILE.pub shop-staff-pc"   # PowerShell loses the quotes around one
    read_key "$@"
    ! key_lines | cut -d' ' -f2 | grep -xF "$(cut -d' ' -f2 <<< "$KEY")" >/dev/null ||
        die "this is the key of a person who can do everything here. The backups need a key of their own (pull-backups.cmd makes it)."
    [ -f $PULL_KEYS ] || install -m 644 -o root -g root /dev/null $PULL_KEYS
    append_key $PULL_KEYS
    echo "It can read the backups and nothing else."
}

remove_backup_key() {
    local kept
    kept=$(without $PULL_KEYS "${1:?the name of the PC, as \"list\" shows it}")
    { [ -z "$kept" ] || echo "$kept"; } > $PULL_KEYS.new
    chmod 644 $PULL_KEYS.new; mv $PULL_KEYS.new $PULL_KEYS
    echo "Removed \"$1\"."
}

list_keys() {
    local line
    [ -n "$(key_lines)" ] || { echo "No key can log in yet."; return; }
    key_lines | while read -r line; do ssh-keygen -l -f <(echo "$line"); done
}

list_all() {
    list_keys
    [ -z "$(key_lines $PULL_KEYS)" ] || { echo; echo "PCs that can only read the backups:"; ssh-keygen -l -f $PULL_KEYS; }
}

remove_key() {
    local name=${1:?the name of the key, as "list" shows it} kept
    kept=$(without $KEYS "$name")
    [ -n "$kept" ] || die "\"$name\" is the only key. Add another one first, or nobody can log in."
    echo "$kept" > $KEYS.new
    chown $ADMIN:$ADMIN $KEYS.new; chmod 600 $KEYS.new; mv $KEYS.new $KEYS
    echo "Removed \"$name\". A window that is open with this key stays open until it is closed."
}

lock() {
    [ -n "$(key_lines)" ] || die "no key can log in yet. First: add-key"
    local logins fingerprint proven=no
    logins=$(journalctl -q _COMM=sshd -o cat | grep "^Accepted publickey for $ADMIN " || true)
    for fingerprint in $(list_keys | cut -d' ' -f2); do  # a key that was removed since proves nothing
        [[ $logins != *"$fingerprint"* ]] || proven=yes
    done
    [ $proven = yes ] ||
        die "nobody has logged in with one of these keys yet. Keep this window open, log in from a second one (ssh $ADMIN@this-server), then run this again."
    cat > $CONFIG <<END
# Written by harden-ssh.sh lock. Take it back with: harden-ssh.sh undo
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
AuthenticationMethods publickey
AllowGroups $GROUP
LoginGraceTime 30
X11Forwarding no
END
    chmod 644 $CONFIG
    # What sshd really makes of all its files together, for root and for us; anything unexpected takes the change back.
    local problem="" user setting
    if ! sshd -t; then problem="sshd does not accept its settings"
    else
        for user in root $ADMIN; do
            for setting in "permitrootlogin no" "passwordauthentication no" "kbdinteractiveauthentication no" \
                           "pubkeyauthentication yes" "authenticationmethods publickey" "allowgroups $GROUP"; do
                effective "$user" | grep -x "$setting" >/dev/null || problem="another file in /etc/ssh overrules \"$setting\" (user $user)"
            done
        done
        id -nG $ADMIN | tr ' ' '\n' | grep -x $GROUP >/dev/null || problem="$ADMIN is not in the group $GROUP"
    fi
    if [ -n "$problem" ]; then rm -f $CONFIG; reload_ssh; die "$problem. Nothing was changed."; fi
    reload_ssh
    echo "Locked: only keys, no passwords, no root."
    echo "KEEP THIS WINDOW OPEN and log in once more from a new one. If that fails, run here:  sudo bash harden-ssh.sh undo"
}

undo() {
    rm -f $CONFIG
    reload_ssh
    echo "Taken back. SSH works again as the provider delivered it. Run lock again when the problem is solved."
}

case ${1:-} in
    add-key)    shift; add_key "$@" ;;
    list)       list_all ;;
    remove-key) shift; remove_key "$@" ;;
    add-backup-key)    shift; add_backup_key "$@" ;;
    remove-backup-key) shift; remove_backup_key "$@" ;;
    lock)       lock ;;
    undo)       undo ;;
    *)          sed -n '2,/^set -e/{/^set -e/d;s/^# \{0,1\}//;p}' "${BASH_SOURCE[0]}"; exit 2 ;;
esac
