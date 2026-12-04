from .apoyo_administrador import administrador_ficticio
"""Sesiones y redirecciones con cuentas ficticias y base aislada, nunca Atlas."""
import ast
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.http import HttpResponse
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ..models import Trabajador
from ..sesion_views import RespuestaPrivadaMiddleware


@override_settings(SESSION_COOKIE_NAME='agrokodit_sessionid', CSRF_COOKIE_NAME='agrokodit_csrftoken')
class SesionesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.cuentas = {}
        for numero, cargo in enumerate(('Temporero/a', 'Planillera/o', 'Jefe/a de Cuadrilla', 'Recursos Humanos')):
            usuario = User.objects.create_user(username='sesion-' + str(numero), password='Clave-aislada-2026!')
            Trabajador.objects.create(rut=f'{numero + 11111111}-{numero}', usuario=usuario, cargo=cargo)
            cls.cuentas[cargo] = usuario
        cls.cuentas['Admin'] = User.objects.create_user(username='sesion-admin', password='Clave-aislada-2026!', is_staff=True)
        administrador_ficticio(cls.cuentas['Admin'])

    def entrar(self, cargo='Temporero/a', recordar=False, **extra):
        datos = {'username': self.cuentas[cargo].username, 'password': 'Clave-aislada-2026!', **extra}
        if recordar:
            datos['mantener_sesion'] = 'on'
        return self.client.post(reverse('login'), datos)

    def test_cookies_habituales_son_exclusivas_del_proyecto(self):
        raiz = Path(__file__).resolve().parents[2]
        configuracion = raiz / 'agrokodit/settings.py'
        if not configuracion.exists():
            # La candidata excluye los settings por seguridad. Solo leer el AST
            # original para esta comprobación estática; nunca importarlo.
            self.assertEqual(raiz.name, 'administrador_explicito')
            configuracion = raiz.parents[1] / 'agrokodit/settings.py'
        arbol = ast.parse(configuracion.read_text(encoding='utf-8-sig'))
        valores = {n.targets[0].id: ast.literal_eval(n.value) for n in arbol.body
                   if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
                   and n.targets[0].id in ('SESSION_COOKIE_NAME', 'CSRF_COOKIE_NAME')}
        self.assertEqual(valores, {'SESSION_COOKIE_NAME': settings.SESSION_COOKIE_NAME,
                                   'CSRF_COOKIE_NAME': settings.CSRF_COOKIE_NAME})

    def test_sin_recordar_cookie_de_sesion_sin_fecha_persistente(self):
        respuesta = self.entrar()
        cookie = respuesta.cookies[settings.SESSION_COOKIE_NAME]
        self.assertFalse(cookie['max-age'])
        self.assertFalse(cookie['expires'])
        self.assertTrue(self.client.session.get_expire_at_browser_close())

    def test_recordar_dura_24_horas_sin_autorizar_offline_a_otro_rol(self):
        respuesta = self.entrar(recordar=True)
        self.assertEqual(int(respuesta.cookies[settings.SESSION_COOKIE_NAME]['max-age']), 86400)
        self.assertFalse(self.client.session['jornada_offline_autorizada'])
        self.assertFalse(self.client.session.get_expire_at_browser_close())

    def test_estado_solo_expone_la_propia_identidad_y_destino_por_rol(self):
        destinos = {'Temporero/a': '/', 'Planillera/o': '/planillera/',
                    'Jefe/a de Cuadrilla': '/jefe-cuadrilla/', 'Recursos Humanos': '/recursos-humanos/', 'Admin': '/'}
        for cargo, destino in destinos.items():
            self.client.logout()
            self.assertEqual(self.entrar(cargo).url, destino)
            respuesta = self.client.get(reverse('sesion_estado'))
            self.assertEqual(respuesta.json(), {'autenticado': True,
                'cuenta': str(self.cuentas[cargo].pk), 'destino': destino})
            self.assertIn('no-store', respuesta['Cache-Control'])
            self.assertFalse(respuesta.cookies)

    def test_consultar_estado_no_renueva_caducidad_ni_sesion(self):
        self.entrar(recordar=True)
        antes = Session.objects.get(session_key=self.client.session.session_key)
        self.client.get(reverse('sesion_estado'))
        despues = Session.objects.get(pk=antes.pk)
        self.assertEqual((antes.expire_date, antes.session_data), (despues.expire_date, despues.session_data))

    def test_sesion_caducada_no_devuelve_pagina_privada(self):
        self.entrar()
        Session.objects.filter(session_key=self.client.session.session_key).update(expire_date=timezone.now()-timedelta(seconds=1))
        respuesta = self.client.get(reverse('sesion_estado'))
        self.assertEqual((respuesta.status_code, respuesta.json()), (401, {'autenticado': False}))
        for ruta in ('/', '/mi-qr/', '/historial/', '/planillera/'):
            respuesta = self.client.get(ruta)
            self.assertEqual(respuesta.status_code, 302)
            self.assertTrue(respuesta.url.startswith(reverse('login')))

    def test_logout_requiere_post_csrf_y_termina_sesion(self):
        self.entrar()
        self.assertEqual(self.client.get(reverse('logout')).status_code, 405)
        seguro = Client(enforce_csrf_checks=True)
        seguro.force_login(self.cuentas['Temporero/a'])
        self.assertEqual(seguro.post(reverse('logout')).status_code, 403)
        self.assertEqual(self.client.post(reverse('logout')).status_code, 302)
        self.assertEqual(self.client.get(reverse('sesion_estado')).status_code, 401)

    def test_otro_proyecto_con_sessionid_y_csrftoken_no_cambia_cuenta(self):
        self.entrar()
        self.client.cookies['sessionid'] = 'sesion-de-otro-proyecto'
        self.client.cookies['csrftoken'] = 'csrf-de-otro-proyecto'
        self.assertEqual(self.client.get(reverse('sesion_estado')).json()['cuenta'], str(self.cuentas['Temporero/a'].pk))
        self.assertContains(self.client.get(reverse('inicio')), 'sesion.js?v=sesion-4')

    def test_cambio_de_cuenta_se_refleja_en_estado_sin_usar_id_enviado(self):
        self.entrar()
        self.client.post(reverse('logout'))
        self.entrar('Planillera/o')
        respuesta = self.client.get(reverse('sesion_estado') + '?cuenta=' + str(self.cuentas['Temporero/a'].pk))
        self.assertEqual(respuesta.json()['cuenta'], str(self.cuentas['Planillera/o'].pk))

    def test_next_del_temporero_conserva_historial_y_qr_pero_no_otro_panel(self):
        for destino in ('/historial/?mes=2026-11', '/mi-qr/'):
            self.client.logout()
            self.assertEqual(self.entrar(next=destino).url, destino)
        self.client.logout()
        self.assertEqual(self.entrar(next='/planillera/').url, '/')

    def test_middleware_impide_cache_privado_sin_cambiar_carcasa_publica(self):
        fabrica = RequestFactory()
        for ruta, contenido in (('/cuarteles/', 'no-store'), ('/pwa/entregas/', 'public')):
            peticion = fabrica.get(ruta)
            peticion.user = self.cuentas['Admin']
            original = HttpResponse('Contenido ficticio', content_type='text/html')
            original['Cache-Control'] = 'public'
            respuesta = RespuestaPrivadaMiddleware(lambda request: original)(peticion)
            self.assertIn(contenido, respuesta['Cache-Control'])

    def test_estado_no_acepta_escrituras(self):
        self.assertEqual(self.client.post(reverse('sesion_estado')).status_code, 405)

    def test_cuenta_sin_perfil_no_muestra_un_temporero_o_qr_incompleto(self):
        usuario = User.objects.create_user(username='sin-perfil-ficticio')
        self.client.force_login(usuario)
        respuesta = self.client.get(reverse('inicio'))
        self.assertContains(respuesta, 'Necesitamos revisar tu cuenta')
        self.assertNotContains(respuesta, 'id="miCodigoQR"')
        Trabajador.objects.create(rut='99999999-9', usuario=usuario, cargo='Cargo no reconocido')
        self.assertContains(self.client.get(reverse('inicio')), 'Necesitamos revisar tu cuenta')
