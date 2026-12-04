"""Lanzador local: entorno ficticio y procesos con un manage.py de prueba, sin Django."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


RAIZ = Path(__file__).resolve().parents[1]
ARCHIVO = RAIZ / 'herramientas/locales/iniciar_local.py'
spec = importlib.util.spec_from_file_location('lanzador_local_aislado', ARCHIVO)
lanzador = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lanzador)


class ArranqueLocalTests(unittest.TestCase):
    def ejecutar(self, entorno=None, codigo=0):
        original = dict(entorno or {})
        with patch.dict(os.environ, original, clear=True), patch.object(
                lanzador.subprocess, 'run', return_value=SimpleNamespace(returncode=codigo)) as ejecutar:
            resultado = lanzador.main()
            self.assertEqual(dict(os.environ), original)
        return resultado, ejecutar.call_args

    def test_mismo_interprete_rutas_absolutas_y_loopback(self):
        with patch.object(lanzador.sys, 'executable', 'interprete-del-operador'):
            _, llamada = self.ejecutar()
        self.assertEqual(llamada.args, (['interprete-del-operador', str(RAIZ / 'manage.py'),
                                        'runserver', '127.0.0.1:8000'],))
        self.assertEqual(llamada.kwargs['cwd'], RAIZ)

    def test_solo_cambia_tres_variables_del_hijo(self):
        original = {'AGROKODIT_CONN_MAX_AGE': '0', 'AGROKODIT_DIAGNOSTICO_TIEMPOS': '1',
                    'AGROKODIT_COMPARAR_CONEXIONES': '1', 'OPCION_AJENA': 'conservar'}
        _, llamada = self.ejecutar(original)
        self.assertEqual(llamada.kwargs['env'], {
            **original, 'AGROKODIT_CONN_MAX_AGE': '60',
            'AGROKODIT_DIAGNOSTICO_TIEMPOS': '0', 'AGROKODIT_COMPARAR_CONEXIONES': '0'})

    def test_siempre_selecciona_sesenta_sin_alterar_la_terminal(self):
        for valor in (None, '0', '60', 'invalido'):
            with self.subTest(valor=valor):
                entorno = {} if valor is None else {'AGROKODIT_CONN_MAX_AGE': valor}
                _, llamada = self.ejecutar(entorno)
                self.assertEqual(llamada.kwargs['env']['AGROKODIT_CONN_MAX_AGE'], '60')

    def test_no_activa_registro_ni_cambia_otras_opciones(self):
        for valor in (None, '0', '1'):
            with self.subTest(valor=valor):
                original = {'DJANGO_SETTINGS_MODULE': 'agrokodit.settings',
                            'COSECHA_REPORTES_ACTIVOS': '0', 'PRIVACIDAD_POLITICA_REVISADA': '0'}
                if valor is not None:
                    original.update(INVITACIONES_ACTIVAS=valor, AUTORREGISTRO_ACTIVO=valor)
                _, llamada = self.ejecutar(original)
                for clave in original:
                    self.assertEqual(llamada.kwargs['env'][clave], original[clave])
                if valor is None:
                    self.assertNotIn('INVITACIONES_ACTIVAS', llamada.kwargs['env'])
                    self.assertNotIn('AUTORREGISTRO_ACTIVO', llamada.kwargs['env'])

    def test_propaga_codigos_de_salida(self):
        for codigo in (0, 7, 23):
            with self.subTest(codigo=codigo):
                resultado, _ = self.ejecutar(codigo=codigo)
                self.assertEqual(resultado, codigo)

    def test_ctrl_c_sin_reintentos_ni_cambios_en_la_terminal(self):
        with patch.dict(os.environ, {'OPCION_AJENA': 'conservar'}, clear=True), patch.object(
                lanzador.subprocess, 'run', side_effect=KeyboardInterrupt) as ejecutar:
            self.assertEqual(lanzador.main(), 130)
            ejecutar.assert_called_once()
            self.assertEqual(dict(os.environ), {'OPCION_AJENA': 'conservar'})

    def ejecutar_proceso_ficticio(self, codigo):
        # Copia exacta del lanzador. Nunca se ejecuta el manage.py habitual.
        with tempfile.TemporaryDirectory(prefix='agrokodit-arranque-local-') as temporal:
            raiz = Path(temporal) / 'proyecto con espacios'
            archivo = raiz / 'herramientas/locales/iniciar_local.py'
            archivo.parent.mkdir(parents=True)
            shutil.copyfile(ARCHIVO, archivo)
            (raiz / 'manage.py').write_text('''import json, os, sys
from pathlib import Path
assert 'django' not in sys.modules and 'agrokodit.settings' not in sys.modules
print(json.dumps({'interprete': sys.executable, 'cwd': str(Path.cwd()), 'argv': sys.argv,
    'edad': os.environ.get('AGROKODIT_CONN_MAX_AGE'),
    'diagnostico': os.environ.get('AGROKODIT_DIAGNOSTICO_TIEMPOS'),
    'comparacion': os.environ.get('AGROKODIT_COMPARAR_CONEXIONES'),
    'invitaciones': os.environ.get('INVITACIONES_ACTIVAS'),
    'autorregistro': os.environ.get('AUTORREGISTRO_ACTIVO'),
    'ajena': os.environ.get('OPCION_AJENA')}))
raise SystemExit(int(os.environ['SALIDA_FICTICIA']))
''', encoding='utf-8')
            # Solo variables del sistema necesarias para iniciar Python y marcadores ficticios.
            entorno = {k: os.environ[k] for k in ('SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP') if k in os.environ}
            entorno.update(AGROKODIT_CONN_MAX_AGE='0', AGROKODIT_DIAGNOSTICO_TIEMPOS='1',
                           AGROKODIT_COMPARAR_CONEXIONES='1', INVITACIONES_ACTIVAS='0',
                           AUTORREGISTRO_ACTIVO='0', OPCION_AJENA='conservar', SALIDA_FICTICIA=str(codigo))
            antes = dict(entorno)
            resultado = subprocess.run([sys.executable, '-B', str(archivo)], cwd=temporal,
                                       env=entorno, capture_output=True, text=True, timeout=20)
            self.assertEqual(entorno, antes)
            self.assertEqual(resultado.returncode, codigo, resultado.stderr)
            self.assertEqual(resultado.stderr, '')
            datos = json.loads(resultado.stdout)
            self.assertEqual(Path(datos.pop('interprete')).resolve(), Path(sys.executable).resolve())
            self.assertEqual(Path(datos.pop('cwd')).resolve(), raiz.resolve())
            self.assertEqual(datos.pop('argv'), [str(raiz / 'manage.py'), 'runserver', '127.0.0.1:8000'])
            self.assertEqual(datos, {'edad': '60', 'diagnostico': '0', 'comparacion': '0',
                                    'invitaciones': '0', 'autorregistro': '0', 'ajena': 'conservar'})

    def test_recorrido_real_desde_otro_directorio_sin_django(self):
        self.ejecutar_proceso_ficticio(0)

    def test_recorrido_real_propaga_error_del_hijo(self):
        self.ejecutar_proceso_ficticio(7)


if __name__ == '__main__':
    unittest.main()
