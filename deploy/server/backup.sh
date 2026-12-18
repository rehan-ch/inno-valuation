#!/usr/bin/env bash
# Back up the database to S3 (P8.05). Run nightly by a systemd timer, before every
# release by release.sh, and by hand:
#
#   sudo /srv/innovaluation/deploy/server/backup.sh
#
# Writes s3://<bucket>/backups/db/<year>/<month>/innovaluation-<time>.dump, in Postgres's
# own format, and proves the file can be read back before calling it a backup. The newest
# backup also stays on the server, in /srv/innovaluation/backups.
set -euo pipefail
# shellcheck source=deploy/server/common.sh
. "$(dirname "$0")/common.sh"

bucket="$(setting FILE_STORAGE_BUCKET)"
region="$(setting AWS_DEFAULT_REGION)"
[ -n "$bucket" ] || fail "FILE_STORAGE_BUCKET is not set in $SETTINGS"
[ -n "$region" ] || fail "AWS_DEFAULT_REGION is not set in $SETTINGS"

now="$(date -u +%Y%m%dT%H%M%SZ)"
name="innovaluation-$now.dump"
key="backups/db/$(date -u +%Y/%m)/$name"
mkdir -p "$ROOT/backups"
file="$ROOT/backups/$name"
trap 'rm -f "$file.part"' EXIT

say "Dumping the database"
compose exec -T postgres pg_dump -U innovaluation --format=custom innovaluation > "$file.part"
# A dump that cannot be listed is not a backup.
tables="$(compose exec -T postgres pg_restore --list < "$file.part" | grep -c ' TABLE DATA ' || true)"
[ "$tables" -gt 0 ] || fail "the dump holds no table data; nothing was uploaded"
mv "$file.part" "$file"

say "Uploading to s3://$bucket/$key ($tables tables, $(du -h "$file" | cut -f1))"
aws s3 cp --only-show-errors --region "$region" "$file" "s3://$bucket/$key"

# Keep only the newest copy on the server; S3 keeps the rest.
find "$ROOT/backups" -maxdepth 1 -name 'innovaluation-*.dump' ! -name "$name" -delete
say "Backup done: s3://$bucket/$key"
