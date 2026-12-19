#!/bin/sh
set -eu
umask 077

if [ -f .env ]; then
  set -a
  . ./.env
  set +a
fi

backup_dir="${POSTGRES_BACKUP_DIR:-./backups}"
timestamp="$(date +%Y%m%d-%H%M%S)-$$"
target="$backup_dir/voyageplanner-$timestamp.dump"

mkdir -p "$backup_dir"
temp="$target.partial"
trap 'rm -f "$temp"' EXIT
docker compose exec -T postgres sh -c \
  'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom' > "$temp"

test -s "$temp"
docker compose exec -T postgres pg_restore --list < "$temp" > /dev/null
mv "$temp" "$target"
echo "$target"
