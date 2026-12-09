"""Configuracion del ejecutor Linux; nunca importa settings/datos privados."""
from pathlib import Path
import tempfile

from .settings_backend_oficial import *  # noqa: F403

carpeta = Path(os.environ.get('AGROKODIT_LINUX_CARPETA', '')).resolve()
if (carpeta.parent != Path(tempfile.gettempdir()).resolve()
        or not re.fullmatch(r'agrokodit-linux-[a-z0-9_]{8}', carpeta.name)
        or not carpeta.is_dir()):
    raise ImproperlyConfigured('Falta carpeta temporal propia del ensayo Linux.')
STATIC_ROOT = carpeta / 'static'
