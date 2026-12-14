#!/usr/bin/env bash
# Run interactively as root on the host running oisha.service.
set -euo pipefail
set +x
[[ $EUID == 0 && -t 0 ]] || { echo "Use sudo from an interactive terminal."; exit 1; }
systemctl is-active --quiet oisha.service
umask 077
dir=/etc/oisha-meta-ads
drop=/etc/systemd/system/oisha.service.d
install -d -m 0700 "$dir"
exec 9>"$dir/rotation.lock"
flock -n 9
read -rs -p "Meta Ads token: " token
printf '\n'
[[ $token =~ ^[A-Za-z0-9._~-]+$ ]] || { echo "Invalid token format."; exit 1; }
tmp=$(mktemp "$dir/token.XXXXXX")
trap 'rm -f -- "$tmp"' EXIT
printf 'META_ADS_ACCESS_TOKEN=%s\n' "$token" > "$tmp"
unset token
mv -f "$tmp" "$dir/token"
mkdir -p "$drop"
printf '[Service]\nEnvironmentFile=%s/token\n' "$dir" > "$drop/90-oisha-meta-ads.conf"
systemctl daemon-reload
systemctl restart oisha.service
systemctl is-active oisha.service
