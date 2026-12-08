from unittest.mock import patch

from django.contrib.auth.models import User, Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, connection
from django.http import QueryDict
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .. import perfil
from ..models import DatosCuenta, Trabajador


class MiPerfilTests(TestCase):
    def setUp(self):
        self.usuario = User.objects.create_user(username='perfil-ficticio', password='Clave-ficticia-2026!', email='antes@example.invalid')
        self.otro = User.objects.create_user(username='otra-cuenta-ficticia', email='ajeno@example.invalid')
        self.client.force_login(self.usuario)
        self.url = reverse('mi_perfil')
        self.datos = {'email': 'Contacto@EXAMPLE.INVALID', 'telefono': '+56 (9) 1234-5678', 'telefono_emergencia': '221234567'}

    def test_get_antiguo_sin_trabajador_no_escribe_ni_cambia_sesion(self):
        sesion = dict(self.client.session)
        with CaptureQueriesContext(connection) as consultas:
            respuesta = self.client.get(self.url)
        self.assertContains(respuesta, 'Datos de contacto')
        self.assertContains(respuesta, 'antes@example.invalid')
        self.assertFalse(DatosCuenta.objects.exists())
        self.assertEqual(dict(self.client.session), sesion)
        self.assertTrue(all(c['sql'].lstrip().upper().startswith('SELECT') for c in consultas))
        self.assertIn('no-store', respuesta['Cache-Control'])

    def test_cinco_roles_y_administrador_sin_trabajador(self):
        for n, cargo in enumerate(('Administrador', 'Recursos Humanos', 'Jefe/a de Cuadrilla', 'Planillera/o', 'Temporero/a')):
            cuenta = User.objects.create_user(username='perfil-rol-' + str(n))
            if cargo == 'Administrador':
                cuenta.groups.add(Group.objects.get_or_create(name='Administrador AgroKODIT')[0])
            else:
                Trabajador.objects.create(rut='7000000' + str(n) + '-0', usuario=cuenta, cargo=cargo)
            with self.subTest(cargo=cargo):
                self.client.force_login(cuenta)
                self.assertEqual(self.client.get(self.url).status_code, 200)
                self.assertRedirects(self.client.post(self.url, self.datos), self.url)
                self.assertEqual(DatosCuenta.objects.get(pk=cuenta.pk).telefono, '+56912345678')

    def test_guardado_solo_campos_permitidos_y_repeticion_no_duplica(self):
        original = User.objects.get(pk=self.usuario.pk)
        for _ in range(2):
            self.assertRedirects(self.client.post(self.url, self.datos), self.url)
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.email, 'Contacto@example.invalid')
        for campo in ('username', 'first_name', 'last_name', 'password', 'is_active', 'is_staff', 'is_superuser'):
            self.assertEqual(getattr(self.usuario, campo), getattr(original, campo))
        self.assertEqual(DatosCuenta.objects.filter(pk=self.usuario.pk).count(), 1)
        self.otro.refresh_from_db()
        self.assertEqual(self.otro.email, 'ajeno@example.invalid')

    def test_identificadores_y_privilegios_manipulados_se_rechazan(self):
        for campo in ('usuario_id', 'rut', 'nombre', 'cargo', 'groups', 'is_staff', 'cuartel', 'tarifa'):
            with self.subTest(campo=campo):
                self.assertEqual(self.client.post(self.url, dict(self.datos, **{campo: str(self.otro.pk)})).status_code, 400)
        self.assertFalse(DatosCuenta.objects.exists())
        respuesta = self.client.get(self.url, {'usuario_id': self.otro.pk})
        self.assertContains(respuesta, 'antes@example.invalid')
        self.assertNotContains(respuesta, 'ajeno@example.invalid')

    def test_opcionales_y_validacion_contactos(self):
        for campo, valor in (('email', 'incorrecto'), ('telefono', '123'), ('telefono', '1234567x'),
                ('telefono', '１２３４５６７'), ('telefono_emergencia', '1'*16), ('telefono', '9+1234567')):
            with self.subTest(campo=campo, valor=valor):
                respuesta = self.client.post(self.url, dict(self.datos, **{campo: valor}))
                self.assertEqual(respuesta.status_code, 400)
                self.assertEqual(respuesta.context['formulario'][campo].value(), valor)
        perfil.guardar(usuario=self.usuario, datos={'email': '', 'telefono': '', 'telefono_emergencia': ''})
        self.assertEqual(DatosCuenta.objects.get(pk=self.usuario.pk).telefono, '')

    def test_campos_repetidos_y_llamada_directa_no_saltan_validaciones(self):
        datos = QueryDict('email=a@example.invalid&email=b@example.invalid')
        with self.assertRaises(ValidationError):
            perfil.guardar(usuario=self.usuario, datos=datos)
        with self.assertRaises(ValidationError):
            perfil.guardar(usuario=self.usuario, datos=dict(self.datos, usuario_id=self.otro.pk))

    def test_inactivo_fresco_y_anonimo_rechazados(self):
        User.objects.filter(pk=self.usuario.pk).update(is_active=False)
        with self.assertRaises(PermissionDenied):
            perfil.guardar(usuario=self.usuario, datos=self.datos)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertFalse(DatosCuenta.objects.exists())

    def test_csrf(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.usuario)
        self.assertEqual(cliente.post(self.url, self.datos).status_code, 403)

    def test_fallo_intermedio_revierte_correo_y_no_deja_perfil_parcial(self):
        with patch.object(DatosCuenta.objects, 'get_or_create', side_effect=DatabaseError('Fallo ficticio')):
            respuesta = self.client.post(self.url, self.datos)
        self.assertEqual(respuesta.status_code, 503)
        self.usuario.refresh_from_db()
        self.assertEqual(self.usuario.email, 'antes@example.invalid')
        self.assertFalse(DatosCuenta.objects.exists())
        self.assertRedirects(self.client.post(self.url, self.datos), self.url)

    def test_guardar_no_sobrescribe_acuse_del_aviso(self):
        perfil.cerrar_aviso(usuario=self.usuario, version=perfil.VERSION_AVISO)
        antes = DatosCuenta.objects.get(pk=self.usuario.pk).aviso_presentado_en
        perfil.guardar(usuario=self.usuario, datos=self.datos)
        despues = DatosCuenta.objects.get(pk=self.usuario.pk)
        self.assertEqual(despues.version_aviso_presentado, perfil.VERSION_AVISO)
        self.assertEqual(despues.aviso_presentado_en, antes)

    def test_next_del_login_admite_solo_ruta_propia_no_acciones_post(self):
        self.client.logout()
        datos = {'username': self.usuario.username, 'password': 'Clave-ficticia-2026!', 'next': self.url}
        self.assertEqual(self.client.post(reverse('login'), datos).url, self.url)

