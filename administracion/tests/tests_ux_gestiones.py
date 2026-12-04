from .apoyo_administrador import administrador_ficticio
"""Rendimiento de formularios y confirmaciones con SQLite aislado y datos ficticios."""
from time import perf_counter
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection, DatabaseError
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from ..models import Cuartel, Cuadrilla, Huerto, Predio, RegistroCosecha, Tarifa, Trabajador


class UXGestionesTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username='admin-ux', is_staff=True)
        administrador_ficticio(self.admin)
        self.predio = Predio.objects.create(nombre='Predio ficticio', ubicacion='Solo pruebas')
        self.huerto = Huerto.objects.create(nombre='Huerto ficticio', predio=self.predio, tipo_unidad='BIN')
        self.cuartel = Cuartel.objects.create(nombre='Cuartel ficticio', huerto=self.huerto, hectareas=1)
        self.planillera = User.objects.create_user(username='planillera-ux', first_name='Planillera ficticia')
        Trabajador.objects.create(rut='11111111-1', usuario=self.planillera, cargo='Planillera/o')
        self.cuadrilla = Cuadrilla.objects.create(nombre='Cuadrilla ficticia', cuartel=self.cuartel,
                                                  planillera=self.planillera, modalidad_pago='INDIVIDUAL')
        self.client.force_login(self.admin)

    def test_formulario_edicion_consultas_acotadas_y_sin_join(self):
        url = reverse('editar_cuadrilla', args=[self.cuadrilla.pk])

        def medir():
            inicio = perf_counter()
            with CaptureQueriesContext(connection) as consultas:
                respuesta = self.client.get(url, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
            self.assertEqual(respuesta.status_code, 200)
            self.assertIn('no-store', respuesta['Cache-Control'])
            self.assertContains(respuesta, 'formEditarCuadrilla')
            self.assertTrue(all(' JOIN ' not in c['sql'].upper() for c in consultas))
            return len(consultas), (perf_counter() - inicio) * 1000

        pequenas, ms_pequenas = medir()
        for i in range(20):
            cuartel = Cuartel.objects.create(nombre='Cuartel extra ' + str(i), huerto=self.huerto, hectareas=1)
            persona = User.objects.create_user(username='extra-ux-' + str(i), first_name='Trabajador ' + str(i))
            Trabajador.objects.create(rut=str(20000000 + i) + '-1', usuario=persona, cargo='Temporero/a', cuartel_asignado=cuartel)
        grandes, ms_grandes = medir()
        print(f'Edición ficticia: {pequenas} consultas/{ms_pequenas:.1f} ms; con 20 trabajadores y cuarteles más: {grandes} consultas/{ms_grandes:.1f} ms.')
        self.assertLessEqual(grandes, pequenas + 6, 'No repetir consultas por trabajador o cuartel al renderizar.')

    def test_edicion_siempre_obtiene_datos_actuales_sin_cache_de_otro_get(self):
        url = reverse('editar_cuadrilla', args=[self.cuadrilla.pk])
        self.client.get(url, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        Cuadrilla.objects.filter(pk=self.cuadrilla.pk).update(nombre='Nombre actualizado por otro administrador')
        respuesta = self.client.get(url, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertContains(respuesta, 'Nombre actualizado por otro administrador')
        self.assertIn('no-store', respuesta['Cache-Control'])

    def test_eliminar_huerto_vacio_json_confirma_identidad_y_conserva_otros(self):
        vacio = Huerto.objects.create(nombre='Vacío ficticio', predio=self.predio)
        identificador = str(vacio.pk)
        anteriores = list(Huerto.objects.exclude(pk=vacio.pk).values())
        respuesta = self.client.post(reverse('eliminar_huerto', args=[vacio.pk]), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json(), {'ok': True, 'eliminado_id': identificador, 'mensaje': 'Huerto eliminado.'})
        self.assertFalse(Huerto.objects.filter(pk=vacio.pk).exists())
        self.assertEqual(anteriores, list(Huerto.objects.values()))
        # Repetir la petición no declara un segundo éxito ni afecta otra ubicación.
        self.assertEqual(self.client.post(reverse('eliminar_huerto', args=[vacio.pk]), HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 404)

    def test_dependencias_rechazan_json_y_conservan_cosecha_tarifa_y_uuid(self):
        trabajador = Trabajador.objects.create(rut='22222222-2', usuario=self.admin,
                                                cargo='Temporero/a', cuartel_asignado=self.cuartel)
        tarifa = Tarifa.objects.create(nombre='Tarifa histórica ficticia', precio=12000, tipo_unidad='bin')
        registro = RegistroCosecha.objects.create(trabajador=trabajador, cuartel=self.cuartel, tarifa=tarifa,
                                                  cantidad=1, unidad_aplicada='BIN', tarifa_aplicada=12000)
        antes = list(RegistroCosecha.objects.values())
        respuesta = self.client.post(reverse('eliminar_huerto', args=[self.huerto.pk]), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(respuesta.status_code, 409)
        self.assertFalse(respuesta.json()['ok'])
        self.assertIn('No se puede eliminar', respuesta.json()['mensaje'])
        self.assertNotIn('eliminado_id', respuesta.json())
        self.assertTrue(Huerto.objects.filter(pk=self.huerto.pk).exists())
        self.assertEqual(antes, list(RegistroCosecha.objects.values()))
        registro.refresh_from_db(); tarifa.refresh_from_db()
        self.assertEqual((registro.tarifa_aplicada, tarifa.precio), (12000, 12000))

    def test_fallo_db_no_muestra_exito_ni_detalles_internos(self):
        with patch('administracion.views.eliminar_geografico', side_effect=DatabaseError('detalle interno ficticio')):
            respuesta = self.client.post(reverse('eliminar_huerto', args=[self.huerto.pk]), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(respuesta.status_code, 503)
        self.assertFalse(respuesta.json()['ok'])
        self.assertNotContains(respuesta, 'detalle interno ficticio', status_code=503)
        self.assertTrue(Huerto.objects.filter(pk=self.huerto.pk).exists())

    def test_no_confirma_si_la_escritura_no_elimino_el_huerto(self):
        with patch('administracion.views.eliminar_geografico'):
            respuesta = self.client.post(reverse('eliminar_huerto', args=[self.huerto.pk]), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(respuesta.status_code, 503)
        self.assertFalse(respuesta.json()['ok'])
        self.assertIn('No se pudo confirmar', respuesta.json()['mensaje'])

    def test_json_conserva_post_csrf_y_permisos_del_servidor(self):
        url = reverse('eliminar_huerto', args=[self.huerto.pk])
        self.assertEqual(self.client.get(url, HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 405)
        cliente = Client(enforce_csrf_checks=True); cliente.force_login(self.admin)
        self.assertEqual(cliente.post(url, HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 403)
        pagina = cliente.get(reverse('huertos'))
        import re
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', pagina.content.decode()).group(1)
        self.assertEqual(cliente.post(url, {'csrfmiddlewaretoken': token}, HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 409)
        for i, cargo in enumerate(('Recursos Humanos', 'Planillera/o', 'Jefe/a de Cuadrilla', 'Temporero/a')):
            usuario = User.objects.create_user(username='sin-admin-ux-' + str(i))
            Trabajador.objects.create(rut=str(30000000 + i) + '-1', usuario=usuario, cargo=cargo)
            self.client.force_login(usuario)
            with patch('administracion.views.eliminar_geografico') as eliminar:
                self.assertEqual(self.client.post(url, HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 302)
                eliminar.assert_not_called()
        self.assertTrue(Huerto.objects.filter(pk=self.huerto.pk).exists())

    def test_solo_huertos_activan_el_piloto_y_otras_gestiones_conservan_redirect(self):
        pagina = self.client.get(reverse('huertos'))
        self.assertContains(pagina, 'data-eliminacion-ajax')
        for ruta in ('predios', 'cuarteles', 'trabajadores'):
            self.assertNotContains(self.client.get(reverse(ruta)), 'data-eliminacion-ajax')
        respuesta = self.client.post(reverse('eliminar_huerto', args=[self.huerto.pk]))
        self.assertRedirects(respuesta, reverse('huertos'))
