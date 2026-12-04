"""Arranque optativo del runserver habitual; no migra ni genera datos de prueba."""
import argparse
import os
from pathlib import Path
import subprocess
import sys


RAIZ = Path(__file__).resolve().parents[2]
PYTHON = RAIZ / '.venv/Scripts/python.exe'

# Se ejecuta en el hijo antes de runserver. Importar settings no abre MongoDB.
# No se cambia la conexión: se rechaza cualquier destino/configuración distinto.
COMPROBAR_Y_ARRANCAR = '''
import importlib
from pathlib import Path
import runpy
import sys
sys.argv = sys.argv[1:]
raiz = Path(sys.argv[0]).resolve().parent
sys.path.insert(0, str(raiz))
from django.conf import settings
modulo = importlib.import_module(settings.SETTINGS_MODULE)
base = settings.DATABASES.get('default', {})
if (settings.SETTINGS_MODULE != 'agrokodit.settings'
        or Path(modulo.__file__).resolve() != raiz / 'agrokodit/settings.py'
        or set(settings.DATABASES) != {'default'} or settings.DATABASE_ROUTERS
        or base.get('ENGINE') != 'djongo' or base.get('NAME') != 'agrokodit_db'
        or settings.DEBUG is not True or settings.DEMOSTRACION_LOCAL is not True
        or settings.ALLOWED_HOSTS != ['127.0.0.1', 'localhost']):
    raise SystemExit('Arranque detenido: configuración habitual, destino o acceso local no válidos.')
runpy.run_path(sys.argv[0], run_name='__main__')
'''


def preparar_arranque(entorno, politica_revisada=False, opciones=()):
    """Crear el entorno del hijo sin modificar las variables de la terminal."""
    if politica_revisada is not True:
        raise ValueError('Debes confirmar la revisión del aviso y la política de demostración.')
    if entorno.get('DJANGO_SETTINGS_MODULE') not in (None, '', 'agrokodit.settings'):
        raise ValueError('Retira la selección de otros settings antes de usar este arranque.')
    if any(opcion not in ('--noreload', '--nothreading') for opcion in opciones):
        raise ValueError('Solo se admiten las opciones locales --noreload y --nothreading.')
    hijo = dict(entorno)
    hijo.update({
        'DJANGO_SETTINGS_MODULE': 'agrokodit.settings',
        'AGROKODIT_DEMOSTRACION_LOCAL': '1',
        'INVITACIONES_ACTIVAS': '1',
        'AUTORREGISTRO_ACTIVO': '1',
        'PRIVACIDAD_RESPONSABLE': 'Mi Empresa (Demostración)',
        'PRIVACIDAD_CONTACTO': 'privacidad@example.invalid',
        # Confirmación explícita del operador, nunca inferida del nombre ficticio.
        'PRIVACIDAD_POLITICA_REVISADA': '1',
    })
    comando = [str(PYTHON), '-B', '-c', COMPROBAR_Y_ARRANCAR,
               str(RAIZ / 'manage.py'), 'runserver', '127.0.0.1:8000', *opciones]
    return comando, hijo


def main(argumentos=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--politica-demostracion-revisada', action='store_true',
                        help='Confirma haber leído la política; solo datos ficticios y acceso local.')
    parser.add_argument('--noreload', action='store_true')
    parser.add_argument('--nothreading', action='store_true')
    args = parser.parse_args(argumentos)
    opciones = [opcion for opcion, activa in
                (('--noreload', args.noreload), ('--nothreading', args.nothreading)) if activa]
    try:
        comando, entorno = preparar_arranque(os.environ, args.politica_demostracion_revisada, opciones)
    except ValueError as error:
        parser.error(str(error))
    if not PYTHON.is_file():
        parser.error('No se encontró el Python de .venv del proyecto.')
    print('Entorno de demostración: solo datos ficticios; destino habitual agrokodit_db.', flush=True)
    print('Login: http://127.0.0.1:8000/accounts/login/ — detener con Ctrl+C.', flush=True)
    try:
        return subprocess.run(comando, cwd=RAIZ, env=entorno).returncode
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    raise SystemExit(main())
