from .apoyo_administrador import administrador_ficticio
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from ..models import Trabajador


class LoginRolesTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username='admin-local', password='Clave-local-2026!', is_staff=True)
        administrador_ficticio(self.admin)
        self.plan = User.objects.create_user(username='plan-local', password='Clave-local-2026!')
        Trabajador.objects.create(rut='11111111-1', usuario=self.plan, cargo='Planillera/o')
        self.worker = User.objects.create_user(username='worker-local', password='Clave-local-2026!')
        Trabajador.objects.create(rut='22222222-2', usuario=self.worker, cargo='Temporero/a')

    def entrar(self, usuario, siguiente='', **opciones):
        self.client.logout()
        return self.client.post(reverse('login'), {'username': usuario.username, 'password': 'Clave-local-2026!', 'next': siguiente}, **opciones)

    def test_admin_despues_de_planillera_sin_sesion(self):
        respuesta = self.client.get(reverse('planillera'))
        self.assertEqual(respuesta.status_code, 302)
        respuesta = self.client.post(respuesta.url, {'username': self.admin.username, 'password': 'Clave-local-2026!'}, follow=True)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.redirect_chain[-1][0], reverse('inicio'))
        self.assertContains(respuesta, 'Panel de Control Principal')

    def test_next_autorizado_se_conserva_con_consulta(self):
        for usuario, destino in ((self.admin, '/cuadrillas/?modo=lista'), (self.plan, '/planillera/?pestana=cuadrillas'), (self.worker, '/')):
            self.assertEqual(self.entrar(usuario, destino).url, destino)

    def test_rol_incorrecto_va_a_su_panel(self):
        for usuario, destino, esperado in ((self.admin, '/planillera/', '/'), (self.plan, '/cuadrillas/', '/planillera/'), (self.worker, '/planillera/', '/'), (self.worker, '/cuadrillas/', '/')):
            self.assertEqual(self.entrar(usuario, destino).url, esperado)

    def test_destinos_externos_y_esquemas_inseguros_se_ignoran(self):
        for destino in ('https://externo.invalid/', '//externo.invalid/', 'javascript:alert(1)', 'http://testserver.evil.invalid/', '/ruta-inexistente/'):
            with self.subTest(destino=destino): self.assertEqual(self.entrar(self.plan, destino).url, '/planillera/')

    def test_login_logout_y_operaciones_post_no_son_destinos(self):
        for destino in ('/accounts/login/', '/accounts/logout/', '/predios/eliminar/1/', '/api/buscar-trabajador/11111111-1/'):
            self.assertEqual(self.entrar(self.admin, destino).url, '/')

    def test_sesion_existente_no_crea_bucle(self):
        self.client.force_login(self.plan)
        respuesta = self.client.get(reverse('login') + '?next=/accounts/login/', follow=True)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(len(respuesta.redirect_chain), 1)
        self.assertEqual(respuesta.redirect_chain[0][0], '/planillera/')

    def test_temporero_recuerda_sesion_sin_preparar_datos_ajenos(self):
        self.client.post(reverse('login'), {'username': self.worker.username, 'password': 'Clave-local-2026!',
                                          'mantener_sesion': 'on', 'preparar_jornada': 'on'})
        self.assertFalse(self.client.session['preparar_jornada'])
        self.assertFalse(self.client.session.get_expire_at_browser_close())
        self.assertTrue(86398 <= self.client.session.get_expiry_age() <= 86400)
        self.assertEqual(self.client.post('/planillera/offline/preparar/').status_code, 403)
        self.client.post(reverse('logout'))
        self.assertEqual(self.client.get('/mi-qr/datos/').status_code, 401)

    def test_sin_recordar_sesion_cierra_con_navegador(self):
        self.entrar(self.worker)
        self.assertTrue(self.client.session.get_expire_at_browser_close())

    def test_login_muestra_una_sola_casilla_para_recordar(self):
        respuesta = self.client.get(reverse('login'))
        self.assertContains(respuesta, 'type="checkbox"', count=1)
        self.assertContains(respuesta, 'Mantener mi sesión iniciada (24 horas)')
        self.assertNotContains(respuesta, 'name="preparar_jornada"')
        self.assertNotContains(respuesta, 'Para Planillera/o también prepara')

    def test_casilla_unica_prepara_solo_planillera_autenticada(self):
        jefe = User.objects.create_user(username='jefe-local', password='Clave-local-2026!')
        Trabajador.objects.create(rut='33333333-3', usuario=jefe, cargo='Jefe/a de Cuadrilla')
        rrhh = User.objects.create_user(username='rrhh-local', password='Clave-local-2026!')
        Trabajador.objects.create(rut='44444444-4', usuario=rrhh, cargo='Recursos Humanos')
        for usuario in (self.plan, self.worker, jefe, rrhh, self.admin):
            with self.subTest(usuario=usuario.username):
                self.client.logout()
                respuesta = self.client.post(reverse('login'), {'username': usuario.username,
                    'password': 'Clave-local-2026!', 'mantener_sesion': 'on'})
                self.assertEqual(respuesta.status_code, 302)
                self.assertEqual(self.client.session['preparar_jornada'], usuario == self.plan)
                self.assertFalse(self.client.session.get_expire_at_browser_close())
                self.assertTrue(86398 <= self.client.session.get_expiry_age() <= 86400)
                if usuario != self.plan:
                    self.assertEqual(self.client.post('/planillera/offline/preparar/').status_code, 403)
        # Un administrador con perfil de planillera conserva su panel y no prepara datos.
        self.plan.is_staff = True
        self.plan.save()
        administrador_ficticio(self.plan)
        self.client.logout()
        self.client.post(reverse('login'), {'username': self.plan.username,
            'password': 'Clave-local-2026!', 'mantener_sesion': 'on'})
        self.assertFalse(self.client.session['preparar_jornada'])

    def test_sin_casilla_y_login_fallido_no_preparan_jornada(self):
        self.entrar(self.plan)
        self.assertFalse(self.client.session['preparar_jornada'])
        self.assertTrue(self.client.session.get_expire_at_browser_close())
        self.client.logout()
        respuesta = self.client.post(reverse('login'), {'username': self.plan.username,
            'password': 'incorrecta', 'mantener_sesion': 'on'})
        self.assertEqual(respuesta.status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertFalse(self.client.session.get('preparar_jornada', False))

    def test_qr_propio_permanente_y_sin_datos_de_otros(self):
        self.client.force_login(self.worker)
        esperado = str(self.worker.trabajador.qr_uuid)
        for _ in range(2):
            respuesta = self.client.get('/mi-qr/datos/?identificador=' + str(self.plan.trabajador.qr_uuid))
            self.assertEqual(set(respuesta.json()), {'qr', 'hasta'})
            self.assertEqual(respuesta.json()['qr'], esperado)
            self.assertIn('no-store', respuesta['Cache-Control'])
        self.assertContains(self.client.get('/'), 'id="miCodigoQR"')
        self.assertContains(self.client.get('/mi-qr/'), 'max-width:320px')
        self.client.force_login(self.plan)
        self.assertEqual(self.client.get('/mi-qr/datos/').status_code, 403)

    def test_staff_sin_grupo_conserva_su_rol_planillera(self):
        self.plan.is_staff = True
        self.plan.save()
        respuesta = self.entrar(self.plan, '/planillera/', follow=True)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.redirect_chain[-1][0], reverse('planillera'))
        self.assertNotContains(respuesta, 'Panel de Control Principal')

    def test_permisos_directos_se_mantienen(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('planillera')).status_code, 403)
        self.client.force_login(self.plan)
        self.assertEqual(self.client.get(reverse('cuadrillas')).status_code, 403)

    def test_login_conserva_csrf_y_rechaza_cuentas_inactivas(self):
        from django.test import Client
        seguro = Client(enforce_csrf_checks=True)
        datos = {'username': self.admin.username, 'password': 'Clave-local-2026!', 'next': '/planillera/'}
        self.assertEqual(seguro.post(reverse('login'), datos).status_code, 403)
        seguro.get(reverse('login'))
        datos['csrfmiddlewaretoken'] = seguro.cookies['csrftoken'].value
        self.assertEqual(seguro.post(reverse('login'), datos).url, '/')
        self.admin.is_active = False
        self.admin.save()
        self.assertEqual(self.entrar(self.admin).status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_formulario_de_otra_pestana_rechaza_csrf_viejo_y_acepta_uno_actual(self):
        from django.test import Client
        from django.middleware.csrf import _get_new_csrf_token
        cliente = Client(enforce_csrf_checks=True)
        cliente.get(reverse('login'))
        viejo = cliente.cookies['csrftoken'].value
        # Simular la rotación de cookie causada por iniciar sesión en otra pestaña.
        cliente.cookies['csrftoken'] = _get_new_csrf_token()
        datos = {'username': self.admin.username, 'password': 'Clave-local-2026!', 'csrfmiddlewaretoken': viejo}
        self.assertEqual(cliente.post(reverse('login'), datos).status_code, 403)
        cliente.get(reverse('login'))
        datos['csrfmiddlewaretoken'] = cliente.cookies['csrftoken'].value
        self.assertEqual(cliente.post(reverse('login'), datos).url, '/')
