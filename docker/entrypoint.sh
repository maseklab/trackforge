#!/bin/sh
# Starts the server under the user the films belong to (PUID, PGID). Without them it runs as root, which also works: a repaired
# film then gets the owner and the rights of the original.
set -e

data="${TRACKFORGE_DATA:-/data}"

# Folders of tools that were ended by force (about 60 MB each). Nothing runs in the container yet, unless /tmp is shared with the host.
if [ -e /.dockerenv ] && ! mountpoint -q /tmp; then
    rm -rf /tmp/staticx-??????
fi

if [ "$(id -u)" = 0 ] && [ -n "${PUID}${PGID}" ]; then
    uid="${PUID:-0}"
    gid="${PGID:-$uid}"
    case "$uid$gid" in
        *[!0-9]*) echo "TrackForge: PUID and PGID must be numbers (PUID=$uid, PGID=$gid)" >&2; exit 1 ;;
    esac
    mkdir -p "$data"
    # the first start, or another user than last time; otherwise nothing is walked through
    if [ "$(stat -c %u:%g "$data")" != "$uid:$gid" ]; then
        chown -R "$uid:$gid" "$data" || echo "TrackForge: the owner of $data could not be changed" >&2
    fi
    export HOME="$data"
    # Docker, when it is connected for updates (trackforge_web/container.py), belongs to a group of the host
    groups=--clear-groups
    if [ -S /var/run/docker.sock ]; then
        groups="--groups=$(stat -c %g /var/run/docker.sock)"
    fi
    exec setpriv --reuid "$uid" --regid "$gid" "$groups" python -m trackforge_web "$@"
fi

exec python -m trackforge_web "$@"
