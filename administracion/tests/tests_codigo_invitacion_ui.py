from .apoyo_administrador import administrador_ficticio
"""Presentación del código: SQLite aislada y las mismas reglas de invitación."""
from copy import deepcopy
from datetime import timedelta
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .. import autorregistro, invitaciones
from ..models import InvitacionTrabajador, Trabajador
from .tests_autorregistro import CONFIGURACION, datos


class Campos(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.campos = []
        self.feed(html)

    def handle_starttag(self, tag, atributos):
        if tag == 'input':
            self.campos.append(dict(atributos))


@override_settings(**CONFIGURACION)
class CodigoInvitacionUITests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user(username='emisor-ui-ficticio', is_staff=True)
        administrador_ficticio(self.admin)
        self.invitacion, self.codigo = invitaciones.emitir_invitacion(usuario=self.admin, rut='12345678-5')
        self.url = reverse('registro_invitacion')

    def test_formato_longitud_y_normalizacion_permanecen_iguales(self):
        self.assertRegex(self.codigo, r'^[A-Za-z0-9_-]{43}$')
        self.assertEqual(invitaciones.huella_codigo(' \t' + self.codigo + '\n'), invitaciones.huella_codigo(self.codigo))
        codigo = 'Ab_9-' * 8 + 'Xy2'
        self.assertNotEqual(invitaciones.huella_codigo(codigo), invitaciones.huella_codigo(codigo.swapcase()))
        for incorrecto in (codigo[:-1], codigo+'x', codigo[:10]+' '+codigo[11:], 'á'*43, '1'*6):
            with self.subTest(longitud=len(incorrecto)), self.assertRaises(ValidationError):
                invitaciones.huella_codigo(incorrecto)

    def test_campo_unico_accesible_sin_verificacion_previa(self):
        with patch.object(autorregistro, 'registrar') as registrar:
            respuesta = self.client.get(self.url)
        campo, = [c for c in Campos(respuesta.content.decode()).campos if c.get('name') == 'codigo']
        self.assertEqual((campo['type'], campo['maxlength'], campo['inputmode']), ('password', '43', 'text'))
        self.assertEqual(campo['autocapitalize'], 'none')
        self.assertIn('ayudaCodigoInvitacion', campo['aria-describedby'])
        for texto in ('id="mostrarCodigoInvitacion"', 'Sin comprobar', 'Pega el código completo de tu invitación.', 'data-envio-creacion="tradicional"'):
            self.assertContains(respuesta, texto)
        self.assertNotContains(respuesta, 'Código válido')
        self.assertNotContains(respuesta, self.codigo)
        registrar.assert_not_called()
        self.invitacion.refresh_from_db()
        self.assertEqual(self.invitacion.estado, 'PENDIENTE')

    def test_error_conserva_codigo_y_datos_no_secretos_sin_echo_de_contrasenas(self):
        enviado = datos(self.codigo)
        enviado['password2'] = 'No-coincide!2026'
        respuesta = self.client.post(self.url, enviado)
        self.assertEqual(respuesta.status_code, 400)
        campo, = [c for c in Campos(respuesta.content.decode()).campos if c.get('name') == 'codigo']
        self.assertEqual(campo['value'], self.codigo)
        for nombre in ('rut', 'nombre', 'apellido'):
            self.assertEqual(respuesta.context['formulario'][nombre].value(), enviado[nombre])
        self.assertNotContains(respuesta, enviado['password1'], status_code=400)
        self.invitacion.refresh_from_db()
        self.assertEqual(self.invitacion.estado, 'PENDIENTE')

    def test_invalida_caducada_y_usada_muestran_error_real_no_exito(self):
        estados = ({'codigo': 'X'*43}, {'vence_en': timezone.now()-timedelta(seconds=1)}, {'estado': 'UTILIZADA'})
        for cambio in estados:
            enviado = datos(self.codigo)
            if 'codigo' in cambio:
                enviado.update(cambio)
            else:
                InvitacionTrabajador.objects.filter(pk=self.invitacion.pk).update(**cambio)
            respuesta = self.client.post(self.url, enviado)
            self.assertEqual(respuesta.status_code, 400)
            self.assertContains(respuesta, 'data-estado="error"', status_code=400)
            self.assertContains(respuesta, invitaciones.NO_DISPONIBLE, status_code=400)
            self.assertNotContains(respuesta, 'Cuenta creada', status_code=400)
            self.assertFalse(Trabajador.objects.exists())
            self.invitacion.save()

    def test_solo_alta_confirmada_muestra_confirmacion_y_no_reutiliza(self):
        respuesta = self.client.post(self.url, datos(self.codigo), follow=True)
        self.assertContains(respuesta, 'Cuenta creada.')
        self.assertEqual(Trabajador.objects.count(), 1)
        self.assertEqual(self.client.post(self.url, datos(self.codigo)).status_code, 400)
        self.assertEqual(Trabajador.objects.count(), 1)

    def test_demo_y_normal_comparten_entrada_y_conservan_sus_avisos(self):
        plantillas = deepcopy(settings.TEMPLATES)
        plantillas[0]['DIRS'] = [Path(__file__).resolve().parents[2] / 'herramientas/locales/plantillas_demo']
        for demo in (False, True):
            with self.subTest(demo=demo), override_settings(TEMPLATES=plantillas if demo else settings.TEMPLATES):
                respuesta = self.client.get(self.url)
                self.assertTemplateUsed(respuesta, 'registration/fragmentos/codigo_invitacion.html')
                self.assertContains(respuesta, 'codigo_invitacion.css')
                if demo:
                    self.assertContains(respuesta, 'En esta demostración utilizaremos los datos ficticios')

    def test_codigo_malicioso_se_escapa_al_conservar_el_campo(self):
        respuesta = self.client.post(self.url, datos('"><script>alert(1)</script>'))
        self.assertEqual(respuesta.status_code, 400)
        self.assertNotContains(respuesta, '<script>alert(1)</script>', status_code=400)
