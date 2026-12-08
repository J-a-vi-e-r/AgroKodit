from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError
from django.test import Client, TestCase
from django.urls import reverse

from .. import perfil
from ..models import DatosCuenta


class AvisoUsoTests(TestCase):
    def setUp(self):
        self.usuario = User.objects.create_user(username='aviso-ficticio', password='Clave-ficticia-2026!')
        self.client.force_login(self.usuario)
        self.url = reverse('cerrar_aviso_datos')

    def test_get_no_registra_version_y_aviso_consultable_en_perfil(self):
        for _ in range(2):
            respuesta = self.client.get(reverse('mi_perfil'))
            self.assertContains(respuesta, 'id="avisoUsoDatos"', count=1)
            self.assertContains(respuesta, 'Uso de datos')
        self.assertFalse(DatosCuenta.objects.exists())
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_cierre_explicito_idempotente_no_significa_consentimiento(self):
        self.client.get(reverse('mi_perfil'))
        for _ in range(2):
            respuesta = self.client.post(self.url, {'version': perfil.VERSION_AVISO}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
            self.assertEqual(respuesta.json(), {'cerrado': True})
            actual = DatosCuenta.objects.get(pk=self.usuario.pk)
            if _ == 0:
                primero = actual.aviso_presentado_en
            self.assertEqual(actual.aviso_presentado_en, primero)
        self.assertNotContains(self.client.get(reverse('mi_perfil')), 'id="avisoUsoDatos"')
        self.assertEqual(DatosCuenta.objects.count(), 1)

    def test_version_antigua_no_marca_la_nueva_y_reaparece(self):
        perfil.cerrar_aviso(usuario=self.usuario, version=perfil.VERSION_AVISO)
        with patch.object(perfil, 'VERSION_AVISO', 'uso-datos-2'):
            self.assertContains(self.client.get(reverse('mi_perfil')), 'value="uso-datos-2"')
            self.assertEqual(self.client.post(self.url, {'version': 'uso-datos-1'}).status_code, 400)
            self.assertEqual(DatosCuenta.objects.get(pk=self.usuario.pk).version_aviso_presentado, 'uso-datos-1')

    def test_sesion_antigua_recupera_version_actual_desde_mi_perfil(self):
        sesion = self.client.session
        sesion['aviso_uso_pendiente'] = 'uso-datos-1'
        sesion.save()
        with patch.object(perfil, 'VERSION_AVISO', 'uso-datos-2'):
            respuesta = self.client.post(self.url, {'version': 'uso-datos-1'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
            self.assertEqual(respuesta.status_code, 400)
            self.assertIn('Abre Mi perfil', respuesta.json()['error'])
            self.assertContains(self.client.get(reverse('mi_perfil')), 'value="uso-datos-2"')
            self.assertFalse(DatosCuenta.objects.exists())

    def test_cierre_sin_js_redirige_y_conserva_contactos(self):
        perfil.guardar(usuario=self.usuario, datos={'email': '', 'telefono': '912345678', 'telefono_emergencia': ''})
        self.assertRedirects(self.client.post(self.url, {'version': perfil.VERSION_AVISO}), reverse('mi_perfil'))
        self.assertEqual(DatosCuenta.objects.get(pk=self.usuario.pk).telefono, '912345678')

    def test_csrf_manipulacion_y_sesion_inactiva(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.usuario)
        self.assertEqual(cliente.post(self.url, {'version': perfil.VERSION_AVISO}).status_code, 403)
        self.assertEqual(self.client.post(self.url, {'version': perfil.VERSION_AVISO, 'usuario_id': 999}).status_code, 400)
        User.objects.filter(pk=self.usuario.pk).update(is_active=False)
        with self.assertRaises(PermissionDenied):
            perfil.cerrar_aviso(usuario=self.usuario, version=perfil.VERSION_AVISO)
        self.assertFalse(DatosCuenta.objects.exists())

    def test_fallo_no_finge_cierre_ni_bloquea_perfil(self):
        with patch.object(perfil, 'cerrar_aviso', side_effect=DatabaseError('Solo ensayo')):
            respuesta = self.client.post(self.url, {'version': perfil.VERSION_AVISO}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(respuesta.status_code, 503)
        self.assertFalse(DatosCuenta.objects.exists())
        self.assertEqual(self.client.get(reverse('mi_perfil')).status_code, 200)

    def test_preparacion_login_no_marca_presentacion_y_fallo_no_rompe_sesion(self):
        self.client.logout()
        for falla in (False, True):
            with patch.object(perfil, 'preparar_aviso', side_effect=DatabaseError('Solo ensayo') if falla else None) as preparar:
                respuesta = self.client.post(reverse('login'), {'username': self.usuario.username, 'password': 'Clave-ficticia-2026!'})
            self.assertEqual(respuesta.status_code, 302)
            self.assertEqual(self.client.session['_auth_user_id'], str(self.usuario.pk))
            self.assertEqual(self.client.session.get('_session_expiry'), 0)
            preparar.assert_called_once()
            self.assertFalse(DatosCuenta.objects.exists())
            self.client.logout()

    def test_login_real_prepara_aviso_pendiente_sin_acusarlo_y_respeta_cierre(self):
        self.client.logout()
        credenciales = {'username': self.usuario.username, 'password': 'Clave-ficticia-2026!'}
        self.assertEqual(self.client.post(reverse('login'), credenciales).status_code, 302)
        self.assertEqual(self.client.session['aviso_uso_pendiente'], perfil.VERSION_AVISO)
        self.assertFalse(DatosCuenta.objects.exists())
        self.client.post(self.url, {'version': perfil.VERSION_AVISO})
        self.assertNotIn('aviso_uso_pendiente', self.client.session)
        self.client.logout()
        self.assertEqual(self.client.post(reverse('login'), credenciales).status_code, 302)
        self.assertNotIn('aviso_uso_pendiente', self.client.session)

