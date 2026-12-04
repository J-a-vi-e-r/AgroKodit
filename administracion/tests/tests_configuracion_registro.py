"""Prueba la configuración real sin importar settings.py, datos.py ni abrir conexiones."""
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from .. import autorregistro


VARIABLES = {'INVITACIONES_ACTIVAS', 'AUTORREGISTRO_ACTIVO', 'PRIVACIDAD_RESPONSABLE',
             'PRIVACIDAD_CONTACTO', 'PRIVACIDAD_POLITICA_REVISADA'}


def configurar_sin_importar_produccion(entorno):
    # Ejecutar únicamente las asignaciones públicas y su lector puro de booleanos.
    ruta = Path(__file__).resolve().parents[2] / 'agrokodit/settings.py'
    arbol = ast.parse(ruta.read_text(encoding='utf-8-sig'))
    nodos = [n for n in arbol.body if isinstance(n, ast.FunctionDef) and n.name == '_bandera_entorno'
             or isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in VARIABLES for t in n.targets)]
    assert len(nodos) == len(VARIABLES) + 1
    assert any(isinstance(n, ast.Import) and any(a.name == 'os' for a in n.names) for n in arbol.body)
    espacio = {'os': SimpleNamespace(environ=dict(entorno))}
    exec(compile(ast.Module(body=nodos, type_ignores=[]), str(ruta), 'exec'), espacio)
    return {nombre: espacio[nombre] for nombre in VARIABLES}


class ConfiguracionRegistroTests(SimpleTestCase):
    def completa(self):
        return {'INVITACIONES_ACTIVAS': '1', 'AUTORREGISTRO_ACTIVO': 'true',
                'PRIVACIDAD_RESPONSABLE': 'Responsable ficticio de prueba',
                'PRIVACIDAD_CONTACTO': 'prueba@example.invalid', 'PRIVACIDAD_POLITICA_REVISADA': '1'}

    def test_sin_variables_todo_permanece_cerrado_y_sin_identidad_inventada(self):
        config = configurar_sin_importar_produccion({})
        self.assertEqual(config, {'INVITACIONES_ACTIVAS': False, 'AUTORREGISTRO_ACTIVO': False,
            'PRIVACIDAD_POLITICA_REVISADA': False, 'PRIVACIDAD_RESPONSABLE': '', 'PRIVACIDAD_CONTACTO': ''})
        with override_settings(**config):
            self.assertFalse(autorregistro.disponible())
            self.assertContains(self.client.get(reverse('login')), 'id="registrarmeLogin"', count=1)
            self.assertEqual(self.client.get(reverse('registro_invitacion')).status_code, 503)

    @override_settings(INVITACIONES_ACTIVAS=False, AUTORREGISTRO_ACTIVO=False)
    def test_enlace_abre_aviso_y_vuelta_al_login_sin_formulario_deshabilitado(self):
        with patch.object(autorregistro, 'registrar') as registrar:
            login = self.client.get(reverse('login'))
            self.assertContains(login, 'id="registrarmeLogin"', count=1)
            self.assertContains(login, 'href="' + reverse('registro_invitacion') + '"')
            respuesta = self.client.get(reverse('registro_invitacion'))
            self.assertContains(respuesta,
                'El registro por invitación aún no está habilitado. Contacta a Recursos Humanos.',
                count=1, status_code=503)
            self.assertContains(respuesta, 'Volver al inicio de sesión', count=1, status_code=503)
            self.assertContains(respuesta, 'href="' + reverse('login') + '"', status_code=503)
            self.assertNotContains(respuesta, '<form', status_code=503)
            self.assertNotContains(respuesta, '<dialog', status_code=503)
            self.assertIsNone(respuesta.context.get('formulario'))
            self.assertIn('no-store', respuesta['Cache-Control'])
            registrar.assert_not_called()

    def test_booleanos_estrictos_no_tratan_false_como_verdadero(self):
        for nombre in ('INVITACIONES_ACTIVAS', 'AUTORREGISTRO_ACTIVO', 'PRIVACIDAD_POLITICA_REVISADA'):
            for valor in ('', '0', 'false', 'False', 'off', 'no', 'yes', 'on', 'error', '  '):
                with self.subTest(nombre=nombre, valor=valor):
                    self.assertIs(configurar_sin_importar_produccion({nombre: valor})[nombre], False)
            for valor in ('1', 'true', 'TRUE', ' True '):
                with self.subTest(nombre=nombre, valor=valor):
                    self.assertIs(configurar_sin_importar_produccion({nombre: valor})[nombre], True)

    def test_textos_se_limpian_sin_crear_valores_legales(self):
        config = configurar_sin_importar_produccion({'PRIVACIDAD_RESPONSABLE': '  Entidad de prueba  ',
                                                      'PRIVACIDAD_CONTACTO': ' prueba@example.invalid '})
        self.assertEqual(config['PRIVACIDAD_RESPONSABLE'], 'Entidad de prueba')
        self.assertEqual(config['PRIVACIDAD_CONTACTO'], 'prueba@example.invalid')

    def test_interruptores_solicitados_no_bastan_sin_privacidad_y_politica(self):
        for falta in ('PRIVACIDAD_RESPONSABLE', 'PRIVACIDAD_CONTACTO', 'PRIVACIDAD_POLITICA_REVISADA'):
            entorno = self.completa()
            entorno.pop(falta)
            with self.subTest(falta=falta), override_settings(**configurar_sin_importar_produccion(entorno)), patch.object(autorregistro, 'registrar') as registrar:
                self.assertFalse(autorregistro.disponible())
                self.assertContains(self.client.get(reverse('login')), 'id="registrarmeLogin"', count=1)
                self.assertEqual(self.client.post(reverse('registro_invitacion'), {}).status_code, 503)
                registrar.assert_not_called()

    def test_configuracion_completa_permite_solo_lectura_del_formulario_existente(self):
        with override_settings(**configurar_sin_importar_produccion(self.completa())), patch.object(autorregistro, 'registrar') as registrar:
            self.assertTrue(autorregistro.disponible())
            self.assertContains(self.client.get(reverse('login')), 'id="registrarmeLogin"')
            self.assertContains(self.client.get(reverse('registro_invitacion')), 'id="registroInvitacion"')
            registrar.assert_not_called()

    def test_revertir_interruptores_o_revision_conserva_enlace_y_bloquea_post(self):
        entorno = self.completa()
        for nombre in ('INVITACIONES_ACTIVAS', 'AUTORREGISTRO_ACTIVO', 'PRIVACIDAD_POLITICA_REVISADA'):
            with self.subTest(nombre=nombre), override_settings(**configurar_sin_importar_produccion(dict(entorno, **{nombre: '0'}))):
                self.assertFalse(autorregistro.disponible())
                self.assertContains(self.client.get(reverse('login')), 'id="registrarmeLogin"', count=1)
                self.assertEqual(self.client.post(reverse('registro_invitacion'), {}).status_code, 503)
