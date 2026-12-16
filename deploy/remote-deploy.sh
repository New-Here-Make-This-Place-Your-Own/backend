#!/usr/bin/env bash
# Runs on the VPS when GitHub Actions deploys. The Actions key is locked to
# this script in authorized_keys (see README), so it can't run anything else.
set -euo pipefail
cd /opt/new-here-api
git fetch --quiet origin main
git reset --hard --quiet origin/main
docker compose build api
docker compose up -d api
# Wait up to 60s for the new container to report healthy.
status=starting
for _ in $(seq 1 30); do
  status=$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose ps -q api)")
  [ "$status" = healthy ] && break
  sleep 2
done
echo "api container: $status"
docker image prune -f >/dev/null
[ "$status" = healthy ]
