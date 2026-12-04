from .apoyo_administrador import administrador_ficticio
"""SQLite en memoria y traductor Djongo simulado; nunca utiliza Atlas."""
import json
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib import admin
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from ..integridad import (CuartelValidadoForm, HuertoValidadoForm, comprobar_eliminacion,
                        eliminar_geografico)
from ..models import (Predio, Huerto, Cuartel, Trabajador, Tarifa, RegistroCosecha,
                     Cuadrilla, MiembroCuadrilla, JornadaCuadrilla, BinCuadrilla,
                     TrazabilidadCosecha, AsignacionJefeCuadrilla)


class IntegridadHistorialTests(TestCase):
    def setUp(self):
        from .tests_planillera import PlanilleraTests
        PlanilleraTests.setUp(self)
        self.cuartel = self.cosechador.cuartel_asignado
        self.predio = self.huerto.predio
        self.admin = User.objects.create_superuser('admin-integridad', 'solo@test.invalid', 'Prueba-aislada-2026!')
        administrador_ficticio(self.admin)
        self.jefe = User.objects.create_user('jefe-integridad')
        Trabajador.objects.create(rut='jefe-ficticio', usuario=self.jefe, cargo='Jefe/a de Cuadrilla')
        self.rrhh = User.objects.create_user('rrhh-integridad')
        Trabajador.objects.create(rut='rrhh-ficticio', usuario=self.rrhh, cargo='Recursos Humanos')
        self.tarifa = Tarifa.objects.create(nombre='Histórica ficticia', tipo_unidad='caja', precio=500, activa=False)
        self.registro = RegistroCosecha.objects.create(trabajador=self.cosechador, cuartel=self.cuartel,
            tarifa=self.tarifa, cantidad=2, unidad_aplicada='CAJA', tarifa_aplicada=500)
        self.cuadrilla = Cuadrilla.objects.create(nombre='Ficticia', cuartel=self.cuartel,
            planillera=self.usuario, modalidad_pago='INDIVIDUAL')
        self.miembro = MiembroCuadrilla.objects.create(trabajador=self.cosechador, cuadrilla=self.cuadrilla)
        self.jornada = JornadaCuadrilla.objects.create(pk=uuid.uuid4(), cuadrilla=self.cuadrilla,
            fecha=timezone.localdate(), modalidad_pago='INDIVIDUAL', cerrada_en=timezone.now(), cerrada_por=self.usuario)
        self.bin = BinCuadrilla.objects.create(jornada=self.jornada, planillera=self.usuario, tarifa_aplicada=0)
        self.asignacion = AsignacionJefeCuadrilla.objects.create(cuadrilla=self.cuadrilla, jefe=self.jefe)
        self.traza = self.traza_ficticia(self.registro.entrega_uuid)
        self.client.force_login(self.admin)

    def traza_ficticia(self, clave=None, **ubicacion):
        datos = {'predio_id': self.predio.pk, 'huerto_id': self.huerto.pk, 'cuartel_id': self.cuartel.pk}
        datos.update(ubicacion)
        return TrazabilidadCosecha.objects.create(entrega_uuid=clave or uuid.uuid4(), recibida_en=timezone.now(),
            planillera_identificador=self.usuario.pk, ubicacion_historica=json.dumps(datos), estado='RECIBIDO')

    def fotografia(self):
        modelos = (Predio, Huerto, Cuartel, Trabajador, Tarifa, RegistroCosecha, Cuadrilla,
                   MiembroCuadrilla, JornadaCuadrilla, BinCuadrilla, TrazabilidadCosecha, AsignacionJefeCuadrilla)
        return {m.__name__: list(m.objects.order_by('pk').values()) for m in modelos}

    def solicitud_admin(self):
        solicitud = RequestFactory().post('/admin/')
        solicitud.user = self.admin
        return solicitud

    def rutas(self):
        return [('predio', self.predio, 'predios'), ('huerto', self.huerto, 'huertos'), ('cuartel', self.cuartel, 'cuarteles')]

    def test_bloquea_eliminaciones_geograficas_y_muestra_mensaje_sin_perder_historial(self):
        antes = self.fotografia()
        for nombre, objeto, _ in self.rutas():
            respuesta = self.client.post(reverse('eliminar_' + nombre, args=[objeto.pk]), follow=True)
            self.assertEqual(respuesta.status_code, 200)
            self.assertContains(respuesta, 'No se puede eliminar')
            self.assertEqual(antes, self.fotografia())

    def test_solo_borra_elementos_vacios_sin_invocar_cascadas(self):
        antes = self.fotografia()
        vacios = [Predio.objects.create(nombre='Vacío', ubicacion='Ficticio'),
                  Huerto.objects.create(nombre='Vacío', predio=self.predio),
                  Cuartel.objects.create(nombre='Vacío', huerto=self.huerto, hectareas=1)]
        with patch('django.db.models.query.QuerySet.delete', side_effect=AssertionError('No usar cascadas')):
            for objeto in vacios:
                eliminar_geografico(usuario=self.admin, objeto=objeto)
                self.assertFalse(type(objeto).objects.filter(pk=objeto.pk).exists())
        self.assertEqual(antes, self.fotografia())

    def test_asignaciones_sin_cosechas_tambien_se_conservan(self):
        vacio = Cuartel.objects.create(nombre='Asignado', huerto=self.huerto, hectareas=1)
        Cuadrilla.objects.create(nombre='Nueva', cuartel=vacio, planillera=self.usuario, modalidad_pago='INDIVIDUAL')
        antes = self.fotografia()
        with self.assertRaises(ValidationError):
            eliminar_geografico(usuario=self.admin, objeto=vacio)
        self.assertEqual(antes, self.fotografia())

    def test_trazabilidad_sin_cosecha_bloquea_el_borrado(self):
        for modelo, campos, campo_traza in (
            (Predio, {'nombre': 'Viejo', 'ubicacion': 'Ficticio'}, 'predio_id'),
            (Huerto, {'nombre': 'Viejo', 'predio': self.predio}, 'huerto_id'),
            (Cuartel, {'nombre': 'Viejo', 'huerto': self.huerto, 'hectareas': 1}, 'cuartel_id')):
            objeto = modelo.objects.create(**campos)
            datos = {'predio_id': -1, 'huerto_id': -1, 'cuartel_id': -1, campo_traza: objeto.pk}
            self.traza_ficticia(**datos)
            antes = self.fotografia()
            with self.assertRaises(ValidationError):
                eliminar_geografico(usuario=self.admin, objeto=objeto)
            self.assertEqual(antes, self.fotografia())

    def test_trazabilidad_incompleta_falla_sin_borrar_nada(self):
        self.traza_ficticia(predio_id=None)
        vacio = Predio.objects.create(nombre='Vacío', ubicacion='Ficticio')
        antes = self.fotografia()
        with self.assertRaises(ValidationError):
            eliminar_geografico(usuario=self.admin, objeto=vacio)
        self.assertEqual(antes, self.fotografia())

    def test_trazabilidad_malformada_falla_sin_borrar_nada(self):
        TrazabilidadCosecha.objects.filter(pk=self.traza.pk).update(ubicacion_historica='dato ilegible')
        vacio = Predio.objects.create(nombre='Vacío', ubicacion='Ficticio')
        antes = self.fotografia()
        respuesta = self.client.post(reverse('eliminar_predio', args=[vacio.pk]), follow=True)
        self.assertContains(respuesta, 'ubicación por revisar')
        self.assertEqual(antes, self.fotografia())

    def test_admin_bloquea_urls_de_borrado_directo_con_mensaje(self):
        antes = self.fotografia()
        for nombre, objeto, _ in self.rutas():
            ruta = reverse('admin:administracion_' + nombre + '_delete', args=[objeto.pk])
            respuesta = self.client.post(ruta, {'post': 'yes'}, follow=True)
            self.assertContains(respuesta, 'No se puede eliminar')
            self.assertEqual(antes, self.fotografia())

    def test_admin_rechaza_toda_eliminacion_masiva_incluso_seleccion_mixta(self):
        vacio = Cuartel.objects.create(nombre='Vacío', huerto=self.huerto, hectareas=1)
        antes = self.fotografia()
        gestor = admin.site._registry[Cuartel]
        self.assertEqual(gestor.get_actions(self.solicitud_admin()), {})
        with self.assertRaises(PermissionDenied):
            gestor.delete_queryset(self.solicitud_admin(), Cuartel.objects.filter(pk__in=[vacio.pk, self.cuartel.pk]))
        self.client.post(reverse('admin:administracion_cuartel_changelist'),
            {'action': 'delete_selected', '_selected_action': [vacio.pk, self.cuartel.pk], 'post': 'yes'})
        self.assertEqual(antes, self.fotografia())

    def test_admin_historial_solo_consulta_tambien_en_llamadas_directas(self):
        antes = self.fotografia()
        for objeto in (self.registro, self.tarifa, self.traza, self.jornada, self.bin,
                       self.cuadrilla, self.miembro, self.cosechador, self.asignacion):
            gestor = admin.site._registry[type(objeto)]
            solicitud = self.solicitud_admin()
            self.assertTrue(gestor.has_view_permission(solicitud, objeto))
            self.assertFalse(gestor.has_add_permission(solicitud))
            self.assertFalse(gestor.has_change_permission(solicitud, objeto))
            self.assertFalse(gestor.has_delete_permission(solicitud, objeto))
            for operacion in (lambda: gestor.save_model(solicitud, objeto, None, True),
                              lambda: gestor.delete_model(solicitud, objeto),
                              lambda: gestor.delete_queryset(solicitud, type(objeto).objects.all())):
                with self.assertRaises(PermissionDenied):
                    operacion()
        self.assertEqual(antes, self.fotografia())

    def test_admin_post_forjado_no_modifica_historia_individual_ni_colectiva(self):
        colectivo = RegistroCosecha.objects.create(trabajador=self.cosechador, cuartel=self.cuartel,
            tarifa=self.tarifa, cantidad=1, unidad_aplicada='CAPACHO', tarifa_aplicada=0, jornada_cuadrilla=self.jornada)
        antes = self.fotografia()
        for modelo, objeto in ((RegistroCosecha, self.registro), (RegistroCosecha, colectivo),
                               (Tarifa, self.tarifa), (BinCuadrilla, self.bin), (TrazabilidadCosecha, self.traza)):
            prefijo = 'admin:administracion_' + modelo._meta.model_name
            self.assertEqual(self.client.post(reverse(prefijo + '_change', args=[objeto.pk]),
                {'cantidad': 999, 'tarifa_aplicada': 999, 'precio': 999, '_save': 'Guardar'}).status_code, 403)
            self.assertEqual(self.client.post(reverse(prefijo + '_delete', args=[objeto.pk]), {'post': 'yes'}).status_code, 403)
            self.assertEqual(self.client.post(reverse(prefijo + '_add'), {'cantidad': 999}).status_code, 403)
        self.assertEqual(antes, self.fotografia())

    def test_admin_no_borra_autoria_de_usuarios(self):
        with self.assertRaises(PermissionDenied):
            admin.site._registry[User].delete_model(self.solicitud_admin(), self.usuario)
        self.assertTrue(User.objects.filter(pk=self.usuario.pk).exists())

    def test_tarifas_y_unidades_invalidas_no_hacen_escrituras_parciales(self):
        antes = self.fotografia()
        casos = [{'tarifa_pago': precio} for precio in ('-1', '1.5', 'nan', 'inf', 'abc', '2147483648')]
        casos += [{'tipo_unidad': 'INVALIDA'}, {'tipo_unidad': ''}, {'huerto_id': 'no-numero'}, {'huerto_id': '9' * 100}, {'huerto_id': 99999}]
        for cambios in casos:
            datos = dict(actualizar_tarifa='1', huerto_id=self.huerto.pk, tarifa_pago=700, tipo_unidad='KG')
            datos.update(cambios)
            respuesta = self.client.post(reverse('inicio'), datos)
            self.assertIn(respuesta.status_code, (302, 404))
            self.assertEqual(antes, self.fotografia())

    def test_cambio_valido_solo_afecta_configuracion_futura_y_acepta_cero(self):
        historico = list(RegistroCosecha.objects.values())
        traza = list(TrazabilidadCosecha.objects.values())
        for precio in (700, 0):
            self.client.post(reverse('inicio'), {'actualizar_tarifa': '1', 'huerto_id': self.huerto.pk,
                                               'tarifa_pago': precio, 'tipo_unidad': 'KG'})
            self.huerto.refresh_from_db()
            self.assertEqual((self.huerto.tipo_unidad, self.huerto.tarifa_pago), ('KG', precio))
            self.assertEqual(historico, list(RegistroCosecha.objects.values()))
            self.assertEqual(traza, list(TrazabilidadCosecha.objects.values()))
            from ..resumen_temporero import resumen_trabajador
            self.assertEqual(resumen_trabajador(self.cosechador)['ganancia_hoy'], 1000)

    def test_colectivo_por_bin_impide_unidad_incompatible_en_app_y_admin(self):
        Huerto.objects.filter(pk=self.huerto.pk).update(tipo_unidad='BIN')
        Cuadrilla.objects.filter(pk=self.cuadrilla.pk).update(modalidad_pago='COLECTIVO_BIN')
        antes = self.fotografia()
        self.client.post(reverse('inicio'), {'actualizar_tarifa': '1', 'huerto_id': self.huerto.pk,
                                           'tarifa_pago': 12345, 'tipo_unidad': 'KG'})
        self.assertEqual(antes, self.fotografia())
        self.huerto.refresh_from_db()
        datos = {'nombre': self.huerto.nombre, 'predio': self.predio.pk, 'estado_cosecha': 'NO_INICIADO',
                 'tipo_unidad': 'CAPACHO', 'tarifa_pago': 12345}
        self.assertFalse(HuertoValidadoForm(datos, instance=self.huerto).is_valid())
        respuesta = self.client.post(reverse('admin:administracion_huerto_change', args=[self.huerto.pk]), datos)
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'pago colectivo por bin')
        self.assertEqual(antes, self.fotografia())

    def test_campos_historicos_desconocidos_siguen_desconocidos(self):
        # Simula una fila antigua sin inventar sus valores históricos.
        RegistroCosecha.objects.filter(pk=self.registro.pk).update(
            registrada_en=None, unidad_aplicada=None, tarifa_aplicada=None)
        antes = list(RegistroCosecha.objects.values())
        self.client.post(reverse('inicio'), {'actualizar_tarifa': '1', 'huerto_id': self.huerto.pk,
                                           'tarifa_pago': 900, 'tipo_unidad': 'BIN'})
        self.assertEqual(antes, list(RegistroCosecha.objects.values()))
        for nombre, objeto, _ in self.rutas():
            self.client.post(reverse('eliminar_' + nombre, args=[objeto.pk]))
        self.assertEqual(antes, list(RegistroCosecha.objects.values()))

    def test_admin_acepta_edicion_valida_y_borrado_individual_vacio(self):
        antes = list(RegistroCosecha.objects.values())
        respuesta = self.client.post(reverse('admin:administracion_huerto_change', args=[self.huerto.pk]),
            {'nombre': 'Nombre actualizado', 'predio': self.predio.pk, 'estado_cosecha': 'EN_PROCESO',
             'tipo_unidad': 'CAJA', 'tarifa_pago': 750, '_save': 'Guardar'})
        self.assertEqual(respuesta.status_code, 302)
        self.huerto.refresh_from_db()
        self.assertEqual((self.huerto.nombre, self.huerto.tarifa_pago), ('Nombre actualizado', 750))
        self.assertEqual(antes, list(RegistroCosecha.objects.values()))
        vacio = Cuartel.objects.create(nombre='Vacío', huerto=self.huerto, hectareas=1)
        respuesta = self.client.post(reverse('admin:administracion_cuartel_delete', args=[vacio.pk]), {'post': 'yes'})
        self.assertEqual(respuesta.status_code, 302)
        self.assertFalse(Cuartel.objects.filter(pk=vacio.pk).exists())
        self.assertEqual(antes, list(RegistroCosecha.objects.values()))

    def test_reparto_colectivo_cerrado_no_cambia_al_rechazar_operaciones(self):
        from ..resumen_temporero import resumen_trabajador
        JornadaCuadrilla.objects.filter(pk=self.jornada.pk).update(modalidad_pago='COLECTIVO_BIN')
        Cuadrilla.objects.filter(pk=self.cuadrilla.pk).update(modalidad_pago='COLECTIVO_BIN')
        Huerto.objects.filter(pk=self.huerto.pk).update(tipo_unidad='BIN')
        BinCuadrilla.objects.filter(pk=self.bin.pk).update(tarifa_aplicada=12000)
        RegistroCosecha.objects.create(trabajador=self.cosechador, cuartel=self.cuartel,
            tarifa=self.tarifa, cantidad=1, unidad_aplicada='CAPACHO', tarifa_aplicada=0,
            jornada_cuadrilla=self.jornada)
        antes = self.fotografia()
        ganancia = resumen_trabajador(self.cosechador)['ganancia_hoy']
        self.assertEqual(ganancia, 13000)
        for nombre, objeto, _ in self.rutas():
            self.client.post(reverse('eliminar_' + nombre, args=[objeto.pk]))
        self.client.post(reverse('admin:administracion_bincuadrilla_change', args=[self.bin.pk]),
                         {'tarifa_aplicada': 1, '_save': 'Guardar'})
        self.assertEqual(antes, self.fotografia())
        self.assertEqual(resumen_trabajador(self.cosechador)['ganancia_hoy'], ganancia)

    def test_hectareas_nombres_y_referencias_invalidas_no_se_guardan(self):
        antes = self.fotografia()
        casos = [{'hectareas': n} for n in ('-1', '0', 'nan', 'inf', '1e309', 'abc', '')]
        casos += [{'nombre': ' '}, {'nombre': 'x' * 101}, {'huerto_id': 99999}, {'huerto_id': '9' * 100}]
        for cambios in casos:
            datos = {'nombre': 'Válido', 'huerto_id': self.huerto.pk, 'hectareas': 1}
            datos.update(cambios)
            for url in (reverse('cuarteles'), reverse('editar_cuartel', args=[self.cuartel.pk])):
                self.assertEqual(self.client.post(url, datos).status_code, 400 if url == reverse('cuarteles') else 302)
                self.assertEqual(antes, self.fotografia())

    def test_altas_validas_y_campos_por_defecto_se_conservan(self):
        self.client.post(reverse('crear_predio'), {'nombre': 'Nuevo', 'ubicacion': 'Ficticio'})
        predio = Predio.objects.get(nombre='Nuevo')
        self.client.post(reverse('crear_huerto'), {'nombre': 'Nuevo', 'predio_id': predio.pk})
        huerto = Huerto.objects.get(nombre='Nuevo')
        self.assertEqual((huerto.tarifa_pago, huerto.tipo_unidad), (150, 'KG'))
        self.client.post(reverse('cuarteles'), {'nombre': 'Nuevo', 'huerto_id': huerto.pk, 'hectareas': '0.25'})
        self.assertEqual(Cuartel.objects.get(nombre='Nuevo').hectareas, .25)

    def test_traslados_no_reescriben_ubicaciones_con_historial(self):
        otro = Predio.objects.create(nombre='Otro', ubicacion='Ficticio')
        huerto = Huerto.objects.create(nombre='Otro', predio=otro)
        antes = self.fotografia()
        self.client.post(reverse('editar_cuartel', args=[self.cuartel.pk]),
                         {'nombre': self.cuartel.nombre, 'huerto_id': huerto.pk, 'hectareas': 1})
        self.assertEqual(antes, self.fotografia())
        self.huerto.predio = otro
        with self.assertRaises(ValidationError):
            admin.site._registry[Huerto].save_model(self.solicitud_admin(), self.huerto, None, True)
        self.assertEqual(antes, self.fotografia())
        self.cuartel.huerto = huerto
        with self.assertRaises(ValidationError):
            admin.site._registry[Cuartel].save_model(self.solicitud_admin(), self.cuartel, None, True)
        self.assertEqual(antes, self.fotografia())

    def test_admin_revalida_precio_y_hectareas_en_llamadas_directas(self):
        antes = self.fotografia()
        self.huerto.tarifa_pago = -5
        self.cuartel.hectareas = float('nan')
        for objeto in (self.huerto, self.cuartel):
            with self.assertRaises(ValidationError):
                admin.site._registry[type(objeto)].save_model(self.solicitud_admin(), objeto, None, True)
        self.assertEqual(antes, self.fotografia())

    def test_roles_no_administrativos_no_pueden_realizar_operaciones_geograficas(self):
        for usuario in (self.usuario, self.cosechador.usuario, self.jefe, self.rrhh):
            self.client.force_login(usuario)
            antes = self.fotografia()
            for nombre, objeto, _ in self.rutas():
                self.assertEqual(self.client.post(reverse('eliminar_' + nombre, args=[objeto.pk])).status_code, 302)
                with self.assertRaises(PermissionDenied):
                    eliminar_geografico(usuario=usuario, objeto=objeto)
            self.assertEqual(antes, self.fotografia())

    def test_csrf_y_referencias_invalidas_no_saltan_protecciones(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.admin)
        antes = self.fotografia()
        for nombre, objeto, _ in self.rutas():
            self.assertEqual(cliente.post(reverse('eliminar_' + nombre, args=[objeto.pk])).status_code, 403)
        self.assertEqual(cliente.post(reverse('admin:administracion_predio_delete', args=[self.predio.pk]), {'post': 'yes'}).status_code, 403)
        self.assertEqual(self.client.post(reverse('eliminar_cuartel', args=[10**100])).status_code, 404)
        self.assertEqual(antes, self.fotografia())

    def test_delete_parametrizado_es_compatible_con_djongo_sin_conexion(self):
        import djongo.base  # Inicializar el backend antes de Query: Djongo 1.3.7 tiene importación circular.
        from djongo.sql2mongo.query import Query
        vacio = Cuartel.objects.create(nombre='Vacío', huerto=self.huerto, hectareas=1)
        borrados = []
        def capturar(execute, sql, params, many, context):
            # Dejar funcionar las lecturas reales de autorización; simular solo el DELETE.
            if sql.startswith('DELETE FROM '):
                borrados.append((sql, params))
                return None
            return execute(sql, params, many, context)
        with patch('administracion.integridad.comprobar_eliminacion'), connection.execute_wrapper(capturar):
            eliminar_geografico(usuario=self.admin, objeto=vacio)
        self.assertEqual(len(borrados), 1)
        sql, parametros = borrados[0]
        self.assertEqual(parametros, [vacio.pk])
        self.assertIn('WHERE "administracion_cuartel"."id" = %s', sql)
        base = MagicMock()
        base.__getitem__.return_value.delete_many.return_value.deleted_count = 1
        consulta = Query(MagicMock(), base, SimpleNamespace(enforce_schema=False, cached_collections=set()), sql, parametros)
        self.assertEqual(consulta.count(), 1)
        base.__getitem__.assert_called_once_with(Cuartel._meta.db_table)
        base.__getitem__.return_value.delete_many.assert_called_once_with(filter={'id': {'$eq': vacio.pk}})
