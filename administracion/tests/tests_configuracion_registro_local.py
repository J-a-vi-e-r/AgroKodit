"""Configuración local real extraída por AST: sin credenciales, Atlas ni escrituras."""
import ast
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from agrokodit.demostracion_local import configurar, contexto
from .. import autorregistro
from .tests_configuracion_registro import configurar_sin_importar_produccion


RAIZ = Path(__file__).resolve().parents[2]
PLANTILLAS = [{'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [], 'APP_DIRS': True, 'OPTIONS': {'context_processors': [
        'django.template.context_processors.request', 'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages']}}]


def configuracion_normal_sin_credenciales(entorno, argumentos=None):
    arbol = ast.parse((RAIZ / 'agrokodit/settings.py').read_text(encoding='utf-8-sig'))
    nodos = [n for n in arbol.body if
             isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'DEMOSTRACION_LOCAL' for t in n.targets)
             or isinstance(n, ast.If) and isinstance(n.test, ast.Name) and n.test.id == 'DEMOSTRACION_LOCAL']
    assert len(nodos) == 2
    espacio = dict(__name__='configuracion_aislada', __package__='agrokodit', BASE_DIR=RAIZ,
                   DEBUG=True, ALLOWED_HOSTS=[], TEMPLATES=deepcopy(PLANTILLAS),
                   _bandera_entorno=lambda nombre: entorno.get(nombre, '').strip().casefold() in ('1', 'true'))
    with patch('sys.argv', argumentos or ['manage.py', 'runserver']):
        exec(compile(ast.Module(body=nodos, type_ignores=[]), 'configuracion_local_aislada', 'exec'), espacio)
    nombres = ('DEMOSTRACION_LOCAL', 'TEMPLATES', 'ALLOWED_HOSTS', 'DEBUG')
    return dict(configurar_sin_importar_produccion(entorno), **{n: espacio[n] for n in nombres})


class RegistroLocalConfiguracionTests(SimpleTestCase):
    def entorno(self):
        return {'AGROKODIT_DEMOSTRACION_LOCAL': '1', 'INVITACIONES_ACTIVAS': '1',
                'AUTORREGISTRO_ACTIVO': '1', 'PRIVACIDAD_RESPONSABLE': 'Mi Empresa (Demostración)',
                'PRIVACIDAD_CONTACTO': 'privacidad@example.invalid', 'PRIVACIDAD_POLITICA_REVISADA': '1'}

    def test_sin_opcion_explicita_no_cambia_configuracion_normal(self):
        config = configuracion_normal_sin_credenciales({})
        self.assertFalse(config['DEMOSTRACION_LOCAL'])
        self.assertEqual(config['TEMPLATES'], PLANTILLAS)
        self.assertEqual(config['ALLOWED_HOSTS'], [])
        with override_settings(**config):
            self.assertFalse(autorregistro.disponible())
            respuesta = self.client.get(reverse('login'), HTTP_HOST='127.0.0.1')
            self.assertContains(respuesta, 'id="registrarmeLogin"', count=1)
            self.assertNotContains(respuesta, 'Entorno de demostración')

    def test_modo_local_solo_no_habilita_funciones_ni_confirma_revision(self):
        config = configuracion_normal_sin_credenciales({'AGROKODIT_DEMOSTRACION_LOCAL': '1'})
        self.assertTrue(config['DEMOSTRACION_LOCAL'])
        for nombre in ('INVITACIONES_ACTIVAS', 'AUTORREGISTRO_ACTIVO', 'PRIVACIDAD_POLITICA_REVISADA'):
            self.assertIs(config[nombre], False)
        self.assertEqual(config['PRIVACIDAD_RESPONSABLE'], '')
        self.assertEqual(config['PRIVACIDAD_CONTACTO'], '')
        with override_settings(**config):
            self.assertFalse(autorregistro.disponible())
            respuesta = self.client.get(reverse('login'), HTTP_HOST='127.0.0.1')
            self.assertContains(respuesta, 'Entorno de demostración')
            self.assertContains(respuesta, 'id="registrarmeLogin"', count=1)
            self.assertEqual(self.client.post(reverse('registro_invitacion'), {}, HTTP_HOST='127.0.0.1').status_code, 503)

    def test_faltando_cualquiera_de_los_cinco_requisitos_el_registro_sigue_bloqueado(self):
        for nombre in ('INVITACIONES_ACTIVAS', 'AUTORREGISTRO_ACTIVO', 'PRIVACIDAD_RESPONSABLE',
                       'PRIVACIDAD_CONTACTO', 'PRIVACIDAD_POLITICA_REVISADA'):
            entorno = self.entorno()
            entorno.pop(nombre)
            with self.subTest(nombre=nombre), override_settings(**configuracion_normal_sin_credenciales(entorno)):
                self.assertFalse(autorregistro.disponible())
                self.assertEqual(self.client.post(reverse('registro_invitacion'), {}, HTTP_HOST='localhost').status_code, 503)

    def test_configuracion_explicita_muestra_pantallas_existentes_sin_crear_cuentas(self):
        with override_settings(**configuracion_normal_sin_credenciales(self.entorno())), patch.object(autorregistro, 'registrar') as registrar:
            self.assertTrue(autorregistro.disponible())
            self.assertContains(self.client.get(reverse('login'), HTTP_HOST='localhost'), 'id="registrarmeLogin"')
            self.assertContains(self.client.get(reverse('registro_invitacion'), HTTP_HOST='localhost'), 'id="registroInvitacion"')
            politica = self.client.get(reverse('politica_privacidad'), HTTP_HOST='localhost')
            for texto in ('Entorno de demostración', 'Mi Empresa (Demostración)', 'privacidad@example.invalid',
                          'No introduzcas datos personales reales', 'no acredita cumplimiento legal'):
                self.assertContains(politica, texto)
            self.assertNotContains(politica, 'proyecto universitario')
            registrar.assert_not_called()

    def test_politica_normal_permanece_independiente_del_modo_local(self):
        entorno = self.entorno()
        entorno.pop('AGROKODIT_DEMOSTRACION_LOCAL')
        with override_settings(**configuracion_normal_sin_credenciales(entorno)):
            respuesta = self.client.get(reverse('politica_privacidad'), HTTP_HOST='localhost')
            self.assertContains(respuesta, 'proyecto universitario')
            self.assertNotContains(respuesta, 'Entorno de demostración')

    def test_rechaza_servidores_externos_otros_comandos_y_debug_desactivado(self):
        argumentos = (['gunicorn', 'agrokodit.wsgi'], ['manage.py', 'shell'], ['manage.py', 'migrate'],
                      ['manage.py', 'test'], ['manage.py', 'runserver', '0.0.0.0:8000'],
                      ['manage.py', 'runserver', '192.168.1.10:8000'], ['manage.py', 'runserver', '[::]:8000'],
                      ['manage.py', 'runserver', '--ipv6'], ['manage.py', 'runserver', '8000', '8001'],
                      ['manage.py', 'runserver', '65536'], ['manage.py', 'runserver', '0'])
        for args in argumentos:
            with self.subTest(args=args), self.assertRaises(ImproperlyConfigured):
                configurar(RAIZ, PLANTILLAS, args, True)
        with self.assertRaises(ImproperlyConfigured):
            configurar(RAIZ, PLANTILLAS, ['manage.py', 'runserver'], False)

    def test_admite_runserver_normal_y_opciones_locales_sin_modificar_plantillas_originales(self):
        antes = deepcopy(PLANTILLAS)
        for opciones in ([], ['8000'], ['localhost:8000'], ['127.0.0.1:8002', '--noreload', '--nothreading']):
            hosts, plantillas = configurar(RAIZ, PLANTILLAS, ['manage.py', 'runserver', *opciones], True)
            self.assertEqual(hosts, ['127.0.0.1', 'localhost'])
            self.assertEqual(plantillas[0]['DIRS'][0], RAIZ / 'herramientas/locales/plantillas_demo')
            self.assertEqual(plantillas[0]['OPTIONS']['context_processors'].count('agrokodit.demostracion_local.contexto'), 1)
        self.assertEqual(antes, PLANTILLAS)

    def test_rechaza_host_externo_y_contexto_es_explicito(self):
        with override_settings(**configuracion_normal_sin_credenciales(self.entorno())):
            self.assertEqual(self.client.get(reverse('politica_privacidad'), HTTP_HOST='externo.example.invalid').status_code, 400)
            self.assertTrue(contexto(None)['entorno_demostracion_local'])
        with override_settings(DEMOSTRACION_LOCAL=False):
            self.assertFalse(contexto(None)['entorno_demostracion_local'])

    def test_retirar_revision_o_interruptor_conserva_enlace_y_bloquea_registro(self):
        for nombre in ('INVITACIONES_ACTIVAS', 'AUTORREGISTRO_ACTIVO', 'PRIVACIDAD_POLITICA_REVISADA'):
            entorno = dict(self.entorno(), **{nombre: '0'})
            with self.subTest(nombre=nombre), override_settings(**configuracion_normal_sin_credenciales(entorno)):
                self.assertFalse(autorregistro.disponible())
                self.assertContains(self.client.get(reverse('login'), HTTP_HOST='localhost'), 'id="registrarmeLogin"', count=1)
                respuesta = self.client.get(reverse('registro_invitacion'), HTTP_HOST='localhost')
                self.assertContains(respuesta, 'El registro por invitación aún no está habilitado.', status_code=503)
                self.assertNotContains(respuesta, '<form', status_code=503)
                self.assertEqual(self.client.post(reverse('registro_invitacion'), {}, HTTP_HOST='localhost').status_code, 503)
