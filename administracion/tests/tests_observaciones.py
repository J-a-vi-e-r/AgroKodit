from datetime import timedelta

from django.contrib.auth.models import User
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ..models import (
    ActividadAdministrativa,
    AsignacionJefeCuadrilla,
    Asistencia,
    JornadaCuadrilla,
    RegistroCosecha,
    Trabajador,
)
from ..models import ObservacionJornada as Nota
from . import tests_jefe_cuadrilla as apoyo


@override_settings(OBSERVACIONES_ACTIVAS=True)
class ObservacionesTests(TransactionTestCase):
    def setUp(self):
        apoyo.JefeCuadrillaTests.setUp(self)
        self.hoy = timezone.localdate()
        self.ruta = reverse("observacion", args=[self.cuadrilla.pk])
        self.datos = dict(fecha=self.hoy.isoformat(), version=0, texto="Riego")

    def enviar(self, estado=200, **datos):
        respuesta = self.client.post(self.ruta, {**self.datos, **datos})
        self.assertEqual(respuesta.status_code, estado)
        return respuesta

    def test_edicion(self):
        for texto in ("", "   ", "a" * 501):
            self.enviar(400, texto=texto)
        self.enviar(texto="á" * 500)
        self.enviar(409)
        texto = "Mañana\n<script>abc</script>"
        self.enviar(version=1, texto=texto)
        panel = self.client.get(self.url)
        self.assertContains(panel, "&lt;script&gt;abc")
        self.assertNotContains(panel, "<script>abc")
        self.enviar(version=2, accion="retirar", texto="")
        self.assertEqual(
            list(Nota.objects.order_by("version").values_list("texto", flat=True)),
            ["á" * 500, texto, ""],
        )
        for modelo in (JornadaCuadrilla, RegistroCosecha, Asistencia, ActividadAdministrativa):
            self.assertFalse(modelo.objects.exists())

    @override_settings(ACTIVIDAD_ADMIN_ACTIVA=True)
    def test_actividad(self):
        self.enviar()
        self.enviar(version=1, texto="Segunda")
        self.enviar(version=2, accion="retirar", texto="")
        eventos = list(ActividadAdministrativa.objects.filter(modulo="observaciones"))
        self.assertCountEqual([e.accion for e in eventos], ["crear", "editar", "retirar"])
        self.assertNotIn("Riego", str([vars(e) for e in eventos]))
        self.assertTrue(all(e.responsable == str(self.jefe.pk) for e in eventos))

    def test_permisos(self):
        self.enviar()
        with override_settings(OBSERVACIONES_ACTIVAS=False):
            self.enviar(404)
            self.assertNotContains(self.client.get(self.url), "Riego")
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.jefe)
        self.assertEqual(csrf.post(self.ruta, self.datos).status_code, 403)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.ruta), "Riego")
        self.enviar(403)
        rr = User.objects.create_user(username="rr")
        Trabajador.objects.create(rut="77777777-7", usuario=rr, cargo="Recursos Humanos")
        for user in (rr, self.otro_jefe, self.usuario, self.cosechador.usuario):
            self.client.force_login(user)
            self.assertIn(self.client.get(self.ruta).status_code, (403, 404))
            self.assertIn(self.client.post(self.ruta, self.datos).status_code, (403, 404))

    def test_fechas_y_grupos(self):
        from ..observaciones import _insertar

        ayer = self.hoy - timedelta(days=1)
        _insertar(self.cuadrilla.pk, ayer, None, texto="Anterior", responsable=str(self.jefe.pk))
        self.enviar(409, fecha=ayer.isoformat())
        self.enviar(400, fecha=(self.hoy + timedelta(days=1)).isoformat())
        self.enviar(400, fecha="mal")
        self.enviar()
        panel = self.client.get(self.url, {"fecha": ayer.isoformat(), "cuadrilla": self.cuadrilla.pk})
        self.assertContains(panel, "Anterior")
        self.assertNotContains(panel, "formNota")
        self.assertNotContains(panel, "Riego")
        self.client.force_login(self.otro_jefe)
        self.assertNotContains(self.client.get(self.url), "Riego")
        self.assertEqual(
            self.client.post(reverse("observacion", args=[self.ajena.pk]), self.datos).status_code, 200
        )
        self.assertEqual(Nota.objects.count(), 3)

    def produccion(self):
        from .tests_cuadrillas import CuadrillaTests

        CuadrillaTests.bin(self)
        CuadrillaTests.aporte(self)
        self.jornada = JornadaCuadrilla.objects.get()

    @override_settings(COSECHA_REPORTES_ACTIVOS=True)
    def test_instantanea(self):
        from django.core.exceptions import PermissionDenied
        from django.http import Http404

        from .. import reportes_jornada as r
        from ..models import BinCuadrilla, Tarifa

        self.produccion()

        def foto():
            return [
                list(m.objects.values()) for m in (BinCuadrilla, RegistroCosecha, Tarifa, Asistencia)
            ]

        antes = foto()
        token = r.preparar_revision(self.usuario, self.jornada.pk)[2]
        self.enviar(texto="Riego norte")
        self.assertEqual(foto(), antes)
        reporte = r.finalizar_con_reporte(
            usuario=self.usuario,
            jornada_id=self.jornada.pk,
            token=token,
            confirmado=True,
            pendientes_dispositivo=0,
            otros_dispositivos_revisados=True,
        )
        self.enviar(409, version=1, texto="Tarde")
        self.assertNotIn("Riego norte", reporte.instantanea)
        self.assertEqual(r.datos_reporte(reporte)["total"], "10001")
        with self.assertRaises(PermissionDenied):
            r.observacion_reporte(self.usuario, reporte)
        self.assertEqual(r.observacion_reporte(self.jefe, reporte)["texto"], "Riego norte")
        AsignacionJefeCuadrilla.objects.filter(cuadrilla=self.cuadrilla).update(jefe=self.otro_jefe)
        with self.assertRaises(Http404):
            r.observacion_reporte(self.jefe, reporte)
        self.jefe.first_name = "Modificado"
        self.jefe.save()
        info = r.observacion_reporte(self.admin, reporte)
        self.assertEqual(info["nombre"], "Jefe ficticio")
        self.assertEqual(info["responsable"], str(self.jefe.pk))
        self.assertEqual(r.observacion_reporte(self.otro_jefe, reporte), info)

    def cerrar(self):
        from ..servicios_cuadrillas import cerrar_jornada

        return cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=True)

    def test_antigua(self):
        from ..observaciones import complemento

        self.produccion()
        with override_settings(OBSERVACIONES_ACTIVAS=False):
            jornada = self.cerrar()
        self.assertIsNone(complemento(self.admin, jornada))
        self.enviar(409)
        self.assertFalse(Nota.objects.exists())

    def test_rollback(self):
        from ..servicios_cuadrillas import cerrar_jornada

        self.produccion()
        self.enviar()

        def fallo(*args):
            raise ValueError

        with self.assertRaises(ValueError):
            cerrar_jornada(
                usuario=self.usuario,
                cuadrilla_id=self.cuadrilla.pk,
                confirmado=True,
                preparar_reporte=fallo,
            )
        self.assertEqual(Nota.objects.count(), 1)
        self.enviar(version=1, texto="Vigente")

    def carrera(self, cerrar):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from unittest.mock import patch

        from django.db import connections

        from .. import observaciones as servicio

        original = servicio._insertar
        listo, continuar = Event(), Event()

        def pausa(*args, **kwargs):
            if kwargs.get("texto") == "Rezagada":
                listo.set()
                self.assertTrue(continuar.wait(15))
            return original(*args, **kwargs)

        cliente = Client()
        cliente.force_login(self.jefe)

        def editar():
            try:
                return cliente.post(self.ruta, {**self.datos, "texto": "Rezagada"}).status_code
            finally:
                connections.close_all()

        with patch.object(servicio, "_insertar", pausa), ThreadPoolExecutor(1) as pool:
            futura = pool.submit(editar)
            try:
                self.assertTrue(listo.wait(15))
                if cerrar:
                    self.cerrar()
                else:
                    self.enviar()
            finally:
                continuar.set()
            self.assertEqual(futura.result(), 409)
        self.assertEqual(Nota.objects.count(), 1)

    def test_dos_ediciones(self):
        self.carrera(False)

    def test_cierre_simultaneo(self):
        self.produccion()
        self.carrera(True)

    def test_edicion_gana_al_cierre(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from unittest.mock import patch

        from django.core.exceptions import ValidationError
        from django.db import connections

        from .. import observaciones as servicio

        self.produccion()
        original = servicio._insertar
        lista, continuar = Event(), Event()

        def pausa(*args, **kwargs):
            if kwargs.get("texto") == "Primera":
                lista.set()
                self.assertTrue(continuar.wait(15))
            if kwargs.get("cierre"):
                continuar.set()
                self.assertEqual(futura.result(timeout=15), 200)
            return original(*args, **kwargs)

        cliente = Client()
        cliente.force_login(self.jefe)

        def editar():
            try:
                return cliente.post(self.ruta, {**self.datos, "texto": "Primera"}).status_code
            finally:
                connections.close_all()

        with patch.object(servicio, "_insertar", pausa), ThreadPoolExecutor(1) as pool:
            futura = pool.submit(editar)
            self.assertTrue(lista.wait(15))
            with self.assertRaises(ValidationError):
                self.cerrar()
        self.jornada.refresh_from_db()
        self.assertIsNone(self.jornada.cerrada_en)
        self.assertIsNone(self.jornada.bloqueo)
        jornada = self.cerrar()
        self.assertEqual(servicio.complemento(self.admin, jornada)["texto"], "Primera")
