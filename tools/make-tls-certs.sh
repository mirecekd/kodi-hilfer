#!/usr/bin/env bash
# tools/make-tls-certs.sh
# Create a private CA, a server certificate and a client certificate for the
# kodi-hilfer mutual-TLS tunnel (stunnel). Run it on a trusted machine, never
# inside a git work tree: the output contains private keys.
#
# Usage: make-tls-certs.sh OUTDIR SERVER_NAME [CLIENT_NAME]
#   OUTDIR       directory to create the files in (created if missing)
#   SERVER_NAME  DNS name or IP address clients connect to (goes into the SAN)
#   CLIENT_NAME  common name of the client certificate (default kodi-proxy)
set -eu

if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
    echo "usage: $0 OUTDIR SERVER_NAME [CLIENT_NAME]" >&2
    exit 2
fi

outdir=$1
server_name=$2
client_name=${3:-kodi-proxy}

command -v openssl >/dev/null 2>&1 || { echo "error: openssl not found" >&2; exit 1; }

case $server_name in
    *[!A-Za-z0-9.:-]* | "")
        echo "error: SERVER_NAME may only contain letters, digits, '.', '-' and ':'" >&2
        exit 2
        ;;
esac
case $client_name in
    *[!A-Za-z0-9._-]* | "")
        echo "error: CLIENT_NAME may only contain letters, digits, '.', '_' and '-'" >&2
        exit 2
        ;;
esac

# An IPv4 address (digits and dots) or an IPv6 address (contains a colon) is an IP SAN.
case $server_name in
    *:*) san="IP:$server_name" ;;
    *[!0-9.]*) san="DNS:$server_name" ;;
    *) san="IP:$server_name" ;;
esac

if [ -e "$outdir/ca.key" ]; then
    echo "error: $outdir/ca.key already exists; refusing to overwrite a CA" >&2
    exit 1
fi

created=no
if [ ! -d "$outdir" ]; then
    mkdir -p "$outdir"
    created=yes
fi
outdir=$(cd "$outdir" && pwd -P)

if git -C "$outdir" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    [ "$created" = yes ] && rmdir "$outdir"
    echo "error: $outdir is inside a git work tree; pick a directory outside any repository" >&2
    exit 1
fi

umask 077
cd "$outdir"

# CA: 10 years.
openssl ecparam -name prime256v1 -genkey -noout -out ca.key
openssl req -new -x509 -key ca.key -sha256 -days 3650 -subj "/CN=kodi-hilfer-ca" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -out ca.crt

# Server certificate: 2 years, serverAuth.
openssl ecparam -name prime256v1 -genkey -noout -out server.key
openssl req -new -key server.key -sha256 -subj "/CN=$server_name" -out server.csr
printf '%s\n' \
    "basicConstraints=CA:FALSE" \
    "keyUsage=critical,digitalSignature" \
    "extendedKeyUsage=serverAuth" \
    "subjectAltName=$san" > server.ext
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
    -days 730 -sha256 -extfile server.ext -out server.crt

# Client certificate: 2 years, clientAuth.
openssl ecparam -name prime256v1 -genkey -noout -out client.key
openssl req -new -key client.key -sha256 -subj "/CN=$client_name" -out client.csr
printf '%s\n' \
    "basicConstraints=CA:FALSE" \
    "keyUsage=critical,digitalSignature" \
    "extendedKeyUsage=clientAuth" > client.ext
openssl x509 -req -in client.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
    -days 730 -sha256 -extfile client.ext -out client.crt

rm -f server.csr client.csr server.ext client.ext ca.srl
chmod 0600 ca.key server.key client.key
chmod 0644 ca.crt server.crt client.crt

cat <<EOF

Created in $outdir:

  ca.key      CA private key. Keep it offline (encrypted backup); it is needed
              only to issue new certificates. Never copy it to a server.
  ca.crt      CA certificate (public).
  server.key  server private key
  server.crt  server certificate (SAN: $san, 2 years)
  client.key  client private key
  client.crt  client certificate (CN: $client_name, 2 years)

Where each file goes:

  Client side (the machine running kodi-hilfer):
      client.crt  client.key  ca.crt
      -> TLS_CERT, TLS_KEY and TLS_CA; ca.crt verifies the server certificate.

  Server side (the machine running stunnel next to the SOCKS server):
      server.crt  server.key  ca.crt
      -> cert, key and CAfile; ca.crt verifies the client certificates.

  Stays offline: ca.key

The certificates expire in 2 years: note the date in your calendar.
EOF
