"""Demostración con pantallas y servicios reales, SQLite en memoria y sin Atlas."""
import importlib
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management.base import CommandError
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from ..management.commands import demostrar_registro as demo
from ..models import InvitacionTrabajador, RegistroCosecha, ReporteJornada, Trabajador


CONFIG = importlib.import_module('agrokodit.settings_demostracion')
AISLAMIENTO = dict(SETTINGS_MODULE='agrokodit.settings_demostracion',
    MIGRATION_MODULES={'administracion': None}, ROOT_URLCONF='agrokodit.urls',
    COSECHA_REPORTES_ACTIVOS=False, COSECHA_TRAZABILIDAD_ACTIVA=False)
FLUJO = dict(AISLAMIENTO, INVITACIONES_ACTIVAS=True, AUTORREGISTRO_ACTIVO=True,
    PRIVACIDAD_RESPONSABLE=CONFIG.PRIVACIDAD_RESPONSABLE,
    PRIVACIDAD_CONTACTO=CONFIG.PRIVACIDAD_CONTACTO, PRIVACIDAD_POLITICA_REVISADA=True,
    TEMPLATES=CONFIG.TEMPLATES, SESSION_COOKIE_NAME=CONFIG.SESSION_COOKIE_NAME,
    CSRF_COOKIE_NAME=CONFIG.CSRF_COOKIE_NAME)


class ConfiguracionDemoTests(SimpleTestCase):
    def test_configuracion_independiente_ignora_variables_del_entorno(self):
        with patch.dict('os.environ', {'INVITACIONES_ACTIVAS': '0', 'AUTORREGISTRO_ACTIVO': '0',
                                      'COSECHA_REPORTES_ACTIVOS': '1', 'AGROKODIT_ENSAYO_HOST': 'no-usar'}):
            config = importlib.reload(CONFIG)
        self.assertEqual(config.DATABASES, {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}})
        self.assertTrue(config.INVITACIONES_ACTIVAS and config.AUTORREGISTRO_ACTIVO)
        self.assertFalse(config.COSECHA_REPORTES_ACTIVOS or config.COSECHA_TRAZABILIDAD_ACTIVA)
        self.assertEqual(config.PRIVACIDAD_RESPONSABLE, 'Mi Empresa (Demostración)')
        self.assertEqual(config.PRIVACIDAD_CONTACTO, 'privacidad@example.invalid')
        self.assertNotEqual(config.SESSION_COOKIE_NAME, 'sessionid')
        self.assertNotEqual(config.CSRF_COOKIE_NAME, 'csrftoken')

    @override_settings(**AISLAMIENTO)
    def test_rechaza_otra_configuracion_conexiones_routers_y_pdf_antes_de_escribir(self):
        cambios = ({'SETTINGS_MODULE': 'agrokodit.settings'},
                   {'DATABASES': {'default': {}, 'otra': {}}},
                   {'DATABASE_ROUTERS': ['ruta.no.autorizada']},
                   {'COSECHA_REPORTES_ACTIVOS': True},
                   {'COSECHA_TRAZABILIDAD_ACTIVA': True},
                   {'MIGRATION_MODULES': {}}, {'ROOT_URLCONF': 'otra.ruta'})
        for cambio in cambios:
            with self.subTest(cambio=cambio), patch.multiple(settings, **cambio), patch.object(demo, 'call_command') as ejecutar:
                with self.assertRaises(CommandError):
                    demo.Command().handle(comprobar=True)
                ejecutar.assert_not_called()

    @override_settings(**AISLAMIENTO)
    def test_rechaza_backend_mongo_o_sqlite_en_archivo_antes_de_escribir(self):
        for motor, nombre in (('djongo', 'agrokodit_db'), ('djongo', 'agrokodit_ensayo'),
                              ('django.db.backends.sqlite3', 'otra.sqlite3')):
            base = {'ENGINE': motor, 'NAME': nombre}
            with self.subTest(motor=motor, nombre=nombre), patch.object(settings, 'DATABASES', {'default': base}), \
                    patch.object(demo, 'connections', {'default': SimpleNamespace(settings_dict=base)}), \
                    patch.object(demo, 'call_command') as ejecutar:
                with self.assertRaises(CommandError):
                    demo.Command().handle(comprobar=True)
                ejecutar.assert_not_called()

    @override_settings(**AISLAMIENTO)
    def test_rechaza_configuracion_principal_importada(self):
        for modulo in ('agrokodit.settings', 'agrokodit.datos'):
            with self.subTest(modulo=modulo), patch.dict('sys.modules', {modulo: object()}):
                with self.assertRaises(CommandError):
                    demo.comprobar_aislamiento()


@override_settings(**FLUJO)
class RecorridoDemostracionTests(TestCase):
    def setUp(self):
        cache.clear()
        demo.preparar_cuentas()
        self.navegador = Client(enforce_csrf_checks=True)

    def enviar(self, url, datos):
        self.navegador.get(url)
        datos = dict(datos, csrfmiddlewaretoken=self.navegador.cookies[settings.CSRF_COOKIE_NAME].value)
        return self.navegador.post(url, datos)

    def entrar_rrhh(self):
        respuesta = self.enviar(reverse('login'), {'username': '15151515-0', 'password': demo.CLAVE_FICTICIA})
        self.assertRedirects(respuesta, reverse('recursos_humanos'))

    def salir(self):
        return self.navegador.post(reverse('logout'), {
            'csrfmiddlewaretoken': self.navegador.cookies[settings.CSRF_COOKIE_NAME].value})

    def test_recorrido_completo_login_real_codigo_uso_unico_y_pendiente_de_asignacion(self):
        self.assertContains(self.navegador.get(reverse('login')), 'id="registrarmeLogin"')
        politica = self.navegador.get(reverse('politica_privacidad'))
        self.assertContains(politica, 'exclusivamente para pruebas')
        self.assertContains(politica, 'Mi Empresa (Demostración)')
        self.assertContains(politica, 'privacidad@example.invalid')
        self.entrar_rrhh()
        invitacion = self.enviar(reverse('invitaciones'), {'rut': '12.345.678-5'})
        self.assertEqual(invitacion.status_code, 200)
        codigo = invitacion.context['codigo_generado']
        self.assertNotContains(self.navegador.get(reverse('invitaciones')), codigo)
        self.salir()
        datos = dict(codigo=codigo, rut='12.345.678-5', nombre='Persona', apellido='Demostración',
                     password1='Cosecha!Local-2026', password2='Cosecha!Local-2026', privacidad='on')
        self.assertEqual(self.enviar(reverse('registro_invitacion'), dict(datos, rut='12.345.678-0')).status_code, 400)
        self.assertEqual(InvitacionTrabajador.objects.get().estado, 'PENDIENTE')
        self.assertRedirects(self.enviar(reverse('registro_invitacion'), datos), reverse('login'))
        self.assertEqual(User.objects.count(), 3)
        cuenta = User.objects.get(username='12345678-5')
        self.assertFalse(cuenta.is_staff or cuenta.is_superuser)
        self.assertEqual(cuenta.trabajador.cargo, 'Temporero/a')
        self.assertIsNone(cuenta.trabajador.cuartel_asignado_id)
        self.assertEqual(InvitacionTrabajador.objects.get().estado, 'UTILIZADA')
        self.assertEqual(self.enviar(reverse('registro_invitacion'), datos).status_code, 400)
        self.assertEqual(User.objects.count(), 3)
        self.assertRedirects(self.enviar(reverse('login'), {'username': '12345678-5', 'password': datos['password1']}), reverse('inicio'))
        self.assertEqual(self.navegador.get(reverse('recursos_humanos')).status_code, 403)
        self.assertEqual(self.navegador.get(reverse('invitaciones')).status_code, 403)
        self.salir()
        self.entrar_rrhh()
        pendientes = self.navegador.get(reverse('recursos_humanos'), {'asignacion': 'pendientes'})
        self.assertContains(pendientes, 'Persona Demostración')
        self.assertContains(pendientes, 'Pendiente de asignación')
        self.assertFalse(RegistroCosecha.objects.exists() or ReporteJornada.objects.exists())

    def test_csrf_se_mantiene_en_emision_y_registro(self):
        self.entrar_rrhh()
        self.assertEqual(self.navegador.post(reverse('invitaciones'), {'rut': '12.345.678-5'}).status_code, 403)
        self.salir()
        self.assertEqual(self.navegador.post(reverse('registro_invitacion'), {}).status_code, 403)
        self.assertFalse(InvitacionTrabajador.objects.exists())

    def test_preparacion_no_duplica_ni_reemplaza_cuentas_existentes(self):
        antes = list(User.objects.order_by('id').values()), list(Trabajador.objects.order_by('rut').values())
        demo.preparar_cuentas()
        self.assertEqual(antes, (list(User.objects.order_by('id').values()), list(Trabajador.objects.order_by('rut').values())))
        usuario = User.objects.get(username='15151515-0')
        usuario.is_active = False
        usuario.save(update_fields=['is_active'])
        with self.assertRaises(CommandError):
            demo.preparar_cuentas()
        usuario.refresh_from_db()
        self.assertFalse(usuario.is_active)

    def test_servidor_solo_loopback_sin_hilos_ni_recarga(self):
        with patch.object(demo, 'call_command') as ejecutar:
            demo.Command(stdout=StringIO()).handle(comprobar=False)
        self.assertEqual(ejecutar.call_args_list[0].args, ('migrate',))
        self.assertTrue(ejecutar.call_args_list[0].kwargs['run_syncdb'])
        self.assertEqual(ejecutar.call_args_list[1].args, ('runserver', '127.0.0.1:8001'))
        self.assertEqual(ejecutar.call_args_list[1].kwargs, {'use_reloader': False, 'use_threading': False})

    def test_modo_comprobar_no_abre_servidor(self):
        with patch.object(demo, 'call_command') as ejecutar:
            demo.Command(stdout=StringIO()).handle(comprobar=True)
        self.assertEqual(ejecutar.call_count, 1)
        self.assertEqual(ejecutar.call_args.args, ('migrate',))
