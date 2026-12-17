#!/bin/sh
set -eu

TLS_MODE="${EGISSO2ECP_TLS:-auto}"
CERT_DIR="${EGISSO2ECP_TLS_DIR:-/app/data/certs}"
CERT="$CERT_DIR/server.crt"
KEY="$CERT_DIR/server.key"

if [ "$TLS_MODE" != "off" ]; then
  if [ ! -s "$CERT" ] || [ ! -s "$KEY" ]; then
    mkdir -p "$CERT_DIR"
    HOSTS="${EGISSO2ECP_TLS_HOSTS:-localhost,127.0.0.1,$(hostname)}"
    SAN=""
    OLD_IFS="$IFS"
    IFS=,
    for h in $HOSTS; do
      [ -z "$h" ] && continue
      case "$h" in
        *[!0-9.]*) SAN="${SAN}DNS:$h," ;;
        *) SAN="${SAN}IP:$h," ;;
      esac
    done
    IFS="$OLD_IFS"
    SAN="${SAN%,}"
    FIRST_HOST="${HOSTS%%,*}"
    openssl req -x509 -nodes -newkey rsa:2048 -days 3650 \
      -keyout "$KEY" -out "$CERT" \
      -subj "/CN=$FIRST_HOST" \
      -addext "subjectAltName=$SAN" >/dev/null 2>&1
    chmod 600 "$KEY"
    chmod 644 "$CERT"
    echo "Generated self-signed TLS certificate in $CERT_DIR (SAN: $SAN)" >&2
  fi
  exec gunicorn --bind 0.0.0.0:8088 \
    --certfile "$CERT" --keyfile "$KEY" \
    --workers 2 --threads 4 --access-logfile - app:app
fi

exec gunicorn --bind 0.0.0.0:8088 \
  --workers 2 --threads 4 --access-logfile - app:app
