"""Personal con datos ficticios en SQLite aislado; nunca usar configuración de Atlas."""
import re
import uuid
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test import Client, RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from ..models import (AsignacionJefeCuadrilla, BinCuadrilla, Cuadrilla, JornadaCuadrilla,
                     MiembroCuadrilla, RegistroCosecha, Tarifa, Trabajador, Cuartel)
from ..personal import personal_visible, registrar_personal, establecer_estado
from ..permisos import es_recursos_humanos, puede_gestionar_personal
from ..resumen_temporero import resumen_trabajador
from ..services import registrar_cosecha
from ..servicios_cuadrillas import registrar_bin


@override_settings(COSECHA_INTERVALO_SEGUNDOS=0)
class RecursosHumanosTests(TestCase):
    def setUp(self):
        from .tests_gestion_cuadrillas import GestionCuadrillasTests
        GestionCuadrillasTests.setUp(self)
        self.rrhh = User.objects.create_user(username='66666666-6', password='Solo-RRHH-local-2026!', first_name='Personal RRHH')
        self.perfil_rrhh = Trabajador.objects.create(rut=self.rrhh.username, usuario=self.rrhh, cargo='Recursos Humanos')
        self.par = User.objects.create_user(username='77777777-7', first_name='Otra cuenta RRHH')
        self.perfil_par = Trabajador.objects.create(rut=self.par.username, usuario=self.par, cargo='Recursos Humanos')
        self.perfil_admin = Trabajador.objects.create(rut='88888888-8', usuario=self.admin, cargo='Jefe/a de Cuadrilla')
        self.url = reverse('recursos_humanos')
        self.client.force_login(self.rrhh)

    def alta(self, **cambios):
        datos = {'rut': '99999999-9', 'nombre': 'Persona nueva', 'apellido': 'Solo pruebas',
                 'password': 'ClaveTemporal-local-2026!', 'cargo': 'Temporero/a', 'cuartel': str(self.cuadrilla.cuartel_id)}
        datos.update(cambios)
        return datos

    def estado(self, trabajador, activo, cliente=None, **datos):
        return (cliente or self.client).post(reverse('estado_trabajador', args=[trabajador.pk]), {'activo': activo, **datos})

    def test_login_propio_y_next_por_rol_sin_permisos_administrativos(self):
        for destino in ('/planillera/', '/cuadrillas/', '/predios/', 'https://otro.invalid/'):
            self.client.logout()
            respuesta = self.client.post(reverse('login'), {'username': self.rrhh.username,
                'password': 'Solo-RRHH-local-2026!', 'next': destino, 'mantener_sesion': 'on'})
            self.assertEqual(respuesta.url, self.url)
            self.assertFalse(self.client.session['preparar_jornada'])
        self.assertRedirects(self.client.get(reverse('inicio')), self.url)
        self.rrhh.refresh_from_db()
        self.assertFalse(self.rrhh.is_staff)
        self.assertFalse(self.rrhh.is_superuser)
        self.assertFalse(self.rrhh.user_permissions.exists())
        self.assertFalse(self.rrhh.groups.exists())

    def test_cargo_normalizado_sesion_y_cuentas_inactivas(self):
        self.perfil_rrhh.cargo = ' RECURSOS HUMANOS '
        self.perfil_rrhh.save()
        self.assertTrue(es_recursos_humanos(self.rrhh))
        self.assertTrue(puede_gestionar_personal(self.rrhh))
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertFalse(puede_gestionar_personal(AnonymousUser()))
        self.rrhh.is_active = False
        self.assertFalse(es_recursos_humanos(self.rrhh))
        with self.assertRaises(PermissionDenied):
            list(personal_visible(self.rrhh))
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def crear_jefe_con_supervision(self):
        usuario = User.objects.create_user(username='jefe-supervision', first_name='Jefe con dos cuadrillas')
        jefe = Trabajador.objects.create(rut='10101010-1', usuario=usuario, cargo='Jefe de Cuadrilla')
        otro_cuartel = Cuartel.objects.create(nombre='Sector Sur supervisado',
            huerto=self.cuadrilla.cuartel.huerto, hectareas=1)
        segundo_grupo = Cuadrilla.objects.create(nombre='Segunda cuadrilla supervisada',
            cuartel=otro_cuartel, planillera=self.usuario, modalidad_pago='INDIVIDUAL')
        for grupo in (self.cuadrilla, segundo_grupo):
            AsignacionJefeCuadrilla.objects.create(cuadrilla=grupo, jefe=usuario)
        return jefe, segundo_grupo

    def test_todas_las_cuadrillas_y_cuarteles_del_jefe_sin_join_ni_escrituras(self):
        jefe, grupo = self.crear_jefe_con_supervision()
        with CaptureQueriesContext(connection) as consultas:
            respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.status_code, 200)
        perfil = next(p for p in respuesta.context['lista_trabajadores'] if p.pk == jefe.pk)
        self.assertTrue(perfil.es_jefe_personal)
        self.assertIsNone(perfil.cuartel_asignado_id)
        self.assertEqual(perfil.cuadrillas_supervisadas, sorted([
            {'nombre': self.cuadrilla.nombre, 'cuartel': self.cuadrilla.cuartel.nombre},
            {'nombre': grupo.nombre, 'cuartel': grupo.cuartel.nombre}], key=lambda fila: fila['nombre'].casefold()))
        detalle = self.client.get(reverse('detalle_personal', args=[jefe.pk])).json()
        for texto in (self.cuadrilla.nombre, grupo.nombre, grupo.cuartel.nombre):
            self.assertIn(texto, str(detalle['cuadrillas']))
        self.assertFalse(any(re.search(r'\b(JOIN|INSERT|UPDATE|DELETE)\b', q['sql'], re.I) for q in consultas))
        # La lista completa se presenta una sola vez, en el modal. La tarjeta resume.
        self.assertEqual(detalle['tipo'], 'jefe')
        self.assertEqual(perfil.cantidad_cuadrillas_personal, 2)
        self.assertEqual(perfil.cantidad_cuarteles_personal, 2)

    def test_geografia_compartida_conserva_ubicacion_supervision_y_opciones(self):
        jefe, segundo = self.crear_jefe_con_supervision()
        directo = Cuartel.objects.create(nombre='Ubicacion personal distinta',
            huerto=self.cuadrilla.cuartel.huerto, hectareas=1)
        sin_asignaciones = Cuartel.objects.create(nombre='Disponible solo como opcion',
            huerto=self.cuadrilla.cuartel.huerto, hectareas=1)
        jefe.cuartel_asignado = directo
        jefe.save()
        self.usuario.is_active = False
        self.usuario.save()
        Trabajador.objects.filter(usuario_id=self.usuario.pk).update(cuartel_asignado=None)
        modelos = (Trabajador, Cuadrilla, AsignacionJefeCuadrilla, RegistroCosecha)
        for gestor in (self.admin, self.rrhh):
            self.client.force_login(gestor)
            anteriores = {m: list(m.objects.order_by('pk').values()) for m in modelos}
            respuesta = self.client.get(reverse('trabajadores') if gestor == self.admin else self.url)
            self.assertEqual(respuesta.status_code, 200)
            perfiles = {p.usuario_id: p for p in respuesta.context['lista_trabajadores']}
            if gestor == self.rrhh:
                self.assertNotIn(self.perfil_admin.usuario_id, perfiles)
                self.assertNotIn(self.rrhh.pk, perfiles)
            perfil_jefe = perfiles[jefe.usuario_id]
            self.assertEqual(perfil_jefe.cuartel_asignado_id, directo.pk)
            self.assertEqual(perfil_jefe.cuartel_asignado.nombre, directo.nombre)
            self.assertEqual(perfil_jefe.cuadrillas_supervisadas, sorted([
                {'nombre': self.cuadrilla.nombre, 'cuartel': self.cuadrilla.cuartel.nombre},
                {'nombre': segundo.nombre, 'cuartel': segundo.cuartel.nombre}], key=lambda fila: fila['nombre'].casefold()))
            plan = perfiles[self.usuario.pk]
            self.assertFalse(plan.usuario.is_active)
            self.assertIsNone(plan.cuartel_asignado_id)
            self.assertIsNone(plan.cuartel_asignado)
            self.assertEqual(plan.cuadrillas_asignadas_personal,
                [{'nombre': self.cuadrilla.nombre, 'cuartel': self.cuadrilla.cuartel.nombre},
                 {'nombre': segundo.nombre, 'cuartel': segundo.cuartel.nombre}])
            self.assertEqual((plan.cantidad_cuadrillas_personal, plan.cantidad_cuarteles_personal), (2, 2))
            self.assertIn(sin_asignaciones.pk, {c.pk for c in respuesta.context['lista_cuarteles']})
            with CaptureQueriesContext(connection) as adicionales:
                for perfil in perfiles.values():
                    if perfil.cuartel_asignado:
                        self.assertEqual(perfil.cuartel_asignado.huerto.predio.pk,
                                         self.cuadrilla.cuartel.huerto.predio_id)
            self.assertEqual(len(adicionales), 0)
            for modelo in modelos:
                self.assertEqual(list(modelo.objects.order_by('pk').values()), anteriores[modelo])

    def test_personal_sin_ubicacion_conserva_pendiente_y_catalogo_completo(self):
        self.disponible.cuartel_asignado = None
        self.disponible.save()
        self.disponible.usuario.first_name = 'Persona sin geografia'
        self.disponible.usuario.save()
        self.client.force_login(self.admin)
        respuesta = self.client.get(reverse('trabajadores'), {'q': 'Persona sin geografia'})
        self.assertEqual([p.pk for p in respuesta.context['lista_trabajadores']], [self.disponible.pk])
        perfil = respuesta.context['lista_trabajadores'][0]
        self.assertIsNone(perfil.cuartel_asignado_id)
        self.assertIsNone(perfil.cuartel_asignado)
        self.assertTrue(perfil.pendiente_asignacion)
        self.assertEqual(perfil.cuadrillas_supervisadas, [])
        self.assertEqual(perfil.cuadrillas_asignadas_personal, [])
        self.assertEqual({c.pk for c in respuesta.context['lista_cuarteles']},
                         set(Cuartel.objects.values_list('pk', flat=True)))

    def test_supervision_se_mantiene_visible_para_jefe_inactivo_y_administrador(self):
        jefe, grupo = self.crear_jefe_con_supervision()
        jefe.usuario.is_active = False
        jefe.usuario.save()
        for gestor in (self.rrhh, self.admin):
            self.client.force_login(gestor)
            respuesta = self.client.get(self.url, {'estado': 'inactivos'})
            perfil = next(p for p in respuesta.context['lista_trabajadores'] if p.pk == jefe.pk)
            self.assertEqual(len(perfil.cuadrillas_supervisadas), 2)
            self.assertIn(grupo.nombre, [g['nombre'] for g in self.client.get(reverse('detalle_personal', args=[jefe.pk])).json()['cuadrillas']])

    def test_no_mezcla_supervisiones_ni_inventa_asignaciones(self):
        jefe, grupo = self.crear_jefe_con_supervision()
        otro = User.objects.create_user(username='jefe-sin-supervision')
        otro_perfil = Trabajador.objects.create(rut='12121212-9', usuario=otro, cargo='Jefe/a de Cuadrilla')
        respuesta = self.client.get(self.url)
        perfiles = {p.pk: p for p in respuesta.context['lista_trabajadores']}
        self.assertEqual(perfiles[otro_perfil.pk].cuadrillas_supervisadas, [])
        self.assertEqual(self.client.get(reverse('detalle_personal', args=[otro_perfil.pk])).json()['cuadrillas'], [])
        AsignacionJefeCuadrilla.objects.filter(cuadrilla=grupo).update(jefe=otro)
        perfiles = {p.pk: p for p in self.client.get(self.url).context['lista_trabajadores']}
        self.assertEqual([g['nombre'] for g in perfiles[jefe.pk].cuadrillas_supervisadas], [self.cuadrilla.nombre])
        self.assertEqual([g['nombre'] for g in perfiles[otro_perfil.pk].cuadrillas_supervisadas], [grupo.nombre])

    def test_supervision_pendiente_no_impide_gestionar_personal(self):
        jefe, _ = self.crear_jefe_con_supervision()
        with patch('administracion.panel_jefe.asignaciones_disponibles', return_value=False), \
             patch('administracion.views.AsignacionJefeCuadrilla.objects.filter') as consulta:
            respuesta = self.client.get(self.url)
            self.assertEqual(respuesta.status_code, 200)
            self.assertFalse(self.client.get(reverse('detalle_personal', args=[jefe.pk])).json()['supervision_disponible'])
            consulta.assert_not_called()

    def test_planillera_muestra_todas_sus_cuadrillas_sin_cambiar_asignaciones(self):
        # Este caso cubre una planillera sin cuartel directo, autorizada por sus cuadrillas.
        self.usuario.trabajador.cuartel_asignado = None
        self.usuario.trabajador.save(update_fields=['cuartel_asignado'])
        segundo_cuartel = Cuartel.objects.create(nombre='Otro sector de la planillera',
            huerto=self.cuadrilla.cuartel.huerto, hectareas=1)
        segundo = Cuadrilla.objects.create(nombre='Segunda cuadrilla de planillera',
            cuartel=segundo_cuartel, planillera=self.usuario, modalidad_pago='INDIVIDUAL')
        ajena = Cuadrilla.objects.create(nombre='Cuadrilla de otra planillera',
            cuartel=segundo_cuartel, planillera=self.planillera_nueva, modalidad_pago='INDIVIDUAL')
        asignaciones_antes = list(Cuadrilla.objects.order_by('pk').values_list('pk', 'cuartel_id', 'planillera_id'))
        perfil_planillera = self.usuario.trabajador
        self.assertIsNone(perfil_planillera.cuartel_asignado_id)
        with CaptureQueriesContext(connection) as consultas:
            respuesta = self.client.get(self.url)
        perfiles = {p.usuario_id: p for p in respuesta.context['lista_trabajadores']}
        perfil = perfiles[self.usuario.pk]
        self.assertTrue(perfil.es_planillera_personal)
        self.assertEqual(perfil.cuadrillas_asignadas_personal, [
            {'nombre': self.cuadrilla.nombre, 'cuartel': self.cuadrilla.cuartel.nombre},
            {'nombre': segundo.nombre, 'cuartel': segundo_cuartel.nombre}])
        self.assertEqual(perfiles[self.planillera_nueva.pk].cuadrillas_asignadas_personal,
            [{'nombre': ajena.nombre, 'cuartel': segundo_cuartel.nombre}])
        self.assertFalse(any(re.search(r'\b(JOIN|INSERT|UPDATE|DELETE)\b', q['sql'], re.I) for q in consultas))
        perfil_planillera.refresh_from_db()
        self.assertIsNone(perfil_planillera.cuartel_asignado_id)
        self.assertEqual(list(Cuadrilla.objects.order_by('pk').values_list('pk', 'cuartel_id', 'planillera_id')), asignaciones_antes)

    def test_planillera_inactiva_conserva_asignaciones_visibles_para_rrhh_y_admin(self):
        perfil = self.usuario.trabajador
        perfil.cargo = ' PLanillera/o '
        perfil.save()
        self.usuario.is_active = False
        self.usuario.save()
        for gestor in (self.rrhh, self.admin):
            self.client.force_login(gestor)
            respuesta = self.client.get(self.url, {'estado': 'inactivos'})
            perfil = next(p for p in respuesta.context['lista_trabajadores'] if p.usuario_id == self.usuario.pk)
            self.assertEqual(perfil.cuadrillas_asignadas_personal,
                [{'nombre': self.cuadrilla.nombre, 'cuartel': self.cuadrilla.cuartel.nombre}])

    def test_planillera_sin_cuadrillas_y_sin_supervision_de_jefes_disponible(self):
        with patch('administracion.panel_jefe.asignaciones_disponibles', return_value=False):
            respuesta = self.client.get(self.url)
        perfiles = {p.usuario_id: p for p in respuesta.context['lista_trabajadores']}
        self.assertEqual(perfiles[self.planillera_nueva.pk].cuadrillas_asignadas_personal, [])
        self.assertEqual(len(perfiles[self.usuario.pk].cuadrillas_asignadas_personal), 1)
        self.assertEqual(self.client.get(reverse('detalle_personal', args=[self.planillera_nueva.trabajador.pk])).json()['cuadrillas'], [])

    def test_solo_operativos_y_filtros_activos_inactivos_sin_join(self):
        self.disponible.usuario.is_active = False
        self.disponible.usuario.save()
        with CaptureQueriesContext(connection) as consultas:
            respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.status_code, 200)
        visibles = {p.pk for p in respuesta.context['lista_trabajadores']}
        self.assertIn(self.disponible.pk, visibles)
        self.assertNotIn(self.perfil_rrhh.pk, visibles)
        self.assertNotIn(self.perfil_par.pk, visibles)
        self.assertNotIn(self.perfil_admin.pk, visibles)
        self.assertFalse(any(re.search(r'\bJOIN\b', q['sql'], re.I) for q in consultas))
        self.assertIn('no-store', respuesta['Cache-Control'])
        for estado, esperado in (('activos', False), ('inactivos', True)):
            respuesta = self.client.get(self.url, {'estado': estado})
            self.assertEqual(self.disponible.pk in {p.pk for p in respuesta.context['lista_trabajadores']}, esperado)
        self.assertEqual(self.client.get(self.url, {'estado': 'desconocido'}).status_code, 400)

    def crear_pendiente(self, rut='17171717-5', cargo='Temporero/a', activo=True):
        usuario = User.objects.create_user(username=rut, first_name='Persona pendiente', last_name='Ficticia', is_active=activo)
        return Trabajador.objects.create(rut=rut, usuario=usuario, cargo=cargo, cuartel_asignado=None)

    def test_etiqueta_pendiente_solo_temporeros_sin_cuartel_sin_necesitar_invitaciones(self):
        pendiente = self.crear_pendiente()
        with patch('administracion.invitaciones._comprobar_almacenamiento', side_effect=AssertionError('No consultar invitaciones')):
            respuesta = self.client.get(self.url)
        por_rut = {p.pk: p for p in respuesta.context['lista_trabajadores']}
        self.assertTrue(por_rut[pendiente.pk].pendiente_asignacion)
        self.assertFalse(por_rut[self.disponible.pk].pendiente_asignacion)
        self.assertFalse(por_rut[self.usuario.trabajador.pk].pendiente_asignacion)
        self.assertContains(respuesta, 'badge-asignacion-pendiente', count=1)
        self.assertContains(respuesta, 'Pendiente de asignación')
        self.assertEqual(respuesta.context['cantidad_pendientes_asignacion'], 1)

    def test_filtro_pendientes_reconoce_cargo_antiguo_y_combina_estados_sin_ocultar_inactivos(self):
        activo = self.crear_pendiente()
        antiguo = self.crear_pendiente('18181818-8', cargo=' Temporero ')
        inactivo = self.crear_pendiente('19191919-1', activo=False)
        for estado, esperados in (('todos', {activo.pk, antiguo.pk, inactivo.pk}),
                                  ('activos', {activo.pk, antiguo.pk}), ('inactivos', {inactivo.pk})):
            with self.subTest(estado=estado):
                respuesta = self.client.get(self.url, {'estado': estado, 'asignacion': 'pendientes'})
                self.assertEqual({p.pk for p in respuesta.context['lista_trabajadores']}, esperados)
                self.assertEqual(respuesta.context['cantidad_pendientes_asignacion'], len(esperados))
                self.assertEqual(respuesta.context['filtro_estado'], estado)
                self.assertEqual(respuesta.context['filtro_asignacion'], 'pendientes')

    def test_cero_pendientes_no_recupera_listado_completo_y_conserva_selector(self):
        self.assertTrue(self.client.get(self.url).context['lista_trabajadores'])
        for estado in ('todos', 'activos', 'inactivos'):
            with self.subTest(estado=estado):
                respuesta = self.client.get(self.url, {'estado': estado, 'asignacion': 'pendientes'})
                self.assertEqual(respuesta.context['lista_trabajadores'], [])
                self.assertEqual(respuesta.context['cantidad_pendientes_asignacion'], 0)
                self.assertContains(respuesta, 'No hay trabajadores pendientes de asignación')
                self.assertNotContains(respuesta, 'personal-tarjeta')
                self.assertContains(respuesta, 'value="pendientes" selected')
                self.assertContains(respuesta, 'value="' + estado + '" selected')
                self.assertContains(respuesta, 'Pendientes de asignación (0)')
                self.assertNotContains(respuesta, 'value="pendientes" disabled')

    def test_supervision_de_jefes_no_sobrescribe_el_filtro_de_asignacion(self):
        self.crear_jefe_con_supervision()
        # Antes de la corrección el bucle de supervisión reemplazaba el texto
        # del GET por una AsignacionJefeCuadrilla, incluso con cero pendientes.
        respuesta = self.client.get(self.url, {'estado': 'todos', 'asignacion': 'pendientes'})
        self.assertEqual(respuesta.wsgi_request.GET['asignacion'], 'pendientes')
        self.assertEqual(respuesta.context['filtro_asignacion'], 'pendientes')
        self.assertEqual(respuesta.context['lista_trabajadores'], [])
        self.assertContains(respuesta, 'value="pendientes" selected')
        self.assertContains(respuesta, 'No hay trabajadores pendientes de asignación')
        self.assertNotContains(respuesta, 'personal-tarjeta')
        activo = self.crear_pendiente()
        inactivo = self.crear_pendiente('19191919-1', activo=False)
        for estado, esperados in (('todos', {activo.pk, inactivo.pk}),
                                   ('activos', {activo.pk}), ('inactivos', {inactivo.pk})):
            with self.subTest(estado=estado):
                respuesta = self.client.get(self.url, {'estado': estado, 'asignacion': 'pendientes'})
                self.assertEqual(respuesta.context['filtro_asignacion'], 'pendientes')
                self.assertEqual({p.pk for p in respuesta.context['lista_trabajadores']}, esperados)
                self.assertEqual(respuesta.context['cantidad_pendientes_asignacion'], len(esperados))
                self.assertContains(respuesta, 'value="' + estado + '" selected')

    def test_pendientes_y_todas_usan_mismo_criterio_y_combinan_estado(self):
        activo = self.crear_pendiente()
        inactivo = self.crear_pendiente('19191919-1', activo=False)
        for estado, pendientes in (('todos', {activo.pk, inactivo.pk}),
                                   ('activos', {activo.pk}), ('inactivos', {inactivo.pk})):
            todas = self.client.get(self.url, {'estado': estado, 'asignacion': 'todos'})
            filtrada = self.client.get(self.url, {'estado': estado, 'asignacion': 'pendientes'})
            esperados = {p.pk for p in todas.context['lista_trabajadores'] if p.pendiente_asignacion}
            self.assertEqual(esperados, pendientes)
            self.assertEqual({p.pk for p in filtrada.context['lista_trabajadores']}, pendientes)
            self.assertEqual(todas.context['cantidad_pendientes_asignacion'], len(pendientes))
            self.assertEqual(filtrada.context['cantidad_pendientes_asignacion'], len(pendientes))
            self.assertContains(todas, 'value="todos" selected')
            self.assertNotContains(filtrada, 'No hay trabajadores pendientes de asignación')
            if estado != 'inactivos':
                self.assertIn(self.disponible.pk, {p.pk for p in todas.context['lista_trabajadores']})
                self.assertNotIn(self.disponible.pk, pendientes)

    def test_formulario_get_y_limpieza_no_persisten_filtros_anteriores(self):
        respuesta = self.client.get(self.url, {'estado': 'inactivos', 'asignacion': 'pendientes'})
        self.assertContains(respuesta, 'method="get" action="' + self.url + '" id="filtrosPersonal"')
        self.assertContains(respuesta, 'id="limpiarFiltrosPersonal" href="' + self.url + '">Limpiar filtros</a>')
        limpia = self.client.get(self.url)
        self.assertEqual(limpia.context['filtro_estado'], 'todos')
        self.assertEqual(limpia.context['filtro_asignacion'], 'todos')
        self.assertIn(self.disponible.pk, {p.pk for p in limpia.context['lista_trabajadores']})

    def test_jefes_planilleras_y_administradores_no_se_marcan_como_temporeros_pendientes(self):
        self.crear_pendiente(cargo='Jefe/a de Cuadrilla')
        self.crear_pendiente('18181818-8', cargo='Planillera/o')
        # La cuenta administrativa prevalece aunque conserve un cargo antiguo en el perfil.
        self.perfil_admin.cargo = 'Temporero/a'
        self.perfil_admin.save(update_fields=['cargo'])
        self.client.force_login(self.admin)
        respuesta = self.client.get(reverse('trabajadores'), {'asignacion': 'pendientes'})
        self.assertEqual(list(respuesta.context['lista_trabajadores']), [])
        self.assertContains(respuesta, 'No hay trabajadores pendientes de asignación')

    def test_asignacion_por_servicio_existente_retira_la_etiqueta_y_el_filtro(self):
        pendiente = self.crear_pendiente()
        qr = pendiente.qr_uuid
        respuesta = self.client.post(reverse('editar_trabajador', args=[pendiente.pk]), {
            'cargo': 'Temporero/a', 'cuartel_id': str(self.cuadrilla.cuartel_id)})
        self.assertRedirects(respuesta, self.url)
        pendiente.refresh_from_db()
        self.assertEqual(pendiente.cuartel_asignado_id, self.cuadrilla.cuartel_id)
        self.assertEqual(pendiente.qr_uuid, qr)
        respuesta = self.client.get(self.url, {'asignacion': 'pendientes'})
        self.assertNotIn(pendiente.pk, {p.pk for p in respuesta.context['lista_trabajadores']})
        self.assertEqual(respuesta.context['cantidad_pendientes_asignacion'], 0)

    def test_filtro_pendientes_no_agrega_join_ni_escrituras_ni_cambios_personales(self):
        self.crear_pendiente()
        antes = [list(m.objects.order_by(m._meta.pk.name).values())
                 for m in (User, Trabajador, RegistroCosecha, Tarifa, Cuadrilla, MiembroCuadrilla)]
        with CaptureQueriesContext(connection) as consultas:
            respuesta = self.client.get(self.url, {'asignacion': 'pendientes', 'nombre': 'No cambiar', 'cargo': 'Administrador'})
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(any(re.search(r'\b(JOIN|INSERT|UPDATE|DELETE)\b', q['sql'], re.I) for q in consultas))
        despues = [list(m.objects.order_by(m._meta.pk.name).values())
                   for m in (User, Trabajador, RegistroCosecha, Tarifa, Cuadrilla, MiembroCuadrilla)]
        self.assertEqual(antes, despues)
        self.assertIn('no-store', respuesta['Cache-Control'])
        self.assertNotContains(respuesta, 'name="nombre" value="No cambiar"')

    def test_filtro_invalido_y_otros_roles_no_saltan_permisos(self):
        for valor in ('otra', 'asignados', '../'):
            self.assertEqual(self.client.get(self.url, {'asignacion': valor}).status_code, 400)
        self.assertEqual(self.client.post(self.url, {'asignacion': 'pendientes'}).status_code, 405)
        for usuario in (self.usuario, self.cosechador.usuario):
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(self.url, {'asignacion': 'pendientes'}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(self.url, {'asignacion': 'pendientes'}).status_code, 302)

    def test_registrar_cuenta_con_password_cifrada_y_qr_propio(self):
        antes = User.objects.count()
        respuesta = self.client.post(reverse('registros'), self.alta())
        self.assertRedirects(respuesta, self.url)
        persona = Trabajador.objects.get(pk='99999999-9')
        self.assertEqual(User.objects.count(), antes + 1)
        self.assertEqual(persona.cuartel_asignado_id, self.cuadrilla.cuartel_id)
        self.assertTrue(persona.usuario.check_password(self.alta()['password']))
        self.assertNotEqual(persona.usuario.password, self.alta()['password'])
        self.assertFalse(persona.usuario.is_staff)
        self.assertFalse(persona.usuario.is_superuser)
        self.assertTrue(persona.usuario.is_active)
        self.assertIsInstance(persona.qr_uuid, uuid.UUID)
        self.assertFalse(persona.usuario.user_permissions.exists())

    def test_rut_inactivo_no_se_duplica_ni_se_regenera_su_qr(self):
        self.client.post(reverse('registros'), self.alta())
        persona = Trabajador.objects.get(pk='99999999-9')
        qr = persona.qr_uuid
        self.estado(persona, '0')
        cantidad = User.objects.count()
        respuesta = self.client.post(reverse('registros'), self.alta(rut='99.999.999-9'))
        self.assertEqual(respuesta.status_code, 400)
        self.assertContains(respuesta, 'reactívalo', status_code=400)
        self.assertNotContains(respuesta, self.alta()['password'], status_code=400)
        self.assertEqual(User.objects.count(), cantidad)
        persona.refresh_from_db()
        self.assertEqual(persona.qr_uuid, qr)

    def test_validaciones_antes_de_crear_sin_elevar_privilegios(self):
        antes = (User.objects.count(), Trabajador.objects.count())
        for cambios in ({'rut': '12345678-0'}, {'rut': 'no-rut'}, {'nombre': '   '},
                        {'password': 'corta'}, {'cargo': 'Administrador'}, {'cargo': 'Recursos Humanos'},
                        {'cuartel': '999999'}, {'is_staff': '1'}, {'user_permissions': '1'}):
            with self.subTest(cambios=cambios):
                self.assertEqual(self.client.post(reverse('registros'), self.alta(**cambios)).status_code, 400)
                self.assertEqual((User.objects.count(), Trabajador.objects.count()), antes)

    def test_solo_admin_crea_y_modifica_rrhh(self):
        for perfil in (self.perfil_par, self.perfil_admin, self.perfil_rrhh):
            self.assertEqual(self.estado(perfil, '0').status_code, 404)
            self.assertEqual(self.client.post(reverse('editar_trabajador', args=[perfil.pk]),
                {'cargo': 'Temporero/a', 'cuartel_id': ''}).status_code, 404)
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.post(reverse('registros'), self.alta(cargo='Recursos Humanos')), reverse('trabajadores'))
        cuenta = User.objects.get(username='99999999-9')
        self.assertFalse(cuenta.is_staff)
        self.assertTrue(es_recursos_humanos(cuenta))

    def test_reasignar_libre_conserva_cosecha_cuartel_tarifa_y_qr_historicos(self):
        persona = self.disponible
        registro, _ = registrar_cosecha(usuario=self.usuario, trabajador_rut=persona.pk, cantidad=2)
        original = RegistroCosecha.objects.values().get(pk=registro.pk)
        qr = persona.qr_uuid
        otro = Cuartel.objects.create(nombre='Destino ficticio', huerto=self.huerto, hectareas=1)
        respuesta = self.client.post(reverse('editar_trabajador', args=[persona.pk]),
            {'cargo': 'Temporero/a', 'cuartel_id': otro.pk})
        self.assertRedirects(respuesta, self.url)
        persona.refresh_from_db()
        self.assertEqual(persona.cuartel_asignado_id, otro.pk)
        self.assertEqual(persona.qr_uuid, qr)
        self.assertEqual(RegistroCosecha.objects.values().get(pk=registro.pk), original)

    def test_no_rompe_membresias_ni_cargos_asignados_a_cuadrillas(self):
        otro = Cuartel.objects.create(nombre='No corresponde', huerto=self.huerto, hectareas=1)
        for cambios in ({'cargo': 'Temporero/a', 'cuartel_id': otro.pk},
                        {'cargo': 'Planillera/o', 'cuartel_id': self.cuadrilla.cuartel_id}):
            self.client.post(reverse('editar_trabajador', args=[self.cosechador.pk]), cambios)
            self.cosechador.refresh_from_db()
            self.assertEqual(self.cosechador.cuartel_asignado_id, self.cuadrilla.cuartel_id)
            self.assertEqual(self.cosechador.cargo, 'Temporero/a')
            self.assertTrue(MiembroCuadrilla.objects.filter(trabajador=self.cosechador).exists())
        self.client.post(reverse('editar_trabajador', args=[self.perfil.pk]), {'cargo': 'Temporero/a', 'cuartel_id': ''})
        self.perfil.refresh_from_db()
        self.assertEqual(self.perfil.cargo, 'Planillera/o')

    def test_desactivar_y_reactivar_conserva_todo_el_historial_y_ganancias(self):
        registro, _ = registrar_cosecha(usuario=self.usuario, trabajador_rut=self.cosechador.pk, cantidad=1)
        registrar_bin(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, entrega_uuid=uuid.uuid4())
        modelos = (RegistroCosecha, JornadaCuadrilla, BinCuadrilla, MiembroCuadrilla, Tarifa)
        antes = [list(m.objects.values()) for m in modelos]
        ganancia = resumen_trabajador(self.cosechador)
        perfil = Trabajador.objects.values().get(pk=self.cosechador.pk)
        password = self.cosechador.usuario.password
        for activo in ('0', '0', '1'):
            self.assertRedirects(self.estado(self.cosechador, activo), self.url)
            self.cosechador.refresh_from_db()
            cuenta = User.objects.get(pk=self.cosechador.usuario_id)
            self.assertEqual(cuenta.is_active, activo == '1')
            self.assertEqual(cuenta.password, password)
            self.assertEqual(Trabajador.objects.values().get(pk=self.cosechador.pk), perfil)
            self.assertEqual([list(m.objects.values()) for m in modelos], antes)
            self.assertEqual(resumen_trabajador(self.cosechador), ganancia)
        self.assertEqual(RegistroCosecha.objects.get(pk=registro.pk).entrega_uuid, registro.entrega_uuid)

    def test_editar_cuadrilla_conserva_miembros_inactivos_sin_admitir_altas_inactivas(self):
        self.estado(self.cosechador, '0')
        self.estado(self.disponible, '0')
        self.client.force_login(self.admin)
        url = reverse('editar_cuadrilla', args=[self.cuadrilla.pk])
        formulario = self.client.get(url).context['formulario']
        opciones = set(formulario.fields['trabajadores'].queryset.values_list('pk', flat=True))
        self.assertIn(self.cosechador.pk, opciones)
        self.assertNotIn(self.disponible.pk, opciones)
        datos = {'nombre': 'Cuadrilla con inactivo conservado', 'cuartel': self.cuadrilla.cuartel_id,
                 'modalidad_pago': self.cuadrilla.modalidad_pago, 'planillera': self.usuario.pk,
                 'trabajadores': [self.cosechador.pk, self.otro.pk]}
        self.assertRedirects(self.client.post(url, datos), reverse('cuadrillas'))
        self.assertTrue(MiembroCuadrilla.objects.filter(trabajador=self.cosechador, cuadrilla=self.cuadrilla).exists())

    def test_cuenta_inactiva_no_accede_ni_recibe_nuevas_entregas(self):
        self.estado(self.disponible, '0')
        cliente = Client()
        cliente.force_login(self.disponible.usuario)
        self.assertEqual(cliente.get('/mi-qr/datos/').status_code, 401)
        self.client.force_login(self.usuario)
        respuesta = self.client.get(reverse('planillera'))
        self.assertNotIn(self.disponible.pk, respuesta.context['datos_trabajadores'])

    def test_ruta_antigua_de_eliminacion_solo_desactiva_y_todos_los_estados_exigen_post_csrf(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.rrhh)
        rutas = [reverse('eliminar_trabajador', args=[self.disponible.pk]),
                 reverse('estado_trabajador', args=[self.disponible.pk])]
        for url in rutas:
            self.assertEqual(cliente.get(url).status_code, 405)
            self.assertEqual(cliente.post(url, {'activo': '0'}).status_code, 403)
        cliente.get(self.url)
        token = cliente.cookies['csrftoken'].value
        self.assertRedirects(cliente.post(rutas[0], {'csrfmiddlewaretoken': token}), self.url)
        self.assertTrue(Trabajador.objects.filter(pk=self.disponible.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.disponible.usuario_id, is_active__in=[False]).exists())
        self.assertRedirects(cliente.post(rutas[1], {'activo': '1', 'csrfmiddlewaretoken': token}), self.url)

    def test_metodos_roles_y_estados_invalidos_no_escriben(self):
        antes = list(Trabajador.objects.values())
        self.assertEqual(self.client.get(reverse('editar_trabajador', args=[self.disponible.pk])).status_code, 405)
        self.estado(self.disponible, 'valor-invalido')
        self.assertTrue(User.objects.get(pk=self.disponible.usuario_id).is_active)
        seguro = Client(enforce_csrf_checks=True)
        seguro.force_login(self.rrhh)
        self.assertEqual(seguro.post(reverse('registros'), self.alta()).status_code, 403)
        self.assertEqual(seguro.post(reverse('editar_trabajador', args=[self.disponible.pk]),
            {'cargo': 'Temporero/a', 'cuartel_id': ''}).status_code, 403)
        for usuario in (self.usuario, self.cosechador.usuario):
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.estado(self.disponible, '0').status_code, 403)
        self.assertEqual(list(Trabajador.objects.values()), antes)

    def test_rrhh_no_modifica_tarifas_registros_o_cuadrillas(self):
        tarifa = self.huerto.tarifa_pago
        self.assertRedirects(self.client.post(reverse('inicio'), {'actualizar_tarifa': '1', 'huerto_id': self.huerto.pk,
            'tarifa_pago': '1', 'tipo_unidad': 'KG'}), self.url)
        self.huerto.refresh_from_db()
        self.assertEqual(self.huerto.tarifa_pago, tarifa)
        self.assertEqual(self.client.post(reverse('planillera'), {'cantidad': '1'}).status_code, 403)
        self.assertEqual(self.client.get(reverse('cuadrillas')).status_code, 403)
        with self.assertRaises(PermissionDenied):
            registrar_cosecha(usuario=self.rrhh, trabajador_rut=self.cosechador.pk, cantidad=1)

    def test_selectores_de_asignacion_y_qr_autorizados(self):
        self.assertEqual(self.client.get('/cargar_huertos/', {'predio_id': self.huerto.predio_id}).status_code, 200)
        self.assertEqual(self.client.get('/cargar_cuarteles/', {'huerto_id': self.huerto.pk}).status_code, 200)
        self.assertEqual(self.client.get('/cargar_huertos/', {'predio_id': 'incorrecto'}).status_code, 400)
        self.assertEqual(self.client.get(reverse('trabajador_qr', args=[self.cosechador.qr_uuid])).status_code, 200)
        self.assertEqual(self.client.get(reverse('trabajador_qr', args=[self.perfil_par.qr_uuid])).status_code, 404)

    def test_formulario_no_incluye_borrado_ni_roles_privilegiados_para_rrhh(self):
        respuesta = self.client.get(self.url)
        self.assertNotContains(respuesta, '/eliminar/')
        self.assertNotContains(respuesta, 'data-confirmar-eliminacion')
        self.assertNotContains(respuesta, 'option value="Recursos Humanos"')
        self.assertNotContains(respuesta, 'Gestión de Cuadrillas')
        self.assertContains(respuesta, 'Desactivar')
        self.assertContains(respuesta, 'name="csrfmiddlewaretoken"')

    def test_admin_django_no_borra_cuentas_de_trabajadores_ni_perfiles(self):
        self.admin.is_superuser = True
        self.admin.save()
        peticion = RequestFactory().get('/admin/')
        peticion.user = self.admin
        self.assertFalse(admin.site._registry[Trabajador].has_delete_permission(peticion, self.disponible))
        self.assertFalse(admin.site._registry[User].has_delete_permission(peticion, self.disponible.usuario))
        with self.assertRaises(PermissionDenied):
            admin.site._registry[User].delete_queryset(peticion, User.objects.filter(pk=self.disponible.usuario_id))
        self.assertTrue(Trabajador.objects.filter(pk=self.disponible.pk).exists())

    def test_no_autodesactivacion_y_no_cambio_de_credenciales(self):
        self.client.force_login(self.admin)
        self.estado(self.perfil_admin, '0')
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertEqual(self.client.post(reverse('editar_trabajador', args=[self.perfil_admin.pk]),
            {'cargo': 'Temporero/a', 'cuartel_id': ''}).status_code, 302)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_staff)

    def test_consulta_por_get_no_crea_cuentas_y_alta_fallida_no_deja_cuenta_activa(self):
        antes = User.objects.count()
        self.client.get(reverse('registros'), self.alta())
        self.assertEqual(User.objects.count(), antes)
        from django.db import DatabaseError
        with patch.object(Trabajador.objects, 'create', side_effect=DatabaseError('Fallo simulado')):
            respuesta = self.client.post(reverse('registros'), self.alta())
        self.assertEqual(respuesta.status_code, 400)
        self.assertFalse(User.objects.filter(username='99999999-9', is_active__in=[True]).exists())

    def test_fallo_sin_transaccion_deja_solo_cuenta_inactiva_para_revision(self):
        from contextlib import nullcontext
        from django.db import DatabaseError
        with patch('administracion.personal.transaction.atomic', return_value=nullcontext()), \
                patch.object(Trabajador.objects, 'create', side_effect=DatabaseError('Fallo sin rollback simulado')):
            respuesta = self.client.post(reverse('registros'), self.alta())
        self.assertEqual(respuesta.status_code, 400)
        cuenta = User.objects.get(username='99999999-9')
        self.assertFalse(cuenta.is_active)
        self.assertFalse(Trabajador.objects.filter(usuario=cuenta).exists())
        respuesta = self.client.post(reverse('registros'), self.alta())
        self.assertContains(respuesta, 'revisar su perfil', status_code=400)
        self.assertEqual(User.objects.filter(username=cuenta.username).count(), 1)

    def test_edicion_sin_cambio_preserva_capitalizacion_antigua_del_cargo(self):
        self.perfil.cargo = 'PLanillera/o'
        self.perfil.save()
        self.client.post(reverse('editar_trabajador', args=[self.perfil.pk]), {'cargo': 'Planillera/o', 'cuartel_id': ''})
        self.perfil.refresh_from_db()
        self.assertEqual(self.perfil.cargo, 'PLanillera/o')

    def test_consultas_booleanas_y_actualizacion_traducibles_por_djongo(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        from django.db.models.sql import UpdateQuery
        from djongo.base import DatabaseWrapper
        from djongo.sql2mongo.query import Query
        backend = DatabaseWrapper({'NAME': 'solo_simulado', 'ENGINE': 'djongo'}, alias='solo_simulado')
        consulta = User.objects.filter(is_staff__in=[False], is_superuser__in=[False]).query
        actualizacion = User.objects.filter(pk=self.disponible.usuario_id).query.chain(UpdateQuery)
        actualizacion.add_update_values({'is_active': False})
        with patch.object(backend, 'ensure_connection', side_effect=AssertionError('Sin conexión real')):
            for query in (consulta, actualizacion):
                sql, parametros = query.get_compiler(connection=backend).as_sql()
                self.assertFalse(re.search(r'\bJOIN\b|WHERE\s+NOT', sql, re.I))
                resultado = Query(MagicMock(), MagicMock(), SimpleNamespace(enforce_schema=False, cached_collections=set()), sql, parametros)
                if query is consulta:
                    list(resultado)
                else:
                    resultado.count()


class PaginacionAdministradorTests(TestCase):
    def setUp(self):
        from .apoyo_administrador import administrador_ficticio
        from ..models import Predio, Huerto
        self.admin = User.objects.create_user(username='admin-paginacion', is_staff=True)
        administrador_ficticio(self.admin)
        predio = Predio.objects.create(nombre='Predio ficticio', ubicacion='Pruebas')
        huerto = Huerto.objects.create(nombre='Huerto ficticio', predio=predio)
        self.cuartel = Cuartel.objects.create(nombre='Cuartel ficticio', huerto=huerto, hectareas=1)
        self.client.force_login(self.admin)
        self.url = reverse('trabajadores')

    def crear(self, inicio, fin):
        personas = []
        for n in range(inicio, fin):
            cuenta = User.objects.create_user(username='pagina-' + str(n), first_name='Persona',
                                             last_name=f'{n:03}', is_active=n % 4 != 3)
            personas.append(Trabajador.objects.create(
                rut=f'{20000000+n}-1', usuario=cuenta, cargo='Temporero/a',
                cuartel_asignado=self.cuartel if n % 2 == 0 else None))
        return personas

    def test_limites_y_solo_modales_visibles(self):
        anterior = 0
        for cantidad in (0, 1, 25, 26, 80):
            self.crear(anterior, cantidad)
            anterior = cantidad
            with self.subTest(cantidad=cantidad):
                respuesta = self.client.get(self.url)
                pagina = respuesta.context['pagina_personal']
                self.assertEqual(pagina.paginator.count, cantidad)
                self.assertEqual(len(respuesta.context['lista_trabajadores']), min(cantidad, 25))
                self.assertEqual(len(re.findall(r'id="modalOpciones[^"]+"', respuesta.content.decode())), min(cantidad, 25))
                self.assertContains(respuesta, 'id="modalDetallePersonal"', count=1)
                self.assertEqual(respuesta.context['cantidad_resultados_personal'], cantidad)

    def test_busqueda_global_nombre_y_rut_sin_limitarse_a_la_pagina(self):
        personas = self.crear(0, 60)
        for consulta in ('Persona 059', personas[-1].pk, personas[-1].rut_formateado):
            with self.subTest(consulta=consulta):
                respuesta = self.client.get(self.url, {'q': consulta, 'pagina': 2})
                self.assertEqual([p.pk for p in respuesta.context['lista_trabajadores']], [personas[-1].pk])
                self.assertEqual(respuesta.context['pagina_personal'].number, 1)
                self.assertEqual(respuesta.context['busqueda_personal'], consulta)

    def test_filtros_contadores_parametros_y_vacio(self):
        personas = self.crear(0, 60)
        respuesta = self.client.get(self.url, {'estado': 'activos', 'asignacion': 'pendientes', 'q': 'Persona'})
        esperado = [p.pk for i,p in enumerate(personas) if i % 4 != 3 and i % 2 != 0]
        self.assertEqual([p.pk for p in respuesta.context['lista_trabajadores']], esperado)
        self.assertEqual(respuesta.context['cantidad_activos'], 45)
        self.assertEqual(respuesta.context['cantidad_inactivos'], 15)
        self.assertEqual(respuesta.context['cantidad_pendientes_asignacion'], 15)
        self.assertEqual(respuesta.context['cantidad_resultados_personal'], 15)
        for texto in ('estado=activos', 'asignacion=pendientes', 'q=Persona'):
            self.assertIn(texto, respuesta.context['consulta_personal'])
        vacia = self.client.get(self.url, {'asignacion': 'pendientes', 'q': 'No existe'})
        self.assertEqual(vacia.context['lista_trabajadores'], [])
        self.assertContains(vacia, 'No hay trabajadores pendientes de asignaci')
        self.assertContains(vacia, 'value="No existe"')

    def test_orden_unico_paginas_invalidas_y_sin_repeticiones(self):
        personas = self.crear(0, 60)
        claves = []
        for numero in (1, 2, 3):
            respuesta = self.client.get(self.url, {'pagina': numero})
            claves.extend(p.pk for p in respuesta.context['lista_trabajadores'])
        self.assertEqual(claves, sorted(p.pk for p in personas))
        self.assertEqual(len(set(claves)), 60)
        for valor,esperado in (('invalida',1),('0',3),('-2',3),('999',3)):
            with self.subTest(valor=valor):
                respuesta = self.client.get(self.url, {'pagina':valor})
                self.assertEqual(respuesta.status_code,200)
                self.assertEqual(respuesta.context['pagina_personal'].number,esperado)

    def test_supervision_se_carga_solo_para_los_visibles(self):
        personas = self.crear(0, 26)
        Trabajador.objects.filter(pk=personas[-1].pk).update(cargo='Jefe/a de Cuadrilla')
        with CaptureQueriesContext(connection) as consultas:
            respuesta = self.client.get(self.url)
        self.assertEqual(len(respuesta.context['lista_trabajadores']),25)
        self.assertFalse(any('administracion_asignacionjefecuadrilla' in q['sql'] for q in consultas))
        self.assertTrue(self.client.get(self.url, {'pagina':2}).context['lista_trabajadores'][0].es_jefe_personal)

    def test_detalle_edicion_retorno_interno_y_validacion_fresca(self):
        persona = self.crear(0,26)[-1]
        contexto = '?estado=todos&asignacion=todos&q=Persona&pagina=2'
        respuesta = self.client.get(self.url+contexto)
        self.assertContains(respuesta, persona.pk)
        self.assertEqual(self.client.get(reverse('detalle_personal',args=[persona.pk])).status_code,200)
        self.assertEqual(self.client.get(reverse('trabajador_qr',args=[persona.qr_uuid])).status_code,200)
        ruta = reverse('editar_trabajador',args=[persona.pk])
        guardada = self.client.post(ruta+contexto+'&next=https://externo.invalid/', {
            'cargo':'Temporero/a', 'cuartel_id':str(self.cuartel.pk)})
        self.assertEqual(guardada.status_code,302)
        self.assertTrue(guardada.url.startswith(self.url+'?'))
        self.assertIn('pagina=2',guardada.url)
        self.assertIn('q=Persona',guardada.url)
        self.assertNotIn('externo',guardada.url)
        self.assertEqual(self.client.get(guardada.url).context['pagina_personal'].number,2)
        rechazada = self.client.post(ruta+contexto, {'cargo':'Administrador', 'cuartel_id':'invalido'})
        self.assertEqual(rechazada.status_code,302)
        persona.refresh_from_db()
        self.assertEqual(persona.cargo,'Temporero/a')

    def test_ultima_pagina_vacia_tras_desactivar_se_ajusta(self):
        personas=self.crear(0,26)
        User.objects.filter(pk__in=[p.usuario_id for p in personas]).update(is_active=True)
        ruta=reverse('estado_trabajador',args=[personas[-1].pk])
        respuesta=self.client.post(ruta+'?estado=activos&asignacion=todos&pagina=2', {'activo':'0'})
        self.assertIn('pagina=2',respuesta.url)
        listado=self.client.get(respuesta.url)
        self.assertEqual(listado.context['pagina_personal'].number,1)
        self.assertEqual(len(listado.context['lista_trabajadores']),25)
        self.assertIn('pagina=1',listado.context['consulta_personal'])
        self.assertEqual(Trabajador.objects.count(),26)

    def test_error_de_alta_conserva_filtros_pagina_y_campos(self):
        self.crear(0,26)
        respuesta=self.client.post(reverse('registros')+'?estado=todos&pagina=2&q=Persona',
            {'rut':'no-valido','nombre':'Nombre a conservar','apellido':'Prueba',
             'password':'','cargo':'Temporero/a'})
        self.assertEqual(respuesta.status_code,400)
        self.assertEqual(respuesta.context['pagina_personal'].number,2)
        self.assertContains(respuesta,'Nombre a conservar',status_code=400)
        self.assertTrue(respuesta.context['abrir_alta'])

    def entrar_rrhh(self):
        cuenta = User.objects.create_user(username='rrhh-paginacion')
        Trabajador.objects.create(rut='10000000-1', usuario=cuenta, cargo='Recursos Humanos')
        self.client.force_login(cuenta)
        return reverse('recursos_humanos')

    def test_rrhh_pagina_despues_de_filtrar_y_conserva_contadores(self):
        personas = self.crear(0, 60)
        url = self.entrar_rrhh()
        # La cuenta staff queda fuera antes de contar o cortar las paginas.
        excluido = User.objects.create_user(username='rrhh-excluido', is_staff=True)
        Trabajador.objects.create(rut='10000001-1', usuario=excluido, cargo='Temporero/a')
        filtros = {'estado': 'activos', 'asignacion': 'todos', 'q': 'No debe filtrar'}
        activos = [p.pk for i, p in enumerate(personas) if i % 4 != 3]
        for pagina, esperados in ((1, activos[:25]), (2, activos[25:])):
            respuesta = self.client.get(url, {**filtros, 'pagina': pagina})
            with self.subTest(pagina=pagina):
                self.assertEqual([p.pk for p in respuesta.context['lista_trabajadores']], esperados)
                self.assertEqual(respuesta.context['cantidad_resultados_personal'], 45)
                self.assertEqual(respuesta.context['cantidad_activos'], 45)
                self.assertEqual(respuesta.context['cantidad_inactivos'], 15)
                self.assertEqual(respuesta.context['cantidad_pendientes_asignacion'], 15)
                self.assertEqual(respuesta.context['pagina_personal'].number, pagina)
                self.assertContains(respuesta, 'estado=activos&amp;asignacion=todos&amp;pagina=')
                self.assertNotContains(respuesta, 'id="busquedaPersonal"')
                self.assertNotContains(respuesta, 'q=No')
        pendientes = self.client.get(url, {'estado': 'inactivos', 'asignacion': 'pendientes', 'pagina': 2})
        self.assertEqual(pendientes.context['pagina_personal'].number, 1)
        self.assertEqual([p.pk for p in pendientes.context['lista_trabajadores']], [p.pk for p in personas[3::4]])
        self.assertEqual(pendientes.context['cantidad_pendientes_asignacion'], 15)
        self.assertEqual(self.client.get(reverse('detalle_personal', args=[excluido.trabajador.pk])).status_code, 404)

    def test_rrhh_acciones_desde_segunda_pagina_y_retorno_filtrado(self):
        personas = self.crear(0, 26)
        persona = personas[-1]
        User.objects.filter(pk__in=[p.usuario_id for p in personas]).update(is_active=True)
        url = self.entrar_rrhh()
        consulta = '?estado=activos&asignacion=todos&pagina=2'
        detalle = reverse('detalle_personal', args=[persona.pk])
        asignar = reverse('asignar_pendiente_rrhh', args=[persona.pk])
        editar = reverse('editar_trabajador', args=[persona.pk])
        estado = reverse('estado_trabajador', args=[persona.pk])
        pagina = self.client.get(url + consulta)
        for accion in (detalle, asignar, editar, estado):
            self.assertContains(pagina, accion)
        self.assertEqual(self.client.get(detalle).status_code, 200)
        self.assertEqual(self.client.get(asignar).status_code, 200)
        guardada = self.client.post(editar + consulta, {'cargo': 'Temporero/a', 'cuartel_id': str(self.cuartel.pk)})
        self.assertRedirects(guardada, url + consulta)
        persona.refresh_from_db()
        self.assertEqual(persona.cuartel_asignado_id, self.cuartel.pk)
        desactivada = self.client.post(estado + consulta, {'activo': '0'})
        self.assertRedirects(desactivada, url + consulta)
        listado = self.client.get(desactivada.url)
        self.assertEqual(listado.context['pagina_personal'].number, 1)
        self.assertEqual(len(listado.context['lista_trabajadores']), 25)
        self.assertEqual(listado.context['cantidad_inactivos'], 1)

    def test_csrf_y_staff_sin_grupo_no_conceden_acceso(self):
        persona=self.crear(0,1)[0]
        protegido=Client(enforce_csrf_checks=True)
        protegido.force_login(self.admin)
        self.assertEqual(protegido.post(reverse('editar_trabajador',args=[persona.pk])+'?pagina=2',
            {'cargo':'Temporero/a'}).status_code,403)
        ajeno=User.objects.create_user(username='staff-sin-grupo',is_staff=True)
        self.client.force_login(ajeno)
        self.assertEqual(self.client.get(self.url+'?pagina=2').status_code,403)
