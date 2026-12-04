import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.db import connection
from django.test.utils import CaptureQueriesContext

from ..forms import trabajadores_cosecha
from ..models import Cuartel, Huerto, Predio, RegistroCosecha, Tarifa, Trabajador
from ..services import registrar_cosecha


@override_settings(COSECHA_INTERVALO_SEGUNDOS=0)
class PlanilleraTests(TestCase):
    def setUp(self):
        self.usuario = User.objects.create_user(username='11111111-1', password='clave-solo-pruebas')
        self.perfil = Trabajador.objects.create(rut='11111111-1', usuario=self.usuario, cargo='Planillera/o')
        predio = Predio.objects.create(nombre='Predio ficticio', ubicacion='Prueba')
        self.huerto = Huerto.objects.create(nombre='Huerto ficticio', predio=predio, tipo_unidad='CAJA', tarifa_pago=500)
        cuartel = Cuartel.objects.create(nombre='Cuartel ficticio', huerto=self.huerto, hectareas=1)
        # Autorización explícita para los registros individuales de esta prueba aislada.
        self.perfil.cuartel_asignado = cuartel
        self.perfil.save(update_fields=['cuartel_asignado'])
        usuario = User.objects.create_user(username='22222222-2', first_name='Cosechador de prueba')
        self.cosechador = Trabajador.objects.create(rut='22222222-2', usuario=usuario, cargo='Temporero/a', cuartel_asignado=cuartel)
        self.url = reverse('planillera')

    def test_get_conserva_modalidades_historicas_y_selector_autorizado(self):
        from datetime import timedelta
        from django.utils import timezone
        from ..models import Cuadrilla, MiembroCuadrilla, JornadaCuadrilla
        from ..servicios_cuadrillas import datos_modalidad
        hoy = timezone.localdate()
        referencias = {}
        casos = (
            ('individual-sin-jornada', 'INDIVIDUAL', None, False, 0),
            ('colectivo-sin-jornada', 'COLECTIVO_BIN', None, False, 0),
            ('individual-abierta', 'COLECTIVO_BIN', 'INDIVIDUAL', False, 0),
            ('individual-cerrada', 'COLECTIVO_BIN', 'INDIVIDUAL', True, 0),
            ('colectivo-abierta', 'INDIVIDUAL', 'COLECTIVO_BIN', False, 0),
            ('colectivo-cerrada', 'INDIVIDUAL', 'COLECTIVO_BIN', True, 0),
            ('otra-fecha', 'INDIVIDUAL', 'COLECTIVO_BIN', True, -1),
        )
        for i, (nombre, actual, historica, cerrada, dias) in enumerate(casos):
            huerto = Huerto.objects.create(nombre=nombre, predio=self.huerto.predio,
                                          tipo_unidad='BIN', tarifa_pago=700+i)
            cuartel = Cuartel.objects.create(nombre=nombre, huerto=huerto, hectareas=1)
            grupo = Cuadrilla.objects.create(nombre=nombre, cuartel=cuartel,
                                            planillera=self.usuario, modalidad_pago=actual)
            cuenta = User.objects.create_user(username=nombre, first_name=nombre)
            trabajador = Trabajador.objects.create(rut='caso-' + str(i), usuario=cuenta,
                        cargo='Temporero/a', cuartel_asignado=cuartel)
            MiembroCuadrilla.objects.create(trabajador=trabajador, cuadrilla=grupo)
            if historica:
                fecha = hoy + timedelta(days=dias)
                JornadaCuadrilla.objects.create(pk=uuid.uuid5(grupo.pk, fecha.isoformat()),
                    cuadrilla=grupo, fecha=fecha, modalidad_pago=historica,
                    cerrada_en=timezone.now() if cerrada else None)
            efectiva = historica if historica and dias == 0 else actual
            esperado = {'cuadrilla_nombre': nombre}
            if efectiva == 'COLECTIVO_BIN':
                esperado.update(tipo_unidad='CAPACHO', unidad='Capachos (aporte a cuadrilla)',
                                tarifa=0, aporte=True)
            self.assertEqual(datos_modalidad(trabajador), esperado)
            referencias[trabajador.pk] = (trabajador, esperado, huerto, cuartel)
        pendiente = User.objects.create_user(username='pendiente-lote')
        sin_cuartel = Trabajador.objects.create(rut='sin-cuartel', usuario=pendiente, cargo='Temporero/a')
        self.client.force_login(self.usuario)
        respuesta = self.client.get(self.url)
        datos = respuesta.context['datos_trabajadores']
        self.assertEqual(list(datos), sorted([self.cosechador.pk, *referencias]))
        self.assertNotIn(sin_cuartel.pk, datos)
        self.assertNotIn('cuadrilla_nombre', datos[self.cosechador.pk])
        self.assertEqual((datos[self.cosechador.pk]['tipo_unidad'], datos[self.cosechador.pk]['tarifa']), ('CAJA', 500))
        for rut, (trabajador, esperado, huerto, cuartel) in referencias.items():
            original = {'qr_uuid': str(trabajador.qr_uuid), 'cuartel': cuartel.nombre,
                'huerto': huerto.nombre, 'predio': huerto.predio.nombre, 'ultima': None,
                'unidad': 'Bines', 'tipo_unidad': 'BIN', 'tarifa': huerto.tarifa_pago}
            original.update(esperado)
            self.assertEqual(datos[rut], original)
        self.assertEqual([t.pk for t in respuesta.context['formulario'].fields['trabajador'].queryset], list(datos))

    def test_get_sin_asignaciones_muestra_selector_vacio(self):
        self.perfil.cuartel_asignado = None
        self.perfil.save(update_fields=['cuartel_asignado'])
        self.client.force_login(self.usuario)
        with CaptureQueriesContext(connection) as consultas:
            respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.context['datos_trabajadores'], {})
        self.assertEqual(list(respuesta.context['formulario'].fields['trabajador'].queryset), [])
        self.assertIsNone(respuesta.context['cuadrilla_actual'])
        self.assertEqual(respuesta.context['resumen_cuadrilla']['cantidad_entregas'], 0)
        self.assertFalse(any('FROM "administracion_jornadacuadrilla"' in q['sql'] for q in consultas))

    def test_post_revalida_asignacion_despues_de_preparar_get(self):
        from ..models import Cuadrilla, MiembroCuadrilla
        self.huerto.tipo_unidad = 'BIN'
        self.huerto.save()
        grupo = Cuadrilla.objects.create(nombre='Lote fresco', cuartel=self.cosechador.cuartel_asignado,
                                        planillera=self.usuario, modalidad_pago='COLECTIVO_BIN')
        MiembroCuadrilla.objects.create(trabajador=self.cosechador, cuadrilla=grupo)
        self.client.force_login(self.usuario)
        pagina = self.client.get(self.url)
        self.assertTrue(pagina.context['datos_trabajadores'][self.cosechador.pk]['aporte'])
        otra = User.objects.create_user(username='nueva-responsable-lote')
        Cuadrilla.objects.filter(pk=grupo.pk).update(planillera=otra)
        respuesta = self.client.post(self.url, {'trabajador': self.cosechador.pk,
            'trabajador_qr': str(self.cosechador.qr_uuid), 'cantidad': 1,
            'entrega_uuid': str(pagina.context['formulario'].initial['entrega_uuid'])},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(respuesta.status_code, 400)
        self.assertEqual(respuesta.json()['codigo'], 'trabajador_no_autorizado')
        with self.assertRaises(PermissionDenied):
            self.registrar(cantidad=1)
        self.assertEqual(RegistroCosecha.objects.count(), 0)
        self.assertEqual(Tarifa.objects.count(), 0)

    def registrar(self, **cambios):
        datos = dict(usuario=self.usuario, trabajador_rut=self.cosechador.pk, cantidad=2)
        datos.update(cambios)
        return registrar_cosecha(**datos)

    def test_consulta_sin_join_filtra_activos_y_cargos(self):
        # Regresión: Djongo rechazaba JOIN junto con el booleano sin comparación.
        inactivo = User.objects.create_user(username='inactivo', is_active=False)
        Trabajador.objects.create(rut='33333333-3', usuario=inactivo, cargo='Temporero/a')
        otro = User.objects.create_user(username='otro-cargo')
        Trabajador.objects.create(rut='44444444-4', usuario=otro, cargo='Recursos Humanos')
        with CaptureQueriesContext(connection) as consultas:
            trabajadores = list(trabajadores_cosecha())
        self.assertEqual([trabajador.pk for trabajador in trabajadores], [self.cosechador.pk])
        self.assertEqual(len(consultas), 2)
        for consulta in consultas:
            self.assertNotIn('JOIN', consulta['sql'].upper())
            self.assertEqual(consulta['sql'].upper().count('SELECT'), 1)
        self.assertIn('"is_active" IN', consultas[0]['sql'])

    def test_consulta_sin_usuarios_activos_no_muestra_trabajadores(self):
        User.objects.all().update(is_active=False)
        self.assertEqual(list(trabajadores_cosecha()), [])

    def test_sin_cuadrilla_solo_cuarteles_autorizados_por_perfil_o_grupo(self):
        from ..models import Cuadrilla, MiembroCuadrilla
        otro = Cuartel.objects.create(nombre='Cuartel ajeno ficticio', huerto=self.huerto, hectareas=1)
        self.cosechador.cuartel_asignado = otro
        self.cosechador.save()
        self.assertEqual(list(trabajadores_cosecha(self.usuario)), [])
        with self.assertRaises(PermissionDenied):
            self.registrar()
        grupo = Cuadrilla.objects.create(nombre='Cuadrilla autorizada', cuartel=otro,
                                        planillera=self.usuario, modalidad_pago='INDIVIDUAL')
        self.assertEqual(list(trabajadores_cosecha(self.usuario)), [self.cosechador])
        self.assertTrue(self.registrar()[1])
        self.assertFalse(MiembroCuadrilla.objects.filter(trabajador=self.cosechador).exists())

    def test_cuadrilla_ajena_no_se_autoriza_por_coincidir_cuartel(self):
        from ..models import Cuadrilla, MiembroCuadrilla
        otra = User.objects.create_user(username='planillera-ajena-ficticia')
        grupo = Cuadrilla.objects.create(nombre='Ajena', cuartel=self.cosechador.cuartel_asignado,
                                        planillera=otra, modalidad_pago='INDIVIDUAL')
        MiembroCuadrilla.objects.create(cuadrilla=grupo, trabajador=self.cosechador)
        self.assertEqual(list(trabajadores_cosecha(self.usuario)), [])
        with self.assertRaises(PermissionDenied):
            self.registrar()
        self.assertEqual(RegistroCosecha.objects.count(), 0)

    def test_planillera_sin_asignaciones_no_tiene_acceso_general(self):
        self.perfil.cuartel_asignado = None
        self.perfil.save()
        self.assertEqual(list(trabajadores_cosecha(self.usuario)), [])
        with self.assertRaises(PermissionDenied):
            self.registrar()
        self.assertEqual(RegistroCosecha.objects.count(), 0)

    def test_escenario_cuartel_1_no_autorizado_desde_cuadrillas_cuartel_3(self):
        from ..models import Cuadrilla
        self.perfil.cuartel_asignado = None
        self.perfil.save()
        otro = Cuartel.objects.create(nombre='Cuartel 3 ficticio', huerto=self.huerto, hectareas=1)
        Cuadrilla.objects.create(nombre='Sector Norte ficticio', cuartel=otro,
                                planillera=self.usuario, modalidad_pago='INDIVIDUAL')
        self.client.force_login(self.usuario)
        consulta = self.client.post(reverse('buscar_trabajador_jornada'), {'consulta': self.cosechador.pk})
        self.assertEqual(consulta.json()['trabajadores'], [])
        self.assertEqual(self.client.get(reverse('identificar_qr'), {'identificador': self.cosechador.qr_uuid}).status_code, 404)
        formulario = self.client.get(self.url).context['formulario']
        self.assertEqual(list(formulario.fields['trabajador'].queryset), [])
        with self.assertRaises(PermissionDenied):
            self.registrar()
        self.assertEqual(RegistroCosecha.objects.count(), 0)

    def test_lista_manual_no_muestra_el_rut_completo(self):
        self.client.force_login(self.usuario)
        formulario = self.client.get(self.url).context['formulario']
        etiqueta = formulario.fields['trabajador'].label_from_instance(self.cosechador)
        self.assertEqual(etiqueta, 'Cosechador de prueba')
        self.assertNotIn(self.cosechador.pk, etiqueta)

    def test_cargos_actual_y_capitalizacion_antigua_acceden(self):
        for cargo in ('Planillera/o', 'PLanillera/o'):
            self.perfil.cargo = cargo
            self.perfil.save()
            self.client.force_login(self.usuario)
            with self.subTest(cargo=cargo):
                self.assertEqual(self.client.get(self.url).status_code, 200)
                self.assertRedirects(self.client.get(reverse('inicio')), self.url, fetch_redirect_response=False)
                self.assertContains(self.client.get(self.url), 'Panel de Planillera/o')

    def test_anonimo_y_otros_roles_no_registran(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
        for cargo in ('Temporero/a', 'Recursos Humanos', 'Jefe/a de Cuadrilla', 'Administrador'):
            self.perfil.cargo = cargo
            self.perfil.save()
            self.client.force_login(self.usuario)
            with self.subTest(cargo=cargo):
                self.assertEqual(self.client.post(self.url, {}).status_code, 403)
                with self.assertRaises(PermissionDenied):
                    self.registrar()
        self.assertEqual(RegistroCosecha.objects.count(), 0)

    def test_servicio_rechaza_cantidades_invalidas(self):
        for cantidad in (0, -1, 'nan', 'inf', '-inf', '', 'texto'):
            with self.subTest(cantidad=cantidad), self.assertRaises(ValidationError):
                self.registrar(cantidad=cantidad)
        self.assertFalse(RegistroCosecha.objects.exists())
        self.assertFalse(Tarifa.objects.exists())

    def test_servicio_rechaza_sin_cuartel_o_cosechador_inactivo(self):
        self.cosechador.cuartel_asignado = None
        self.cosechador.save()
        with self.assertRaises(ValidationError):
            self.registrar()
        usuario = self.cosechador.usuario
        usuario.is_active = False
        usuario.save()
        with self.assertRaises(ValidationError):
            self.registrar()
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_registra_cuatro_unidades_y_conserva_tarifa(self):
        for unidad, _ in Huerto.UNIDADES_COSECHA:
            self.huerto.tipo_unidad = unidad
            self.huerto.save()
            registro, creado = self.registrar(cantidad=1 if unidad == 'CAPACHO' else 2.5)
            self.assertTrue(creado)
            registro.refresh_from_db()
            self.assertEqual(registro.unidad_aplicada, unidad)
            self.assertEqual(registro.tarifa_aplicada, 500)
            self.assertEqual(registro.cuartel_id, self.cosechador.cuartel_asignado_id)
            self.assertIsNotNone(registro.fecha)
            registro.tarifa.full_clean()
        self.huerto.tarifa_pago = 900
        self.huerto.save()
        registro.refresh_from_db()
        self.assertEqual(registro.tarifa_aplicada, 500)

    def test_reintento_uuid_no_duplica_y_detecta_conflictos(self):
        identificador = uuid.uuid4()
        primero, _ = self.registrar(entrega_uuid=identificador)
        segundo, creado = self.registrar(entrega_uuid=str(identificador))
        self.assertFalse(creado)
        self.assertEqual(primero.pk, segundo.pk)
        self.assertEqual(RegistroCosecha.objects.count(), 1)
        with self.assertRaises(ValidationError):
            self.registrar(entrega_uuid=identificador, cantidad=3)

    def test_consulta_real_del_servicio_es_traducible_por_djongo(self):
        import djongo
        from djongo.base import DatabaseWrapper
        from djongo.exceptions import SQLDecodeError
        from djongo.sql2mongo.query import Query
        from django.db.models.query import QuerySet
        from ..tarifas_automaticas import obtener_tarifa_automatica
        self.assertEqual(djongo.__version__, '1.3.7', 'Ejecuta esta regresión con .venv.')
        # Desde 0020 el servicio resuelve por clave; el manager original ya no se usa.
        with patch('administracion.tarifas_automaticas.obtener_tarifa_automatica', wraps=obtener_tarifa_automatica) as resolver, \
             patch.object(QuerySet, 'get_or_create', autospec=True, side_effect=QuerySet.get_or_create) as obtener:
            registro, creado = self.registrar()
        resolver.assert_called_once_with(huerto_id=self.huerto.pk, unidad='CAJA', precio=500)
        obtener.assert_called_once()
        self.assertTrue(creado)
        registro.refresh_from_db()
        self.assertFalse(registro.tarifa.activa)
        datos = dict(obtener.call_args.kwargs)
        self.assertEqual(datos.pop('defaults'), {
            'nombre': f'Cosecha huerto {self.huerto.pk} · CAJA', 'tipo_unidad': 'caja',
            'precio': 500, 'activa': False,
        })
        self.assertEqual(datos, {'clave_automatica': f'v1:h{self.huerto.pk}:uCAJA:p500:a0'})
        self.assertEqual(registro.tarifa.clave_automatica, datos['clave_automatica'])
        self.assertNotIn('activa', datos)
        # Usar el compilador y traductor reales, con MongoDB simulado y sin red.
        backend = DatabaseWrapper({'NAME': 'solo_simulado', 'ENGINE': 'djongo'}, alias='solo_simulado')
        def traducir(filtros):
            consulta = Tarifa.objects.filter(**filtros).query
            consulta.set_limits(high=21)
            sql, parametros = consulta.get_compiler(connection=backend).as_sql()
            base = MagicMock()
            resultado = Query(MagicMock(), base, SimpleNamespace(enforce_schema=False, cached_collections=set()), sql, parametros)
            list(resultado)
            base.__getitem__.return_value.insert_many.assert_not_called()
            return sql
        with patch.object(backend, 'ensure_connection', side_effect=AssertionError('Sin conexión real')), \
             patch('socket.socket.connect', side_effect=AssertionError('Sin red')), \
             patch('socket.getaddrinfo', side_effect=AssertionError('Sin DNS')):
            sql = traducir(datos)
            self.assertIn('"clave_automatica" =', sql)
            self.assertNotIn('NOT "administracion_tarifa"."activa"', sql)
            # Conservar también la regresión anterior: IN es traducible, NOT no.
            antigua = {'nombre': registro.tarifa.nombre, 'tipo_unidad': 'caja',
                       'precio': 500, 'activa__in': [False]}
            self.assertIn('"activa" IN', traducir(antigua))
            antigua.pop('activa__in')
            antigua['activa'] = False
            # Control: la consulta anterior reproduce la incompatibilidad conocida.
            with self.assertRaises(SQLDecodeError):
                traducir(antigua)

    def test_resolver_tarifa_djongo_usa_clave_nativa_sin_consulta_booleana(self):
        from .. import tarifas_automaticas
        clave = f'v1:h{self.huerto.pk}:uCAJA:p500:a0'
        documento = {'id': 123, 'clave_automatica': clave,
                     'nombre': f'Cosecha huerto {self.huerto.pk} · CAJA',
                     'tipo_unidad': 'caja', 'precio': 500, 'activa': False}
        base = MagicMock(name='mongo_simulado')
        base.name = 'solo_simulado'
        conexion = MagicMock(vendor='djongo', settings_dict={'NAME': base.name}, connection=base)
        tarifas, esquema = MagicMock(), MagicMock()
        base.__getitem__.side_effect = {Tarifa._meta.db_table: tarifas, '__schema__': esquema}.__getitem__
        base.list_collection_names.return_value = [Tarifa._meta.db_table, '__schema__']
        tarifas.list_indexes.return_value = [{'name': 'tarifa_auto_clave_unica',
            'key': {'clave_automatica': 1}, 'unique': True,
            'partialFilterExpression': {'clave_automatica': {'$type': 'string'}}}]
        esquema.find_one.return_value = {'fields': {'clave_automatica': {'type_code': 'string'}}}
        tarifas.find_one.return_value = documento
        # Ejecutar la rama real de Djongo, con Mongo simulado y cualquier ORM/red prohibidos.
        with patch.object(tarifas_automaticas, 'connections', {'default': conexion}), \
             patch.object(Tarifa.objects, 'using', side_effect=AssertionError('Sin SQL')), \
             patch('socket.socket.connect', side_effect=AssertionError('Sin red')):
            tarifa, creada = tarifas_automaticas.obtener_tarifa_automatica(
                huerto_id=self.huerto.pk, unidad='CAJA', precio=500)
        conexion.ensure_connection.assert_called_once_with()
        tarifas.find_one.assert_called_once_with({'clave_automatica': clave})
        self.assertFalse(creada)
        self.assertEqual(tarifa.pk, 123)
        self.assertFalse(tarifa.activa)
        self.assertEqual(tarifa.precio, 500)
        tarifas.update_one.assert_not_called()
        esquema.find_one_and_update.assert_not_called()

    def test_tarifa_inactiva_se_crea_y_reutiliza_sin_tocar_la_activa(self):
        activa = Tarifa.objects.create(
            nombre=f'Cosecha huerto {self.huerto.pk} · CAJA', tipo_unidad='caja', precio=500, activa=True,
        )
        primero, _ = self.registrar()
        segundo, _ = self.registrar()
        self.assertEqual(primero.tarifa_id, segundo.tarifa_id)
        self.assertNotEqual(primero.tarifa_id, activa.pk)
        self.assertFalse(primero.tarifa.activa)
        activa.refresh_from_db()
        self.assertTrue(activa.activa)
        self.assertEqual(Tarifa.objects.count(), 2)

    def test_reintento_tras_cambio_de_precio_conserva_la_entrega_original(self):
        identificador = uuid.uuid4()
        primero, _ = self.registrar(entrega_uuid=identificador)
        self.huerto.tarifa_pago = 900
        self.huerto.save()
        repetido, creado = self.registrar(entrega_uuid=identificador)
        self.assertFalse(creado)
        self.assertEqual(repetido.pk, primero.pk)
        self.assertEqual(repetido.tarifa_aplicada, 500)
        self.assertEqual(RegistroCosecha.objects.count(), 1)
        self.assertEqual(Tarifa.objects.count(), 1)

    def test_post_valido_ignora_tarifa_y_cuartel_manipulados(self):
        self.client.force_login(self.usuario)
        datos = {'trabajador': self.cosechador.pk, 'cantidad': '3.5', 'entrega_uuid': str(uuid.uuid4()),
                 'tarifa_aplicada': '999999', 'unidad_aplicada': 'BIN', 'cuartel': '999'}
        self.assertRedirects(self.client.post(self.url, datos), self.url)
        registro = RegistroCosecha.objects.get()
        self.assertEqual((registro.cantidad, registro.unidad_aplicada, registro.tarifa_aplicada), (3.5, 'CAJA', 500))
        self.assertEqual(registro.cuartel_id, self.cosechador.cuartel_asignado_id)
        self.assertRedirects(self.client.post(self.url, datos), self.url)
        self.assertEqual(RegistroCosecha.objects.count(), 1)

    def test_formulario_invalido_no_escribe(self):
        self.client.force_login(self.usuario)
        for cambios in ({'cantidad': '-1'}, {'trabajador': 'no-existe'}, {'entrega_uuid': 'invalido'}):
            datos = {'trabajador': self.cosechador.pk, 'cantidad': '2', 'entrega_uuid': str(uuid.uuid4())}
            datos.update(cambios)
            self.assertEqual(self.client.post(self.url, datos).status_code, 200)
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_post_requiere_csrf(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.usuario)
        respuesta = cliente.get(self.url)
        self.assertEqual(respuesta.status_code, 200)
        datos = {'trabajador': self.cosechador.pk, 'cantidad': '2', 'entrega_uuid': str(uuid.uuid4())}
        self.assertEqual(cliente.post(self.url, datos).status_code, 403)
        self.assertFalse(RegistroCosecha.objects.exists())
        datos['csrfmiddlewaretoken'] = cliente.cookies['csrftoken'].value
        self.assertEqual(cliente.post(self.url, datos).status_code, 302)
        self.assertEqual(RegistroCosecha.objects.count(), 1)
