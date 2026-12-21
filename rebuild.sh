#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

git fetch origin dev
git checkout dev
git reset --hard origin/dev

docker compose -f docker-compose.dev.yml up -d --build --remove-orphans
