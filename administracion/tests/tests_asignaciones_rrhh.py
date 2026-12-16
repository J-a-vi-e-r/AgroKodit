"""Asignación inicial aislada. MongoDB real se comprueba con el ensayo desechable."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from bson import ObjectId
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, connections
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from pymongo.collection import Collection

from ..asignaciones_personal import asignar_pendiente, validar_pendiente
from ..resumen_temporero import historial_diario
from ..models import ActividadAdministrativa, Cuadrilla, Cuartel, MiembroCuadrilla, RegistroCosecha, Tarifa, Trabajador


class AsignacionesRRHHTests(TestCase):
    def setUp(self):
        from .tests_recursos_humanos import RecursosHumanosTests

        RecursosHumanosTests.setUp(self)
        cuenta = User.objects.create_user(
            username="pendiente-asignacion", first_name="Persona ficticia", last_name="Pendiente"
        )
        self.pendiente = Trabajador.objects.create(rut="17171717-5", usuario=cuenta)
        self.asignar = reverse("asignar_pendiente_rrhh", args=[self.pendiente.pk])
        self.datos = {"cuadrilla": str(self.cuadrilla.pk), "confirmar": "on"}

    def comprobar_sin_asignacion(self):
        self.pendiente.refresh_from_db()
        self.assertIsNone(self.pendiente.cuartel_asignado_id)
        self.assertFalse(MiembroCuadrilla.objects.filter(trabajador=self.pendiente).exists())

    def test_asignacion_coherente_y_desaparicion_de_pendientes(self):
        qr = self.pendiente.qr_uuid
        respuesta = self.client.post(self.asignar, self.datos)
        self.assertRedirects(respuesta, self.url + "?asignacion=pendientes")
        self.pendiente.refresh_from_db()
        self.assertEqual(self.pendiente.cuartel_asignado_id, self.cuadrilla.cuartel_id)
        self.assertEqual(
            MiembroCuadrilla.objects.get(pk=self.pendiente.pk).cuadrilla_id, self.cuadrilla.pk
        )
        self.assertEqual(self.pendiente.qr_uuid, qr)
        self.assertEqual(self.pendiente.cargo, "Temporero/a")
        cuenta = User.objects.get(pk=self.pendiente.usuario_id)
        self.assertFalse(cuenta.is_staff or cuenta.is_superuser)
        listado = self.client.get(self.url, {"asignacion": "pendientes"})
        self.assertNotIn(self.pendiente.pk, {p.pk for p in listado.context["lista_trabajadores"]})
        self.assertNotContains(listado, self.asignar)

    def test_misma_asignacion_no_se_repite_ni_se_traslada(self):
        self.assertEqual(self.client.post(self.asignar, self.datos).status_code, 302)
        otra = Cuadrilla.objects.create(
            nombre="Otra existente",
            cuartel=self.cuadrilla.cuartel,
            planillera=self.usuario,
            modalidad_pago="INDIVIDUAL",
        )
        for grupo in (self.cuadrilla, otra):
            respuesta = self.client.post(self.asignar, {**self.datos, "cuadrilla": str(grupo.pk)})
            self.assertEqual(respuesta.status_code, 409)
        self.assertEqual(MiembroCuadrilla.objects.filter(pk=self.pendiente.pk).count(), 1)
        self.assertEqual(
            MiembroCuadrilla.objects.get(pk=self.pendiente.pk).cuadrilla_id, self.cuadrilla.pk
        )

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

    def test_identificadores_campos_y_confirmacion_manipulados(self):
        inexistente = reverse("asignar_pendiente_rrhh", args=["no-existe"])
        self.assertEqual(self.client.post(inexistente, self.datos).status_code, 404)
        for datos in (
            {"cuadrilla": "invalida", "confirmar": "on"},
            {"cuadrilla": str(uuid.uuid4()), "confirmar": "on"},
            {"cuadrilla": str(self.cuadrilla.pk)},
            {**self.datos, "trabajador": self.cosechador.pk},
            {**self.datos, "cuartel_id": "1"},
            {**self.datos, "cargo": "Administrador"},
            {**self.datos, "cuadrilla": [str(self.cuadrilla.pk), str(self.cuadrilla.pk)]},
        ):
            with self.subTest(datos=list(datos)):
                self.assertEqual(self.client.post(self.asignar, datos).status_code, 400)
                self.comprobar_sin_asignacion()

    def test_csrf_y_metodos(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.rrhh)
        self.assertEqual(cliente.post(self.asignar, self.datos).status_code, 403)
        self.assertEqual(self.client.put(self.asignar).status_code, 405)
        self.comprobar_sin_asignacion()

    def test_historial_tarifas_uuid_y_cuenta_permanecen_intactos(self):
        tarifa = Tarifa.objects.create(nombre="Histórica ficticia", precio=12000, tipo_unidad="bin")
        RegistroCosecha.objects.create(
            trabajador=self.pendiente,
            cuartel=self.cuadrilla.cuartel,
            tarifa=tarifa,
            cantidad=1,
            unidad_aplicada="BIN",
            tarifa_aplicada=12000,
        )
        dia = timezone.localdate(RegistroCosecha.objects.get(trabajador=self.pendiente).registrada_en)
        historial = historial_diario(self.pendiente, dia)
        self.assertEqual(historial['confirmada'], 12000)
        anteriores = list(RegistroCosecha.objects.values())
        tarifas = list(Tarifa.objects.values())
        cuentas = list(User.objects.values())
        self.assertEqual(self.client.post(self.asignar, self.datos).status_code, 302)
        self.assertEqual(list(RegistroCosecha.objects.values()), anteriores)
        self.assertEqual(list(Tarifa.objects.values()), tarifas)
        self.assertEqual(historial_diario(self.pendiente, dia), historial)
        # El login de pruebas se realizó antes de capturar; asignar no edita cuentas.
        self.assertEqual(list(User.objects.values()), cuentas)

    @override_settings(ACTIVIDAD_ADMIN_ACTIVA=True)
    def test_fallo_de_membresia_revierte_cuartel_y_permite_reintento(self):
        eventos = ActividadAdministrativa.objects.filter(modulo="personal", accion="asignar")
        with patch.object(MiembroCuadrilla, "save", side_effect=DatabaseError("Fallo simulado")) as guardar:
            respuesta = self.client.post(self.asignar, self.datos)
        guardar.assert_called_once()
        self.assertEqual(respuesta.status_code, 503)
        self.assertFalse(eventos.exists())
        self.comprobar_sin_asignacion()

        self.assertEqual(self.client.post(self.asignar, self.datos).status_code, 302)
        self.pendiente.refresh_from_db()
        self.assertEqual(self.pendiente.cuartel_asignado_id, self.cuadrilla.cuartel_id)
        self.assertEqual(MiembroCuadrilla.objects.get(pk=self.pendiente.pk).cuadrilla_id, self.cuadrilla.pk)
        self.assertEqual(eventos.count(), 1)

    @override_settings(ACTIVIDAD_ADMIN_ACTIVA=True)
    def test_fallo_despues_de_insertar_revierte_ambas_escrituras(self):
        guardar = MiembroCuadrilla.save

        def insertar_y_fallar(miembro, **kwargs):
            guardar(miembro, **kwargs)
            raise DatabaseError("Fallo simulado antes de confirmar")

        with patch.object(MiembroCuadrilla, "save", insertar_y_fallar):
            respuesta = self.client.post(self.asignar, self.datos)
        self.assertEqual(respuesta.status_code, 503)
        self.comprobar_sin_asignacion()
        self.assertFalse(ActividadAdministrativa.objects.filter(accion="asignar").exists())

    def test_revocacion_tras_abrir_formulario(self):
        self.assertEqual(self.client.get(self.asignar).status_code, 200)
        Trabajador.objects.filter(pk=self.perfil_rrhh.pk).update(cargo="Temporero/a")
        with self.assertRaises(PermissionDenied):
            asignar_pendiente(usuario=self.rrhh, rut=self.pendiente.pk, datos=self.datos)
        self.assertEqual(self.client.post(self.asignar, self.datos).status_code, 403)
        self.comprobar_sin_asignacion()

    @override_settings(ACTIVIDAD_ADMIN_ACTIVA=True)
    def test_asignaciones_simultaneas_a_cuarteles_distintos(self):
        otro = Cuartel.objects.create(nombre="Otro", huerto=self.cuadrilla.cuartel.huerto, hectareas=1)
        segunda = Cuadrilla.objects.create(
            nombre="Segunda", cuartel=otro, planillera=self.usuario, modalidad_pago="INDIVIDUAL"
        )
        cliente = Client()
        cliente.force_login(self.par)
        barrera = Barrier(2, timeout=15)

        def validar_y_esperar(trabajador):
            validar_pendiente(trabajador)
            # Ambas solicitudes ya comprobaron que el trabajador sigue pendiente.
            barrera.wait()

        def enviar(sesion, grupo):
            try:
                datos = {**self.datos, "cuadrilla": str(grupo.pk)}
                return sesion.post(self.asignar, datos).status_code
            finally:
                connections.close_all()

        with patch("administracion.asignaciones_personal.validar_pendiente", validar_y_esperar):
            with ThreadPoolExecutor(max_workers=2) as executor:
                grupos = [self.cuadrilla, segunda]
                estados = list(executor.map(enviar, [self.client, cliente], grupos))
        self.assertEqual(estados.count(302), 1, estados)
        self.assertIn(estados[1 - estados.index(302)], (409, 503))
        ganadora = grupos[estados.index(302)]
        self.pendiente.refresh_from_db()
        self.assertEqual(self.pendiente.cuartel_asignado_id, ganadora.cuartel_id)
        self.assertEqual(MiembroCuadrilla.objects.get(pk=self.pendiente.pk).cuadrilla_id, ganadora.pk)
        self.assertEqual(ActividadAdministrativa.objects.filter(accion="asignar").count(), 1)

    def test_consultas_acotadas_al_abrir_y_asignar(self):
        def contar(metodo, url, estado, *args):
            with patch.object(Collection, "aggregate", autospec=True, side_effect=Collection.aggregate) as consultas:
                respuesta = metodo(url, *args)
            self.assertEqual(respuesta.status_code, estado)
            return consultas.call_count

        referencia = None
        for n in (1, 5, 10):
            while Cuadrilla.objects.count() < n:
                Cuadrilla.objects.create(
                    nombre=f"Equipo {Cuadrilla.objects.count()}", cuartel=self.cuadrilla.cuartel,
                    planillera=self.usuario, modalidad_pago="INDIVIDUAL",
                )
            persona = Trabajador.objects.create(
                rut=f"{15000000 + n}-1", usuario=User.objects.create_user(username=f"pendiente-{n}")
            )
            url = reverse("asignar_pendiente_rrhh", args=[persona.pk])
            medidas = (contar(self.client.get, url, 200), contar(self.client.post, url, 302, self.datos))
            if referencia is None:
                self.assertTrue(all(medidas))
                referencia = medidas
            with self.subTest(cuadrillas=n):
                self.assertEqual(medidas, referencia)

    def test_destino_revocado_se_rechaza_y_se_conservan_opciones_validas(self):
        alternativa = Cuadrilla.objects.create(
            nombre="Alternativa", cuartel=self.cuadrilla.cuartel,
            planillera=self.planillera_nueva, modalidad_pago="INDIVIDUAL",
        )
        self.assertContains(self.client.get(self.asignar), str(self.cuadrilla.pk))
        User.objects.filter(pk=self.usuario.pk).update(is_active=False)
        respuesta = self.client.post(self.asignar, self.datos)
        self.assertNotContains(respuesta, f'<option value="{self.cuadrilla.pk}"', status_code=400)
        self.assertContains(respuesta, f'<option value="{alternativa.pk}"', status_code=400)
        with self.assertRaises(ValidationError):
            asignar_pendiente(usuario=self.rrhh, rut=self.pendiente.pk, datos=self.datos)
        self.comprobar_sin_asignacion()

    def test_modalidad_incompatible_y_cuartel_inexistente(self):
        self.huerto.tipo_unidad = "CAPACHO"
        self.huerto.save(update_fields=["tipo_unidad"])
        self.assertEqual(self.client.post(self.asignar, self.datos).status_code, 400)
        Cuadrilla.objects.filter(pk=self.cuadrilla.pk).update(modalidad_pago="INDIVIDUAL", cuartel_id=ObjectId())
        self.assertEqual(self.client.post(self.asignar, self.datos).status_code, 400)
        self.comprobar_sin_asignacion()
