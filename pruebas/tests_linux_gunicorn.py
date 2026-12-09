"""Barreras del ejecutor sin red. No equivale a ejecutar Gunicorn en Linux."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from pruebas import ensayo_linux_gunicorn as ensayo


class BarrerasLinux(unittest.TestCase):
    def test_no_linux_detiene_antes_de_procesos_sockets_o_archivos(self):
        with patch.object(ensayo.sys, 'platform', 'win32'), \
                patch.object(ensayo.subprocess, 'check_output', side_effect=AssertionError('proceso')), \
                patch.object(ensayo.socket, 'socket', side_effect=AssertionError('red')), \
                patch.object(ensayo.tempfile, 'mkdtemp', side_effect=AssertionError('archivo')):
            with self.assertRaisesRegex(ensayo.EnsayoDetenido, 'Falta Linux'):
                ensayo.comprobar_entorno('/no/mongod', '/no/nginx')

    def test_entrada_real_detiene_sin_importar_django_ni_pymongo(self):
        programa = '''
import runpy, sys
from unittest.mock import patch
class SinBase:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in ('django', 'pymongo'):
            raise AssertionError('No debe cargar la base')
sys.meta_path.insert(0, SinBase())
sys.argv = ['ensayo', '--mongod', '/no/mongod', '--ejecutar']
with patch('sys.platform', 'win32'), patch('socket.socket', side_effect=AssertionError('red')):
    runpy.run_path('pruebas/ensayo_linux_gunicorn.py', run_name='__main__')
'''
        resultado = subprocess.run([sys.executable, '-B', '-c', programa], cwd=ensayo.RAIZ,
                                   capture_output=True, text=True, timeout=15)
        self.assertEqual(resultado.returncode, 1)
        self.assertIn('Falta Linux utilizable', resultado.stdout)
        self.assertEqual(resultado.stderr, '')

    def test_hijo_no_hereda_destinos_secretos_o_opciones_gunicorn(self):
        with patch.dict(os.environ, {'DJANGO_SETTINGS_MODULE': 'agrokodit.settings',
                'MONGO_URI': 'NO-COPIAR', 'HTTP_PROXY': 'NO-COPIAR',
                'GUNICORN_CMD_ARGS': '--preload', 'AGROKODIT_OFICIAL_CLAVE': 'NO-COPIAR'}):
            entorno = ensayo.entorno_hijo('/tmp/ensayo', 28000, 'agrokodit_wsgi_' + 'a' * 16)
        self.assertEqual(entorno['DJANGO_SETTINGS_MODULE'], 'pruebas.settings_linux_ensayo')
        self.assertEqual(entorno['AGROKODIT_OFICIAL_PUERTO'], '28000')
        self.assertNotEqual(entorno['AGROKODIT_OFICIAL_CLAVE'], 'NO-COPIAR')
        self.assertTrue({'MONGO_URI', 'HTTP_PROXY', 'GUNICORN_CMD_ARGS'}.isdisjoint(entorno))

    def cargar_settings(self, carpeta, base):
        programa = '''
import json, socket
def bloqueado(*args, **kwargs):
    raise AssertionError('Conexion no autorizada')
socket.socket.connect = bloqueado
from django.conf import settings
db = settings.DATABASES['default']
print(json.dumps({'debug': settings.DEBUG, 'host': db['HOST'], 'base': db['NAME'],
    'static': str(settings.STATIC_ROOT), 'invita': settings.INVITACIONES_ACTIVAS,
    'diag': settings.AGROKODIT_DIAGNOSTICO_TIEMPOS,
    'migraciones': settings.MIGRATION_MODULES['administracion']}))
'''
        entorno = ensayo.entorno_hijo(carpeta, 28000, base)
        entorno['TMPDIR'] = tempfile.gettempdir()
        if sys.platform == 'win32':
            # Solo montaje Windows de estas pruebas: asyncio necesita Winsock.
            entorno['SystemRoot'] = os.environ['SystemRoot']
        return subprocess.run([sys.executable, '-B', '-c', programa], cwd=ensayo.RAIZ,
                              env=entorno, capture_output=True, text=True, timeout=15)

    def test_settings_reales_debug_false_destino_local_y_migraciones_nuevas(self):
        with tempfile.TemporaryDirectory(prefix='agrokodit-linux-') as carpeta:
            resultado = self.cargar_settings(carpeta, 'agrokodit_wsgi_' + 'a' * 16)
            self.assertEqual(resultado.returncode, 0, resultado.stderr)
            datos = json.loads(resultado.stdout)
            self.assertIs(datos['debug'], False)
            self.assertIs(datos['invita'], False)
            self.assertIs(datos['diag'], False)
            self.assertEqual(datos['host'], 'mongodb://127.0.0.1:28000')
            self.assertEqual(datos['migraciones'], 'administracion.migrations_oficiales')
            self.assertEqual(Path(datos['static']), Path(carpeta).resolve() / 'static')

    def test_destino_habitual_rechazado_sin_red(self):
        with tempfile.TemporaryDirectory(prefix='agrokodit-linux-') as carpeta:
            resultado = self.cargar_settings(carpeta, 'agrokodit_db')
            self.assertNotEqual(resultado.returncode, 0)
            self.assertIn('ImproperlyConfigured', resultado.stderr)
            self.assertNotIn('Conexion no autorizada', resultado.stderr)

    def test_carpeta_estatica_fuera_del_ensayo_rechazada_sin_red(self):
        resultado = self.cargar_settings(ensayo.RAIZ, 'agrokodit_wsgi_' + 'a' * 16)
        self.assertNotEqual(resultado.returncode, 0)
        self.assertIn('Falta carpeta temporal propia', resultado.stderr)

    def test_nginx_loopback_estaticos_y_worker_pasan_por_rutas_distintas(self):
        conf = ensayo.configuracion_nginx('/tmp/agrokodit-linux-abcdefgh', 28001, 28002)
        self.assertIn('listen 127.0.0.1:28001;', conf)
        self.assertIn('location /static/', conf)
        self.assertIn('alias "/tmp/agrokodit-linux-abcdefgh/static/";', conf)
        self.assertIn('proxy_pass http://127.0.0.1:28002;', conf)
        self.assertNotIn('location /service-worker.js', conf)

    def test_token_csrf_extraido_del_formulario_sin_inventarlo(self):
        parser = ensayo.TokenCSRF()
        parser.feed('<input name="otro" value="x"><input value="ficticio" name="csrfmiddlewaretoken">')
        self.assertEqual(parser.token, 'ficticio')

    def test_redireccion_no_se_sigue_automaticamente(self):
        self.assertIsNone(ensayo.SinRedireccion().redirect_request(None, None, 302, '', {}, 'https://ajeno.invalid/'))


if __name__ == '__main__':
    unittest.main()
