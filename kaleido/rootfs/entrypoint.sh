#!/bin/sh
set -eu
umask 077
install -d -m 0700 -o 10001 -g 10001 /data/plugins
if [ -f /data/options.json ]; then
    chown 10001:10001 /data/options.json
    chmod 0600 /data/options.json
fi
exec setpriv --reuid=10001 --regid=10001 --init-groups python -m kaleido.host
