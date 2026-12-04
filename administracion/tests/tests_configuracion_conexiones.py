"""Configuracion real por AST; sin importar datos.py ni abrir clientes MongoDB."""
import ast
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

from django.db.utils import ConnectionHandler
from django.test import SimpleTestCase


RAIZ = Path(__file__).resolve().parents[2]


def base_sin_credenciales(entorno):
    arbol = ast.parse((RAIZ / 'agrokodit/settings.py').read_text(encoding='utf-8-sig'))
    nodos = [n for n in arbol.body if isinstance(n, ast.Assign)
             and any(isinstance(t, ast.Name) and t.id == 'DATABASES' for t in n.targets)]
    assert len(nodos) == 1
    espacio = {'os': SimpleNamespace(environ=entorno), 'link_seguro': 'mongodb://127.0.0.1:1'}
    exec(compile(ast.Module(body=nodos, type_ignores=[]), 'base_aislada', 'exec'), espacio)
    return espacio['DATABASES']['default']


class ConfiguracionConexionesTests(SimpleTestCase):
    def test_sin_variable_valor_cero(self):
        self.assertEqual(base_sin_credenciales({}).get('CONN_MAX_AGE', 0), 0)

    def test_solo_literal_60_habilita_reutilizacion_limitada(self):
        self.assertEqual(base_sin_credenciales({'AGROKODIT_CONN_MAX_AGE': '60'}).get('CONN_MAX_AGE', 0), 60)
        for valor in ('', '0', '1', 'true', '600', '-1', 'None', ' 60 '):
            with self.subTest(valor=valor):
                self.assertEqual(base_sin_credenciales({'AGROKODIT_CONN_MAX_AGE': valor}).get('CONN_MAX_AGE', 0), 0)

    def test_no_modifica_destino_cliente_ni_otras_opciones(self):
        normal = base_sin_credenciales({})
        activa = base_sin_credenciales({'AGROKODIT_CONN_MAX_AGE': '60'})
        normal.pop('CONN_MAX_AGE', None)
        activa.pop('CONN_MAX_AGE', None)
        self.assertEqual(normal, activa)
        self.assertEqual(normal, {'ENGINE': 'djongo', 'NAME': 'agrokodit_db', 'ENFORCE_SCHEMA': False,
                                  'CLIENT': {'host': 'mongodb://127.0.0.1:1'}})

    def test_valor_efectivo_del_backend_sin_conexion(self):
        with patch('socket.socket.connect', side_effect=AssertionError('Sin red')), \
                patch('socket.create_connection', side_effect=AssertionError('Sin red')), \
                patch('djongo.database.MongoClient', side_effect=AssertionError('Sin clientes')) as cliente:
            for entorno, esperado in (({}, 0), ({'AGROKODIT_CONN_MAX_AGE': '60'}, 60)):
                configuracion = deepcopy(base_sin_credenciales(entorno))
                configuracion['NAME'] = 'agrokodit_config_aislada'
                conexiones = ConnectionHandler({'default': configuracion})
                base = conexiones['default']
                self.assertEqual(base.settings_dict['CONN_MAX_AGE'], esperado)
                self.assertIsNone(base.connection)
                conexiones.close_all()
            cliente.assert_not_called()

    def test_procesos_nuevos_ausente_activada_y_retirada(self):
        programa = '''import json,os,runpy,sys
from unittest.mock import patch
from django.conf import settings
settings.configure(INSTALLED_APPS=[],DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'}})
os.environ.pop('AGROKODIT_CONN_MAX_AGE',None)
if sys.argv[1]!='ausente': os.environ['AGROKODIT_CONN_MAX_AGE']=sys.argv[1]
with patch('socket.socket.connect',side_effect=AssertionError('Sin red')),patch('socket.create_connection',side_effect=AssertionError('Sin red')),patch('djongo.database.MongoClient',side_effect=AssertionError('Sin clientes')) as cliente:
    funciones=runpy.run_path('administracion/tests/tests_configuracion_conexiones.py')
    config=funciones['base_sin_credenciales'](os.environ)
    config['NAME']='agrokodit_config_aislada'
    from django.db.utils import ConnectionHandler
    base=ConnectionHandler({'default':config})['default']
    assert base.connection is None and 'agrokodit.settings' not in sys.modules and 'agrokodit.datos' not in sys.modules
    cliente.assert_not_called()
    print(json.dumps({'edad':base.settings_dict['CONN_MAX_AGE'],'cliente_creado':False}))
'''
        for variable, esperado in (('ausente', 0), ('60', 60), ('ausente', 0)):
            resultado = subprocess.run([sys.executable, '-B', '-c', programa, variable], cwd=RAIZ,
                                       capture_output=True, text=True, timeout=30)
            self.assertEqual(resultado.returncode, 0, resultado.stderr)
            self.assertEqual(json.loads(resultado.stdout), {'edad': esperado, 'cliente_creado': False})
