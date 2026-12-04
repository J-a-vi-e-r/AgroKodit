"""Creaciones tradicionales: identidad de operación, errores y confirmación real."""
import uuid
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.test import TestCase
from django.urls import reverse
from pymongo.errors import BulkWriteError, OperationFailure

from ..errores_mongo import es_duplicado
from ..invitaciones import emitir_invitacion
from ..models import Predio, Huerto, Cuartel, Trabajador, Cuadrilla, InvitacionTrabajador
from ..servicios_cuadrillas import guardar_cuadrilla


class EnviosCreacionTests(TestCase):
    def setUp(self):
        from .tests_recursos_humanos import RecursosHumanosTests
        RecursosHumanosTests.setUp(self)

    def alta(self):
        return dict(rut='99999999-9', nombre='Persona ficticia nueva', apellido='Prueba',
            password='Clave-Solo-Creaciones-2026!', cargo='Temporero/a', cuartel_id='')

    def test_repetir_trabajador_no_crea_otra_cuenta_y_error_conserva_datos(self):
        primero = self.client.post(reverse('registros'), self.alta(), follow=True)
        self.assertContains(primero, '✓ Creado: Trabajador y cuenta')
        segundo = self.client.post(reverse('registros'), self.alta())
        self.assertEqual(segundo.status_code, 400)
        self.assertEqual(User.objects.filter(username='99999999-9').count(), 1)
        self.assertEqual(Trabajador.objects.filter(pk='99999999-9').count(), 1)
        self.assertContains(segundo, 'Persona ficticia nueva', status_code=400)
        self.assertNotContains(segundo, self.alta()['password'], status_code=400)

    def test_error_de_base_no_finge_fracaso_definitivo_ni_expone_causa(self):
        with patch('administracion.views.registrar_personal', side_effect=OperationFailure('secreto-ficticio')):
            respuesta = self.client.post(reverse('registros'), self.alta())
        self.assertContains(respuesta, 'No se pudo confirmar el alta', status_code=400)
        self.assertNotContains(respuesta, 'secreto-ficticio', status_code=400)
        self.assertNotContains(respuesta, '✓ Creado', status_code=400)

    def test_componente_es_explicito_no_se_aplica_a_filtros(self):
        html = self.client.get(reverse('recursos_humanos')).content.decode()
        self.assertIn('envios_creacion.js', html)
        filtro = html.split('id="filtrosPersonal"',1)[1].split('>',1)[0]
        self.assertNotIn('data-envio-creacion', filtro)
        self.assertIn('data-envio-creacion="tradicional"', html)

    def test_errores_geograficos_conservan_campos_y_reabren_modal(self):
        self.client.force_login(self.admin)
        casos = [(reverse('crear_predio'), {'nombre':'Conservar predio','ubicacion':''}, 'modalNuevoPredio'),
            (reverse('crear_huerto'), {'nombre':'Conservar huerto','predio_id':'invalido'}, 'modalNuevoHuerto'),
            (reverse('cuarteles'), {'nombre':'Conservar cuartel','huerto_id':str(self.cuadrilla.cuartel.huerto_id),'hectareas':'-1'}, 'modalNuevoCuartel')]
        for ruta, datos, modal in casos:
            with self.subTest(ruta=ruta):
                respuesta = self.client.post(ruta, datos)
                self.assertEqual(respuesta.status_code, 400)
                self.assertContains(respuesta, datos['nombre'], status_code=400)
                self.assertContains(respuesta, 'data-reabrir-creacion', status_code=400)
                self.assertContains(respuesta, 'role="alert"', status_code=400)
                self.assertNotContains(respuesta, '✓ Creado', status_code=400)

    def test_confirmacion_geografica_solo_despues_de_guardar_y_redirigir(self):
        self.client.force_login(self.admin)
        respuesta = self.client.post(reverse('crear_predio'), {'nombre':'Predio confirmado','ubicacion':'Ficticia'})
        self.assertRedirects(respuesta, reverse('predios'), fetch_redirect_response=False)
        self.assertTrue(Predio.objects.filter(nombre='Predio confirmado').exists())
        self.assertContains(self.client.get(reverse('predios')), '✓ Creado: Predio registrado.')

    def test_nombres_iguales_no_se_convierten_en_identidad_de_operacion(self):
        self.client.force_login(self.admin)
        datos={'nombre':'Mismo nombre válido','ubicacion':'Ficticia'}
        for _ in range(2):self.assertEqual(self.client.post(reverse('crear_predio'),datos).status_code,302)
        self.assertEqual(Predio.objects.filter(nombre=datos['nombre']).count(),2)

    def test_uuid_de_cuadrilla_repetido_no_crea_ni_sobrescribe(self):
        clave = uuid.uuid4()
        datos=dict(nombre='Cuadrilla de operación',cuartel=str(self.cuadrilla.cuartel_id),
            planillera=str(self.usuario.pk),modalidad_pago='INDIVIDUAL',trabajadores=[],operacion_uuid=str(clave))
        guardar_cuadrilla(usuario=self.admin, datos=datos)
        with self.assertRaises(ValidationError):
            guardar_cuadrilla(usuario=self.admin, datos={**datos,'nombre':'No sobrescribir'})
        self.assertEqual(Cuadrilla.objects.get(pk=clave).nombre, datos['nombre'])
        guardar_cuadrilla(usuario=self.admin, datos={**datos,'operacion_uuid':str(uuid.uuid4())})
        self.assertEqual(Cuadrilla.objects.filter(nombre=datos['nombre']).count(),2)

    def test_invitacion_repetida_no_revela_codigo_ni_emite_otra(self):
        clave = uuid.uuid4()
        invitacion, codigo = emitir_invitacion(usuario=self.rrhh,rut='99999999-9',operacion_uuid=clave)
        with self.assertRaises(ValidationError) as error:
            emitir_invitacion(usuario=self.rrhh,rut='99999999-9',operacion_uuid=clave)
        self.assertNotIn(codigo, str(error.exception))
        self.assertEqual(InvitacionTrabajador.objects.filter(pk=clave).count(),1)
        self.assertNotIn(codigo, str(InvitacionTrabajador.objects.values().get(pk=clave)))

    def test_no_confunde_error_desconocido_con_colision_unica(self):
        interno = BulkWriteError({'writeErrors':[{'code':11000}], 'writeConcernErrors':[]})
        error = DatabaseError('Fallo envuelto'); error.__cause__ = interno
        self.assertTrue(es_duplicado(error))
        self.assertFalse(es_duplicado(DatabaseError('Otro fallo')))
        self.assertFalse(es_duplicado(BulkWriteError({'writeErrors':[{'code':11000},{'code':121}]})))
