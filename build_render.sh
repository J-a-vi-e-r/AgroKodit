#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
export DJANGO_SETTINGS_MODULE=agrokodit.settings_atlas_ensayo
python -m pip install --no-cache-dir -r requirements.despliegue-oficial.txt
python -m pip check
python -m django collectstatic --noinput
python -m django check --deploy
