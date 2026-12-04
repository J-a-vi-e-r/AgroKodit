from html.parser import HTMLParser
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth.models import AnonymousUser, User
from django.conf import settings
from django.middleware.csrf import get_token
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase
from django.views.decorators.csrf import csrf_protect

from .. import views
from .apoyo_administrador import administrador_ficticio


class FormulariosParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.actual = None
        self.formularios = {}
        self.botones = []
        self.anidados = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'form':
            self.anidados |= self.actual is not None
            self.actual = attrs
            self.actual['csrf'] = False
            self.formularios[attrs.get('id', attrs.get('action'))] = self.actual
        elif tag == 'input' and self.actual is not None:
            if attrs.get('name') == 'csrfmiddlewaretoken':
                self.actual['csrf'] = bool(attrs.get('value'))
        elif tag == 'button' and attrs.get('form', '').startswith('eliminar-'):
            self.botones.append(attrs)

    def handle_endtag(self, tag):
        if tag == 'form':
            self.actual = None


class SeguridadEliminacionesTests(TestCase):
    # La autorización usa pertenencia real en SQLite aislado; los borrados siguen siendo mocks.
    def setUp(self):
        self.admin = administrador_ficticio(User.objects.create_user(
            username='admin-eliminaciones-ficticio', first_name='Prueba'))

    casos = (
        ('predio', 'Predio', 'predios', {'predio_id': 1}),
        ('huerto', 'Huerto', 'huertos', {'huerto_id': 1}),
        ('cuartel', 'Cuartel', 'cuarteles', {'cuartel_id': 1}),
    )

    def solicitud(self, metodo, usuario, token=True):
        request = getattr(RequestFactory(), metodo)('/eliminar/')
        request.user = usuario
        if metodo == 'post' and token:
            datos = request.POST.copy()
            datos['csrfmiddlewaretoken'] = get_token(request)
            request.COOKIES[settings.CSRF_COOKIE_NAME] = request.META['CSRF_COOKIE']
            request.POST = datos
        return request

    def test_get_no_elimina(self):
        for nombre, modelo, _, argumentos in self.casos:
            with self.subTest(nombre=nombre), patch.object(getattr(views, modelo).objects, 'get') as obtener:
                request = self.solicitud('get', self.admin)
                response = getattr(views, 'eliminar_' + nombre)(request, **argumentos)
                self.assertEqual(response.status_code, 405)
                obtener.assert_not_called()

    def test_solo_administradores(self):
        for nombre, modelo, _, argumentos in self.casos:
            for usuario in (AnonymousUser(), SimpleNamespace(is_authenticated=True, is_staff=False)):
                with self.subTest(nombre=nombre, usuario=usuario), patch.object(getattr(views, modelo).objects, 'get') as obtener:
                    request = self.solicitud('post', usuario)
                    response = getattr(views, 'eliminar_' + nombre)(request, **argumentos)
                    self.assertEqual(response.status_code, 302)
                    obtener.assert_not_called()

    def test_post_sin_csrf_no_elimina(self):
        for nombre, modelo, _, argumentos in self.casos:
            with self.subTest(nombre=nombre), patch.object(getattr(views, modelo).objects, 'get') as obtener:
                request = self.solicitud('post', self.admin, token=False)
                response = csrf_protect(getattr(views, 'eliminar_' + nombre))(request, **argumentos)
                self.assertEqual(response.status_code, 403)
                obtener.assert_not_called()

    def test_post_autorizado_con_csrf(self):
        for nombre, modelo, destino, argumentos in self.casos:
            registro = Mock()
            with self.subTest(nombre=nombre), patch.object(views, 'obtener_geografico', return_value=registro), patch.object(views, 'eliminar_geografico') as eliminar:
                request = self.solicitud('post', self.admin)
                response = csrf_protect(getattr(views, 'eliminar_' + nombre))(request, **argumentos)
                self.assertRedirects(response, '/' + destino + '/', fetch_redirect_response=False)
                eliminar.assert_called_once_with(usuario=request.user, objeto=registro)
                registro.delete.assert_not_called()
                if nombre == 'trabajador':
                    registro.usuario.delete.assert_called_once_with()

    def test_botones_con_formulario_csrf_y_confirmacion(self):
        usuario = self.admin
        registro = SimpleNamespace(id=1, rut='11111111-1', nombre='Prueba', usuario=usuario)
        request = self.solicitud('get', usuario)
        for _, _, destino, _ in self.casos:
            with self.subTest(pantalla=destino):
                html = render_to_string('administracion/' + destino + '.html', {'user': usuario, 'lista_' + destino: [registro]}, request=request)
                parser = FormulariosParser()
                parser.feed(html)
                self.assertFalse(parser.anidados)
                self.assertEqual(len(parser.botones), 1)
                boton = parser.botones[0]
                formulario = parser.formularios[boton['form']]
                self.assertEqual(formulario['method'].lower(), 'post')
                self.assertTrue(formulario['csrf'])
                self.assertIn('data-confirmar-eliminacion', formulario)
                self.assertTrue(formulario['data-nombre'])
                self.assertNotIn('onsubmit', formulario)
                self.assertEqual(html.count('id="modalConfirmarEliminacion"'), 1)
                self.assertIn('id="confirmarEliminacion"', html)
                self.assertIn('confirmar_eliminacion.js', html)
                self.assertIn('/eliminar/', formulario['action'])
                self.assertEqual(boton['type'], 'submit')
                self.assertIn('formnovalidate', boton)
