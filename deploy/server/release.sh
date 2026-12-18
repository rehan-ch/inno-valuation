#!/usr/bin/env bash
# Put a release in use on the server (P8.05). Run by bin/release from a developer's
# machine after it has loaded the images; by hand to go back to an earlier release:
#
#   sudo /srv/innovaluation/deploy/server/release.sh <tag> [--no-backup]
#
# Order: back up the database, run the database updates, then replace the API, the
# worker and the website and wait until each answers its health check. If the updates
# fail, nothing is replaced and the release before stays in use.
set -euo pipefail
# shellcheck source=deploy/server/common.sh
. "$(dirname "$0")/common.sh"

tag="${1:-}"
[ -n "$tag" ] || fail "usage: $0 <tag> [--no-backup]"
backup=yes
[ "${2:-}" != --no-backup ] || backup=no

for image in innovaluation-backend innovaluation-web; do
  docker image inspect "$image:$tag" >/dev/null 2>&1 \
    || fail "the image $image:$tag is not on this server (bin/release loads it)"
done

for name in SITE_DOMAIN SECRET_KEY POSTGRES_PASSWORD FILE_STORAGE_BUCKET AWS_DEFAULT_REGION; do
  [ -n "$(setting "$name")" ] || fail "$name is not set in $SETTINGS"
done

before="$(current_tag)"
export IMAGE_TAG="$tag"

say "Database and Redis"
compose up -d --wait postgres redis

if [ "$backup" = yes ] && [ -n "$before" ]; then
  say "Backup before the database updates"
  IMAGE_TAG="$before" "$DEPLOY_DIR/server/backup.sh"
fi

say "Database updates"
compose --profile release run --rm migrate

say "Starting release $tag"
compose up -d --wait --remove-orphans

if [ -n "$before" ] && [ "$before" != "$tag" ]; then
  echo "$before" > "$ROOT/previous-release"
fi
echo "$tag" > "$ROOT/current-release"

# Keep this release and the one before it; older images only fill the server's disk.
# Not on a developer's machine (deploy/trial), where other images of the same name live.
if [ "${INNOVALUATION_KEEP_IMAGES:-}" != 1 ]; then
  keep="$tag $(cat "$ROOT/previous-release" 2>/dev/null || true)"
  for image in innovaluation-backend innovaluation-web; do
    docker image ls "$image" --format '{{.Tag}}' | while read -r old; do
      case " $keep " in
        *" $old "*) ;;
        *) docker image rm "$image:$old" >/dev/null 2>&1 || true ;;
      esac
    done
  done
  docker image prune -f >/dev/null
fi

compose ps --format 'table {{.Service}}\t{{.Status}}'
say "Release $tag is in use (before it: ${before:-none})"
