from .apoyo_administrador import administrador_ficticio
"""Comprobación previa de solo lectura; SQLite aislada y Mongo simulado, sin red."""
from datetime import timedelta
from unittest.mock import Mock, patch

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .. import autorregistro, invitaciones
from ..models import InvitacionTrabajador, Trabajador
from .tests_autorregistro import CONFIGURACION, datos


@override_settings(**CONFIGURACION)
class ComprobacionInvitacionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.emisor = User.objects.create_user(username='emisor-dos-pasos', is_staff=True)
        administrador_ficticio(self.emisor)
        self.invitacion, self.codigo = invitaciones.emitir_invitacion(usuario=self.emisor, rut='12345678-5')
        self.url = reverse('comprobar_invitacion')
        self.campos = {'codigo': self.codigo, 'rut': '12.345.678-5'}

    def instantanea(self):
        return [list(modelo.objects.order_by('pk').values()) for modelo in (User, Trabajador, InvitacionTrabajador)]

    def test_valida_sin_reserva_consumo_cuentas_o_datos_en_respuesta(self):
        antes = self.instantanea()
        for _ in range(2):
            respuesta = self.client.post(self.url, self.campos)
            self.assertEqual((respuesta.status_code, respuesta.json()), (200, {'valida': True}))
            self.assertIn('no-store', respuesta['Cache-Control'])
            self.assertEqual(respuesta['Referrer-Policy'], 'no-referrer')
            self.assertFalse(respuesta.cookies)
        self.assertEqual(antes, self.instantanea())

    def test_invalida_caducada_consumida_o_reservada_no_cambian_datos(self):
        for cambio in ({'codigo': 'X'*43}, {'codigo': '1234'}, {'rut': '99999999-9'},
                       {'rut': '12345678-0'}, {'vence_en': timezone.now()-timedelta(seconds=1)},
                       {'estado': 'UTILIZADA'}, {'estado': 'EN_PROCESO'}, {'estado': 'REVOCADA'}):
            enviado = dict(self.campos)
            if set(cambio) & set(enviado):
                enviado.update(cambio)
            else:
                InvitacionTrabajador.objects.filter(pk=self.invitacion.pk).update(**cambio)
            antes = self.instantanea()
            respuesta = self.client.post(self.url, enviado)
            self.assertEqual((respuesta.status_code, respuesta.json()),
                (400, {'valida': False, 'error': invitaciones.NO_DISPONIBLE}))
            self.assertEqual(antes, self.instantanea())
            self.invitacion.save()

    def test_consumida_o_caducada_despues_de_comprobar_se_rechaza_en_alta(self):
        for cambio in ({'estado': 'UTILIZADA'}, {'vence_en': timezone.now()-timedelta(seconds=1)}):
            self.assertEqual(self.client.post(self.url, self.campos).status_code, 200)
            InvitacionTrabajador.objects.filter(pk=self.invitacion.pk).update(**cambio)
            antes = self.instantanea()
            respuesta = self.client.post(reverse('registro_invitacion'), datos(self.codigo))
            self.assertEqual(respuesta.status_code, 400)
            self.assertEqual(antes, self.instantanea())
            self.invitacion.save()

    def test_dos_comprobaciones_y_dos_altas_solo_crean_una_cuenta(self):
        self.assertEqual(self.client.post(self.url, self.campos).status_code, 200)
        otro = Client()
        self.assertEqual(otro.post(self.url, self.campos).status_code, 200)
        self.assertEqual(self.client.post(reverse('registro_invitacion'), datos(self.codigo)).status_code, 302)
        self.assertEqual(otro.post(reverse('registro_invitacion'), datos(self.codigo)).status_code, 400)
        self.assertEqual((User.objects.count(), Trabajador.objects.count()), (2, 1))

    def test_get_no_admitido_y_csrf_obligatorio(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        seguro = Client(enforce_csrf_checks=True)
        self.assertEqual(seguro.post(self.url, self.campos).status_code, 403)
        seguro.get(reverse('registro_invitacion'))
        respuesta = seguro.post(self.url, self.campos,
            HTTP_X_CSRFTOKEN=seguro.cookies[settings.CSRF_COOKIE_NAME].value)
        self.assertEqual(respuesta.status_code, 200)

    def test_autenticada_o_funcion_desactivada_no_consultan_invitaciones(self):
        with patch.object(autorregistro, 'comprobar_invitacion') as comprobar:
            self.client.force_login(self.emisor)
            self.assertEqual(self.client.post(self.url, self.campos).status_code, 403)
            self.client.logout()
            with override_settings(AUTORREGISTRO_ACTIVO=False):
                self.assertEqual(self.client.post(self.url, self.campos).status_code, 503)
            with override_settings(PRIVACIDAD_POLITICA_REVISADA=False):
                self.assertEqual(self.client.post(self.url, self.campos).status_code, 503)
            comprobar.assert_not_called()

    def test_no_admite_campos_extra_o_repetidos_y_conserva_normalizacion(self):
        for extra in ({'cargo': 'Administrador'}, {'rut': ['12345678-5', '99999999-9']}, {'codigo': [self.codigo]*2}):
            respuesta = self.client.post(self.url, {**self.campos, **extra})
            self.assertEqual(respuesta.status_code, 400)
        self.assertEqual(self.client.post(self.url, {**self.campos, 'codigo': ' \t'+self.codigo+'\n'}).status_code, 200)

    def test_limite_compartido_ignora_cabeceras_de_ip_y_no_consume(self):
        clave = 'autorregistro:' + salted_hmac('limite-registro', '127.0.0.1').hexdigest()
        cache.set(clave, 20, timeout=300)
        with patch.object(autorregistro, 'comprobar_invitacion') as comprobar:
            self.assertEqual(self.client.post(self.url, self.campos, HTTP_X_FORWARDED_FOR='otro').status_code, 429)
            comprobar.assert_not_called()
        self.invitacion.refresh_from_db()
        self.assertEqual(self.invitacion.estado, 'PENDIENTE')

    def test_error_de_motor_no_filtra_secretos_ni_modifica_invitacion(self):
        antes = self.instantanea()
        with patch.object(autorregistro, 'comprobar_invitacion', side_effect=RuntimeError(self.codigo+' secreto')):
            respuesta = self.client.post(self.url, self.campos)
        self.assertEqual(respuesta.status_code, 503)
        self.assertNotIn(self.codigo, respuesta.content.decode())
        self.assertNotIn(self.campos['rut'], respuesta.content.decode())
        self.assertNotIn('secreto', respuesta.content.decode())
        self.assertEqual(antes, self.instantanea())

    def test_mongo_simulado_usa_solo_find_con_proyeccion_minima(self):
        coleccion = Mock()
        coleccion.find_one.return_value = {'_id': 'ficticio'}
        with patch.object(invitaciones, '_comprobar_almacenamiento', return_value=coleccion):
            respuesta = self.client.post(self.url, self.campos)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(len(coleccion.mock_calls), 1)
        filtro, proyeccion = coleccion.find_one.call_args.args
        self.assertEqual(proyeccion, {'_id': 1})
        self.assertEqual((filtro['rut'], filtro['estado']), ('12345678-5', 'PENDIENTE'))
        self.assertIsNone(filtro['reserva_uuid'])

    def test_sin_javascript_conserva_formulario_completo_y_validacion_final(self):
        pagina = self.client.get(reverse('registro_invitacion'))
        for nombre in ('codigo', 'rut', 'nombre', 'apellido', 'password1', 'password2', 'privacidad'):
            self.assertContains(pagina, 'name="'+nombre+'"')
        self.assertContains(pagina, 'id="modalTuInvitacion"')
        self.assertEqual(self.client.post(reverse('registro_invitacion'), datos(self.codigo)).status_code, 302)

    def test_modal_sin_tarjeta_intermedia_ni_x_y_cancelacion_clara(self):
        pagina = self.client.get(reverse('registro_invitacion'))
        self.assertNotContains(pagina, 'id="registroPausado"')
        self.assertNotContains(pagina, 'id="retomarInvitacion"')
        self.assertNotContains(pagina, 'id="cerrarModalInvitacion"')
        for texto in ('closedby="closerequest"', 'Volver al inicio de sesión', 'Tu RUT',
                      'Debe coincidir con el indicado en la invitación.', 'Pega el código completo de tu invitación.'):
            self.assertContains(pagina, texto)
