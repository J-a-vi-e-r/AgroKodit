"""Red bloqueada por el ejecutor; SQLite en memoria y datos completamente ficticios."""
import json
import uuid
from datetime import timedelta
from unittest.mock import patch, Mock
from bson import BSON
from django.core import signing
from djongo.features import DatabaseFeatures

from django.contrib.auth.models import User
from django.test import Client, TestCase, SimpleTestCase, override_settings
from django.utils import timezone

from ..models import RegistroCosecha, Cuadrilla, MiembroCuadrilla
from .tests_planillera import PlanilleraTests
from .. import control_entregas


@override_settings(COSECHA_INTERVALO_SEGUNDOS=30)
class OfflineTests(TestCase):
    def setUp(self):
        PlanilleraTests.setUp(self)
        self.huerto.tipo_unidad = 'CAPACHO'
        self.huerto.save()
        self.client.force_login(self.usuario)
        self.ahora = timezone.now() - timedelta(hours=1)
        with patch('administracion.offline_views.timezone.now', return_value=self.ahora):
            self.paquete = self.client.post('/planillera/offline/preparar/').json()
        self.entrega = {'firma': self.paquete['firma'], 'qr': str(self.cosechador.qr_uuid),
                        'uuid': str(uuid.uuid4()), 'cantidad': 1, 'fecha': (self.ahora + timedelta(minutes=1)).isoformat()}

    def enviar(self, **cambios):
        return self.client.post('/planillera/offline/sincronizar/', json.dumps(dict(self.entrega, **cambios)), content_type='application/json')

    def test_datos_minimos_firmados_sin_rut_nombres_ni_credenciales(self):
        texto = json.dumps(self.paquete)
        for prohibido in (self.cosechador.pk, self.usuario.username, 'password', 'csrf'):
            self.assertNotIn(prohibido, texto)
        self.assertEqual(self.paquete['jornada']['trabajadores'][0]['nombre'], 'Cosechador de prueba')
        self.assertEqual(self.paquete['jornada']['trabajadores'][0]['huerto'], 'Huerto ficticio')
        self.assertEqual(self.paquete['jornada']['trabajadores'][0]['tarifa'], 500)
        self.assertEqual(len(self.paquete['jornada']['trabajadores']), 1)

    def test_estado_informa_configuracion_efectiva_sin_crear_trazabilidad(self):
        from ..models import TrazabilidadCosecha
        for activa in (False, True):
            with override_settings(COSECHA_TRAZABILIDAD_ACTIVA=activa):
                self.assertEqual(self.client.get('/planillera/offline/estado/').json()['trazabilidad_activa'], activa)
        self.assertEqual(TrazabilidadCosecha.objects.count(), 0)
        self.client.logout()
        self.assertEqual(self.client.get('/planillera/offline/estado/').status_code, 401)

    def test_busqueda_offline_descarga_huella_por_jornada_sin_rut_completo(self):
        import hashlib
        from ..qr_views import clave_rut_busqueda
        jornada = self.paquete['jornada']
        fila = jornada['trabajadores'][0]
        esperado = hashlib.sha256((jornada['busqueda_sal'] + ':' + clave_rut_busqueda(self.cosechador.pk)).encode()).hexdigest()
        self.assertEqual(fila['rut_busqueda'], esperado)
        self.assertNotIn(self.cosechador.pk, json.dumps(self.paquete))
        otra = self.client.post('/planillera/offline/preparar/').json()['jornada']
        self.assertNotEqual(jornada['busqueda_sal'], otra['busqueda_sal'])

    def test_catalogo_antiguo_sin_huellas_sincroniza_con_uuid_original(self):
        antigua = dict(self.paquete['jornada'])
        antigua.pop('busqueda_sal')
        antigua['trabajadores'] = [{k: v for k, v in fila.items() if k != 'rut_busqueda'} for fila in antigua['trabajadores']]
        firma = signing.dumps(antigua, salt='agrokodit.jornada.v1', compress=True)
        for _ in range(2):
            self.assertEqual(self.enviar(firma=firma).status_code, 200)
        self.assertEqual(RegistroCosecha.objects.count(), 1)
        self.assertEqual(str(RegistroCosecha.objects.get().entrega_uuid), self.entrega['uuid'])

    def test_catalogo_nuevo_conserva_vigencia_y_evade_descargas_repetidas(self):
        respuesta = self.client.post('/planillera/offline/preparar/', {'firma': self.paquete['firma']}).json()
        self.assertTrue(respuesta['sin_cambios'])
        self.assertEqual(respuesta['hasta'], self.paquete['jornada']['hasta'])

    def test_catalogo_contiene_alcance_explicito_sin_ampliar_asignaciones(self):
        jornada = self.paquete['jornada']
        self.assertEqual(jornada['regla_autorizacion'], 2)
        self.assertEqual(jornada['cuarteles_autorizados'], [self.cosechador.cuartel_asignado_id])
        self.perfil.cuartel_asignado = None
        self.perfil.save()
        descargado = self.client.post('/planillera/offline/preparar/').json()['jornada']
        self.assertEqual(descargado['trabajadores'], [])
        self.assertEqual(descargado['cuarteles_autorizados'], [])
        self.cosechador.refresh_from_db()
        self.assertEqual(self.cosechador.cuartel_asignado_id, jornada['cuarteles_autorizados'][0])

    def test_pendiente_antes_autorizado_no_se_guarda_si_se_revoca_el_cuartel(self):
        self.perfil.cuartel_asignado = None
        self.perfil.save()
        uuid_original = self.entrega['uuid']
        firma_original = self.entrega['firma']
        respuesta = self.enviar()
        self.assertEqual(respuesta.status_code, 409)
        self.assertTrue(respuesta.json()['conflicto'])
        self.assertIsNone(respuesta.json()['actual'])
        self.assertEqual((self.entrega['uuid'], self.entrega['firma']), (uuid_original, firma_original))
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_firma_antigua_no_evade_permisos_y_uuid_confirmado_no_duplica(self):
        antigua = dict(self.paquete['jornada'])
        antigua.pop('regla_autorizacion')
        antigua.pop('cuarteles_autorizados')
        firma = signing.dumps(antigua, salt='agrokodit.jornada.v1', compress=True)
        self.assertEqual(self.enviar(firma=firma).status_code, 200)
        original = RegistroCosecha.objects.get().entrega_uuid
        self.perfil.cuartel_asignado = None
        self.perfil.save()
        self.assertEqual(self.enviar(firma=firma).status_code, 200)
        self.assertEqual(RegistroCosecha.objects.get().entrega_uuid, original)
        nueva = self.enviar(firma=firma, uuid=str(uuid.uuid4()), fecha=(self.ahora + timedelta(minutes=3)).isoformat())
        self.assertEqual(nueva.status_code, 409)
        self.assertEqual(RegistroCosecha.objects.count(), 1)

    def test_registro_hora_original_tarifa_y_reintento_sin_duplicar(self):
        primero = self.enviar()
        self.assertEqual(primero.status_code, 200)
        self.assertTrue(primero.json()['creado'])
        registro = RegistroCosecha.objects.get()
        self.assertEqual(registro.registrada_en.isoformat(), self.entrega['fecha'])
        self.assertEqual((registro.unidad_aplicada, registro.tarifa_aplicada, registro.cantidad), ('CAPACHO', 500, 1))
        self.huerto.tarifa_pago = 700
        self.huerto.save()
        repetido = self.enviar()
        self.assertEqual(repetido.status_code, 200)
        self.assertFalse(repetido.json()['creado'])
        self.assertEqual(RegistroCosecha.objects.count(), 1)

    def test_sesion_expirada_no_es_confirmacion_y_puede_reintentar_despues(self):
        self.client.logout()
        self.assertEqual(self.enviar().status_code, 401)
        self.assertEqual(RegistroCosecha.objects.count(), 0)
        self.client.force_login(self.usuario)
        self.assertEqual(self.enviar().status_code, 200)

    def test_cambio_tarifa_no_escribe_ni_pierde_identificador(self):
        self.huerto.tarifa_pago = 700
        self.huerto.save()
        respuesta = self.enviar()
        self.assertEqual(respuesta.status_code, 409)
        self.assertEqual(respuesta.json()['actual']['tarifa'], 700)
        self.assertEqual(respuesta.json()['anterior']['tarifa'], 500)
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_cambio_cuartel_desactivacion_y_otra_planillera_no_escriben(self):
        self.cosechador.cuartel_asignado = None
        self.cosechador.save()
        self.assertEqual(self.enviar().status_code, 409)
        self.cosechador.usuario.is_active = False
        self.cosechador.usuario.save()
        self.assertEqual(self.enviar().status_code, 409)
        self.client.force_login(self.cosechador.usuario)
        self.assertEqual(self.enviar().status_code, 401)
        self.cosechador.usuario.is_active = True
        self.cosechador.usuario.save()
        self.client.force_login(self.cosechador.usuario)
        self.assertEqual(self.enviar().status_code, 403)
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_caducidad_no_impide_sincronizar_entrega_capturada_dentro_del_plazo(self):
        with patch('administracion.offline_views.timezone.now', return_value=self.ahora + timedelta(days=3)):
            self.assertEqual(self.enviar().status_code, 200)
        self.assertEqual(self.enviar(uuid=str(uuid.uuid4()), fecha=(self.ahora + timedelta(hours=25)).isoformat()).status_code, 409)

    def test_firma_uuid_cantidad_y_fecha_invalidos_no_escriben(self):
        for cambios in ({'firma': 'alterada'}, {'cantidad': 2}, {'cantidad': True}, {'uuid': 123}, {'fecha': '2026-01-01'}, {'uuid': 'invalido'},
                        {'fecha': (self.ahora - timedelta(minutes=1)).isoformat()}):
            with self.subTest(cambios=cambios):
                self.assertIn(self.enviar(**cambios).status_code, (400, 409))
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_intervalo_por_hora_captura_y_entregas_fuera_de_orden(self):
        self.assertEqual(self.enviar().status_code, 200)
        momento = self.ahora + timedelta(minutes=1)
        self.assertEqual(self.enviar(uuid=str(uuid.uuid4()), fecha=(momento + timedelta(seconds=29)).isoformat()).status_code, 409)
        self.assertEqual(self.enviar(uuid=str(uuid.uuid4()), fecha=(momento + timedelta(seconds=60)).isoformat()).status_code, 200)
        self.assertEqual(self.enviar(uuid=str(uuid.uuid4()), fecha=(momento + timedelta(seconds=30)).isoformat()).status_code, 200)
        self.assertEqual(RegistroCosecha.objects.count(), 3)

    def test_uuid_no_se_reutiliza_para_cambiar_fecha(self):
        self.assertEqual(self.enviar().status_code, 200)
        self.assertEqual(self.enviar(fecha=(self.ahora + timedelta(minutes=3)).isoformat()).status_code, 409)
        self.assertEqual(RegistroCosecha.objects.count(), 1)

    def test_sincronizar_otro_dia_conserva_fecha_local_de_cosecha(self):
        captura = timezone.now() - timedelta(days=1)
        with patch('administracion.offline_views.timezone.now', return_value=captura - timedelta(minutes=1)):
            paquete = self.client.post('/planillera/offline/preparar/').json()
        self.assertEqual(self.enviar(firma=paquete['firma'], fecha=captura.isoformat()).status_code, 200)
        registro = RegistroCosecha.objects.get()
        self.assertEqual(registro.fecha, timezone.localdate(captura))
        self.assertEqual(registro.registrada_en, captura)

    def test_csrf_en_preparacion_y_sincronizacion(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.usuario)
        for url in ('preparar', 'sincronizar'):
            self.assertEqual(cliente.post('/planillera/offline/' + url + '/').status_code, 403)
        token = cliente.get('/planillera/offline/estado/').json()['csrf']
        self.assertEqual(cliente.post('/planillera/offline/preparar/', HTTP_X_CSRFTOKEN=token).status_code, 200)

    def test_recordarme_no_autentica_otro_usuario_ni_omite_roles(self):
        cliente = Client()
        respuesta = cliente.post('/accounts/login/', {'username': self.usuario.username, 'password': 'clave-solo-pruebas', 'mantener_sesion': 'on'})
        self.assertEqual(respuesta.status_code, 302)
        self.assertTrue(86398 <= cliente.session.get_expiry_age() <= 86400)
        self.assertTrue(cliente.get('/planillera/offline/estado/').json()['preparar'])
        self.assertTrue(cliente.get('/planillera/offline/estado/').json()['actualizar'])
        self.assertEqual(Client().get('/planillera/offline/estado/').status_code, 401)
        preparado = cliente.post('/planillera/offline/preparar/')
        self.assertEqual(preparado.status_code, 200)
        self.assertEqual(preparado.json()['jornada']['trabajadores'][0]['qr'], str(self.cosechador.qr_uuid))
        self.assertFalse(cliente.get('/planillera/offline/estado/').json()['preparar'])
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_actualizacion_repetida_no_extiende_la_sesion(self):
        from django.test import RequestFactory
        from ..offline_views import preparar
        request = RequestFactory().post('/planillera/offline/preparar/')
        request.user = self.usuario
        request.session = self.client.session
        request.session.modified = False
        self.assertEqual(preparar(request).status_code, 200)
        self.assertFalse(request.session.modified)
        self.assertTrue(request.session['jornada_offline_autorizada'])

    def test_login_sin_recordar_no_autoriza_descarga_automatica(self):
        cliente = Client()
        cliente.post('/accounts/login/', {'username': self.usuario.username, 'password': 'clave-solo-pruebas'})
        datos = cliente.get('/planillera/offline/estado/').json()
        self.assertFalse(datos['preparar'])
        self.assertIs(datos['actualizar'], False)
        self.assertTrue(cliente.session.get_expire_at_browser_close())
        self.assertEqual(cliente.post('/planillera/offline/preparar/').status_code, 200)
        self.assertTrue(cliente.get('/planillera/offline/estado/').json()['actualizar'])

    def test_actualizar_no_extiende_plazo_offline_de_24_horas(self):
        limite = self.client.session['jornada_offline_hasta']
        with patch('administracion.offline_views.timezone.now', return_value=self.ahora + timedelta(hours=23)):
            renovada = self.client.post('/planillera/offline/preparar/')
        self.assertEqual(renovada.status_code, 200)
        self.assertEqual(renovada.json()['jornada']['hasta'], limite)
        with patch('administracion.offline_views.timezone.now', return_value=self.ahora + timedelta(hours=25)):
            vencida = self.client.post('/planillera/offline/preparar/')
        self.assertEqual(vencida.status_code, 401)
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_catalogo_sin_cambios_no_se_descarga_ni_extiende_autorizacion(self):
        respuesta = self.client.post('/planillera/offline/preparar/', {'firma': self.paquete['firma']})
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json(), {'sin_cambios': True, 'propietario': self.paquete['propietario'],
                                           'hasta': self.paquete['jornada']['hasta']})
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_condicional_detecta_tarifa_nombre_asignacion_y_usuario_inactivo(self):
        for campo, valor in (('tarifa_pago', 700), ('nombre', 'Huerto actualizado')):
            anterior = getattr(self.huerto, campo)
            setattr(self.huerto, campo, valor)
            self.huerto.save()
            respuesta = self.client.post('/planillera/offline/preparar/', {'firma': self.paquete['firma']}).json()
            self.assertIn('jornada', respuesta)
            self.assertEqual(respuesta['jornada']['hasta'], self.paquete['jornada']['hasta'])
            setattr(self.huerto, campo, anterior)
            self.huerto.save()
        self.cosechador.usuario.is_active = False
        self.cosechador.usuario.save()
        respuesta = self.client.post('/planillera/offline/preparar/', {'firma': self.paquete['firma']}).json()
        self.assertEqual(respuesta['jornada']['trabajadores'], [])
        self.cosechador.usuario.is_active = True
        self.cosechador.usuario.save()
        self.cosechador.cuartel_asignado = None
        self.cosechador.save()
        respuesta = self.client.post('/planillera/offline/preparar/', {'firma': self.paquete['firma']}).json()
        self.assertEqual(respuesta['jornada']['trabajadores'], [])
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_firma_alterada_o_de_otra_cuenta_no_confirma_un_catalogo_ajeno(self):
        ajena = dict(self.paquete['jornada'], propietario=str(uuid.uuid4()))
        for firma in ('alterada', signing.dumps(ajena, salt='agrokodit.jornada.v1')):
            respuesta = self.client.post('/planillera/offline/preparar/', {'firma': firma})
            self.assertEqual(respuesta.status_code, 200)
            self.assertEqual(respuesta.json()['propietario'], self.paquete['propietario'])
            self.assertIn('jornada', respuesta.json())

    def test_condicional_ignora_orden_de_colecciones_y_manual_descarga_completa(self):
        for numero in (1, 2):
            Cuadrilla.objects.create(nombre='Grupo ficticio ' + str(numero), planillera=self.usuario,
                                     cuartel=self.cosechador.cuartel_asignado, modalidad_pago='INDIVIDUAL')
        paquete = self.client.post('/planillera/offline/preparar/').json()
        anterior = dict(paquete['jornada'], cuadrillas=list(reversed(paquete['jornada']['cuadrillas'])))
        respuesta = self.client.post('/planillera/offline/preparar/', {'firma': signing.dumps(anterior, salt='agrokodit.jornada.v1')})
        self.assertTrue(respuesta.json()['sin_cambios'])
        self.assertIn('jornada', self.client.post('/planillera/offline/preparar/').json())

    def test_condicional_respeta_csrf_y_vencimiento_de_autorizacion(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.usuario)
        self.assertEqual(cliente.post('/planillera/offline/preparar/', {'firma': self.paquete['firma']}).status_code, 403)
        with patch('administracion.offline_views.timezone.now', return_value=self.ahora + timedelta(hours=25)):
            self.assertEqual(self.client.post('/planillera/offline/preparar/', {'firma': self.paquete['firma']}).status_code, 401)

    def test_cuadrilla_ajena_y_colectiva_sin_huerto_bin_no_se_descargan(self):
        otra = User.objects.create_user(username='otra')
        cuadrilla = Cuadrilla.objects.create(nombre='Otra', planillera=otra, cuartel=self.cosechador.cuartel_asignado, modalidad_pago='INDIVIDUAL')
        MiembroCuadrilla.objects.create(trabajador=self.cosechador, cuadrilla=cuadrilla)
        self.assertEqual(self.client.post('/planillera/offline/preparar/').json()['jornada']['trabajadores'], [])
        cuadrilla.planillera = self.usuario
        cuadrilla.modalidad_pago = 'COLECTIVO_BIN'
        cuadrilla.save()
        self.assertEqual(self.client.post('/planillera/offline/preparar/').json()['jornada']['trabajadores'], [])

    def test_otra_planillera_no_puede_sincronizar_firma_ajena(self):
        otra = User.objects.create_user(username='planillera-ajena')
        from ..models import Trabajador
        Trabajador.objects.create(rut='33333333-3', usuario=otra, cargo='Planillera/o')
        self.client.force_login(otra)
        self.assertEqual(self.enviar().status_code, 403)
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_diagnostico_cero_trabajadores_sin_inventar_asignaciones(self):
        self.cosechador.cuartel_asignado = None
        self.cosechador.save()
        datos = self.client.post('/planillera/offline/preparar/').json()
        self.assertEqual(datos['jornada']['trabajadores'], [])
        self.assertEqual(datos['diagnostico']['autorizados'], 0)
        self.assertEqual(datos['diagnostico']['sin_cuartel'], 0)
        self.assertEqual(datos['diagnostico']['descargados'], 0)
        self.cosechador.refresh_from_db()
        self.assertIsNone(self.cosechador.cuartel_asignado_id)

    def test_diagnostico_no_confunde_otra_unidad_con_error_indexeddb(self):
        self.huerto.tipo_unidad = 'KG'
        self.huerto.save()
        datos = self.client.post('/planillera/offline/preparar/').json()
        self.assertEqual(datos['diagnostico']['otra_unidad_o_modalidad'], 1)
        self.assertEqual(datos['diagnostico']['descargados'], 0)

    def test_error_de_guardado_no_deja_reserva_huerfana(self):
        with patch('administracion.tarifas_automaticas.obtener_tarifa_automatica', side_effect=RuntimeError('No mostrar este detalle')) as obtener:
            with self.assertLogs('administracion.offline_views', level='ERROR') as logs:
                respuesta = self.enviar()
            self.assertEqual(respuesta.status_code, 500)
            self.assertIn('referencia', respuesta.json())
            self.assertNotIn('No mostrar este detalle', respuesta.content.decode())
            self.assertNotIn('No mostrar este detalle', ''.join(logs.output))
            obtener.assert_called_once_with(huerto_id=self.huerto.pk, unidad='CAPACHO', precio=500)
        self.cosechador.refresh_from_db()
        self.assertIsNone(self.cosechador.ultima_entrega_uuid)
        self.assertEqual(self.enviar().status_code, 200)

    def test_consultas_nativas_djongo_para_intervalo_historico_sin_sql(self):
        conexion = Mock(vendor='djongo')
        esquema, registros, trabajadores = Mock(), Mock(), Mock()
        tablas = {RegistroCosecha._meta.db_table: registros,
                  self.cosechador._meta.db_table: trabajadores, '__schema__': esquema}
        conexion.connection.__getitem__ = Mock(side_effect=tablas.__getitem__)
        esquema.find_one.return_value = {'fields': {'registrada_en': {}, 'ultima_entrega_en': {}, 'ultima_entrega_uuid': {}}}
        registros.find_one.return_value = None
        trabajadores.find_one.return_value = {'ultima_entrega_en': None, 'ultima_entrega_uuid': None}
        trabajadores.find_one_and_update.return_value = {'rut': self.cosechador.pk}
        clave = uuid.uuid4()
        with patch.object(control_entregas, 'connection', conexion):
            anterior, reserva = control_entregas.reservar_entrega_historica(self.cosechador, clave, self.ahora, 30)
        self.assertEqual(anterior, (None, None))
        filtro = registros.find_one.call_args[0][0]
        self.assertEqual(set(filtro['registrada_en']), {'$gt', '$lt'})
        self.assertEqual(trabajadores.find_one_and_update.call_args[0][1]['$set']['ultima_entrega_uuid'], clave.hex)

    def test_regresion_uuid_nativo_djongo_no_coincide_con_texto_hex(self):
        # Es el formato real del driver BSON, no el almacenamiento de SQLite.
        clave_anterior = uuid.uuid4()
        conexion = Mock(vendor='djongo')
        conexion.features = DatabaseFeatures(conexion)
        campo = RegistroCosecha._meta.get_field('entrega_uuid')
        valor_djongo = campo.get_db_prep_value(clave_anterior, conexion)
        documento = BSON.encode({'entrega_uuid': valor_djongo}).decode()
        self.assertIsInstance(documento['entrega_uuid'], uuid.UUID)
        self.assertNotEqual(documento['entrega_uuid'], clave_anterior.hex)
        esquema, registros, trabajadores = Mock(), Mock(), Mock()
        tablas = {RegistroCosecha._meta.db_table: registros, self.cosechador._meta.db_table: trabajadores, '__schema__': esquema}
        conexion.connection.__getitem__ = Mock(side_effect=tablas.__getitem__)
        esquema.find_one.return_value = {'fields': {'registrada_en': {}, 'ultima_entrega_en': {}, 'ultima_entrega_uuid': {}}}
        def encontrar(filtro, *args, **kwargs):
            valor = filtro.get('entrega_uuid')
            if isinstance(valor, dict) and documento['entrega_uuid'] in valor.get('$in', []):
                return {'_id': 'ficticio'}
            return None
        registros.find_one.side_effect = encontrar
        trabajadores.find_one.return_value = {'ultima_entrega_en': control_entregas.fecha_mongo(self.ahora - timedelta(minutes=1)), 'ultima_entrega_uuid': clave_anterior.hex}
        trabajadores.find_one_and_update.return_value = trabajadores.find_one.return_value
        with patch.object(control_entregas, 'connection', conexion):
            control_entregas.reservar_entrega_historica(self.cosechador, uuid.uuid4(), self.ahora, 30)
        self.assertTrue(trabajadores.find_one_and_update.called)

    def test_dos_entregas_con_firmas_antiguas_sin_nombres_siguen_siendo_compatibles(self):
        from ..offline_views import SAL
        original = signing.loads(self.paquete['firma'], salt=SAL)
        for item in original['trabajadores']:
            for campo in ('nombre', 'cuartel', 'huerto'):
                item.pop(campo, None)
        firma = signing.dumps(original, salt=SAL, compress=True)
        primer_uuid = self.entrega['uuid']
        segunda = str(uuid.uuid4())
        fecha = self.ahora + timedelta(minutes=1, seconds=30)
        for _ in range(2):
            self.assertEqual(self.enviar(firma=firma).json()['confirmado'], primer_uuid)
            self.assertEqual(self.enviar(firma=firma, uuid=segunda, fecha=fecha.isoformat()).json()['confirmado'], segunda)
        self.assertEqual(RegistroCosecha.objects.count(), 2)
        self.assertEqual(set(str(r.entrega_uuid) for r in RegistroCosecha.objects.all()), {primer_uuid, segunda})


@override_settings(COSECHA_INTERVALO_SEGUNDOS=60, COSECHA_TRAZABILIDAD_ACTIVA=True)
class TrazabilidadTests(TestCase):
    def setUp(self):
        OfflineTests.setUp(self)

    enviar = OfflineTests.enviar

    def test_captura_recepcion_autoria_y_ubicacion_inmutables(self):
        import json
        from ..models import TrazabilidadCosecha
        self.assertEqual(self.enviar().status_code, 200)
        registro = RegistroCosecha.objects.get()
        detalle = TrazabilidadCosecha.objects.get(pk=registro.entrega_uuid)
        self.assertGreater(detalle.recibida_en, registro.registrada_en)
        self.assertEqual(detalle.planillera_identificador, self.usuario.pk)
        self.assertEqual(detalle.estado, 'CONFIRMADO')
        ubicacion = json.loads(detalle.ubicacion_historica)
        self.assertEqual(ubicacion['huerto'], 'Huerto ficticio')
        self.assertEqual(ubicacion['predio'], 'Predio ficticio')
        self.huerto.nombre = 'Nombre nuevo'
        self.huerto.save()
        self.assertEqual(self.enviar().status_code, 200)
        detalle.refresh_from_db()
        self.assertEqual(detalle.ubicacion_historica, json.dumps(ubicacion, ensure_ascii=False))
        self.assertEqual(TrazabilidadCosecha.objects.count(), 1)

    def test_juan_pedro_inmediatos_y_juan_solo_despues_de_60(self):
        from ..models import Trabajador
        usuario = User.objects.create_user(username='pedro-ficticio', first_name='Pedro')
        pedro = Trabajador.objects.create(rut='33333333-3', usuario=usuario, cargo='Temporero/a', cuartel_asignado=self.cosechador.cuartel_asignado)
        with patch('administracion.offline_views.timezone.now', return_value=self.ahora):
            self.entrega['firma'] = self.client.post('/planillera/offline/preparar/').json()['firma']
        self.assertEqual(self.enviar().status_code, 200)
        self.assertEqual(self.enviar(qr=str(pedro.qr_uuid), uuid=str(uuid.uuid4())).status_code, 200)
        fecha = self.ahora + timedelta(minutes=1)
        self.assertEqual(self.enviar(uuid=str(uuid.uuid4()), fecha=(fecha + timedelta(seconds=59)).isoformat()).status_code, 409)
        self.assertEqual(self.enviar(uuid=str(uuid.uuid4()), fecha=(fecha + timedelta(seconds=60)).isoformat()).status_code, 200)
        self.assertEqual(RegistroCosecha.objects.count(), 3)

    def test_historicos_no_se_rellenan_al_reintentar(self):
        from ..models import TrazabilidadCosecha
        with override_settings(COSECHA_TRAZABILIDAD_ACTIVA=False):
            self.assertEqual(self.enviar().status_code, 200)
        self.assertEqual(self.enviar().status_code, 200)
        self.assertFalse(TrazabilidadCosecha.objects.exists())

    def test_desactivada_no_consulta_la_coleccion_pendiente(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with override_settings(COSECHA_TRAZABILIDAD_ACTIVA=False), CaptureQueriesContext(connection) as consultas:
            self.assertEqual(self.enviar().status_code, 200)
        self.assertFalse(any('administracion_trazabilidadcosecha' in q['sql'] for q in consultas))

    def test_activacion_sin_esquema_rechaza_antes_de_insertar(self):
        with patch('administracion.trazabilidad.connection.introspection.table_names', return_value=[]):
            self.assertEqual(self.enviar().status_code, 409)
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_migracion_no_altera_registros_anteriores(self):
        from importlib import import_module
        from django.db.migrations import CreateModel
        migracion = import_module('administracion.migrations.0016_trazabilidad_cosecha').Migration('0016', 'administracion')
        self.assertEqual(len(migracion.operations), 1)
        self.assertIsInstance(migracion.operations[0], CreateModel)

    def test_sql_creacion_djongo_sin_alter_ni_conexion(self):
        from djongo.base import DatabaseWrapper
        from ..models import TrazabilidadCosecha
        conexion = DatabaseWrapper({'ENGINE': 'djongo', 'NAME': 'solo_compilacion_local', 'OPTIONS': {}, 'TIME_ZONE': None})
        with patch.object(conexion, 'ensure_connection', side_effect=AssertionError('No conectar')):
            with conexion.schema_editor(collect_sql=True, atomic=False) as editor:
                editor.create_model(TrazabilidadCosecha)
        sql = ' '.join(editor.collected_sql).upper()
        self.assertIn('CREATE TABLE', sql)
        self.assertIn('PRIMARY KEY', sql)
        self.assertNotIn('ALTER', sql)
        self.assertNotIn('SET DEFAULT', sql)

    def test_reanudar_recepcion_incompleta_conserva_fecha_original(self):
        from ..models import TrazabilidadCosecha
        from ..trazabilidad import guardar
        from django.utils.dateparse import parse_datetime
        registro = RegistroCosecha(entrega_uuid=uuid.UUID(self.entrega['uuid']), trabajador=self.cosechador,
            cuartel=self.cosechador.cuartel_asignado, cantidad=1, unidad_aplicada='CAPACHO', tarifa_aplicada=500,
            registrada_en=parse_datetime(self.entrega['fecha']))
        primera_recepcion = self.ahora + timedelta(minutes=10)
        guardar(registro, self.usuario, self.paquete['jornada']['trabajadores'][0], primera_recepcion)
        self.cosechador.ultima_entrega_en = registro.registrada_en
        self.cosechador.ultima_entrega_uuid = registro.entrega_uuid
        self.cosechador.save()
        self.assertEqual(self.enviar().status_code, 200)
        detalle = TrazabilidadCosecha.objects.get(pk=registro.entrega_uuid)
        self.assertEqual(detalle.recibida_en, primera_recepcion)
        self.assertEqual(detalle.estado, 'CONFIRMADO')
        self.assertEqual(RegistroCosecha.objects.count(), 1)

    def test_pendiente_antiguo_no_inventa_nombres_ni_predio(self):
        from ..models import TrazabilidadCosecha
        from ..offline_views import SAL
        paquete = signing.loads(self.paquete['firma'], salt=SAL)
        for item in paquete['trabajadores']:
            for campo in ('predio_id', 'predio', 'huerto', 'cuartel', 'nombre'):
                item.pop(campo, None)
        self.assertEqual(self.enviar(firma=signing.dumps(paquete, salt=SAL)).status_code, 200)
        datos = json.loads(TrazabilidadCosecha.objects.get().ubicacion_historica)
        for campo in ('predio_id', 'predio', 'huerto', 'cuartel'):
            self.assertIsNone(datos[campo])


class PantallaPublicaTests(SimpleTestCase):
    def test_mismo_formulario_sin_consultas_credenciales_csrf_ni_datos_privados(self):
        respuesta = self.client.get('/pwa/entregas/')
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'id="formRegistroCosecha"')
        self.assertNotContains(respuesta, 'csrfmiddlewaretoken')
        self.assertNotContains(respuesta, 'Cerrar sesión')
        self.assertFalse(respuesta.cookies)
        self.assertNotContains(respuesta, 'name="password"')
        self.assertContains(respuesta, 'Navegación local sin conexión')
        self.assertContains(respuesta, 'data-seccion="entregas"')
        self.assertContains(respuesta, 'data-seccion="cuadrillas"')
        self.assertNotContains(respuesta, 'data-seccion="pendientes"')
        self.assertNotContains(respuesta, 'data-seccion="historial"')
        self.assertContains(respuesta, 'id="contadorPendientes"')
        self.assertContains(respuesta, 'id="menuPlanillera"')
        self.assertContains(respuesta, 'id="recuperacionJornada"')
        self.assertNotContains(respuesta, 'id="recuperacionJornada" open')
        self.assertNotContains(respuesta, '>Iniciar sesión</a>')

    def test_carcasa_qr_sin_cuenta_y_sin_datos_privados(self):
        respuesta = self.client.get('/pwa/mi-qr/')
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'id="miCodigoQR"')
        self.assertNotContains(respuesta, 'csrfmiddlewaretoken')
        self.assertFalse(respuesta.cookies)


@override_settings(COSECHA_INTERVALO_SEGUNDOS=60)
class RegistroRapidoTests(TestCase):
    """Aportes colectivos y registros rápidos sobre datos ficticios aislados."""
    def setUp(self):
        from .tests_cuadrillas import CuadrillaTests
        CuadrillaTests.setUp(self)
        self.huerto.tarifa_pago = 12000
        self.huerto.save()
        self.ahora = timezone.now() - timedelta(minutes=5)
        with patch('administracion.offline_views.timezone.now', return_value=self.ahora):
            self.paquete = self.client.post('/planillera/offline/preparar/').json()
        self.entrega = {'firma': self.paquete['firma'], 'qr': str(self.cosechador.qr_uuid),
                        'uuid': str(uuid.uuid4()), 'cantidad': 1,
                        'fecha': (self.ahora + timedelta(minutes=1)).isoformat()}

    def enviar(self, **cambios):
        return self.client.post('/planillera/offline/sincronizar/', json.dumps(dict(self.entrega, **cambios)), content_type='application/json')

    def test_catalogo_colectivo_y_varias_cuadrillas_sin_asumir_un_cuartel(self):
        from ..models import Cuartel, Huerto, Trabajador
        huerto = Huerto.objects.create(nombre='Otro huerto autorizado', predio=self.huerto.predio, tipo_unidad='CAPACHO', tarifa_pago=600)
        cuartel = Cuartel.objects.create(nombre='Otro sector autorizado', huerto=huerto, hectareas=1)
        cuadrilla = Cuadrilla.objects.create(nombre='Individual autorizada', cuartel=cuartel, planillera=self.usuario, modalidad_pago='INDIVIDUAL')
        persona = User.objects.create_user(username='nueva-persona', first_name='Persona autorizada')
        trabajador = Trabajador.objects.create(rut='44444444-4', usuario=persona, cargo='Temporero/a', cuartel_asignado=cuartel)
        MiembroCuadrilla.objects.create(trabajador=trabajador, cuadrilla=cuadrilla)
        paquete = self.client.post('/planillera/offline/preparar/').json()['jornada']
        self.assertEqual(paquete['version'], 2)
        self.assertEqual({g['id'] for g in paquete['cuadrillas']}, {str(self.cuadrilla.pk), str(cuadrilla.pk)})
        personas = {p['qr']: p for p in paquete['trabajadores']}
        self.assertEqual(len(personas), 3)
        self.assertEqual((personas[str(self.cosechador.qr_uuid)]['modalidad'], personas[str(self.cosechador.qr_uuid)]['tarifa']), ('COLECTIVO_BIN', 0))
        self.assertEqual(personas[str(trabajador.qr_uuid)]['tarifa'], 600)
        self.assertNotIn(self.cosechador.pk, json.dumps(paquete))

    @override_settings(COSECHA_TRAZABILIDAD_ACTIVA=True)
    def test_aportes_offline_no_crean_bines_y_reparten_solo_su_valor(self):
        from ..models import BinCuadrilla, TrazabilidadCosecha
        from ..servicios_cuadrillas import registrar_bin, resumen_jornada
        self.assertEqual(self.enviar().status_code, 200)
        self.assertEqual(self.enviar(uuid=str(uuid.uuid4()), qr=str(self.otro.qr_uuid)).status_code, 200)
        self.assertEqual(BinCuadrilla.objects.count(), 0)
        for registro in RegistroCosecha.objects.all():
            self.assertEqual((registro.unidad_aplicada, registro.tarifa_aplicada, registro.cantidad), ('CAPACHO', 0, 1))
            self.assertEqual(registro.registrada_en.isoformat(), self.entrega['fecha'])
            trazabilidad = TrazabilidadCosecha.objects.get(pk=registro.entrega_uuid)
            self.assertGreater(trazabilidad.recibida_en, registro.registrada_en)
            self.assertEqual(trazabilidad.planillera_identificador, self.usuario.pk)
            self.assertEqual(json.loads(trazabilidad.ubicacion_historica)['cuadrilla_id'], str(self.cuadrilla.pk))
        bin, _ = registrar_bin(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, entrega_uuid=uuid.uuid4())
        self.assertEqual(bin.tarifa_aplicada, 12000)
        resumen = resumen_jornada(bin.jornada)
        self.assertEqual(resumen['total'], 12000)
        self.assertEqual(resumen['capachos'], 2)
        self.assertEqual(self.enviar().json()['creado'], False)
        self.assertEqual(RegistroCosecha.objects.count(), 2)
        self.assertEqual(TrazabilidadCosecha.objects.count(), 2)

    def test_cooldown_60_segundos_por_persona_y_uuid_antes_del_intervalo(self):
        self.assertEqual(self.enviar().status_code, 200)
        self.assertEqual(self.enviar(qr=str(self.otro.qr_uuid), uuid=str(uuid.uuid4())).status_code, 200)
        fecha = self.ahora + timedelta(minutes=1)
        self.assertEqual(self.enviar(uuid=str(uuid.uuid4()), fecha=(fecha + timedelta(seconds=59)).isoformat()).status_code, 409)
        self.assertFalse(self.enviar().json()['creado'])
        self.assertEqual(self.enviar(uuid=str(uuid.uuid4()), fecha=(fecha + timedelta(seconds=60)).isoformat()).status_code, 200)
        self.assertEqual(RegistroCosecha.objects.count(), 3)

    def test_cierre_y_tarifa_bin_cambiada_rechazan_nuevos_aportes(self):
        from ..servicios_cuadrillas import obtener_jornada
        self.huerto.tarifa_pago = 15000
        self.huerto.save()
        self.assertEqual(self.enviar().status_code, 409)
        self.huerto.tarifa_pago = 12000
        self.huerto.save()
        jornada = obtener_jornada(self.cuadrilla, fecha=timezone.localdate(self.ahora + timedelta(minutes=1)), crear=True)
        jornada.cerrada_en = timezone.now()
        jornada.save()
        self.assertEqual(self.enviar().status_code, 409)
        self.assertEqual(RegistroCosecha.objects.count(), 0)

    def test_renovar_no_reinterpreta_pendientes_tras_reasignar(self):
        self.assertEqual(self.enviar().status_code, 200)
        original = RegistroCosecha.objects.get().entrega_uuid
        nueva = Cuadrilla.objects.create(nombre='Otra cuadrilla autorizada', planillera=self.usuario,
            cuartel=self.cuadrilla.cuartel, modalidad_pago='COLECTIVO_BIN')
        MiembroCuadrilla.objects.filter(trabajador=self.cosechador).update(cuadrilla=nueva)
        renovada = self.client.post('/planillera/offline/preparar/').json()
        self.assertFalse(self.enviar().json()['creado'])
        self.assertEqual(RegistroCosecha.objects.get().entrega_uuid, original)
        self.assertEqual(self.enviar(uuid=str(uuid.uuid4())).status_code, 409)
        fecha = (self.ahora + timedelta(minutes=2)).isoformat()
        self.assertEqual(self.enviar(firma=renovada['firma'], uuid=str(uuid.uuid4()), fecha=fecha).status_code, 409)
        # No inventar una captura anterior al comienzo del paquete renovado.
        self.assertEqual(RegistroCosecha.objects.count(), 1)
        respuesta = self.enviar(firma=renovada['firma'], uuid=str(uuid.uuid4()), fecha=timezone.now().isoformat())
        self.assertEqual(respuesta.status_code, 200)
        nuevo = RegistroCosecha.objects.get(entrega_uuid=respuesta.json()['confirmado'])
        self.assertEqual(nuevo.jornada_cuadrilla.cuadrilla_id, nueva.pk)
        self.assertEqual(RegistroCosecha.objects.count(), 2)

    def test_paquete_v1_individual_puede_sincronizar_sin_migrar_pendientes(self):
        self.cuadrilla.modalidad_pago = 'INDIVIDUAL'
        self.cuadrilla.save()
        self.huerto.tipo_unidad = 'CAPACHO'
        self.huerto.save()
        with patch('administracion.offline_views.timezone.now', return_value=self.ahora):
            paquete = self.client.post('/planillera/offline/preparar/').json()['jornada']
        paquete['version'] = 1
        paquete.pop('cuadrillas')
        for item in paquete['trabajadores']:
            item.pop('modalidad'); item.pop('tarifa_bin')
        firma = signing.dumps(paquete, salt='agrokodit.jornada.v1', compress=True)
        self.assertEqual(self.enviar(firma=firma).status_code, 200)
        self.assertFalse(self.enviar(firma=firma).json()['creado'])

    @override_settings(COSECHA_INTERVALO_SEGUNDOS=0)
    def test_post_rapido_otras_unidades_y_qr_sin_guardar_rut_en_cliente(self):
        self.cuadrilla.modalidad_pago = 'INDIVIDUAL'
        self.cuadrilla.save()
        for unidad, cantidad in (('CAJA', 6), ('KG', 2.5), ('BIN', 1)):
            self.huerto.tipo_unidad = unidad
            self.huerto.save()
            clave = str(uuid.uuid4())
            datos = {'trabajador': str(self.cosechador.qr_uuid), 'trabajador_qr': str(self.cosechador.qr_uuid),
                     'cantidad': cantidad, 'entrega_uuid': clave}
            respuesta = self.client.post('/planillera/', datos, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
            self.assertEqual(respuesta.status_code, 200)
            self.assertEqual(respuesta.json()['confirmado'], clave)
            self.assertFalse(self.client.post('/planillera/', datos, HTTP_X_REQUESTED_WITH='XMLHttpRequest').json()['creado'])
            registro = RegistroCosecha.objects.get(entrega_uuid=clave)
            self.assertEqual((registro.unidad_aplicada, registro.cantidad, registro.tarifa_aplicada), (unidad, cantidad, 12000))

    def test_post_rapido_colectivo_exige_uno_y_conserva_csrf(self):
        datos = {'trabajador': self.cosechador.pk, 'cantidad': 6, 'entrega_uuid': str(uuid.uuid4())}
        self.assertEqual(self.client.post('/planillera/', datos, HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 400)
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.usuario)
        datos['cantidad'] = 1
        self.assertEqual(cliente.post('/planillera/', datos, HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 403)
        self.assertEqual(RegistroCosecha.objects.count(), 0)

    @override_settings(COSECHA_TRAZABILIDAD_ACTIVA=True)
    def test_qr_devuelve_ultima_y_rechazo_cooldown_no_duplica(self):
        from django.urls import reverse
        from ..models import TrazabilidadCosecha
        clave = str(uuid.uuid4())
        datos = {'trabajador_qr': str(self.cosechador.qr_uuid), 'cantidad': 1, 'entrega_uuid': clave}
        respuesta = self.client.post('/planillera/', datos, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(respuesta.status_code, 200)
        registro = RegistroCosecha.objects.get()
        recibida = TrazabilidadCosecha.objects.get(pk=clave).recibida_en
        identificada = self.client.get(reverse('identificar_qr'), {'identificador': str(self.cosechador.qr_uuid)}).json()
        self.assertEqual(identificada['ultima'], registro.registrada_en.isoformat())
        rechazo = self.client.post('/planillera/', dict(datos, entrega_uuid=str(uuid.uuid4())), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(rechazo.status_code, 409)
        self.assertEqual(rechazo.json()['codigo'], 'cooldown')
        self.assertEqual(rechazo.json()['fase'], 'registro')
        self.assertFalse(rechazo.json()['guardado'])
        self.assertTrue(1 <= rechazo.json()['espera_segundos'] <= 60)
        self.assertIn('Espera ', rechazo.json()['error_usuario'])
        with patch('administracion.services.reservar_entrega', side_effect=AssertionError('Un reintento no reserva otra cosecha')):
            repetida = self.client.post('/planillera/', datos, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(repetida.status_code, 200)
        self.assertFalse(repetida.json()['creado'])
        self.assertEqual(repetida.json()['confirmado'], clave)
        self.assertEqual(RegistroCosecha.objects.count(), 1)
        self.assertEqual(TrazabilidadCosecha.objects.get(pk=clave).recibida_en, recibida)

    def test_diagnostico_seguro_de_campos_invalidos(self):
        clave = str(uuid.uuid4())
        datos = {'trabajador': self.cosechador.pk, 'trabajador_qr': str(self.cosechador.qr_uuid),
                 'cantidad': 'cantidad-invalida', 'entrega_uuid': clave}
        respuesta = self.client.post('/planillera/', datos, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(respuesta.status_code, 400)
        diagnostico = respuesta.json()
        self.assertEqual(diagnostico['fase'], 'formulario')
        self.assertEqual(diagnostico['campos'], ['cantidad'])
        self.assertFalse(diagnostico['guardado'])
        self.assertIn('Cantidad:', diagnostico['error_usuario'])
        for sensible in (clave, self.cosechador.pk, str(self.cosechador.qr_uuid), 'cantidad-invalida'):
            self.assertNotIn(sensible, respuesta.content.decode())
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_servidor_deriva_cuartel_jornada_y_unidad_sin_confiar_en_cliente(self):
        datos = {'trabajador_qr': str(self.cosechador.qr_uuid), 'cantidad': 1, 'entrega_uuid': str(uuid.uuid4()),
                 'cuadrilla': str(uuid.uuid4()), 'jornada': str(uuid.uuid4()), 'unidad': 'CAJA', 'tarifa': 999999}
        respuesta = self.client.post('/planillera/', datos, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(respuesta.status_code, 200)
        registro = RegistroCosecha.objects.get()
        self.assertEqual(registro.trabajador_id, self.cosechador.pk)
        self.assertEqual(registro.cuartel_id, self.cuadrilla.cuartel_id)
        self.assertEqual(registro.jornada_cuadrilla.cuadrilla_id, self.cuadrilla.pk)
        self.assertEqual((registro.unidad_aplicada, registro.cantidad, registro.tarifa_aplicada), ('CAPACHO', 1, 0))

    def test_jornada_cerrada_devuelve_motivo_y_no_crea_otra_cosecha(self):
        from ..servicios_cuadrillas import obtener_jornada
        jornada = obtener_jornada(self.cuadrilla, crear=True)
        jornada.cerrada_en = timezone.now()
        jornada.save()
        respuesta = self.client.post('/planillera/', {'trabajador_qr': str(self.cosechador.qr_uuid),
            'cantidad': 1, 'entrega_uuid': str(uuid.uuid4())}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('cerrada', respuesta.json()['error_usuario'])
        self.assertEqual(respuesta.json()['fase'], 'registro')
        self.assertFalse(respuesta.json()['guardado'])
        self.assertFalse(RegistroCosecha.objects.exists())
