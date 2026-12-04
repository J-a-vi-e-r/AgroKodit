"""Runserver local con conexiones de 60 segundos, sin diagnostico ni comparacion."""
import os
from pathlib import Path
import subprocess
import sys


RAIZ = Path(__file__).resolve().parents[2]


def main():
    entorno = dict(os.environ)
    entorno.update({
        'AGROKODIT_CONN_MAX_AGE': '60',
        'AGROKODIT_DIAGNOSTICO_TIEMPOS': '0',
        'AGROKODIT_COMPARAR_CONEXIONES': '0',
    })
    comando = [sys.executable, str(RAIZ / 'manage.py'), 'runserver', '127.0.0.1:8000']
    try:
        return subprocess.run(comando, cwd=RAIZ, env=entorno).returncode
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    raise SystemExit(main())
