#!/bin/bash
# Puts the Python packages and the screens of this release in use, for the code of the same version in /srv/rebel/app.
# setup.sh, an update and a rollback (then the older release's own copy) run it as the user rebel. It prints what it changed.
#   --prepare   only make the Python environment ready; nothing that is in use changes
set -euo pipefail
umask 022

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
HOME_DIR=/srv/rebel
APP=$HOME_DIR/app
die() { printf '%s\n' "$*" >&2; exit 1; }
commit=$(sed -n 's/^ *"commit": "\([0-9a-f]\{40\}\)".*/\1/p' "$HERE/manifest.json")

# One environment per list of packages, so going back to an older version needs no internet and no installing.
venv=$HOME_DIR/venvs/$(sha256sum "$HERE/requirements.lock" | cut -c1-12)
if [ ! -f "$venv/.complete" ]; then
    rm -rf "$venv"
    python3 -m venv "$venv"
    "$venv/bin/python" -m pip install -q --disable-pip-version-check --no-cache-dir --no-index --no-deps --require-hashes \
        --find-links "$HERE/wheels" -r "$HERE/requirements.lock"
    "$venv/bin/python" -m pip check -q --disable-pip-version-check
    sync -f "$venv"
    touch "$venv/.complete"
    echo "Python packages"
fi
if [ "${1:-}" = --prepare ]; then exit 0; fi

[ "$(git -C $APP rev-parse HEAD)" = "$commit" ] || die "the code in use is not the version of this release (${commit:0:10})."
if ! grep -qs "$commit" $APP/frontend/out/.rebel-build.json; then
    new=$HOME_DIR/screens.new old=$HOME_DIR/screens.old
    rm -rf $new $old
    mkdir $new
    tar -xzf "$HERE/screens.tar.gz" -C $new --no-same-owner
    grep -qs "$commit" $new/.rebel-build.json || { rm -rf $new; die "the screens in the release belong to another version."; }
    sync -f $new
    if [ -e $APP/frontend/out ]; then mv $APP/frontend/out $old; fi
    mv $new $APP/frontend/out
    rm -rf $old
    echo "screens"
fi
if [ "$(readlink $APP/.venv || true)" != "$venv" ]; then
    ln -sfn "$venv" $HOME_DIR/venv.new
    mv -T $HOME_DIR/venv.new $APP/.venv
    echo "$APP/.venv"
fi
