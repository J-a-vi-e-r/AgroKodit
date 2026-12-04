import importlib
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

from django.core.exceptions import PermissionDenied, ValidationError
from django.contrib.auth.models import User
from django.apps import apps
from django.db import IntegrityError, transaction, connection
from django.db.migrations import RemoveField
from django.db.migrations.state import ProjectState
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from ..forms import RegistroCosechaForm
from ..models import Trabajador, RegistroCosecha
from ..services import registrar_cosecha
from .tests_planillera import PlanilleraTests as _DatosPlanillera


@override_settings(COSECHA_INTERVALO_SEGUNDOS=30)
class QRTests(TestCase):
    def setUp(self):
        # Reutilizar solo los datos ficticios, sin heredar las pruebas anteriores.
        _DatosPlanillera.setUp(self)
        self.client.force_login(self.usuario)

    def identificar(self, valor=None):
        return self.client.get(reverse('identificar_qr'), {'identificador': valor or self.cosechador.qr_uuid})

    def buscar(self, consulta):
        return self.client.post(reverse('buscar_trabajador_jornada'), {'consulta': consulta})

    def test_busqueda_nombre_rut_completo_y_asignacion_actual_sin_escrituras(self):
        self.cosechador.usuario.first_name = 'José'
        self.cosechador.usuario.last_name = 'Paredes'
        self.cosechador.usuario.save()
        for consulta in ('jose par', self.cosechador.pk, self.cosechador.rut_formateado,
                         self.cosechador.pk.replace('-', '').replace('.', '')):
            respuesta = self.buscar(consulta)
            self.assertEqual(respuesta.status_code, 200)
            fila = respuesta.json()['trabajadores'][0]
            self.assertEqual((fila['qr_uuid'], fila['nombre']), (str(self.cosechador.qr_uuid), 'José Paredes'))
            self.assertIn('no-store', respuesta['Cache-Control'])
        self.huerto.nombre = 'Asignación actualizada'
        self.huerto.save()
        self.assertEqual(self.buscar('jose').json()['trabajadores'][0]['huerto'], self.huerto.nombre)
        self.assertEqual(RegistroCosecha.objects.count(), 0)

    def test_busqueda_rol_sesion_post_y_csrf_obligatorios(self):
        from django.test import Client
        url = reverse('buscar_trabajador_jornada')
        self.assertEqual(self.client.get(url).status_code, 405)
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.usuario)
        self.assertEqual(cliente.post(url, {'consulta': 'Cosechador'}).status_code, 403)
        self.client.force_login(self.cosechador.usuario)
        self.assertEqual(self.buscar('Cosechador').status_code, 403)
        self.client.logout()
        self.assertEqual(self.buscar('Cosechador').status_code, 401)

    def test_rut_no_autoriza_consultar_ni_registrar_integrante_ajeno(self):
        from django.contrib.auth.models import User
        from ..models import Cuadrilla, MiembroCuadrilla
        otra = User.objects.create_user(username='planillera-busqueda-ajena')
        Trabajador.objects.create(rut='planillera-busqueda-ajena', usuario=otra, cargo='Planillera/o')
        grupo = Cuadrilla.objects.create(nombre='Ajena', cuartel=self.cosechador.cuartel_asignado,
                                        planillera=otra, modalidad_pago='INDIVIDUAL')
        MiembroCuadrilla.objects.create(cuadrilla=grupo, trabajador=self.cosechador)
        for consulta in (self.cosechador.pk, 'Cosechador'):
            self.assertEqual(self.buscar(consulta).json()['trabajadores'], [])
        with self.assertRaises(PermissionDenied):
            self.registrar_qr()
        self.assertEqual(RegistroCosecha.objects.count(), 0)

    def test_busqueda_excluye_sin_cuartel_inactivos_y_jornadas_cerradas(self):
        from django.utils import timezone
        from ..models import Cuadrilla, MiembroCuadrilla
        from ..servicios_cuadrillas import obtener_jornada
        grupo = Cuadrilla.objects.create(nombre='Propia', cuartel=self.cosechador.cuartel_asignado,
                                        planillera=self.usuario, modalidad_pago='INDIVIDUAL')
        MiembroCuadrilla.objects.create(cuadrilla=grupo, trabajador=self.cosechador)
        jornada = obtener_jornada(grupo, crear=True)
        jornada.cerrada_en = timezone.now()
        jornada.save()
        self.assertEqual(self.buscar(self.cosechador.pk).json()['trabajadores'], [])
        self.cosechador.cuartel_asignado = None
        self.cosechador.save()
        self.assertEqual(self.buscar(self.cosechador.pk).json()['trabajadores'], [])
        self.cosechador.usuario.is_active = False
        self.cosechador.usuario.save()
        self.assertEqual(self.buscar(self.cosechador.pk).json()['trabajadores'], [])

    def test_busqueda_invalida_o_inexistente_no_crea_cosechas(self):
        for consulta in ('', ' ', 'a', 'x' * 81):
            self.assertEqual(self.buscar(consulta).status_code, 400)
        respuesta = self.buscar('Nadie con este nombre')
        self.assertEqual(respuesta.json()['trabajadores'], [])
        self.assertEqual(respuesta.json()['mensaje'], 'No encontramos trabajadores con ese nombre')
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_nombre_coincidente_muestra_solo_autorizados_y_contexto_de_cuadrilla(self):
        from ..models import Cuadrilla, MiembroCuadrilla
        usuario = User.objects.create_user(username='homonimo-ficticio', first_name='Cosechador de prueba')
        segundo = Trabajador.objects.create(rut='homonimo-ficticio', usuario=usuario, cargo='Temporero/a',
                                           cuartel_asignado=self.cosechador.cuartel_asignado)
        grupo = Cuadrilla.objects.create(nombre='Sector autorizado', cuartel=segundo.cuartel_asignado,
                                        planillera=self.usuario, modalidad_pago='INDIVIDUAL')
        MiembroCuadrilla.objects.create(trabajador=segundo, cuadrilla=grupo)
        filas = self.buscar('Cosechador de prueba').json()['trabajadores']
        self.assertEqual({f['trabajador'] for f in filas}, {segundo.pk, self.cosechador.pk})
        self.assertEqual(next(f for f in filas if f['trabajador'] == segundo.pk)['cuadrilla_nombre'], grupo.nombre)
        self.assertTrue(all(f['cuartel'] == self.cosechador.cuartel_asignado.nombre for f in filas))
        self.assertEqual(len(self.buscar(self.cosechador.rut_formateado).json()['trabajadores']), 1)

    def test_nombre_ajeno_solo_informa_existencia_sin_identidades(self):
        self.perfil.cuartel_asignado = None
        self.perfil.save()
        respuesta = self.buscar('Cosechador')
        datos = respuesta.json()
        self.assertEqual(datos['trabajadores'], [])
        self.assertEqual(datos['mensaje'], 'Hay trabajadores registrados con ese nombre, pero no pertenecen a tus cuadrillas o cuarteles asignados')
        for secreto in (self.cosechador.pk, str(self.cosechador.qr_uuid), self.cosechador.usuario.get_full_name()):
            self.assertNotContains(respuesta, secreto)
        self.assertEqual(self.buscar(self.cosechador.pk).json()['mensaje'], 'No encontramos un trabajador autorizado con ese RUT.')
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_interfaz_conserva_camara_manual_y_cierre_sin_subida_de_imagenes(self):
        respuesta = self.client.get(reverse('planillera'))
        for control in ('iniciarQR', 'buscarTrabajadorTexto', 'buscarTrabajadorBoton', 'id_trabajador', 'id_cantidad'):
            self.assertContains(respuesta, 'id="' + control + '"')
        for eliminado in ('imagenQR', 'textoQR', 'buscarQR', 'Introducir identificador', 'Imagen u otro lector QR'):
            self.assertNotContains(respuesta, eliminado)
        self.assertNotContains(respuesta, 'Finalizar jornada')
        self.assertContains(respuesta, 'vendor/jsQR.js')

    def registrar_qr(self, **cambios):
        datos = dict(usuario=self.usuario, trabajador_qr=self.cosechador.qr_uuid, cantidad=1, entrega_uuid=uuid.uuid4())
        datos.update(cambios)
        return registrar_cosecha(**datos)

    def test_identidad_aleatoria_unica_y_permanente(self):
        original = self.cosechador.qr_uuid
        self.assertEqual(original.version, 4)
        self.assertNotEqual(original, self.perfil.qr_uuid)
        self.cosechador.cuartel_asignado = None
        self.cosechador.save()
        self.cosechador.refresh_from_db()
        self.assertEqual(self.cosechador.qr_uuid, original)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Trabajador.objects.filter(pk=self.perfil.pk).update(qr_uuid=original)

    def test_consulta_actual_y_sin_cache(self):
        self.huerto.tarifa_pago = 777
        self.huerto.save()
        respuesta = self.identificar()
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json()['tarifa'], 777)
        self.assertIn('no-store', respuesta['Cache-Control'])
        self.cosechador.cuartel_asignado = None
        self.cosechador.save()
        self.assertEqual(self.identificar().status_code, 404)

    def test_permisos_roles_inactivos_y_qr_invalido(self):
        self.assertEqual(self.identificar('no-es-un-uuid').status_code, 400)
        self.assertEqual(self.identificar(uuid.uuid4()).status_code, 404)
        self.cosechador.usuario.is_active = False
        self.cosechador.usuario.save()
        self.assertEqual(self.identificar().status_code, 404)
        self.cosechador.usuario.is_active = True
        self.cosechador.usuario.save()
        self.client.force_login(self.cosechador.usuario)
        self.assertEqual(self.identificar().status_code, 403)
        self.client.logout()
        self.assertEqual(self.identificar().status_code, 302)

    def test_impresion_solo_uuid_en_payload_y_acceso_protegido(self):
        url = reverse('trabajador_qr', args=[self.cosechador.qr_uuid])
        respuesta = self.client.get(url)
        self.assertContains(respuesta, str(self.cosechador.qr_uuid))
        self.assertContains(respuesta, 'identificadorQR')
        self.assertNotContains(respuesta, self.cosechador.rut)
        self.assertIn('no-store', respuesta['Cache-Control'])
        self.client.force_login(self.cosechador.usuario)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(reverse('trabajador_qr', args=[self.perfil.qr_uuid])).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_qr_servicio_historico_reintento_y_bloqueo(self):
        identificador = uuid.uuid4()
        registro, creado = self.registrar_qr(entrega_uuid=identificador)
        self.assertTrue(creado)
        self.huerto.tarifa_pago = 900
        self.huerto.save()
        repetido, creado = self.registrar_qr(entrega_uuid=identificador)
        self.assertFalse(creado)
        self.assertEqual(repetido.pk, registro.pk)
        self.assertEqual(repetido.tarifa_aplicada, 500)
        with self.assertRaises(ValidationError):
            self.registrar_qr()
        self.assertEqual(RegistroCosecha.objects.count(), 1)

    def test_capacho_y_coherencia_qr_formulario_y_servicio(self):
        self.huerto.tipo_unidad = 'CAPACHO'
        self.huerto.save()
        datos = {'trabajador': self.cosechador.pk, 'trabajador_qr': self.cosechador.qr_uuid, 'cantidad': 2, 'entrega_uuid': uuid.uuid4()}
        self.assertFalse(RegistroCosechaForm(datos).is_valid())
        with self.assertRaises(ValidationError):
            self.registrar_qr(cantidad=2)
        with self.assertRaises(ValidationError):
            self.registrar_qr(trabajador_rut=self.perfil.pk)
        datos.update(cantidad=1, trabajador_qr=self.perfil.qr_uuid)
        self.assertFalse(RegistroCosechaForm(datos).is_valid())
        registro, _ = self.registrar_qr()
        self.assertEqual((registro.cantidad, registro.unidad_aplicada), (1, 'CAPACHO'))

    def test_reintento_qr_no_depende_de_asignacion_actual(self):
        identificador = uuid.uuid4()
        original, _ = self.registrar_qr(entrega_uuid=identificador)
        self.cosechador.cuartel_asignado = None
        self.cosechador.save()
        registro, creado = self.registrar_qr(entrega_uuid=identificador)
        self.assertFalse(creado)
        self.assertEqual(registro.pk, original.pk)
        with self.assertRaises(ValidationError):
            self.registrar_qr(entrega_uuid=identificador, cantidad=2)
        with self.assertRaises(PermissionDenied):
            self.registrar_qr(usuario=self.cosechador.usuario)

    def test_migracion_nativa_preserva_y_reanuda_sin_alter(self):
        migracion = importlib.import_module('administracion.migrations.0014_trabajador_qr')
        existente = uuid.uuid4()
        documentos = [{'_id': 1, 'rut': 'ficticio-1', 'qr_uuid': existente}, {'_id': 2, 'rut': 'ficticio-2'}]
        coleccion, esquema = MagicMock(), MagicMock()
        esquema.find_one.return_value = {'fields': {}}
        esquema.update_one.return_value.matched_count = 1
        indices = {}
        coleccion.index_information.side_effect = lambda: dict(indices)
        coleccion.create_index.side_effect = lambda claves, **opciones: indices.update({'qr': {'key': claves, **opciones}})
        coleccion.find.side_effect = lambda filtro, proyeccion: [dict(doc) for doc in documentos if filtro == {} or doc.get('qr_uuid') is None]
        def actualizar(filtro, operacion):
            for doc in documentos:
                if doc['_id'] == filtro['_id'] and doc.get('qr_uuid') is None:
                    doc.update(operacion['$set'])
                    return SimpleNamespace(matched_count=1)
            return SimpleNamespace(matched_count=0)
        coleccion.update_one.side_effect = actualizar
        tabla = Trabajador._meta.db_table
        base = MagicMock()
        base.list_collection_names.return_value = [tabla, '__schema__']
        base.__getitem__.side_effect = lambda nombre: esquema if nombre == '__schema__' else coleccion
        editor = MagicMock()
        editor.connection.vendor = 'djongo'
        editor.connection.connection = base
        apps = MagicMock()
        apps.get_model.return_value = Trabajador
        migracion.preparar_qr(apps, editor)
        nuevos = [doc['qr_uuid'] for doc in documentos]
        self.assertEqual(nuevos[0], existente)
        self.assertEqual(len(set(nuevos)), 2)
        # El valor antiguo y el nuevo deben ser consultables con parámetros del ORM.
        from bson import BSON
        self.assertEqual(BSON.encode({'qr_uuid': nuevos[1]}).decode()['qr_uuid'], nuevos[1])
        migracion.preparar_qr(apps, editor)
        self.assertEqual(nuevos, [doc['qr_uuid'] for doc in documentos])
        editor.execute.assert_not_called()
        documentos[1]['qr_uuid'] = existente
        coleccion.update_one.reset_mock()
        with self.assertRaises(RuntimeError):
            migracion.preparar_qr(apps, editor)
        coleccion.update_one.assert_not_called()

    def test_filtro_qr_traducido_por_djongo_sin_conexion(self):
        from djongo.base import DatabaseWrapper
        from djongo.sql2mongo.query import Query
        from unittest.mock import patch
        backend = DatabaseWrapper({'NAME': 'solo_simulado', 'ENGINE': 'djongo'}, alias='solo_simulado')
        consulta = Trabajador.objects.filter(qr_uuid=self.cosechador.qr_uuid, usuario_id__in=[self.cosechador.usuario_id]).query
        with patch.object(backend, 'ensure_connection', side_effect=AssertionError('Sin conexión')):
            sql, parametros = consulta.get_compiler(connection=backend).as_sql()
            self.assertIn(self.cosechador.qr_uuid, parametros)
            base = MagicMock()
            resultado = Query(MagicMock(), base, SimpleNamespace(enforce_schema=False, cached_collections=set()), sql, parametros)
            list(resultado)
            self.assertNotIn('JOIN', sql)

    def test_entrega_posterior_qr_y_post_sin_duplicados(self):
        from datetime import timedelta
        from unittest.mock import patch
        from django.utils import timezone
        ahora = timezone.now()
        with patch('administracion.services.timezone.now', return_value=ahora):
            primero, _ = self.registrar_qr()
        with patch('administracion.services.timezone.now', return_value=ahora + timedelta(seconds=30)):
            segundo, creado = self.registrar_qr()
        self.assertTrue(creado)
        self.assertNotEqual(primero.entrega_uuid, segundo.entrega_uuid)
        datos = {'trabajador': self.cosechador.pk, 'trabajador_qr': str(self.cosechador.qr_uuid), 'cantidad': 1, 'entrega_uuid': str(segundo.entrega_uuid)}
        self.assertRedirects(self.client.post(reverse('planillera'), datos), reverse('planillera'))
        self.assertEqual(RegistroCosecha.objects.count(), 2)


class MigracionQRLocalTests(TransactionTestCase):
    def test_migracion_local_conserva_perfiles_y_genera_identidades_unicas(self):
        from django.contrib.auth.models import User
        estado = ProjectState.from_apps(apps)
        estado.models['administracion', 'trabajador'].options['db_table'] = 'prueba_trabajadores_sin_qr'
        RemoveField('trabajador', 'qr_uuid').state_forwards('administracion', estado)
        Anterior = estado.apps.get_model('administracion', 'Trabajador')
        with connection.schema_editor() as editor:
            editor.create_model(Anterior)
        try:
            for numero in range(2):
                usuario = User.objects.create(username='historico-qr-' + str(numero))
                Anterior.objects.create(rut=str(numero), usuario_id=usuario.pk, cargo='Temporero/a')
            modulo = importlib.import_module('administracion.migrations.0014_trabajador_qr')
            with connection.schema_editor(atomic=False) as editor:
                estado = modulo.Migration('0014_trabajador_qr', 'administracion').apply(estado, editor)
            Actual = estado.apps.get_model('administracion', 'Trabajador')
            registros = list(Actual.objects.order_by('rut'))
            self.assertEqual([registro.pk for registro in registros], ['0', '1'])
            self.assertEqual(len({registro.qr_uuid for registro in registros}), 2)
            self.assertTrue(all(registro.qr_uuid.version == 4 for registro in registros))
            self.assertTrue(all(registro.cargo == 'Temporero/a' for registro in registros))
            with self.assertRaises(IntegrityError), transaction.atomic():
                Actual.objects.filter(pk='1').update(qr_uuid=registros[0].qr_uuid)
        finally:
            with connection.schema_editor() as editor:
                editor.delete_model(estado.apps.get_model('administracion', 'Trabajador'))
