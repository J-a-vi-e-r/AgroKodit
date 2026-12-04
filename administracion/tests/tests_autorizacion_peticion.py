"""Resolución HTTP de lectura; las escrituras nunca aceptan esa decisión previa."""
from contextvars import copy_context
from django.contrib.auth.models import AnonymousUser, Group, User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.template import Template, RequestContext
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from ..models import Predio, Huerto, Cuartel, Cuadrilla, MiembroCuadrilla, Trabajador, InvitacionTrabajador
from ..permisos import (GRUPO_ADMINISTRADOR, es_administrador, es_administrador_lectura,
                       exigir_administrador, contexto_lectura_administrativa,
                       ids_administradores, lectura_por_peticion)
from ..personal import PersonalForm, personal_visible, registrar_personal, editar_personal, establecer_estado
from ..servicios_cuadrillas import guardar_cuadrilla
from ..integridad import eliminar_geografico, guardar_desde_admin
from ..invitaciones import emitir_invitacion
from ..asignaciones_personal import asignar_pendiente


class AutorizacionPorPeticionTests(TestCase):
    def setUp(self):
        from .tests_administrador_explicito import AdministradorExplicitoTests
        AdministradorExplicitoTests.setUp(self)
        self.grupo = Group.objects.get(name=GRUPO_ADMINISTRADOR)

    def solicitud(self, usuario=None, metodo='get', **datos):
        request = getattr(RequestFactory(), metodo)('/trabajadores/', datos)
        request.user = self.admin if usuario is None else usuario
        return request

    def test_una_resolucion_para_vista_formulario_y_plantilla(self):
        request = self.solicitud()
        plantilla = Template('{% load permisos_agrokodit %}{% rol_administrador as admin %}{{ admin }}')
        with contexto_lectura_administrativa(request), CaptureQueriesContext(connection) as consultas:
            self.assertTrue(es_administrador_lectura(self.admin))
            self.assertTrue(es_administrador_lectura(self.admin))
            PersonalForm(usuario=self.admin)
            self.assertEqual(plantilla.render(RequestContext(request, {'user': self.admin})), 'True')
        self.assertEqual(len(consultas), 3)
        self.assertTrue(all('JOIN' not in q['sql'].upper() for q in consultas))

    def test_matriz_no_concede_por_banderas_cargo_o_entrada_del_cliente(self):
        for usuario in (AnonymousUser(), self.staff, self.superusuario, self.etiquetado, *self.roles.values()):
            with self.subTest(usuario=str(usuario)):
                request = self.solicitud(usuario, es_administrador='true', grupo=GRUPO_ADMINISTRADOR)
                request.es_administrador = True
                request._decision_administrativa = True
                with contexto_lectura_administrativa(request):
                    self.assertFalse(es_administrador_lectura(usuario))
                self.assertFalse(es_administrador(usuario))

    def test_retirada_se_observa_en_la_peticion_http_siguiente(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('predios')).status_code, 200)
        self.admin.groups.remove(self.grupo)
        self.assertEqual(self.client.get(reverse('predios')).status_code, 302)
        self.assertNotContains(self.client.get(reverse('inicio')), 'Panel de Control Principal')

    def test_inactivacion_se_observa_en_la_peticion_http_siguiente(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('predios')).status_code, 200)
        User.objects.filter(pk=self.admin.pk).update(is_active=False)
        respuesta = self.client.get(reverse('predios'))
        self.assertEqual(respuesta.status_code, 302)
        self.assertIn(reverse('login'), respuesta.url)
        with contexto_lectura_administrativa(self.solicitud()):
            self.assertTrue(self.admin.is_active)  # objeto retenido adrede
            self.assertFalse(es_administrador_lectura(self.admin))

    def test_helpers_frescos_no_aceptan_una_lectura_previa(self):
        with contexto_lectura_administrativa(self.solicitud()):
            self.assertTrue(es_administrador_lectura(self.admin))
            self.admin.groups.remove(self.grupo)
            self.assertTrue(es_administrador_lectura(self.admin))  # solo instantánea de presentación
            self.assertFalse(es_administrador(self.admin))
            with self.assertRaises(PermissionDenied):
                exigir_administrador(self.admin)

    def test_escrituras_se_rechazan_tras_retirada_aunque_la_lectura_fuera_positiva(self):
        predio = Predio.objects.create(nombre='Conservar', ubicacion='Ficticia')
        objetivo = self.roles['Temporero/a'].trabajador
        operaciones = {
            'predio': lambda: eliminar_geografico(usuario=self.admin, objeto=predio),
            'admin-geografia': lambda: guardar_desde_admin(usuario=self.admin, objeto=predio),
            'cuadrilla': lambda: guardar_cuadrilla(usuario=self.admin, datos={}),
            'alta': lambda: registrar_personal(usuario=self.admin, datos={}),
            'edicion': lambda: editar_personal(usuario=self.admin, trabajador=objetivo, datos={}),
            'estado': lambda: establecer_estado(usuario=self.admin, trabajador=objetivo, activo=False),
            'invitacion': lambda: emitir_invitacion(usuario=self.admin, rut='12345678-5'),
        }
        for nombre, operacion in operaciones.items():
            with self.subTest(operacion=nombre):
                self.admin.groups.add(self.grupo)
                with contexto_lectura_administrativa(self.solicitud()):
                    self.assertTrue(es_administrador_lectura(self.admin))
                    self.admin.groups.remove(self.grupo)
                    with self.assertRaises(PermissionDenied):
                        operacion()
                    self.assertFalse(es_administrador_lectura(self.admin))
        self.assertTrue(Predio.objects.filter(pk=predio.pk).exists())
        objetivo.usuario.refresh_from_db()
        self.assertTrue(objetivo.usuario.is_active)
        self.assertFalse(InvitacionTrabajador.objects.exists())
        self.assertFalse(Cuadrilla.objects.exists())

    def test_escritura_rechazada_con_cuenta_inactiva_y_objeto_antiguo(self):
        predio = Predio.objects.create(nombre='Conservar', ubicacion='Ficticia')
        with contexto_lectura_administrativa(self.solicitud()):
            self.assertTrue(es_administrador_lectura(self.admin))
            User.objects.filter(pk=self.admin.pk).update(is_active=False)
            self.assertTrue(self.admin.is_active)
            with self.assertRaises(PermissionDenied):
                eliminar_geografico(usuario=self.admin, objeto=predio)
        self.assertTrue(Predio.objects.filter(pk=predio.pk).exists())

    def test_fuera_de_http_no_hay_reutilizacion_ni_en_servicios(self):
        for _ in range(2):
            with CaptureQueriesContext(connection) as consultas:
                self.assertTrue(es_administrador_lectura(self.admin))
            self.assertEqual(len(consultas), 3)
        self.admin.groups.remove(self.grupo)
        self.assertFalse(es_administrador_lectura(self.admin))
        with self.assertRaises(PermissionDenied):
            guardar_cuadrilla(usuario=self.admin, datos={})

    def test_personal_relee_cuenta_y_cargo_aunque_el_actor_tenga_rrhh(self):
        Trabajador.objects.create(rut='admin-rrhh-ficticio', usuario=self.admin, cargo='Recursos Humanos')
        with contexto_lectura_administrativa(self.solicitud()):
            self.assertTrue(es_administrador_lectura(self.admin))
            User.objects.filter(pk=self.admin.pk).update(is_active=False)
            with self.assertRaises(PermissionDenied):
                registrar_personal(usuario=self.admin, datos={})
        rrhh = self.roles['Recursos Humanos']
        self.assertEqual(rrhh.trabajador.cargo, 'Recursos Humanos')
        Trabajador.objects.filter(usuario_id=rrhh.pk).update(cargo='Temporero/a')
        with self.assertRaises(PermissionDenied):
            registrar_personal(usuario=rrhh, datos={})

    def test_cambio_de_cuenta_entre_peticiones_no_comparte_la_decision(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('predios')).status_code, 200)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse('predios')).status_code, 302)
        self.assertNotContains(self.client.get(reverse('inicio')), 'Panel de Control Principal')
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('predios')).status_code, 200)

    def test_lecturas_directas_de_personal_releen_tambien_la_cuenta_rrhh(self):
        rrhh = self.roles['Recursos Humanos']
        self.assertEqual(rrhh.trabajador.cargo, 'Recursos Humanos')
        list(personal_visible(rrhh))
        User.objects.filter(pk=rrhh.pk).update(is_active=False)
        self.assertTrue(rrhh.is_active)
        with self.assertRaises(PermissionDenied):
            personal_visible(rrhh)
        with self.assertRaises(PermissionDenied):
            PersonalForm(usuario=rrhh)

    def test_un_resultado_de_otro_usuario_no_se_aprovecha_para_el_actor(self):
        with contexto_lectura_administrativa(self.solicitud()):
            self.assertTrue(es_administrador_lectura(self.admin))
            self.assertFalse(es_administrador_lectura(self.staff))
            self.assertTrue(es_administrador_lectura(self.admin))
        with contexto_lectura_administrativa(self.solicitud(self.staff)):
            self.assertFalse(es_administrador_lectura(self.staff))

    def test_el_contexto_se_cierra_ante_error_y_no_sobrevive_en_una_copia(self):
        with self.assertRaisesMessage(RuntimeError, 'Error ficticio'):
            with contexto_lectura_administrativa(self.solicitud()):
                self.assertTrue(es_administrador_lectura(self.admin))
                copia = copy_context()
                raise RuntimeError('Error ficticio')
        self.admin.groups.remove(self.grupo)
        self.assertFalse(es_administrador_lectura(self.admin))
        self.assertFalse(copia.run(es_administrador_lectura, self.admin))

    def test_post_no_instala_ambito_de_lectura(self):
        @lectura_por_peticion
        def vista(request):
            self.assertTrue(es_administrador_lectura(request.user))
            request.user.groups.remove(self.grupo)
            self.assertFalse(es_administrador_lectura(request.user))
        vista(self.solicitud(metodo='post', es_administrador='true'))

    def test_login_next_preparacion_y_redireccion_autenticada_resuelven_una_vez(self):
        destinos = [(self.admin, 'predios'),
                    (self.roles['Recursos Humanos'], 'recursos_humanos'),
                    (self.roles['Planillera/o'], 'planillera'),
                    (self.roles['Jefe/a de Cuadrilla'], 'jefe_cuadrilla'),
                    (self.roles['Temporero/a'], 'inicio')]
        def contar(consultas):
            return sum(' FROM "auth_group" ' in q['sql'] or ' FROM "auth_user_groups" ' in q['sql']
                       or (q['sql'].startswith('SELECT (1) AS ') and ' FROM "auth_user" ' in q['sql']
                           and '"is_active" IN' in q['sql']) for q in consultas)
        for usuario, destino in destinos:
            with self.subTest(destino=destino):
                self.client.logout()
                datos = {'username': usuario.username, 'password': 'Solo-prueba-2026!',
                         'next': reverse(destino), 'mantener_sesion': 'on'}
                with CaptureQueriesContext(connection) as consultas:
                    respuesta = self.client.post(reverse('login'), datos)
                self.assertEqual(respuesta.url, reverse(destino))
                self.assertEqual(contar(consultas), 3)
                self.assertEqual(self.client.session['preparar_jornada'], destino == 'planillera')
                # Otro POST de login ya autenticado es solo una redirección.
                with CaptureQueriesContext(connection) as consultas:
                    respuesta = self.client.post(reverse('login'), datos)
                self.assertEqual(respuesta.url, reverse(destino))
                self.assertEqual(contar(consultas), 3)

    def test_escritura_legitima_puede_revalidar_una_lectura_negativa_antigua(self):
        predio = Predio.objects.create(nombre='Vacío ficticio', ubicacion='Ficticia')
        self.admin.groups.remove(self.grupo)
        with contexto_lectura_administrativa(self.solicitud()):
            self.assertFalse(es_administrador_lectura(self.admin))
            self.admin.groups.add(self.grupo)
            eliminar_geografico(usuario=self.admin, objeto=predio)
            self.assertTrue(es_administrador_lectura(self.admin))
        self.assertFalse(Predio.objects.exists())

    def test_asignacion_rrhh_no_usa_la_lista_anterior_de_administradores(self):
        cuenta = User.objects.create_user(username='pendiente-ficticio')
        trabajador = Trabajador.objects.create(rut='pendiente-ficticio', usuario=cuenta)
        predio = Predio.objects.create(nombre='Ficticio', ubicacion='Ficticia')
        huerto = Huerto.objects.create(nombre='Ficticio', predio=predio, tipo_unidad='BIN')
        cuartel = Cuartel.objects.create(nombre='Ficticio', huerto=huerto, hectareas=1)
        cuadrilla = Cuadrilla.objects.create(nombre='Ficticia', cuartel=cuartel, planillera=self.roles['Planillera/o'])
        with contexto_lectura_administrativa(self.solicitud(self.roles['Recursos Humanos'])):
            self.assertNotIn(cuenta.pk, ids_administradores())
            cuenta.groups.add(self.grupo)
            with self.assertRaises(ValidationError):
                asignar_pendiente(usuario=self.roles['Recursos Humanos'], rut=trabajador.pk,
                                  datos={'cuadrilla': str(cuadrilla.pk), 'confirmar': 'on'})
        trabajador.refresh_from_db()
        self.assertIsNone(trabajador.cuartel_asignado_id)
        self.assertFalse(MiembroCuadrilla.objects.filter(pk=trabajador.pk).exists())
