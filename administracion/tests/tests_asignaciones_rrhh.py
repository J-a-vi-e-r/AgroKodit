"""Asignación inicial aislada. MongoDB real se comprueba con el ensayo desechable."""
import uuid
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from ..asignaciones_personal import asignar_pendiente, cuadrillas_elegibles
from ..models import Cuadrilla, MiembroCuadrilla, RegistroCosecha, Trabajador, Tarifa


class AsignacionesRRHHTests(TestCase):
    def setUp(self):
        from .tests_recursos_humanos import RecursosHumanosTests
        RecursosHumanosTests.setUp(self)
        cuenta = User.objects.create_user(username='pendiente-asignacion', first_name='Persona ficticia', last_name='Pendiente')
        self.pendiente = Trabajador.objects.create(rut='17171717-5', usuario=cuenta)
        self.asignar = reverse('asignar_pendiente_rrhh', args=[self.pendiente.pk])
        self.datos = {'cuadrilla': str(self.cuadrilla.pk), 'confirmar': 'on'}

    def comprobar_sin_asignacion(self):
        self.pendiente.refresh_from_db()
        self.assertIsNone(self.pendiente.cuartel_asignado_id)
        self.assertFalse(MiembroCuadrilla.objects.filter(trabajador=self.pendiente).exists())

    def test_formulario_y_accion_solo_en_pendientes_rrhh_sin_escrituras(self):
        with CaptureQueriesContext(connection) as consultas:
            listado = self.client.get(self.url, {'asignacion': 'pendientes'})
            respuesta = self.client.get(self.asignar)
        self.assertContains(listado, self.asignar)
        self.assertContains(respuesta, 'Persona ficticia Pendiente')
        self.assertContains(respuesta, 'csrfmiddlewaretoken')
        self.assertContains(respuesta, 'Confirmar asignación')
        self.assertNotContains(respuesta, self.pendiente.rut)
        self.assertIn('no-store', respuesta['Cache-Control'])
        self.assertFalse(any(q['sql'].lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE')) for q in consultas))
        self.assertFalse(any(' JOIN ' in q['sql'].upper() for q in consultas))
        self.comprobar_sin_asignacion()

    def test_asignacion_coherente_y_desaparicion_de_pendientes(self):
        qr = self.pendiente.qr_uuid
        respuesta = self.client.post(self.asignar, self.datos)
        self.assertRedirects(respuesta, self.url + '?asignacion=pendientes')
        self.pendiente.refresh_from_db()
        self.assertEqual(self.pendiente.cuartel_asignado_id, self.cuadrilla.cuartel_id)
        self.assertEqual(MiembroCuadrilla.objects.get(pk=self.pendiente.pk).cuadrilla_id, self.cuadrilla.pk)
        self.assertEqual(self.pendiente.qr_uuid, qr)
        self.assertEqual(self.pendiente.cargo, 'Temporero/a')
        cuenta = User.objects.get(pk=self.pendiente.usuario_id)
        self.assertFalse(cuenta.is_staff or cuenta.is_superuser)
        listado = self.client.get(self.url, {'asignacion': 'pendientes'})
        self.assertNotIn(self.pendiente.pk, {p.pk for p in listado.context['lista_trabajadores']})
        self.assertNotContains(listado, self.asignar)

    def test_misma_asignacion_no_se_repite_ni_se_traslada(self):
        self.assertEqual(self.client.post(self.asignar, self.datos).status_code, 302)
        otra = Cuadrilla.objects.create(nombre='Otra existente', cuartel=self.cuadrilla.cuartel,
                                        planillera=self.usuario, modalidad_pago='INDIVIDUAL')
        for grupo in (self.cuadrilla, otra):
            respuesta = self.client.post(self.asignar, {**self.datos, 'cuadrilla': str(grupo.pk)})
            self.assertEqual(respuesta.status_code, 409)
        self.assertEqual(MiembroCuadrilla.objects.filter(pk=self.pendiente.pk).count(), 1)
        self.assertEqual(MiembroCuadrilla.objects.get(pk=self.pendiente.pk).cuadrilla_id, self.cuadrilla.pk)

    def test_roles_no_autorizados_y_staff_no_son_suficientes(self):
        for cuenta in (self.admin, self.usuario, self.cosechador.usuario, self.perfil_admin.usuario):
            cliente = Client()
            cliente.force_login(cuenta)
            for metodo in (cliente.get, lambda url: cliente.post(url, self.datos)):
                self.assertEqual(metodo(self.asignar).status_code, 403)
            with self.assertRaises(PermissionDenied):
                asignar_pendiente(usuario=cuenta, rut=self.pendiente.pk, datos=self.datos)
        self.assertEqual(Client().get(self.asignar).status_code, 302)
        self.comprobar_sin_asignacion()

    def test_no_expone_accion_al_administrador_y_revalida_rol(self):
        self.client.force_login(self.admin)
        self.assertNotContains(self.client.get(reverse('trabajadores')), self.asignar)
        self.client.force_login(self.rrhh)
        self.perfil_rrhh.cargo = 'Jefe/a de Cuadrilla'
        self.perfil_rrhh.save()
        self.assertEqual(self.client.post(self.asignar, self.datos).status_code, 403)
        self.comprobar_sin_asignacion()

    def test_identificadores_campos_y_confirmacion_manipulados(self):
        inexistente = reverse('asignar_pendiente_rrhh', args=['no-existe'])
        self.assertEqual(self.client.post(inexistente, self.datos).status_code, 404)
        for datos in ({'cuadrilla': 'invalida', 'confirmar': 'on'},
                      {'cuadrilla': str(uuid.uuid4()), 'confirmar': 'on'},
                      {'cuadrilla': str(self.cuadrilla.pk)},
                      {**self.datos, 'trabajador': self.cosechador.pk},
                      {**self.datos, 'cuartel_id': '1'}, {**self.datos, 'cargo': 'Administrador'},
                      {**self.datos, 'cuadrilla': [str(self.cuadrilla.pk), str(self.cuadrilla.pk)]}):
            with self.subTest(datos=list(datos)):
                self.assertEqual(self.client.post(self.asignar, datos).status_code, 400)
                self.comprobar_sin_asignacion()

    def test_rechaza_cuentas_inactivas_privilegiadas_roles_y_ya_asignados(self):
        casos = [(self.pendiente.usuario, 'is_active', False),
                 (self.pendiente.usuario, 'is_staff', True),
                 (self.pendiente.usuario, 'is_superuser', True),
                 (self.pendiente, 'cargo', 'Planillera/o'),
                 (self.pendiente, 'cuartel_asignado_id', self.cuadrilla.cuartel_id)]
        for objeto, campo, valor in casos:
            anterior = getattr(objeto, campo)
            setattr(objeto, campo, valor)
            objeto.save()
            self.assertEqual(self.client.post(self.asignar, self.datos).status_code, 409)
            self.assertFalse(MiembroCuadrilla.objects.filter(pk=self.pendiente.pk).exists())
            setattr(objeto, campo, anterior)
            objeto.save()

    def test_integrante_incoherente_se_rechaza_sin_repararlo(self):
        MiembroCuadrilla.objects.create(trabajador=self.pendiente, cuadrilla=self.cuadrilla)
        self.assertEqual(self.client.post(self.asignar, self.datos).status_code, 409)
        self.pendiente.refresh_from_db()
        self.assertIsNone(self.pendiente.cuartel_asignado_id)
        self.assertEqual(MiembroCuadrilla.objects.filter(pk=self.pendiente.pk).count(), 1)

    def test_solo_cuadrillas_existentes_compatibles_con_planillera_activa(self):
        valida = Cuadrilla.objects.create(nombre='Individual disponible', cuartel=self.cuadrilla.cuartel,
                                         planillera=self.usuario, modalidad_pago='INDIVIDUAL')
        invalida = Cuadrilla.objects.create(nombre='Modalidad inválida', cuartel=self.cuadrilla.cuartel,
                                           planillera=self.usuario, modalidad_pago='OTRA')
        opciones = {g.pk for g in cuadrillas_elegibles(self.rrhh)}
        self.assertIn(valida.pk, opciones)
        self.assertNotIn(invalida.pk, opciones)
        self.assertEqual(self.client.post(self.asignar, {**self.datos, 'cuadrilla': str(invalida.pk)}).status_code, 400)
        self.usuario.is_active = False
        self.usuario.save()
        self.assertNotIn(self.cuadrilla.pk, {g.pk for g in cuadrillas_elegibles(self.rrhh)})
        self.assertEqual(self.client.post(self.asignar, self.datos).status_code, 400)
        self.comprobar_sin_asignacion()

    def test_csrf_y_metodos(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.rrhh)
        self.assertEqual(cliente.post(self.asignar, self.datos).status_code, 403)
        self.assertEqual(self.client.put(self.asignar).status_code, 405)
        self.comprobar_sin_asignacion()

    def test_fallo_entre_cuartel_e_integrante_revierte_y_permite_reintento(self):
        with patch.object(MiembroCuadrilla, 'save', side_effect=RuntimeError('Fallo local controlado')):
            self.assertEqual(self.client.post(self.asignar, self.datos).status_code, 503)
        self.comprobar_sin_asignacion()
        self.assertEqual(self.client.post(self.asignar, self.datos).status_code, 302)
        self.assertEqual(MiembroCuadrilla.objects.filter(pk=self.pendiente.pk).count(), 1)

    def test_historial_tarifas_uuid_y_cuenta_permanecen_intactos(self):
        tarifa = Tarifa.objects.create(nombre='Histórica ficticia', precio=12000, tipo_unidad='bin')
        RegistroCosecha.objects.create(trabajador=self.pendiente, cuartel=self.cuadrilla.cuartel,
            tarifa=tarifa, cantidad=1, unidad_aplicada='BIN', tarifa_aplicada=12000)
        anteriores = list(RegistroCosecha.objects.values())
        tarifas = list(Tarifa.objects.values())
        cuentas = list(User.objects.values())
        self.assertEqual(self.client.post(self.asignar, self.datos).status_code, 302)
        self.assertEqual(list(RegistroCosecha.objects.values()), anteriores)
        self.assertEqual(list(Tarifa.objects.values()), tarifas)
        # El login de pruebas se realizó antes de capturar; asignar no edita cuentas.
        self.assertEqual(list(User.objects.values()), cuentas)
