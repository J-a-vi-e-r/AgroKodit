"""Protecciones del lanzador: sin importar settings habituales ni utilizar la red."""
from copy import deepcopy
import importlib
from pathlib import Path
import runpy
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

from herramientas.locales import iniciar_registro_local as lanzador


class ArranqueRegistroLocalTests(unittest.TestCase):
    def test_exige_confirmacion_explicita_sin_inferirla_del_entorno(self):
        for confirmacion in (False, None, '1', 1):
            with self.subTest(confirmacion=confirmacion), self.assertRaises(ValueError):
                lanzador.preparar_arranque({'PRIVACIDAD_POLITICA_REVISADA': '1'}, confirmacion)

    def test_no_modifica_terminal_y_conserva_opciones_ajenas(self):
        entorno = {'COSECHA_TRAZABILIDAD_ACTIVA': '1', 'COSECHA_REPORTES_ACTIVOS': '0',
                   'OPCION_LOCAL_AJENA': 'conservar', 'INVITACIONES_ACTIVAS': '0'}
        antes = deepcopy(entorno)
        _, hijo = lanzador.preparar_arranque(entorno, True)
        self.assertEqual(entorno, antes)
        for nombre in ('COSECHA_TRAZABILIDAD_ACTIVA', 'COSECHA_REPORTES_ACTIVOS', 'OPCION_LOCAL_AJENA'):
            self.assertEqual(hijo[nombre], entorno[nombre])

    def test_solo_habilita_modo_ficticio_y_requisitos_del_registro(self):
        comando, hijo = lanzador.preparar_arranque({}, True)
        self.assertEqual(hijo, {
            'DJANGO_SETTINGS_MODULE': 'agrokodit.settings', 'AGROKODIT_DEMOSTRACION_LOCAL': '1',
            'INVITACIONES_ACTIVAS': '1', 'AUTORREGISTRO_ACTIVO': '1',
            'PRIVACIDAD_POLITICA_REVISADA': '1',
            'PRIVACIDAD_RESPONSABLE': 'Mi Empresa (Demostración)',
            'PRIVACIDAD_CONTACTO': 'privacidad@example.invalid',
        })
        self.assertEqual(Path(comando[0]), lanzador.PYTHON)
        self.assertEqual(comando[-3:], [str(lanzador.RAIZ / 'manage.py'), 'runserver', '127.0.0.1:8000'])
        self.assertNotIn('migrate', comando)

    def test_rechaza_settings_distintos_sin_sustituirlos_silenciosamente(self):
        for nombre in ('agrokodit.settings_demostracion', 'agrokodit.settings_pruebas', 'otros.settings'):
            with self.subTest(nombre=nombre), self.assertRaises(ValueError):
                lanzador.preparar_arranque({'DJANGO_SETTINGS_MODULE': nombre}, True)

    def test_rechaza_opciones_que_puedan_cambiar_destino_o_comando(self):
        for opcion in ('0.0.0.0:8000', '--settings=agrokodit.settings_demostracion', 'migrate', '--skip-checks'):
            with self.subTest(opcion=opcion), self.assertRaises(ValueError):
                lanzador.preparar_arranque({}, True, [opcion])

    def test_conserva_opciones_locales_admitidas(self):
        comando, _ = lanzador.preparar_arranque({}, True, ['--noreload', '--nothreading'])
        self.assertEqual(comando[-2:], ['--noreload', '--nothreading'])

    def configuracion(self):
        return SimpleNamespace(SETTINGS_MODULE='agrokodit.settings',
            DATABASES={'default': {'ENGINE': 'djongo', 'NAME': 'agrokodit_db'}},
            DATABASE_ROUTERS=[], DEBUG=True, DEMOSTRACION_LOCAL=True,
            ALLOWED_HOSTS=['127.0.0.1', 'localhost'])

    def ejecutar_previo_simulado(self, config, archivo=None):
        # El bootstrap real se ejecuta con módulos ficticios: no importa credenciales.
        modulo = SimpleNamespace(__file__=str(archivo or lanzador.RAIZ / 'agrokodit/settings.py'))
        argv = ['-c', str(lanzador.RAIZ / 'manage.py'), 'runserver', '127.0.0.1:8000']
        with (patch.dict(sys.modules, {'django.conf': SimpleNamespace(settings=config)}),
              patch.object(importlib, 'import_module', return_value=modulo),
              patch.object(sys, 'argv', argv), patch.object(sys, 'path', list(sys.path)),
              patch.object(runpy, 'run_path') as ejecutar):
            exec(compile(lanzador.COMPROBAR_Y_ARRANCAR, '<arranque-aislado>', 'exec'), {})
            ejecutar.assert_called_once_with(str(lanzador.RAIZ / 'manage.py'), run_name='__main__')

    def test_configuracion_habitual_ejecuta_unicamente_manage_real(self):
        self.ejecutar_previo_simulado(self.configuracion())

    def test_destino_de_ensayo_sqlite_y_routers_se_rechazan_antes_de_arrancar(self):
        for cambio in ({'DATABASES': {'default': {'ENGINE': 'djongo', 'NAME': 'agrokodit_ensayo'}}},
                       {'DATABASES': {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}},
                       {'DATABASE_ROUTERS': ['router.no.autorizado']},
                       {'DATABASES': {}}):
            with self.subTest(cambio=cambio), self.assertRaises(SystemExit):
                config = self.configuracion()
                config.__dict__.update(cambio)
                self.ejecutar_previo_simulado(config)

    def test_rechaza_otro_archivo_settings_aunque_tenga_el_mismo_nombre(self):
        with self.assertRaises(SystemExit):
            self.ejecutar_previo_simulado(self.configuracion(), Path('otra_copia/agrokodit/settings.py'))

    def test_rechaza_acceso_externo_y_ausencia_del_modo_local(self):
        for cambio in ({'ALLOWED_HOSTS': ['*']}, {'DEBUG': False}, {'DEMOSTRACION_LOCAL': False}):
            with self.subTest(cambio=cambio), self.assertRaises(SystemExit):
                config = self.configuracion()
                config.__dict__.update(cambio)
                self.ejecutar_previo_simulado(config)

    def test_sin_confirmacion_no_lanza_subprocesos(self):
        with patch.object(lanzador.subprocess, 'run') as ejecutar, self.assertRaises(SystemExit):
            lanzador.main([])
        ejecutar.assert_not_called()

    def test_lanzamiento_hereda_solo_entorno_del_operador_no_de_otro_proceso(self):
        with patch.dict(lanzador.os.environ, {}, clear=True), patch.object(lanzador.subprocess, 'run') as ejecutar:
            ejecutar.return_value.returncode = 0
            self.assertEqual(lanzador.main(['--politica-demostracion-revisada']), 0)
        self.assertEqual(ejecutar.call_args.kwargs['cwd'], lanzador.RAIZ)
        self.assertEqual(ejecutar.call_args.kwargs['env']['DJANGO_SETTINGS_MODULE'], 'agrokodit.settings')


if __name__ == '__main__':
    unittest.main()
