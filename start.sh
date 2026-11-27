#!/usr/bin/env bash
set -euo pipefail

app_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
launcher="$app_dir/.venv/bin/wp-catch"

if [[ ! -x "$launcher" ]]; then
    printf '%s\n' 'WP Catch is not installed in this checkout. See README.md for setup.' >&2
    exit 1
fi

exec "$launcher" "$@"
