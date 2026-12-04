from .apoyo_administrador import administrador_ficticio
"""Detalles de consulta con datos ficticios; sin Atlas ni cambios en el historial."""
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.template.loader import render_to_string
from django.urls import reverse

from ..models import Cuartel, Huerto, Predio, Trabajador
from ..views import _resumen_superficie


class DetallesGeograficosTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username='detalles-admin', is_staff=True)
        administrador_ficticio(self.admin)
        self.predio = Predio.objects.create(nombre='Predio Norte', ubicacion='Sector agrícola ficticio')
        self.otro_predio = Predio.objects.create(nombre='Predio vacío', ubicacion='')
        self.huerto = Huerto.objects.create(nombre='Huerto Manzanos', predio=self.predio,
                                            tipo_unidad='BIN', tarifa_pago=12000)
        self.vacio = Huerto.objects.create(nombre='Huerto sin cuarteles', predio=self.predio,
                                           tipo_unidad='CAPACHO', tarifa_pago=600)
        Cuartel.objects.create(nombre='Cuartel Norte', huerto=self.huerto, hectareas=1.25)
        Cuartel.objects.create(nombre='Cuartel Sur', huerto=self.huerto, hectareas=2.5)
        self.client.force_login(self.admin)

    def test_predio_resume_solo_sus_huertos_cuarteles_y_superficies(self):
        ajeno = Huerto.objects.create(nombre='Huerto ajeno', predio=self.otro_predio)
        Cuartel.objects.create(nombre='Cuartel ajeno', huerto=ajeno, hectareas=100)
        respuesta = self.client.get(reverse('predios'))
        self.assertEqual(respuesta.status_code, 200)
        predio = next(p for p in respuesta.context['lista_predios'] if p.pk == self.predio.pk)
        self.assertEqual(predio.detalle['cantidad_cuarteles'], 2)
        self.assertEqual(predio.detalle['superficie'], Decimal('3.75'))
        self.assertEqual([h.nombre for h in predio.detalle['huertos']], ['Huerto Manzanos', 'Huerto sin cuarteles'])
        self.assertContains(respuesta, '3,75')
        self.assertContains(respuesta, self.predio.ubicacion)
        self.assertNotContains(respuesta, 'Proximamente')

    def test_huerto_muestra_predio_unidad_tarifa_actual_y_cuarteles(self):
        respuesta = self.client.get(reverse('huertos'))
        huerto = next(h for h in respuesta.context['lista_huertos'] if h.pk == self.huerto.pk)
        self.assertEqual(huerto.detalle['predio'].pk, self.predio.pk)
        self.assertEqual(huerto.detalle['unidad'], 'Bines')
        self.assertEqual([c['nombre'] for c in huerto.detalle['cuarteles']], ['Cuartel Norte', 'Cuartel Sur'])
        for texto in ('Tarifa actual', '$12.000', 'Bines', 'Cuartel Norte', '1,25 ha', 'Cuartel Sur', '2,5 ha'):
            self.assertContains(respuesta, texto)
        self.assertNotContains(respuesta, 'Proximamente')

    def test_estados_vacios_no_inventan_superficies(self):
        respuesta = self.client.get(reverse('predios'))
        predio = next(p for p in respuesta.context['lista_predios'] if p.pk == self.otro_predio.pk)
        self.assertEqual(predio.detalle['huertos'], [])
        self.assertEqual(predio.detalle['cantidad_cuarteles'], 0)
        self.assertIsNone(predio.detalle['superficie'])
        self.assertContains(respuesta, 'Este predio aún no tiene huertos asociados.')
        self.assertContains(respuesta, 'Ubicación no registrada')
        self.assertContains(respuesta, 'No informada')
        respuesta = self.client.get(reverse('huertos'))
        self.assertContains(respuesta, 'Este huerto aún no tiene cuarteles asociados.')

    def test_superficies_desconocidas_invalidas_o_parciales_no_se_inventan(self):
        datos = [{'hectareas': valor} for valor in (1.25, 2.5, None, '', 'NaN', 'Infinity', -1, 0)]
        resumen = _resumen_superficie(datos)
        self.assertEqual(resumen, {'superficie': Decimal('3.75'), 'superficies_faltantes': 6, 'cantidad_cuarteles': 8})
        self.assertTrue(all(c['superficie_disponible'] is None for c in datos[2:]))
        self.assertIsNone(_resumen_superficie(datos[2:])['superficie'])
        self.assertIsNone(_resumen_superficie([])['superficie'])

    def test_superficie_parcial_se_advierte_en_la_ventana(self):
        # Simula metadatos antiguos incompletos sin cambiar el modelo obligatorio.
        consulta = [{'id': 1, 'nombre': 'Sin superficie', 'huerto_id': self.huerto.pk, 'hectareas': None},
                    {'id': 2, 'nombre': 'Con superficie', 'huerto_id': self.huerto.pk, 'hectareas': 1.25}]
        with patch('administracion.views.Cuartel.objects.values') as valores:
            valores.return_value.order_by.return_value = consulta
            respuesta = self.client.get(reverse('predios'))
        self.assertContains(respuesta, 'Parcial: faltan superficies por informar.')
        self.assertContains(respuesta, '1,25')

    def test_solo_administradores_acceden_sin_ampliar_permisos(self):
        for i, cargo in enumerate(('Recursos Humanos', 'Jefe/a de Cuadrilla', 'Planillera/o', 'Temporero/a')):
            usuario = User.objects.create_user(username='consulta-' + str(i))
            Trabajador.objects.create(rut=str(10000000 + i) + '-1', usuario=usuario, cargo=cargo)
            self.client.force_login(usuario)
            with patch('administracion.views._preparar_detalles_geograficos') as preparar:
                for ruta in ('predios', 'huertos'):
                    respuesta = self.client.get(reverse(ruta))
                    self.assertEqual(respuesta.status_code, 302)
                    self.assertNotIn(self.predio.nombre, respuesta.content.decode())
                preparar.assert_not_called()

    def test_anonimo_no_obtiene_detalles(self):
        self.client.logout()
        for ruta in ('predios', 'huertos'):
            respuesta = self.client.get(reverse(ruta))
            self.assertEqual(respuesta.status_code, 302)
            self.assertIn(reverse('login'), respuesta.url)
            self.assertNotIn(self.predio.nombre, respuesta.content.decode())

    def test_consultar_no_escribe_y_no_agrega_join_ni_consultas_por_elemento(self):
        for i in range(5):
            huerto = Huerto.objects.create(nombre='Adicional ' + str(i), predio=self.predio)
            Cuartel.objects.create(nombre='Adicional ' + str(i), huerto=huerto, hectareas=1)
        antes = {m.__name__: list(m.objects.order_by('pk').values()) for m in (Predio, Huerto, Cuartel)}
        for ruta in ('predios', 'huertos'):
            with CaptureQueriesContext(connection) as consultas:
                self.assertEqual(self.client.get(reverse(ruta)).status_code, 200)
            sql = [c['sql'].upper() for c in consultas]
            self.assertTrue(all(c.lstrip().startswith('SELECT') for c in sql), sql)
            self.assertTrue(all(' JOIN ' not in c for c in sql), sql)
            geograficas = [c for c in sql if any('FROM "ADMINISTRACION_' + m + '"' in c for m in ('PREDIO', 'HUERTO', 'CUARTEL'))]
            self.assertEqual(len(geograficas), 3, geograficas)
        self.assertEqual(antes, {m.__name__: list(m.objects.order_by('pk').values()) for m in (Predio, Huerto, Cuartel)})

    def test_textos_escapados_y_modales_accesibles_sin_formulario_de_escritura(self):
        self.predio.nombre = '<script>alert("prueba")</script>'
        self.predio.save(update_fields=['nombre'])
        respuesta = self.client.get(reverse('predios'))
        self.assertContains(respuesta, '&lt;script&gt;')
        self.assertNotContains(respuesta, self.predio.nombre)
        self.assertContains(respuesta, 'aria-controls="modalDetallesPredio' + str(self.predio.pk) + '"')
        self.assertContains(respuesta, 'aria-labelledby="titulomodalDetallesPredio' + str(self.predio.pk) + '"')
        self.assertContains(respuesta, 'aria-label="Cerrar detalles"')
        detalle = render_to_string('administracion/detalle_geografico.html', {
            'elemento': respuesta.context['lista_predios'][0], 'tipo': 'predio', 'prefijo': 'modalDetallesPredio'})
        self.assertNotIn('<form', detalle)

    def test_edicion_creacion_y_eliminacion_conservan_sus_formularios(self):
        for ruta, objeto, tipo in (('predios', self.predio, 'predio'), ('huertos', self.huerto, 'huerto')):
            respuesta = self.client.get(reverse(ruta))
            for accion in ('crear', 'editar', 'eliminar'):
                destino = reverse(accion + '_' + tipo, args=[objeto.pk] if accion != 'crear' else [])
                self.assertContains(respuesta, 'action="' + destino + '"')
            self.assertContains(respuesta, 'csrfmiddlewaretoken')
            self.assertContains(respuesta, 'Guardar Cambios')
