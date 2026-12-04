"""Consultas y telemetría sin datos privados: SQLite aislado y cuentas ficticias."""
from collections import Counter
import re

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import connection
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from ..sesion_views import RespuestaPrivadaMiddleware
from . import tests_rendimiento_paneles as rendimiento


class NavegacionLecturasTests(TestCase):
    def setUp(self):
        rendimiento.RendimientoPanelesTests.setUp(self)
        self.client.force_login(self.admin)

    def medir_tablas(self, nombre):
        with CaptureQueriesContext(connection) as consultas:
            respuesta = self.client.get(reverse(nombre))
        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(all(q['sql'].lstrip().upper().startswith('SELECT') for q in consultas))
        tablas = Counter()
        for consulta in consultas:
            tabla = re.search(r'FROM\s+"([^"]+)"', consulta['sql'], re.I)
            if tabla:
                tablas[tabla.group(1)] += 1
            self.assertNotIn(' JOIN ', consulta['sql'].upper())
        return respuesta, tablas

    def test_cuarteles_comparten_huertos_y_predios_con_selectores(self):
        respuesta, tablas = self.medir_tablas('cuarteles')
        for tabla in ('administracion_cuartel', 'administracion_huerto', 'administracion_predio'):
            self.assertEqual(tablas[tabla], 1)
        huertos = {h.pk: h for h in respuesta.context['lista_huertos']}
        for cuartel in respuesta.context['lista_cuarteles']:
            self.assertIs(cuartel.huerto, huertos[cuartel.huerto_id])

    def test_personal_reutiliza_catalogo_del_formulario_sin_alterar_validacion(self):
        respuesta, tablas = self.medir_tablas('trabajadores')
        lista = respuesta.context['lista_cuarteles']
        campo = respuesta.context['formulario_alta'].fields['cuartel_id']
        with self.assertNumQueries(0):
            self.assertEqual([c.pk for c in campo.queryset], [c.pk for c in lista])
        # El campo sigue siendo ModelChoiceField: su clean consulta y valida una PK.
        with self.assertRaises(ValidationError):
            campo.clean('no-es-una-clave')
        self.assertLessEqual(tablas['administracion_cuartel'], 4)

    def test_cuadrillas_reutilizan_geografia_precargada(self):
        respuesta, tablas = self.medir_tablas('cuadrillas')
        formulario = respuesta.context['formulario']
        catalogo = {c.pk: c for c in formulario.fields['cuartel'].queryset}
        self.assertEqual(tablas['administracion_predio'], 1)
        for fila in respuesta.context['filas_cuadrillas']:
            self.assertIs(fila['cuadrilla'].cuartel, catalogo[fila['cuadrilla'].cuartel_id])

    @override_settings(DEBUG=True)
    def test_cabecera_solo_agregada_sin_identidad_o_sql(self):
        peticion = RequestFactory().get('/sesion/estado/')
        peticion.user = self.admin
        def vista(request):
            self.assertTrue(User.objects.filter(pk=self.admin.pk).exists())
            return HttpResponse('prueba', content_type='application/json')
        respuesta = RespuestaPrivadaMiddleware(vista)(peticion)
        self.assertRegex(respuesta['Server-Timing'], r'^app;dur=\d+\.\d+,orm;desc="1 consultas"$')
        self.assertNotIn(self.admin.username, respuesta['Server-Timing'])
        self.assertIn('no-store', respuesta['Cache-Control'])

    @override_settings(DEBUG=False)
    def test_sin_metricas_con_debug_desactivado(self):
        peticion = RequestFactory().get('/')
        peticion.user = self.admin
        respuesta = RespuestaPrivadaMiddleware(lambda r: HttpResponse('prueba'))(peticion)
        self.assertNotIn('Server-Timing', respuesta)
