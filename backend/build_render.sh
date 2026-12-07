#!/usr/bin/env bash
# Render API build when rootDir=backend.
# Delegates to the repo-root script. Never requires latest_critical_backup.json.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
TARGET="$ROOT/build_render.sh"

if [ -f "$TARGET" ]; then
  exec bash "$TARGET"
fi

echo "backend/build_render.sh: repo-root build_render.sh missing; migrate and collectstatic only."
cd "$HERE"
pip install -r requirements.txt
python manage.py migrate --noinput
python manage.py seed_client_catalog
python manage.py collectstatic --noinput
echo "backend/build_render.sh finished OK"
