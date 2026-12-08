from .apoyo_administrador import administrador_ficticio
"""Navegación de cuenta con SQLite aislado; no altera autenticación ni datos reales."""
from html.parser import HTMLParser
import re

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse

from ..models import Cuartel, Huerto, Predio, Trabajador


class ElementosOpciones(HTMLParser):
    def __init__(self, contenido):
        super().__init__()
        self.ids = []
        self.botones = []
        self.formularios = []
        self.pila = []
        self.formulario = None
        self.feed(contenido)

    def handle_starttag(self, tag, attrs):
        atributos = dict(attrs)
        if 'id' in atributos:
            self.ids.append(atributos['id'])
        if tag == 'button':
            self.botones.append(atributos)
        if tag == 'form':
            self.formulario = dict(atributos, padres=[a.get('id') for t, a in self.pila],
                                  en_nav=any(t == 'nav' for t, a in self.pila), csrf=False)
            self.formularios.append(self.formulario)
        if tag == 'input' and atributos.get('name') == 'csrfmiddlewaretoken' and self.formulario is not None:
            self.formulario['csrf'] = bool(atributos.get('value'))
        if tag not in ('input', 'link', 'meta', 'img', 'br', 'hr'):
            self.pila.append((tag, atributos))

    def handle_endtag(self, tag):
        if tag == 'form':
            self.formulario = None
        for i in range(len(self.pila) - 1, -1, -1):
            if self.pila[i][0] == tag:
                self.pila = self.pila[:i]
                break


class OpcionesUsuarioTests(TestCase):
    def setUp(self):
        predio = Predio.objects.create(nombre='Solo pruebas', ubicacion='Ficticia')
        huerto = Huerto.objects.create(nombre='Solo pruebas', predio=predio, tipo_unidad='CAPACHO', tarifa_pago=600)
        cuartel = Cuartel.objects.create(nombre='Solo pruebas', huerto=huerto, hectareas=1)
        self.usuarios = {}
        for indice, (rol, cargo) in enumerate((('rrhh', 'Recursos Humanos'), ('jefe', 'Jefe/a de Cuadrilla'),
                ('planillera', 'Planillera/o'), ('temporero', 'Temporero/a')), 1):
            usuario = User.objects.create_user(username='opciones-' + rol, first_name='Persona ficticia')
            Trabajador.objects.create(rut=str(10000000 + indice) + '-1', usuario=usuario, cargo=cargo,
                                      cuartel_asignado=cuartel if rol == 'temporero' else None)
            self.usuarios[rol] = usuario
        self.admin = User.objects.create_user(username='admin-opciones', is_staff=True)
        administrador_ficticio(self.admin)
        self.rutas = {'rrhh': reverse('recursos_humanos'), 'jefe': reverse('jefe_cuadrilla'),
                      'planillera': reverse('planillera'), 'temporero': reverse('inicio')}

    def abrir(self, rol):
        self.client.force_login(self.usuarios[rol])
        respuesta = self.client.get(self.rutas[rol])
        self.assertEqual(respuesta.status_code, 200)
        return respuesta, ElementosOpciones(respuesta.content.decode())

    def test_cuatro_roles_tienen_tuerquita_y_un_solo_cierre_post_csrf_fuera_de_navbar(self):
        for rol in self.rutas:
            with self.subTest(rol=rol):
                respuesta, pagina = self.abrir(rol)
                menu = 'menuPlanillera' if rol == 'planillera' else 'menuCuenta'
                self.assertEqual(pagina.ids.count(menu), 1)
                botones = [b for b in pagina.botones if 'boton-configuracion' in b.get('class', '').split()]
                self.assertEqual(len(botones), 2)  # Un botón por encabezado, visible según el ancho.
                self.assertTrue(all(b.get('aria-controls') == menu and b.get('data-bs-target') == '#' + menu for b in botones))
                self.assertContains(respuesta, '<i class="bi bi-gear" aria-hidden="true"></i>', count=2)
                salidas = [f for f in pagina.formularios if f.get('action') == reverse('logout')]
                self.assertEqual(len(salidas), 1)
                self.assertEqual(salidas[0]['method'], 'post')
                self.assertTrue(salidas[0]['csrf'])
                self.assertFalse(salidas[0]['en_nav'])
                self.assertIn(menu, salidas[0]['padres'])
                self.assertNotIn('menuMovil', pagina.ids)

    def test_menu_rrhh_y_jefe_muestran_solo_sus_enlaces_existentes(self):
        for rol, esperados, ausentes in (
            ('rrhh', ('Personal y Trabajadores', 'Invitaciones'), ('Sincronizar pendientes', 'Mis Cuadrillas')),
            ('jefe', ('Mis Cuadrillas',), ('Invitaciones', 'Sincronizar pendientes', 'Asistencia')),
            ('temporero', (), ('Invitaciones', 'Sincronizar pendientes', 'Mis Cuadrillas')),
        ):
            with self.subTest(rol=rol):
                respuesta, _ = self.abrir(rol)
                menu = respuesta.content.decode().split('id="menuCuenta"', 1)[1].split('<!--', 1)[0]
                for texto in esperados:
                    self.assertIn(texto, menu)
                for texto in ausentes:
                    self.assertNotIn(texto, menu)

    def test_planillera_conserva_jornada_respaldo_recuperacion_y_pendientes(self):
        respuesta, pagina = self.abrir('planillera')
        for identificador in ('sincronizarEntregas', 'respaldarPendientes', 'recuperacionJornada',
                'prepararJornada', 'diagnosticoSincronizacion', 'listaPendientes', 'contadorPendientes'):
            self.assertEqual(pagina.ids.count(identificador), 1)
        self.assertNotIn('menuCuenta', pagina.ids)
        self.assertContains(respuesta, 'Actualizar datos')

    def test_planillera_en_otra_pagina_tiene_destino_existente_y_vuelve_a_jornada(self):
        self.client.force_login(self.usuarios['planillera'])
        respuesta = self.client.get(reverse('trabajador_qr', args=[self.usuarios['planillera'].trabajador.qr_uuid]))
        self.assertEqual(respuesta.status_code, 200)
        pagina = ElementosOpciones(respuesta.content.decode())
        self.assertEqual(pagina.ids.count('menuCuenta'), 1)
        self.assertNotIn('menuPlanillera', pagina.ids)
        self.assertContains(respuesta, 'Volver a mi jornada')

    def test_publica_offline_conserva_menu_jornada_sin_logout_ni_datos_de_cuenta(self):
        self.client.force_login(self.usuarios['planillera'])
        respuesta = self.client.get(reverse('offline_pantalla'))
        pagina = ElementosOpciones(respuesta.content.decode())
        self.assertEqual(pagina.ids.count('menuPlanillera'), 1)
        self.assertFalse([f for f in pagina.formularios if f.get('action') == reverse('logout')])
        self.assertNotIn('menuCuenta', pagina.ids)
        self.assertNotContains(respuesta, self.usuarios['planillera'].username)

    def test_administrador_conserva_sidebar_hamburguesa_y_cierres_existentes(self):
        self.client.force_login(self.admin)
        respuesta = self.client.get(reverse('inicio'))
        pagina = ElementosOpciones(respuesta.content.decode())
        self.assertContains(respuesta, 'Navegación administrativa')
        self.assertContains(respuesta, 'class="navbar-toggler"')
        self.assertEqual(pagina.ids.count('menuMovil'), 1)
        self.assertEqual(pagina.ids.count('menuCuenta'), 1)
        self.assertNotIn('menuPlanillera', pagina.ids)
        botones = [b for b in pagina.botones if 'boton-configuracion' in b.get('class', '').split()]
        self.assertEqual(len(botones), 2)  # Mi perfil, un acceso por tamaño.
        self.assertTrue(all(b.get('data-bs-target') == '#menuCuenta' for b in botones))
        self.assertContains(respuesta, 'href="' + reverse('mi_perfil') + '"', count=1)
        salidas = [f for f in pagina.formularios if f.get('action') == reverse('logout')]
        self.assertEqual(len([f for f in salidas if f['en_nav']]), 2)  # Cierres previos intactos.
        self.assertEqual(len(salidas), 3)  # Más el menú de configuración.
        self.assertTrue(all(f['method'] == 'post' and f['csrf'] for f in salidas))

    def test_cierre_csrf_obligatorio_y_sesion_termina_sin_cambiar_cuentas(self):
        cliente = Client(enforce_csrf_checks=True)
        usuario = self.usuarios['rrhh']
        cliente.force_login(usuario)
        antes = list(User.objects.order_by('pk').values())
        respuesta = cliente.get(reverse('recursos_humanos'))
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', respuesta.content.decode()).group(1)
        self.assertEqual(cliente.post(reverse('logout')).status_code, 403)
        self.assertIn('_auth_user_id', cliente.session)
        self.assertEqual(cliente.post(reverse('logout'), {'csrfmiddlewaretoken': token}).status_code, 302)
        self.assertNotIn('_auth_user_id', cliente.session)
        self.assertEqual(list(User.objects.order_by('pk').values()), antes)
