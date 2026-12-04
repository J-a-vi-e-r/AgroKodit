from .apoyo_administrador import administrador_ficticio
"""Interfaz privada con cuentas ficticias y SQLite aislado; ninguna conexión a Atlas."""
from datetime import timedelta
import json
from unittest.mock import patch
import uuid

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from .. import invitaciones as servicio
from ..models import InvitacionTrabajador, Trabajador


@override_settings(INVITACIONES_ACTIVAS=True)
class InterfazInvitacionesTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username='admin-interfaz', password='Solo-local-2026!', is_staff=True)
        administrador_ficticio(self.admin)
        self.rrhh = User.objects.create_user(username='rrhh-interfaz', password='Solo-local-2026!')
        Trabajador.objects.create(rut='rrhh-local', usuario=self.rrhh, cargo='Recursos Humanos')
        self.url = reverse('invitaciones')
        self.client.force_login(self.admin)

    def emitir(self):
        return servicio.emitir_invitacion(usuario=self.admin, rut='12345678-5')

    def test_admin_y_rrhh_pueden_generar_sin_crear_cuentas_o_asignaciones(self):
        antes = list(User.objects.order_by('pk').values())
        perfiles = list(Trabajador.objects.order_by('rut').values())
        for usuario in (self.admin, self.rrhh):
            with self.subTest(usuario=usuario.pk):
                self.client.force_login(usuario)
                respuesta = self.client.post(self.url, {'rut': '12.345.678-5'})
                self.assertEqual(respuesta.status_code, 200)
                codigo = respuesta.context['codigo_generado']
                invitacion = InvitacionTrabajador.objects.get(codigo_hash=servicio.huella_codigo(codigo))
                self.assertEqual((invitacion.rut, invitacion.emisor_id, invitacion.cargo), ('12345678-5', usuario.pk, 'Temporero/a'))
                self.assertContains(respuesta, codigo)
                self.assertNotContains(respuesta, invitacion.codigo_hash)
        # force_login actualiza last_login; comparar únicamente el alta, roles y credenciales.
        actuales = list(User.objects.order_by('pk').values())
        for fila in antes + actuales: fila.pop('last_login', None)
        self.assertEqual(antes, actuales)
        self.assertEqual(perfiles, list(Trabajador.objects.order_by('rut').values()))

    def test_anonimos_y_otras_funciones_no_consultan_ni_emiten(self):
        with patch.object(servicio, 'emitir_invitacion') as emitir, patch.object(servicio, '_comprobar_almacenamiento') as esquema:
            self.client.logout()
            self.assertEqual(self.client.get(self.url).status_code, 302)
            for n, cargo in enumerate(('Temporero/a', 'Planillera/o', 'Jefe/a de Cuadrilla'), 1):
                persona = User.objects.create_user(username='rol-' + str(n))
                Trabajador.objects.create(rut='perfil-' + str(n), usuario=persona, cargo=cargo)
                self.client.force_login(persona)
                self.assertEqual(self.client.get(self.url).status_code, 403)
                self.assertEqual(self.client.post(self.url, {'rut': '12345678-5'}).status_code, 403)
            emitir.assert_not_called(); esquema.assert_not_called()

    def test_sesion_inactiva_no_accede(self):
        User.objects.filter(pk=self.admin.pk).update(is_active=False)
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertEqual(InvitacionTrabajador.objects.count(), 0)

    def test_csrf_y_metodos_no_permitidos_no_guardan(self):
        seguro = Client(enforce_csrf_checks=True); seguro.force_login(self.admin)
        self.assertEqual(seguro.post(self.url, {'rut': '12345678-5'}).status_code, 403)
        for metodo in ('put', 'delete', 'patch'):
            self.assertEqual(getattr(self.client, metodo)(self.url).status_code, 405)
        self.assertEqual(InvitacionTrabajador.objects.count(), 0)
        self.assertContains(seguro.get(self.url), 'csrfmiddlewaretoken')
        token = seguro.cookies['csrftoken'].value
        self.assertEqual(seguro.post(self.url, {'rut': '12345678-5', 'csrfmiddlewaretoken': token}).status_code, 200)

    def test_rut_invalido_y_cuenta_inactiva_existente_se_rechazan(self):
        for rut in ('12345678-0', '', 'texto'):
            with self.subTest(rut=rut): self.assertEqual(self.client.post(self.url, {'rut': rut}).status_code, 400)
        User.objects.create_user(username='12.345.678-5', is_active=False)
        self.assertContains(self.client.post(self.url, {'rut': '12345678-5'}), 'reactivación', status_code=400)
        self.assertEqual(InvitacionTrabajador.objects.count(), 0)

    def test_cargo_permisos_emisor_y_fechas_no_son_elegibles_por_post(self):
        for campo in ('cargo', 'is_staff', 'is_superuser', 'groups', 'user_permissions', 'emisor_id', 'estado', 'vence_en', 'codigo_hash'):
            with self.subTest(campo=campo):
                respuesta = self.client.post(self.url, {'rut': '12345678-5', campo: 'valor-no-autorizado'})
                self.assertEqual(respuesta.status_code, 400)
                self.assertNotContains(respuesta, 'valor-no-autorizado', status_code=400)
        self.assertEqual(InvitacionTrabajador.objects.count(), 0)

    def test_codigo_solo_en_respuesta_de_creacion_sin_sesion_mensajes_o_url(self):
        respuesta = self.client.post(self.url, {'rut': '12345678-5'})
        codigo = respuesta.context['codigo_generado']
        self.assertIn('no-store', respuesta['Cache-Control'])
        self.assertIn('private', respuesta['Cache-Control'])
        self.assertEqual(respuesta['Referrer-Policy'], 'no-referrer')
        self.assertNotIn(codigo, json.dumps(dict(self.client.session), default=str))
        self.assertNotIn(codigo, json.dumps(dict(respuesta.items())))
        siguiente = self.client.get(self.url)
        self.assertNotContains(siguiente, codigo)
        self.assertNotContains(siguiente, servicio.huella_codigo(codigo))
        self.assertNotIn('codigo_generado', siguiente.context)
        self.assertEqual(InvitacionTrabajador.objects.count(), 1)

    def test_estados_visibles_sin_modificar_fechas_ni_reservas(self):
        pendiente, _ = self.emitir()
        vencida, _ = self.emitir()
        utilizada, _ = self.emitir()
        en_proceso, _ = self.emitir()
        revocada, _ = self.emitir()
        ahora = timezone.now()
        InvitacionTrabajador.objects.filter(pk=vencida.pk).update(creada_en=ahora - timedelta(days=2), vence_en=ahora - timedelta(days=1))
        InvitacionTrabajador.objects.filter(pk=utilizada.pk).update(estado='UTILIZADA', reserva_uuid=uuid.uuid4(), reservada_en=ahora, utilizada_en=ahora)
        InvitacionTrabajador.objects.filter(pk=en_proceso.pk).update(estado='EN_PROCESO', reserva_uuid=uuid.uuid4(), reservada_en=ahora)
        InvitacionTrabajador.objects.filter(pk=revocada.pk).update(estado='REVOCADA')
        antes = list(InvitacionTrabajador.objects.order_by('pk').values())
        respuesta = self.client.get(self.url)
        for estado in ('Pendiente', 'Vencida', 'Utilizada', 'En proceso', 'Revocada'):
            self.assertContains(respuesta, estado)
        self.assertEqual(antes, list(InvitacionTrabajador.objects.order_by('pk').values()))

    def test_listado_paginado_no_recupera_hashes_ni_hace_join(self):
        for _ in range(21): self.emitir()
        with CaptureQueriesContext(connection) as consultas:
            respuesta = self.client.get(self.url)
        registradas = list(consultas)
        self.assertEqual(len(respuesta.context['invitaciones']), 20)
        self.assertEqual(len(self.client.get(self.url + '?pagina=2').context['invitaciones']), 1)
        sql = [c['sql'] for c in registradas if 'FROM "administracion_invitaciontrabajador"' in c['sql']]
        self.assertTrue(sql)
        for consulta in sql:
            for interno in ('codigo_hash', 'reserva_uuid', ' JOIN '): self.assertNotIn(interno, consulta)

    @override_settings(INVITACIONES_ACTIVAS=False)
    def test_apagada_no_consulta_0019_ni_modifica_el_alta_actual(self):
        with patch.object(servicio, '_comprobar_almacenamiento') as esquema, patch.object(servicio, 'emitir_invitacion') as emitir, \
                patch.object(InvitacionTrabajador.objects, 'order_by') as consulta:
            self.assertContains(self.client.get(self.url), 'aún no están habilitadas')
            self.assertEqual(self.client.post(self.url, {'rut': '12345678-5'}).status_code, 503)
            esquema.assert_not_called(); emitir.assert_not_called(); consulta.assert_not_called()
        self.assertContains(self.client.get(reverse('trabajadores')), 'Nuevo Trabajador')

    def test_almacenamiento_incompleto_falla_antes_de_emitir(self):
        with patch.object(servicio, '_comprobar_almacenamiento', side_effect=ValidationError('Esquema incompleto')), \
                patch.object(servicio, 'emitir_invitacion') as emitir:
            self.assertEqual(self.client.get(self.url).status_code, 503)
            self.assertEqual(self.client.post(self.url, {'rut': '12345678-5'}).status_code, 503)
            emitir.assert_not_called()

    def test_error_de_base_no_revela_parametros_y_conserva_formulario(self):
        with patch.object(servicio, 'emitir_invitacion', side_effect=DatabaseError('mongodb+srv://secreto-no-publicar')):
            respuesta = self.client.post(self.url, {'rut': '12345678-5'})
        self.assertContains(respuesta, 'No se pudo confirmar la emisión', status_code=400)
        self.assertContains(respuesta, 'rutInvitacion', status_code=400)
        self.assertNotContains(respuesta, 'secreto-no-publicar', status_code=400)
        self.assertEqual(InvitacionTrabajador.objects.count(), 0)

    def test_error_nativo_mongo_no_expone_detalles_y_fechas_naive_son_utc(self):
        from datetime import datetime, timezone as utc
        from pymongo.errors import OperationFailure
        from ..invitaciones_views import _fila
        with patch.object(servicio, '_comprobar_almacenamiento', side_effect=OperationFailure('secreto-no-publicar', 13)), \
                self.assertLogs('administracion.invitaciones_views', level='WARNING') as registro:
            respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.status_code, 503)
        self.assertNotIn('secreto-no-publicar', str(registro.output))
        self.assertNotContains(respuesta, 'secreto-no-publicar', status_code=503)
        ahora = datetime(2026, 11, 23, 15, tzinfo=utc.utc)
        fila = _fila({'rut': '12345678-5', 'creada_en': datetime(2026, 11, 22, 12),
                      'vence_en': datetime(2026, 11, 23, 12), 'estado': 'EN_PROCESO'}, ahora)
        self.assertEqual(fila['creada_en'].utcoffset(), timedelta(0))
        self.assertEqual(fila['vence_en'].utcoffset(), timedelta(0))
        self.assertEqual(fila['estado'], 'En revisión')

    def test_navegacion_en_admin_rrhh_y_next_autorizado(self):
        for usuario in (self.admin, self.rrhh):
            with self.subTest(usuario=usuario.pk):
                self.client.force_login(usuario)
                self.assertContains(self.client.get(reverse('trabajadores')), 'href="' + self.url + '"')
                self.client.logout()
                respuesta = self.client.post(reverse('login'), {'username': usuario.username, 'password': 'Solo-local-2026!', 'next': self.url})
                self.assertRedirects(respuesta, self.url)

    def test_get_no_emite_y_entrada_se_escapa_sin_registro_publico(self):
        self.assertEqual(self.client.get(self.url + '?rut=12345678-5').status_code, 200)
        self.assertEqual(InvitacionTrabajador.objects.count(), 0)
        respuesta = self.client.post(self.url, {'rut': '<svg/onload=x>'})
        self.assertNotContains(respuesta, '<svg/onload=x>', status_code=400)
        self.assertNotContains(respuesta, 'name="password"', status_code=400)

    def test_consulta_del_listado_es_compatible_con_traductor_djongo(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        from djongo.base import DatabaseWrapper
        from djongo.sql2mongo.query import Query
        backend = DatabaseWrapper({'NAME': 'solo_simulado', 'ENGINE': 'djongo'}, alias='solo_simulado')
        consulta = InvitacionTrabajador.objects.order_by('-creada_en', '-id').values('rut', 'creada_en', 'vence_en', 'estado')[:20]
        sql, parametros = consulta.query.get_compiler(connection=backend).as_sql()
        self.assertNotIn('JOIN', sql.upper()); self.assertNotIn('codigo_hash', sql)
        base = MagicMock()
        with patch.object(backend, 'ensure_connection', side_effect=AssertionError('Sin Atlas')):
            list(Query(MagicMock(), base, SimpleNamespace(enforce_schema=False, cached_collections=set()), sql, parametros))
        tabla = base[InvitacionTrabajador._meta.db_table]
        self.assertTrue(tabla.find.called)
        tabla.insert_one.assert_not_called(); tabla.update_one.assert_not_called()
