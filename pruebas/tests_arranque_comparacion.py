"""Arranque real de manage.py con backend aislado; sin servidor ni red."""
from contextlib import ExitStack, redirect_stdout
from io import StringIO
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import runpy
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from django.conf import settings

settings.configure(DEBUG=True, INSTALLED_APPS=[],
                   AGROKODIT_DIAGNOSTICO_TIEMPOS=False,
                   DATABASES={'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}})

from django.db.utils import ConnectionHandler

RAIZ = Path(__file__).resolve().parents[1]


class ArranqueComparacionTests(unittest.TestCase):
    def ejecutar(self, edad, argumentos, entorno, *, debug=True, diagnostico=False, archivo=None, pid=None):
        conexiones = ConnectionHandler({'default': {
            'ENGINE': 'djongo', 'NAME': 'agrokodit_arranque_aislado',
            'CLIENT': {'host': 'mongodb://127.0.0.1:1'}, 'CONN_MAX_AGE': edad}})
        salida = StringIO()
        with ExitStack() as pila:
            pila.enter_context(patch('socket.socket.connect', side_effect=AssertionError('Sin red')))
            pila.enter_context(patch('socket.create_connection', side_effect=AssertionError('Sin red')))
            cliente = pila.enter_context(patch('djongo.database.MongoClient', side_effect=AssertionError('Sin clientes')))
            pila.enter_context(patch('django.db.connections', conexiones))
            pila.enter_context(patch.object(settings, 'DEBUG', debug))
            pila.enter_context(patch.object(settings, 'AGROKODIT_DIAGNOSTICO_TIEMPOS', diagnostico))
            pila.enter_context(patch.dict(os.environ, entorno, clear=True))
            pila.enter_context(patch.object(sys, 'argv', ['manage.py', *argumentos]))
            if pid is not None:
                pila.enter_context(patch('os.getpid', return_value=pid))
            delegado = pila.enter_context(patch('django.core.management.execute_from_command_line'))
            with redirect_stdout(salida):
                runpy.run_path(str(archivo or RAIZ / 'manage.py'), run_name='__main__')
            delegado.assert_called_once_with(['manage.py', *argumentos])
            self.assertIsNone(conexiones['default'].connection)
            cliente.assert_not_called()
        self.assertNotIn('agrokodit.settings', sys.modules)
        self.assertNotIn('agrokodit.datos', sys.modules)
        return salida.getvalue()

    def test_proceso_servidor_muestra_backend_efectivo_0_y_60_sin_consultas(self):
        for edad in (0, 60):
            with self.subTest(edad=edad):
                self.assertEqual(self.ejecutar(edad, ['runserver', '127.0.0.1:8000'], {'RUN_MAIN': 'true'}),
                                 f'[Comparacion local] CONN_MAX_AGE={edad}; diagnostico_ampliado=apagado\n')

    def test_noreload_informa_y_conserva_todas_las_opciones(self):
        salida = self.ejecutar(60, ['runserver', '127.0.0.1:8000', '--noreload', '--nothreading'], {})
        self.assertIn('CONN_MAX_AGE=60', salida)

    def test_no_informa_en_padre_ni_otros_comandos_ni_debug_apagado(self):
        for argumentos, entorno, debug in ((['runserver'], {}, True),
                                           (['shell'], {'RUN_MAIN': 'true'}, True),
                                           (['runserver'], {'RUN_MAIN': 'true'}, False)):
            with self.subTest(argumentos=argumentos, debug=debug):
                self.assertEqual(self.ejecutar(0, argumentos, entorno, debug=debug), '')

    def test_no_infiere_valor_desde_entorno_ni_oculta_diagnostico_encendido(self):
        salida = self.ejecutar(0, ['runserver', '--noreload'], {'AGROKODIT_CONN_MAX_AGE': '60'}, diagnostico=True)
        self.assertEqual(salida, '[Comparacion local] CONN_MAX_AGE=0; diagnostico_ampliado=encendido\n')


class RegistroPreparadoTests(ArranqueComparacionTests):
    """Copia candidata completa, nunca el manage.py habitual ni su servidor."""
    def setUp(self):
        self.temporal = tempfile.TemporaryDirectory(prefix='agrokodit-registro-arranque-')
        self.base = Path(self.temporal.name).resolve()
        self.proyecto = self.base / 'proyecto'
        self.proyecto.mkdir()
        self.archivo = self.proyecto / 'manage.py'
        self.archivo.write_bytes((RAIZ / 'herramientas/locales/manage_comparacion.preparado').read_bytes())
        self.appdata = self.base / 'appdata'
        self.carpeta = self.appdata / 'AgroKODIT/comparacion_conexiones'

    def tearDown(self):
        assert self.base.parent == Path(tempfile.gettempdir()).resolve()
        self.temporal.cleanup()

    def ejecutar(self, edad, argumentos, entorno, **opciones):
        entorno = {'LOCALAPPDATA': str(self.appdata), **entorno}
        return super().ejecutar(edad, argumentos, entorno, archivo=self.archivo, **opciones)

    def registros(self):
        return [json.loads(p.read_text(encoding='utf-8')) for p in self.carpeta.glob('arranque-*.json')]

    def arrancar(self, edad=0, pid=222, diagnostico=False):
        return self.ejecutar(edad, ['runserver'], {'RUN_MAIN': 'true', 'AGROKODIT_COMPARAR_CONEXIONES': '1'},
                             pid=pid, diagnostico=diagnostico)

    def test_manage_incorporado_coincide_con_copia_aprobada(self):
        preparado = self.archivo.read_text(encoding='utf-8')
        actual = (RAIZ / 'manage.py').read_text(encoding='utf-8')
        self.assertEqual(actual, preparado)

    def test_apagado_por_defecto_no_hace_escrituras(self):
        for valor in (None, '', '0', 'true', '60', ' 1 '):
            entorno = {'RUN_MAIN': 'true'}
            if valor is not None:
                entorno['AGROKODIT_COMPARAR_CONEXIONES'] = valor
            with patch('pathlib.Path.mkdir', side_effect=AssertionError('No escribir')):
                self.ejecutar(0, ['runserver'], entorno)
        self.assertFalse(self.carpeta.exists())

    def test_activo_guarda_solo_cuatro_campos_efectivos(self):
        for edad in (0, 60):
            self.ejecutar(edad, ['runserver'], {'RUN_MAIN': 'true', 'AGROKODIT_COMPARAR_CONEXIONES': '1',
                'AGROKODIT_CONN_MAX_AGE': 'NO USAR', 'MONGO_URI': 'SECRETO_NO_EXPORTAR'}, pid=222)
        registros = self.registros()
        self.assertEqual(len(registros), 2)
        self.assertEqual({r['conn_max_age'] for r in registros}, {0, 60})
        for r in registros:
            self.assertEqual(set(r), {'pid', 'fecha_arranque', 'conn_max_age', 'diagnostico_ampliado'})
            self.assertEqual(r['pid'], 222)
            self.assertIs(r['diagnostico_ampliado'], False)
            self.assertEqual(datetime.fromisoformat(r['fecha_arranque']).utcoffset(), timedelta(0))
        self.assertNotIn('SECRETO', json.dumps(registros))

    def test_padre_otros_comandos_debug_apagado_no_registran(self):
        activo = {'AGROKODIT_COMPARAR_CONEXIONES': '1'}
        self.ejecutar(0, ['runserver'], activo)
        self.ejecutar(0, ['shell'], {**activo, 'RUN_MAIN': 'true'})
        self.ejecutar(0, ['runserver'], {**activo, 'RUN_MAIN': 'true'}, debug=False)
        self.assertEqual(self.registros(), [])
        self.ejecutar(60, ['runserver', '--noreload'], activo, pid=333)
        self.assertEqual(self.registros()[0]['pid'], 333)

    def test_fallo_de_guardado_no_expone_error_ni_cambia_arranque(self):
        with patch('pathlib.Path.mkdir', side_effect=OSError('SECRETO_NO_EXPORTAR')):
            salida = self.arrancar()
        self.assertIn('No se pudo guardar', salida)
        self.assertNotIn('SECRETO', salida)
        self.assertEqual(self.registros(), [])

    def test_no_permite_guardar_dentro_del_proyecto_ni_ruta_relativa(self):
        for ubicacion in (str(self.proyecto / 'datos'), 'relativa', ''):
            salida = self.ejecutar(0, ['runserver', '--noreload'],
                {'AGROKODIT_COMPARAR_CONEXIONES': '1', 'LOCALAPPDATA': ubicacion})
            self.assertIn('No se pudo guardar', salida)
        self.assertFalse((self.proyecto / 'datos').exists())
        self.assertEqual(self.registros(), [])

    def verificar(self, pid=222, *, reutilizado=False, direccion='127.0.0.1'):
        try:
            registros = [r for r in self.registros() if r.get('pid') == pid]
        except json.JSONDecodeError:
            registros = [] # El contenido corrupto lo evaluará el verificador, no el montaje.
        fecha = datetime.fromisoformat(registros[-1]['fecha_arranque']) if registros else datetime.now().astimezone()
        creacion = (fecha + timedelta(seconds=1 if reutilizado else -1)).isoformat()
        def literal(valor):
            return "'" + str(valor).replace("'", "''") + "'"
        programa = f'''
$env:LOCALAPPDATA={literal(self.appdata)}
function Get-NetTCPConnection {{ param($LocalPort,$State,$ErrorAction)
    if ($LocalPort -ne 8000 -or $State -ne 'Listen') {{ throw 'Consulta inesperada' }}
    [pscustomobject]@{{OwningProcess={pid};LocalAddress={literal(direccion)}}}
}}
function Get-CimInstance {{ param($ClassName,$Filter)
    if ($ClassName -ne 'Win32_Process' -or $Filter -ne 'ProcessId={pid}') {{ throw 'Consulta inesperada' }}
    [pscustomobject]@{{ProcessId={pid};CreationDate=[datetime]::Parse({literal(creacion)})}}
}}
'''
        # Ejecutar el texto exacto revisado con mocks, sin cambiar ExecutionPolicy.
        programa += (RAIZ / 'herramientas/locales/verificar_arranque_comparacion.ps1').read_text(encoding='utf-8')
        return subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', programa],
                              cwd=RAIZ, capture_output=True, text=True, timeout=20)

    def test_recarga_verificador_elige_proceso_vigente_y_conserva_anteriores(self):
        self.arrancar(0, 111)
        self.arrancar(60, 222)
        salida = self.verificar()
        self.assertEqual(salida.returncode, 0, salida.stdout + salida.stderr)
        self.assertIn('CORRECTO', salida.stdout)
        registro = json.loads(salida.stdout.strip().splitlines()[-1])
        self.assertEqual(registro['pid'], 222)
        self.assertEqual(registro['conn_max_age'], 60)
        self.assertEqual(len(self.registros()), 2)

    def test_rechaza_registro_anterior_pid_reutilizado_y_escucha_no_local(self):
        self.arrancar(0, 111)
        salida = self.verificar(222)
        self.assertNotEqual(salida.returncode, 0)
        self.assertIn('NO SE PUDO VERIFICAR', salida.stdout)
        self.arrancar(0, 222)
        for opciones in ({'reutilizado': True}, {'direccion': '0.0.0.0'}):
            with self.subTest(opciones=opciones):
                salida = self.verificar(**opciones)
                self.assertNotEqual(salida.returncode, 0)
                self.assertIn('NO SE PUDO VERIFICAR', salida.stdout)

    def test_rechaza_diagnostico_activo_y_registros_corruptos(self):
        self.arrancar(0, 222, diagnostico=True)
        salida = self.verificar()
        self.assertNotEqual(salida.returncode, 0)
        self.assertIn('NO LISTO', salida.stdout)
        for contenido in ('{"SECRETO":"NO_EXPORTAR"}', '{"SECRETO":"NO_EXPORTAR"'):
            for archivo in self.carpeta.glob('arranque-*.json'):
                archivo.write_text(contenido, encoding='utf-8')
            salida = self.verificar()
            self.assertNotEqual(salida.returncode, 0)
            self.assertIn('NO SE PUDO VERIFICAR', salida.stdout)
            self.assertNotIn('NO_EXPORTAR', salida.stdout + salida.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
