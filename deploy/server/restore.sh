#!/usr/bin/env bash
# Bring the database back from a backup (P8.05).
#
#   restore.sh --check  <backup>   restore into a scratch database, count what arrived,
#                                  drop it again. Touches nothing live. Run it now and
#                                  then: a backup is only as good as its last restore.
#   restore.sh --replace <backup>  replace the live database with the backup. The API and
#                                  the worker are stopped while it runs. Everything
#                                  written since the backup is lost.
#
# <backup> is a file on the server, or a key in the bucket such as
# backups/db/2027/01/innovaluation-20270105T023000Z.dump ("latest" for the newest one).
set -euo pipefail
# shellcheck source=deploy/server/common.sh
. "$(dirname "$0")/common.sh"

mode="${1:-}"
source_name="${2:-}"
case "$mode" in
  --check | --replace) ;;
  *) fail "usage: $0 --check|--replace <file | bucket key | latest>" ;;
esac
[ -n "$source_name" ] || fail "name the backup: a file, a key in the bucket, or latest"

bucket="$(setting FILE_STORAGE_BUCKET)"
region="$(setting AWS_DEFAULT_REGION)"
downloaded=""
trap '[ -z "$downloaded" ] || rm -f "$downloaded"' EXIT

if [ -f "$source_name" ]; then
  file="$source_name"
else
  key="$source_name"
  if [ "$key" = latest ]; then
    key="$(aws s3api list-objects-v2 --region "$region" --bucket "$bucket" --prefix backups/db/ \
      --query 'sort_by(Contents, &LastModified)[-1].Key' --output text)"
    [ -n "$key" ] && [ "$key" != None ] || fail "no backup found in s3://$bucket/backups/db/"
  fi
  downloaded="$(mktemp "$ROOT/backups/restore-XXXXXX.dump")"
  file="$downloaded"
  say "Fetching s3://$bucket/$key"
  aws s3 cp --only-show-errors --region "$region" "s3://$bucket/$key" "$file"
fi

psql() { compose exec -T postgres psql -U innovaluation -v ON_ERROR_STOP=1 "$@"; }
# How many rows each table holds, one "table count" line per table.
counts() {
  psql -d "$1" -At -F ' ' -c "
    SELECT table_name,
           (xpath('/row/n/text()', query_to_xml(format('SELECT count(*) AS n FROM %I', table_name), false, true, '')))[1]::text
    FROM information_schema.tables WHERE table_schema = 'public' ORDER BY table_name"
}

if [ "$mode" = --check ]; then
  scratch="restore_check"
  say "Restoring into the scratch database $scratch"
  psql -d postgres -q -c "DROP DATABASE IF EXISTS $scratch" -c "CREATE DATABASE $scratch"
  compose exec -T postgres pg_restore -U innovaluation --no-owner --exit-on-error -d "$scratch" < "$file"
  restored="$(counts "$scratch")"
  psql -d postgres -q -c "DROP DATABASE $scratch"
  tables="$(printf '%s\n' "$restored" | grep -c . || true)"
  rows="$(printf '%s\n' "$restored" | awk '{ total += $2 } END { print total + 0 }')"
  [ "$tables" -gt 0 ] || fail "the backup restored no tables"
  printf '%s\n' "$restored"
  say "The backup restores: $tables tables, $rows rows. The live database was not touched."
  exit 0
fi

domain="$(setting SITE_DOMAIN)"
echo "This replaces the live database of $domain with the backup."
echo "Everything written since the backup was made is lost."
if [ "${RESTORE_CONFIRM:-}" != "$domain" ]; then
  read -r -p "Type the site's address to go on: " answer
  [ "$answer" = "$domain" ] || fail "not confirmed; nothing was changed"
fi

say "Stopping the API and the worker"
compose stop api worker
say "Restoring"
compose exec -T postgres pg_restore -U innovaluation --no-owner --clean --if-exists \
  --exit-on-error --single-transaction -d innovaluation < "$file"
say "Starting the API and the worker"
compose up -d --wait api worker
say "Restored. Check the site, and that the newest records are the ones you expect."
