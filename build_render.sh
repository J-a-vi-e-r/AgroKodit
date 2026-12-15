#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
export DJANGO_SETTINGS_MODULE=agrokodit.settings_produccion
python -m pip install --no-cache-dir -r requirements-produccion.txt
python -m pip check
python -m django collectstatic --noinput
python -m django check --deploy
