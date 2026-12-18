#!/usr/bin/env bash
# Prepare a new server once (P8.05): Ubuntu 24.04 on AWS. Run as root:
#
#   sudo deploy/server/setup.sh
#
# Installs Docker and the AWS command line, adds swap, makes /srv/innovaluation and sets
# the nightly database backup. Safe to run again: each step is skipped when already done.
set -euo pipefail

ROOT=/srv/innovaluation
SWAP_FILE=/swapfile
SWAP_SIZE=2G

say() { printf '==> %s\n' "$*"; }

[ "$(id -u)" = 0 ] || { echo "run as root: sudo $0" >&2; exit 1; }
owner="${SUDO_USER:-root}"

if ! command -v docker >/dev/null; then
  say "Docker, from Docker's own package source"
  apt-get update
  apt-get install -y ca-certificates curl
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  # shellcheck disable=SC1091
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
fi
systemctl enable --now docker

if ! command -v aws >/dev/null; then
  say "The AWS command line, for the database backups"
  snap install aws-cli --classic
fi

if ! grep -q "$SWAP_FILE" <<<"$(swapon --show)"; then
  say "Swap ($SWAP_SIZE): room for a busy moment on a server with 2 GB"
  [ -f "$SWAP_FILE" ] || { fallocate -l "$SWAP_SIZE" "$SWAP_FILE"; chmod 600 "$SWAP_FILE"; mkswap "$SWAP_FILE"; }
  swapon "$SWAP_FILE"
  grep -q "^$SWAP_FILE " /etc/fstab || echo "$SWAP_FILE none swap sw 0 0" >> /etc/fstab
fi
# Use swap only when memory is nearly full.
echo "vm.swappiness=10" > /etc/sysctl.d/60-innovaluation.conf
sysctl -q --system

say "Folders under $ROOT"
install -d -m 0755 -o "$owner" "$ROOT" "$ROOT/deploy"
install -d -m 0700 "$ROOT/backups"
if [ ! -e "$ROOT/settings.env" ]; then
  install -m 0600 /dev/null "$ROOT/settings.env"
  echo "    $ROOT/settings.env is empty: fill it in from deploy/settings.example"
fi

say "Nightly database backup (02:30 UTC)"
cat > /etc/systemd/system/innovaluation-backup.service <<UNIT
[Unit]
Description=InnoValuation database backup to S3
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
ExecStart=$ROOT/deploy/server/backup.sh
UNIT
cat > /etc/systemd/system/innovaluation-backup.timer <<UNIT
[Unit]
Description=InnoValuation database backup, nightly

[Timer]
OnCalendar=*-*-* 02:30:00 UTC
RandomizedDelaySec=10m
Persistent=true

[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now innovaluation-backup.timer

say "Done. Next: fill in $ROOT/settings.env, then release from a developer's machine (bin/release)."
