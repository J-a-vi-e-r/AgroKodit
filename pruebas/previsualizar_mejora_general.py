"""Candidata B3–B8: pantallas reales, cinco cuentas ficticias y SQLite en memoria."""
import argparse
from pathlib import Path
import sys
from unittest.mock import patch

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from pruebas.ensayo_historial_temporero import SinConfiguracionReal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--comprobar', action='store_true', help='Comprobar sin abrir el servidor.')
    args = parser.parse_args()
    sys.meta_path.insert(0, SinConfiguracionReal())
    from django.conf import LazySettings
    from herramientas.locales import previsualizar_planillera
    original = LazySettings.configure

    def configurar(instancia, *posicionales, **valores):
        assert valores['DATABASES'] == {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
        valores.update(DEMOSTRACION_LOCAL=True, ALLOWED_HOSTS=['127.0.0.1'] + (['testserver'] if args.comprobar else []),
            SESSION_COOKIE_NAME='agrokodit_candidata_session', CSRF_COOKIE_NAME='agrokodit_candidata_csrf',
            PRIVACIDAD_RESPONSABLE='Mi Empresa (Demostración)', PRIVACIDAD_CONTACTO='privacidad@example.invalid',
            INVITACIONES_ACTIVAS=False, AUTORREGISTRO_ACTIVO=False, COSECHA_REPORTES_ACTIVOS=False)
        valores['TEMPLATES'][0]['DIRS'] = [RAIZ / 'herramientas/locales/plantillas_demo']
        valores['TEMPLATES'][0]['OPTIONS']['context_processors'].append('agrokodit.demostracion_local.contexto')
        original(instancia, *posicionales, **valores)

    sys.argv = ['preview', '--jefe-cuadrilla', '--recursos-humanos', '--tarjetas-temporero']
    if args.comprobar:
        sys.argv.append('--check')
    print('CANDIDATA AISLADA: solo datos ficticios, no Atlas. No ejecutar manage.py de esta copia.')
    with patch.object(LazySettings, 'configure', configurar), patch('djongo.database.MongoClient',
            side_effect=RuntimeError('MongoDB deshabilitado en esta previsualización')):
        previsualizar_planillera.main()


if __name__ == '__main__':
    main()
