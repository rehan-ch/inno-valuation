# Shared by the server's scripts (sourced, not run).
# shellcheck shell=bash

ROOT="${INNOVALUATION_ROOT:-/srv/innovaluation}"
SETTINGS="${INNOVALUATION_SETTINGS:-$ROOT/settings.env}"
DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT="${INNOVALUATION_PROJECT:-innovaluation}"
# Extra compose files, for trying the setup on a developer's machine (deploy/trial.yml).
EXTRA_COMPOSE_FILES="${INNOVALUATION_EXTRA_COMPOSE_FILES:-}"

say() { printf '==> %s\n' "$*"; }
fail() {
  printf 'failed: %s\n' "$*" >&2
  exit 1
}

[ -r "$SETTINGS" ] || fail "cannot read $SETTINGS (copy deploy/settings.example there and fill it in)"

# One value from the settings file, without running the file as a script.
setting() {
  local line value
  line="$(grep -E "^$1=" "$SETTINGS" | tail -n1 || true)"
  value="${line#*=}"
  value="${value%\"}"
  printf '%s' "${value#\"}"
}

current_tag() { cat "$ROOT/current-release" 2>/dev/null || true; }

# docker compose for this setup. The release in use is the default tag; release.sh sets
# IMAGE_TAG itself while it moves to a new one.
compose() {
  local files=(-f "$DEPLOY_DIR/compose.yml") file
  for file in $EXTRA_COMPOSE_FILES; do files+=(-f "$file"); done
  IMAGE_TAG="${IMAGE_TAG:-$(current_tag)}" docker compose \
    --project-name "$PROJECT" --env-file "$SETTINGS" "${files[@]}" "$@"
}
