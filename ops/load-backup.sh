#!/usr/bin/env bash
# Puts a backup from another computer into a NEW server.
#   ops/load-backup.sh db-....dump evidence-....tar
# Stops if the server already holds companies, so nothing is overwritten.
set -euo pipefail
cd "$(dirname "$0")/.."
dump=${1:?give the database .dump file}; evidence=${2:?give the evidence .tar file}
[[ -r $dump && -r $evidence ]] || { echo "Cannot read one of the files." >&2; exit 1; }
dc() { docker compose -f docker-compose.prod.yml --env-file .env.production "$@"; }
psql() { dc exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At '"$1"; }

dc up -d --wait db
if [[ $(psql "-c \"select to_regclass('public.organizations') is not null\"") == t ]]; then
  count=$(psql '-c "select count(*) from organizations"')
  if [[ $count != 0 ]]; then
    echo "This server already holds $count companies. Nothing was changed." >&2
    exit 1
  fi
fi
dc stop api worker 2>/dev/null || true
psql '-c "drop schema public cascade; create schema public"' > /dev/null
dc exec -T db sh -c 'pg_restore --no-owner --exit-on-error -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < "$dump"
dc run --rm -T --no-deps worker tar -xf - -C /data < "$evidence"
dc up -d --wait
echo "Done. Companies now on this server: $(psql '-c "select count(*) from organizations"')"
