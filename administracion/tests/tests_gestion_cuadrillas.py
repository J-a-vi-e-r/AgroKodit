from .apoyo_administrador import administrador_ficticio
import uuid
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from ..forms import CuadrillaForm
from ..models import Cuadrilla, MiembroCuadrilla, Trabajador, Cuartel, Huerto, RegistroCosecha, JornadaCuadrilla, BinCuadrilla
from ..services import registrar_cosecha
from ..servicios_cuadrillas import guardar_cuadrilla, registrar_bin, obtener_jornada, resumen_jornada


@override_settings(COSECHA_INTERVALO_SEGUNDOS=0)
class GestionCuadrillasTests(TestCase):
    def setUp(self):
        from .tests_cuadrillas import CuadrillaTests
        CuadrillaTests.setUp(self)
        self.admin = User.objects.create_user(username='admin-ficticio', is_staff=True)
        administrador_ficticio(self.admin)
        otra = User.objects.create_user(username='planillera-ficticia', first_name='Nueva planillera')
        Trabajador.objects.create(rut='44444444-4', usuario=otra, cargo='PLanillera/o')
        self.planillera_nueva = otra
        persona = User.objects.create_user(username='disponible', first_name='Integrante disponible')
        self.disponible = Trabajador.objects.create(rut='55555555-5', usuario=persona, cargo='Temporero/a', cuartel_asignado=self.cuadrilla.cuartel)
        self.url = reverse('cuadrillas')
        self.editar = reverse('editar_cuadrilla', args=[self.cuadrilla.pk])
        self.client.force_login(self.admin)

    def datos(self, **cambios):
        datos = {'nombre': 'Nueva cuadrilla', 'cuartel': str(self.cuadrilla.cuartel_id),
                 'modalidad_pago': 'COLECTIVO_BIN',
                 'planillera': str(self.planillera_nueva.pk), 'trabajadores': [self.disponible.pk]}
        datos.update(cambios)
        return datos

    def test_creacion_y_menu_integrados(self):
        respuesta = self.client.get(self.url)
        self.assertContains(respuesta, 'Gestión de Cuadrillas')
        self.assertContains(respuesta, self.editar)
        self.assertRedirects(self.client.post(self.url, self.datos()), self.url)
        nueva = Cuadrilla.objects.get(nombre='Nueva cuadrilla')
        self.assertEqual(nueva.planillera_id, self.planillera_nueva.pk)
        self.assertEqual(nueva.cuartel_id, self.cuadrilla.cuartel_id)
        self.assertEqual(MiembroCuadrilla.objects.get(trabajador=self.disponible).cuadrilla_id, nueva.pk)

    def test_edicion_precarga_integrantes_actuales(self):
        respuesta = self.client.get(self.editar)
        self.assertEqual(respuesta.status_code, 200)
        formulario = respuesta.context['formulario']
        self.assertEqual(formulario.initial['nombre'], self.cuadrilla.nombre)
        self.assertEqual(set(formulario.initial['trabajadores']), {self.cosechador.pk, self.otro.pk})
        self.assertContains(respuesta, 'Guardar cambios')

    def test_ayudas_de_creacion_sin_advertencias_de_edicion(self):
        respuesta = self.client.get(self.url)
        self.assertContains(respuesta, 'Organiza el equipo y asigna a sus responsables.')
        self.assertContains(respuesta, '<summary>Cómo funciona</summary>', html=True)
        self.assertContains(respuesta, 'Requiere un huerto por BIN.')
        self.assertNotContains(respuesta, 'integrantes actuales')
        self.assertNotContains(respuesta, 'jornadas anteriores')
        self.assertContains(respuesta, 'aria-current="page"')

    def test_ayudas_de_edicion_conservan_condiciones_historicas(self):
        respuesta = self.client.get(self.editar, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertContains(respuesta, 'Los integrantes actuales inactivos se conservan')
        self.assertContains(respuesta, 'Si hoy hay actividad')
        self.assertContains(respuesta, 'jornadas anteriores')
        self.assertContains(respuesta, 'data-ayuda-campo="modalidad_pago"')

    def test_error_conserva_modalidad_e_instruccion_correspondiente(self):
        respuesta = self.client.post(self.editar, self.datos(nombre=''), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(respuesta.status_code, 400)
        self.assertContains(respuesta, 'role="alert"', status_code=400)
        self.assertContains(respuesta, '<span data-ayuda-pago="INDIVIDUAL" hidden>', status_code=400)
        self.assertContains(respuesta, '<span data-ayuda-pago="COLECTIVO_BIN" >', status_code=400)
        self.assertEqual(respuesta.context['formulario']['modalidad_pago'].value(), 'COLECTIVO_BIN')

    def test_ruta_de_edicion_mantiene_creacion_vacia_y_abre_modal(self):
        respuesta = self.client.get(self.editar)
        self.assertFalse(respuesta.context['creacion']['formulario'].is_bound)
        self.assertNotIn('nombre', respuesta.context['creacion']['formulario'].initial)
        self.assertContains(respuesta, 'id="formCuadrilla"')
        self.assertContains(respuesta, 'id="formEditarCuadrilla"')
        self.assertContains(respuesta, 'data-abrir="true"')
        self.assertContains(respuesta, 'action="' + self.url + '"')

    def test_editar_no_navega_y_javascript_tiene_url_nueva(self):
        respuesta = self.client.get(self.url)
        self.assertContains(respuesta, '/static/administracion/js/gestion_cuadrillas.js?v=modal-4')
        self.assertContains(respuesta, 'data-editar-url="' + self.editar + '"')
        self.assertRegex(respuesta.content.decode(), r'<button type="button"[^>]*editar-cuadrilla')
        self.assertNotRegex(respuesta.content.decode(), r'<a\b[^>]*editar-cuadrilla')

    def test_modal_precarga_todos_los_campos_y_solo_devuelve_el_formulario(self):
        from ..models import AsignacionJefeCuadrilla
        jefe = User.objects.create_user(username='jefe-del-modal', first_name='Jefe del modal')
        Trabajador.objects.create(rut='99999999-9', usuario=jefe, cargo='Jefe/a de Cuadrilla')
        AsignacionJefeCuadrilla.objects.create(cuadrilla=self.cuadrilla, jefe=jefe)
        respuesta = self.client.get(self.editar, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(respuesta.status_code, 200)
        formulario = respuesta.context['formulario']
        for campo, valor in {'nombre': self.cuadrilla.nombre, 'cuartel': self.cuadrilla.cuartel_id,
                             'modalidad_pago': self.cuadrilla.modalidad_pago,
                             'planillera': self.usuario.pk, 'jefe': jefe.pk}.items():
            self.assertEqual(formulario.initial[campo], valor)
        self.assertContains(respuesta, 'id="editar_cuartel"')
        self.assertNotContains(respuesta, 'id="formCuadrilla"')
        self.assertIn('no-store', respuesta['Cache-Control'])

    def test_guardado_modal_actualiza_tarjeta_y_todos_los_campos(self):
        from ..models import AsignacionJefeCuadrilla
        jefe = User.objects.create_user(username='nuevo-jefe-modal', first_name='Responsable nuevo')
        Trabajador.objects.create(rut='99999999-9', usuario=jefe, cargo='Jefe/a de Cuadrilla')
        otro_cuartel = Cuartel.objects.create(nombre='Sector nuevo del modal', huerto=self.huerto, hectareas=1)
        self.disponible.cuartel_asignado = otro_cuartel
        self.disponible.save()
        respuesta = self.client.post(self.editar, self.datos(nombre='Editada desde modal', cuartel=otro_cuartel.pk,
            modalidad_pago='INDIVIDUAL', jefe=jefe.pk), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(respuesta.status_code, 200)
        datos = respuesta.json()
        self.assertTrue(datos['ok'])
        self.assertEqual(datos['id'], str(self.cuadrilla.pk))
        for texto in ('Editada desde modal', otro_cuartel.nombre, jefe.first_name, 'Individual por entregas'):
            self.assertIn(texto, datos['tarjeta'])
        self.cuadrilla.refresh_from_db()
        self.assertEqual((self.cuadrilla.cuartel_id, self.cuadrilla.planillera_id, self.cuadrilla.modalidad_pago),
                         (otro_cuartel.pk, self.planillera_nueva.pk, 'INDIVIDUAL'))
        self.assertEqual(AsignacionJefeCuadrilla.objects.get(cuadrilla=self.cuadrilla).jefe_id, jefe.pk)
        self.assertEqual(list(MiembroCuadrilla.objects.filter(cuadrilla=self.cuadrilla).values_list('trabajador_id', flat=True)), [self.disponible.pk])
        self.assertEqual(Cuadrilla.objects.count(), 1)

    def test_error_modal_conserva_datos_y_no_toca_creacion_ni_cuadrilla(self):
        respuesta = self.client.post(self.editar, self.datos(nombre='   '), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(respuesta.status_code, 400)
        self.assertContains(respuesta, 'id="formEditarCuadrilla"', status_code=400)
        self.assertNotContains(respuesta, 'id="formCuadrilla"', status_code=400)
        self.assertTrue(respuesta.context['formulario'].is_bound)
        self.cuadrilla.refresh_from_db()
        self.assertEqual(self.cuadrilla.nombre, 'Cuadrilla ficticia')

    def test_modal_rechaza_modalidad_incompatible_y_conserva_historial(self):
        self.huerto.tipo_unidad = 'CAPACHO'
        self.huerto.save()
        respuesta = self.client.post(self.editar, self.datos(trabajadores=[]), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertContains(respuesta, 'El pago colectivo requiere un huerto con tarifa por BIN', status_code=400)
        self.cuadrilla.refresh_from_db()
        self.assertEqual(self.cuadrilla.nombre, 'Cuadrilla ficticia')

    def test_modal_conserva_csrf_y_permisos(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.admin)
        self.assertEqual(cliente.post(self.editar, self.datos(), HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 403)
        cliente.get(self.editar, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        datos = self.datos(csrfmiddlewaretoken=cliente.cookies['csrftoken'].value)
        self.assertEqual(cliente.post(self.editar, datos, HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 200)
        for usuario in (self.usuario, self.otro.usuario):
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(self.editar, HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 403)
            self.assertEqual(self.client.post(self.editar, self.datos(), HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 403)

    def test_editar_cambia_asignaciones_sin_alterar_historial_ni_qr(self):
        aporte, _ = registrar_cosecha(usuario=self.usuario, trabajador_rut=self.otro.pk, cantidad=1, entrega_uuid=uuid.uuid4())
        bin, _ = registrar_bin(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, entrega_uuid=uuid.uuid4())
        qr = self.otro.qr_uuid
        datos = self.datos(nombre='Cuadrilla editada', trabajadores=[self.cosechador.pk, self.disponible.pk])
        self.assertRedirects(self.client.post(self.editar, datos), self.url)
        self.cuadrilla.refresh_from_db()
        self.assertEqual(self.cuadrilla.planillera_id, self.planillera_nueva.pk)
        self.assertEqual(set(MiembroCuadrilla.objects.filter(cuadrilla=self.cuadrilla).values_list('trabajador_id', flat=True)), {self.cosechador.pk, self.disponible.pk})
        self.assertFalse(MiembroCuadrilla.objects.filter(trabajador=self.otro).exists())
        aporte.refresh_from_db()
        bin.refresh_from_db()
        self.otro.refresh_from_db()
        self.assertEqual(self.otro.qr_uuid, qr)
        self.assertEqual(aporte.tarifa_aplicada, 0)
        self.assertEqual(bin.tarifa_aplicada, 10001)
        resumen = resumen_jornada(obtener_jornada(self.cuadrilla))
        self.assertEqual((resumen['capachos'], resumen['cantidad_bines']), (1, 1))

    def test_post_csrf_y_roles_administrativos(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.admin)
        self.assertEqual(cliente.post(self.url, self.datos()).status_code, 403)
        cliente.get(self.url)
        self.assertEqual(cliente.post(self.url, self.datos(csrfmiddlewaretoken=cliente.cookies['csrftoken'].value)).status_code, 302)
        for usuario in (self.usuario, self.otro.usuario):
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.client.post(self.editar, self.datos()).status_code, 403)
            with self.assertRaises(PermissionDenied): guardar_cuadrilla(usuario=usuario, datos=self.datos())
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_get_y_metodos_invalidos_no_guardan(self):
        cantidad = Cuadrilla.objects.count()
        self.client.get(self.url, self.datos())
        self.client.get(self.editar, self.datos())
        self.assertEqual(Cuadrilla.objects.count(), cantidad)
        self.cuadrilla.refresh_from_db()
        self.assertEqual(self.cuadrilla.nombre, 'Cuadrilla ficticia')
        self.assertEqual(self.client.put(self.editar, self.datos()).status_code, 405)
        self.assertEqual(self.client.get(reverse('editar_cuadrilla', args=[uuid.uuid4()])).status_code, 404)

    def test_nombre_y_rol_de_planillera_validos(self):
        for cambios in ({'nombre': '   '}, {'nombre': 'x' * 101}, {'planillera': self.admin.pk}, {'planillera': self.otro.usuario_id}):
            with self.subTest(cambios=cambios):
                self.assertFalse(CuadrillaForm(self.datos(**cambios)).is_valid())
        self.planillera_nueva.is_active = False
        self.planillera_nueva.save()
        self.assertFalse(CuadrillaForm(self.datos()).is_valid())

    def test_cuartel_bin_y_trabajadores_del_mismo_cuartel(self):
        huerto = Huerto.objects.create(nombre='Individual', predio=self.huerto.predio, tipo_unidad='KG')
        cuartel = Cuartel.objects.create(nombre='Otro cuartel', huerto=huerto, hectareas=1)
        self.assertFalse(CuadrillaForm(self.datos(cuartel=cuartel.pk)).is_valid())
        self.disponible.cuartel_asignado = cuartel
        self.disponible.save()
        formulario = CuadrillaForm(self.datos())
        self.assertFalse(formulario.is_valid())
        self.assertIn('trabajadores', formulario.errors)
        with self.assertRaises(ValidationError): guardar_cuadrilla(usuario=self.admin, datos=self.datos())
        self.assertEqual(Cuadrilla.objects.count(), 1)

    def test_no_asigna_trabajador_a_dos_cuadrillas(self):
        self.assertFalse(CuadrillaForm(self.datos(trabajadores=[self.cosechador.pk])).is_valid())
        self.assertEqual(self.client.post(self.url, self.datos(trabajadores=[self.cosechador.pk])).status_code, 200)
        self.assertEqual(MiembroCuadrilla.objects.get(trabajador=self.cosechador).cuadrilla_id, self.cuadrilla.pk)

    def test_rechaza_trabajador_inactivo_o_con_otro_cargo(self):
        self.disponible.usuario.is_active = False
        self.disponible.usuario.save()
        self.assertFalse(CuadrillaForm(self.datos()).is_valid())
        self.disponible.usuario.is_active = True
        self.disponible.usuario.save()
        self.disponible.cargo = 'Jefe de cuadrilla'
        self.disponible.save()
        self.assertFalse(CuadrillaForm(self.datos()).is_valid())

    def test_formulario_vacio_de_integrantes_permite_configuracion_inicial(self):
        self.assertRedirects(self.client.post(self.url, self.datos(trabajadores=[])), self.url)
        nueva = Cuadrilla.objects.get(nombre='Nueva cuadrilla')
        self.assertFalse(MiembroCuadrilla.objects.filter(cuadrilla=nueva).exists())

    def test_visibilidad_y_registro_tras_asignar_planillera(self):
        self.assertRedirects(self.client.post(self.url, self.datos()), self.url)
        nueva = Cuadrilla.objects.get(nombre='Nueva cuadrilla')
        self.client.force_login(self.planillera_nueva)
        respuesta = self.client.get(reverse('planillera') + '?pestana=cuadrillas')
        ids = set(respuesta.context['formulario_bin'].fields['cuadrilla'].queryset.values_list('pk', flat=True))
        self.assertEqual(ids, {nueva.pk})
        trabajadores = respuesta.context['datos_trabajadores']
        self.assertIn(self.disponible.pk, trabajadores)
        self.assertNotIn(self.cosechador.pk, trabajadores)
        self.assertNotIn(self.otro.pk, trabajadores)
        self.assertEqual(self.client.get(reverse('identificar_qr'), {'identificador': self.cosechador.qr_uuid}).status_code, 404)
        self.assertEqual(self.client.get(reverse('trabajador_qr', args=[self.cosechador.qr_uuid])).status_code, 404)
        self.assertEqual(self.client.get(reverse('trabajador_qr', args=[self.disponible.qr_uuid])).status_code, 200)
        registro, creado = registrar_cosecha(usuario=self.planillera_nueva, trabajador_qr=self.disponible.qr_uuid, cantidad=1, entrega_uuid=uuid.uuid4())
        self.assertTrue(creado)
        self.assertEqual(registro.jornada_cuadrilla.cuadrilla_id, nueva.pk)
        self.assertEqual(registro.tarifa_aplicada, 0)
        bin, creado = registrar_bin(usuario=self.planillera_nueva, cuadrilla_id=nueva.pk, entrega_uuid=uuid.uuid4())
        self.assertTrue(creado)
        self.assertEqual(bin.jornada_id, registro.jornada_cuadrilla_id)
        with self.assertRaises(PermissionDenied): registrar_bin(usuario=self.usuario, cuadrilla_id=nueva.pk, entrega_uuid=uuid.uuid4())

    def test_edicion_permita_cambiar_cuartel_sin_cambiar_asignacion_personal(self):
        otro = Cuartel.objects.create(nombre='Cuartel nuevo', huerto=self.huerto, hectareas=1)
        self.assertRedirects(self.client.post(self.editar, self.datos(cuartel=otro.pk, trabajadores=[])), self.url)
        self.cuadrilla.refresh_from_db()
        self.assertEqual(self.cuadrilla.cuartel_id, otro.pk)
        self.cosechador.refresh_from_db()
        self.assertNotEqual(self.cosechador.cuartel_asignado_id, otro.pk)

    def test_fallo_de_asignacion_conserva_estado_en_base_local(self):
        from django.db import IntegrityError
        with patch.object(MiembroCuadrilla.objects, 'create', side_effect=IntegrityError('Conflicto simulado')):
            respuesta = self.client.post(self.editar, self.datos(nombre='No guardar', trabajadores=[self.disponible.pk]))
        self.assertContains(respuesta, 'Una asignación cambió')
        self.cuadrilla.refresh_from_db()
        self.assertEqual(self.cuadrilla.nombre, 'Cuadrilla ficticia')
        self.assertEqual(MiembroCuadrilla.objects.filter(cuadrilla=self.cuadrilla).count(), 2)


    def test_get_no_repite_la_lectura_de_perfiles_para_candidatos(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as consultas:
            respuesta=self.client.get(self.url)
        perfiles=[q for q in consultas if 'FROM "administracion_trabajador"' in q['sql']]
        self.assertLessEqual(len(perfiles),3)  # Perfiles, integrantes de tarjetas y perfil del actor.
        self.assertEqual([x['valor'] for x in respuesta.context['creacion']['candidatos']],[self.disponible.pk])

    def test_lectura_distingue_activos_actuales_inactivos_y_cargos_exactos(self):
        User.objects.filter(pk=self.cosechador.usuario_id).update(is_active=False)
        User.objects.filter(pk=self.disponible.usuario_id).update(is_active=False)
        perfiles=[]
        for i,cargo in enumerate(('TEMPORERO','Temporero','temporero/a','Temporero/a')):
            u=User.objects.create_user(username='candidato-'+str(i),first_name='Candidato '+str(i),is_staff=i==3)
            perfiles.append(Trabajador.objects.create(rut=str(60000000+i)+'-1',usuario=u,cargo=cargo))
        pagina=self.client.get(self.editar)
        nuevos={x['valor'] for x in pagina.context['creacion']['candidatos']}
        actuales={x['valor'] for x in pagina.context['edicion']['candidatos']}
        self.assertEqual(nuevos,{perfiles[0].pk,perfiles[1].pk,perfiles[3].pk})
        self.assertEqual(actuales,nuevos|{self.cosechador.pk,self.otro.pk})
        self.assertNotIn(self.disponible.pk,actuales)
        self.assertNotIn(perfiles[2].pk,actuales)
        self.assertEqual(pagina.context['edicion']['seleccionados'],{self.cosechador.pk,self.otro.pk})
        self.assertEqual({str(x) for x in pagina.context['formulario'].fields['trabajadores'].queryset.values_list('pk',flat=True)},actuales)
        envio=CuadrillaForm(self.datos(),instancia=self.cuadrilla)
        self.assertEqual(set(envio.fields['trabajadores'].queryset.values_list('pk',flat=True)),actuales)
        self.assertIsNone(envio.datos_lectura)

    def test_creacion_y_edicion_comparten_solo_lecturas_no_selecciones_ni_uuid(self):
        pagina=self.client.get(self.editar)
        alta=pagina.context['creacion']['formulario'];edicion=pagina.context['edicion']['formulario']
        self.assertIsNot(alta,edicion)
        self.assertIs(alta.datos_lectura,edicion.datos_lectura)
        self.assertEqual(pagina.context['creacion']['seleccionados'],set())
        self.assertNotEqual(alta['operacion_uuid'].value(),edicion['operacion_uuid'].value())
        self.assertNotEqual({x['valor'] for x in pagina.context['creacion']['candidatos']},
                            {x['valor'] for x in pagina.context['edicion']['candidatos']})

    def test_post_no_reutiliza_snapshot_tras_inactivar_o_cambiar_cuartel(self):
        lectura=CuadrillaForm().datos_lectura
        User.objects.filter(pk=self.disponible.usuario_id).update(is_active=False)
        formulario=CuadrillaForm(self.datos(trabajadores=[self.disponible.pk]),datos_lectura=lectura)
        self.assertIsNone(formulario.datos_lectura)
        self.assertFalse(formulario.is_valid())
        self.assertIn('trabajadores',formulario.errors)
        User.objects.filter(pk=self.disponible.usuario_id).update(is_active=True)
        otro_cuartel=Cuartel.objects.create(nombre='Otro cuartel',huerto=self.huerto,hectareas=1)
        Trabajador.objects.filter(pk=self.disponible.pk).update(cuartel_asignado=otro_cuartel)
        formulario=CuadrillaForm(self.datos(trabajadores=[self.disponible.pk]),datos_lectura=lectura)
        self.assertFalse(formulario.is_valid())
        self.assertIn('trabajadores',formulario.errors)
        respuesta=self.client.post(self.editar,self.datos(trabajadores=[self.disponible.pk]),
                                   HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(respuesta.status_code,400)
        self.assertFalse(MiembroCuadrilla.objects.filter(trabajador=self.disponible).exists())

    def test_post_rechaza_candidato_ocupado_y_responsable_inactivo_despues_del_get(self):
        self.client.get(self.url)
        otra=Cuadrilla.objects.create(nombre='Otra',cuartel=self.cuadrilla.cuartel,planillera=self.usuario)
        MiembroCuadrilla.objects.create(trabajador=self.disponible,cuadrilla=otra)
        respuesta=self.client.post(self.editar,self.datos(trabajadores=[self.disponible.pk]),
                                   HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(respuesta.status_code,400)
        self.assertEqual(MiembroCuadrilla.objects.get(trabajador=self.disponible).cuadrilla_id,otra.pk)
        User.objects.filter(pk=self.planillera_nueva.pk).update(is_active=False)
        respuesta=self.client.post(self.editar,self.datos(),HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(respuesta.status_code,400)
        self.assertIn('planillera',respuesta.context['formulario'].errors)

    def test_lectura_vacia_no_recupera_candidatos_y_siguiente_peticion_se_renueva(self):
        antes=self.client.get(self.url)
        self.assertEqual(len(antes.context['creacion']['candidatos']),1)
        User.objects.filter(pk=self.disponible.usuario_id).update(is_active=False)
        despues=self.client.get(self.url)
        self.assertEqual(despues.context['creacion']['candidatos'],[])
        self.assertContains(despues,'No hay trabajadores disponibles para asignar.')
        self.assertTrue(MiembroCuadrilla.objects.filter(trabajador=self.cosechador).exists())

    def test_snapshot_no_conserva_disponibilidad_de_supervision_en_post(self):
        lectura=CuadrillaForm().datos_lectura
        with patch('administracion.panel_jefe.asignaciones_disponibles',return_value=False):
            formulario=CuadrillaForm(self.datos(jefe='999'),datos_lectura=lectura)
            self.assertFalse(formulario.asignaciones_habilitadas)
            self.assertFalse(formulario.is_valid())
            self.assertIn('jefe',formulario.errors)
        self.assertIn('0017',str(formulario.errors['jefe']))

    def test_retirar_grupo_entre_get_y_post_rechaza_sin_escribir(self):
        self.client.get(self.url)
        self.admin.groups.clear()
        antes=list(Cuadrilla.objects.values())
        self.assertEqual(self.client.post(self.url,self.datos()).status_code,403)
        self.assertEqual(list(Cuadrilla.objects.values()),antes)
