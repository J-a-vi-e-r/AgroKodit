from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ..models import ActividadAdministrativa, JornadaCuadrilla, Trabajador
from . import tests_jefe_cuadrilla as apoyo


@override_settings(
    COSECHA_REPORTES_ACTIVOS=True, REPORTES_PDF_ACTIVOS=True, COSECHA_INTERVALO_SEGUNDOS=0
)
class DocumentosTests(TransactionTestCase):
    def setUp(self):
        apoyo.JefeCuadrillaTests.setUp(self)
        self.ruta = reverse("documento_pdf")
        self.hoy = timezone.localdate()
        self.filtros = dict(cuadrilla=str(self.cuadrilla.pk), desde=self.hoy, hasta=self.hoy)

    def test_alcance(self):
        with override_settings(REPORTES_PDF_ACTIVOS=False):
            self.assertEqual(self.client.get(self.ruta, self.filtros).status_code, 404)
        with override_settings(COSECHA_REPORTES_ACTIVOS=False):
            self.assertEqual(self.client.get(self.ruta, self.filtros).status_code, 404)
        for cambios in [
            dict(cuadrilla="x"),
            dict(monto=1),
            dict(hasta=self.hoy + timedelta(days=1)),
            dict(desde="2026-02-30"),
            dict(usuario="otro"),
        ]:
            self.assertEqual(self.client.get(self.ruta, {**self.filtros, **cambios}).status_code, 400)
        self.assertEqual(self.client.post(self.ruta, self.filtros).status_code, 405)
        self.client.force_login(self.otro_jefe)
        self.assertIn(self.client.get(self.ruta, self.filtros).status_code, (403, 404))
        rr = User.objects.create_user(username="rr")
        Trabajador.objects.create(rut="77777777-7", usuario=rr, cargo="Recursos Humanos")
        self.client.force_login(rr)
        self.assertEqual(self.client.get(self.ruta, self.filtros).status_code, 403)
        self.client.force_login(self.cosechador.usuario)
        self.assertEqual(self.client.get(self.ruta, self.filtros).status_code, 400)
        self.client.logout()
        self.assertEqual(self.client.get(self.ruta).status_code, 302)

    def obtener(self, usuario, **params):
        self.client.force_login(usuario)
        r = self.client.get(self.ruta, params)
        self.assertEqual(r.status_code, 200)
        self.assertIn("private", r["Cache-Control"])
        self.assertIn("no-store", r["Cache-Control"])
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF-"))
        self.assertTrue(r.content.rstrip().endswith(b"%%EOF"))
        return r.content

    def texto(self, contenido):
        import pymupdf

        with pymupdf.open(stream=contenido, filetype="pdf") as pdf:
            self.assertTrue(all(abs(p.rect.width - 595) < 1 for p in pdf))
            return " ".join(" ".join(p.get_text() for p in pdf).split())

    def generar(self, usuario):
        return self.texto(self.obtener(usuario, **self.filtros, modalidad="detallado"))

    def personal(self):
        return self.texto(
            self.obtener(self.cosechador.usuario, desde=self.hoy, hasta=self.hoy, modalidad="detallado")
        )

    def nota(self, texto, version=0):
        self.client.force_login(self.jefe)
        r = self.client.post(
            reverse("observacion", args=[self.cuadrilla.pk]),
            {
                "fecha": self.hoy,
                "version": version,
                "texto": texto,
                "accion": "guardar" if texto else "retirar",
            },
        )
        self.assertEqual(r.status_code, 200)

    @override_settings(OBSERVACIONES_ACTIVAS=True, COSECHA_TRAZABILIDAD_ACTIVA=True)
    def test_cierre_privado(self):
        from ..models import MiembroCuadrilla
        from .tests_cuadrillas import CuadrillaTests
        from .tests_trazabilidad import CompatibilidadCierreTests as C

        self.nota("Anterior")
        self.nota("Sólo jefe & <área> " + "ñ" * 481, 1)
        C.aporte(self)
        C.aporte(self)
        CuadrillaTests.aporte(self, trabajador=self.otro)
        C.bin(self)
        self.assertIn("Provisional", self.generar(self.admin))
        reporte = C.finalizar(self)
        self.huerto.tarifa_pago = 77777
        self.huerto.save()
        MiembroCuadrilla.objects.filter(trabajador=self.cosechador).delete()
        admin = self.generar(self.admin)
        self.assertIn("$10.001", admin)
        for actor in (self.admin, self.usuario, self.jefe):
            resumen = self.texto(self.obtener(actor, **self.filtros))
            self.assertIn("Resumido", resumen)
            self.assertNotIn("Detalle de entregas", resumen)
            if actor == self.admin:
                self.assertIn("$10.001", resumen)
            else:
                self.assertNotIn("$", resumen)
                self.assertNotIn("Tarifa", resumen)
            if actor == self.usuario:
                self.assertNotIn("Sólo jefe", resumen)
        self.assertNotIn("$77.777", admin)
        self.assertIn("Sólo jefe & <área>", admin)
        self.assertNotIn("Anterior", admin)
        jefe = self.generar(self.jefe)
        self.assertIn("Sólo jefe", jefe)
        self.assertIn("ñ" * 481, jefe.replace(" ", ""))
        planilla = self.generar(self.usuario)
        self.assertNotIn("Sólo jefe", planilla)
        for texto in (jefe, planilla):
            for secreto in ("$", "Tarifa", "Ganancia", "Reparto", str(self.cosechador.qr_uuid)):
                self.assertNotIn(secreto, texto)
        propio = self.personal()
        self.assertIn("$6.667", propio)
        self.assertIn("66,67 %", propio)
        self.assertEqual(propio.count("$6.667"), 2)
        self.assertIn("Mis aportes al grupo", propio)
        for secreto in ("Otra persona", "$3.334", "Sólo jefe", "$10.001"):
            self.assertNotIn(secreto, propio)
        self.cosechador.usuario.is_active = False
        self.cosechador.usuario.save()
        import re

        def sin_emision(texto):
            return re.sub(r"Emisión [0-9/: ]+ / America/Santiago", "", texto)

        self.assertEqual(sin_emision(admin), sin_emision(self.generar(self.admin)))
        self.assertEqual(reporte.jornada_id, JornadaCuadrilla.objects.get().pk)

    @override_settings(COSECHA_TRAZABILIDAD_ACTIVA=True)
    def test_individual(self):
        from .tests_trazabilidad import CompatibilidadCierreTests as C

        self.cuadrilla.modalidad_pago = "INDIVIDUAL"
        self.cuadrilla.save()
        for i, unidad in enumerate(("CAPACHO", "KG", "CAJA", "BIN")):
            self.huerto.tipo_unidad = unidad
            self.huerto.tarifa_pago = 500 + i
            self.huerto.save()
            C.aporte(self, 2.5 if i == 1 else 1)
        C.bin(self)
        C.finalizar(self)
        for texto in (self.generar(self.admin), self.personal()):
            for contenido in ("$2.757,5", "2,5 kilos", "$501", "$502", "$503"):
                self.assertIn(contenido, texto)

    @override_settings(OBSERVACIONES_ACTIVAS=True, COSECHA_TRAZABILIDAD_ACTIVA=False)
    def test_sin_traza(self):
        from .tests_trazabilidad import CompatibilidadCierreTests as C

        self.nota("Retirada")
        self.nota("", 1)
        C.aporte(self)
        C.bin(self)
        C.finalizar(self)
        self.assertNotIn("Retirada", self.generar(self.jefe))
        self.assertIn("Sin ubicación histórica", self.generar(self.admin))
        self.assertNotIn("Cosechador de prueba", self.generar(self.usuario))

    @override_settings(ACTIVIDAD_ADMIN_ACTIVA=True)
    def test_emision(self):
        self.client.force_login(self.admin)
        r = self.client.get(self.ruta, self.filtros)
        eventos = ActividadAdministrativa.objects.filter(modulo="reportes")
        self.assertCountEqual(eventos.values_list("accion", flat=True), ["solicitar", "generar"])
        self.assertIn("Sin producción", self.texto(b"".join(r)))
        self.assertEqual(eventos.filter(accion="respuesta").count(), 1)
        self.assertIn("Pendiente", self.personal())
        ayer = self.hoy - timedelta(days=1)
        self.assertIn(
            "Sin registro", self.texto(self.obtener(self.cosechador.usuario, desde=ayer, hasta=ayer))
        )

    @override_settings(COSECHA_TRAZABILIDAD_ACTIVA=True)
    def test_reasignacion_y_fuera_de_alcance(self):
        from ..models import TrazabilidadCosecha
        from .tests_trazabilidad import CompatibilidadCierreTests as C

        C.aporte(self)
        C.bin(self)
        TrazabilidadCosecha.objects.update(planillera_identificador=str(self.otro_jefe.pk))
        self.assertNotIn("Cosechador de prueba", self.generar(self.usuario))
        reporte = C.finalizar(self)
        nueva = User.objects.create_user(username="relevo")
        Trabajador.objects.create(usuario=nueva, rut="88888888-8", cargo="Planillera/o")
        self.cuadrilla.planillera = nueva
        self.cuadrilla.save()
        self.assertIn("Sin producción", self.generar(nueva))
        url = reverse("reporte_jornada_pdf", args=[reporte.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.usuario)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(self.ruta, self.filtros).status_code, 404)

    def test_paginacion(self):
        import pymupdf

        from ..documentos import ADMIN, preparar
        from ..pdf_roles import componer

        datos = preparar(self.admin, ADMIN, self.cuadrilla, self.hoy, self.hoy)
        filas = [(str(n), "Muñoz & Díaz " * 7) for n in range(120)]
        datos["tablas"].append(("Participantes", ["Referencia", "Nombre"], (20, 80), filas, ()))
        with pymupdf.open(stream=componer(datos), filetype="pdf") as pdf:
            self.assertGreater(len(pdf), 3)
            for p in pdf:
                self.assertIn("Referencia", p.get_text())
                self.assertTrue(all(30 < w[0] and w[2] < 566 for w in p.get_text("words")))

    @override_settings(COSECHA_TRAZABILIDAD_ACTIVA=True)
    def test_modalidades_y_geografia(self):
        from .tests_trazabilidad import CompatibilidadCierreTests as C

        self.cuadrilla.modalidad_pago = "INDIVIDUAL"
        self.cuadrilla.save()
        self.huerto.tipo_unidad = "CAPACHO"
        self.huerto.tarifa_pago = 450
        self.huerto.save()
        C.aporte(self)
        fechas = dict(desde=self.hoy, hasta=self.hoy)
        for filtros in (
            {},
            {"predio": self.huerto.predio_id},
            {"huerto": self.huerto.pk},
            {"cuartel": self.cuadrilla.cuartel_id},
            {"cuadrilla": self.cuadrilla.pk},
        ):
            texto = self.texto(self.obtener(self.admin, **fechas, **filtros))
            self.assertIn("Resumido", texto)
            self.assertIn("$450", texto)
            self.assertIn("Página 1 de", texto)
            self.assertNotIn("Detalle de entregas", texto)
        detalle = self.texto(self.obtener(self.admin, **self.filtros, modalidad="detallado"))
        self.assertIn("Detalle de entregas", detalle)
        self.assertIn("Confirmada", detalle)
        for usuario, filtros in [
            (self.jefe, fechas),
            (self.usuario, fechas),
            (self.admin, dict(fechas, modalidad="detallado")),
            (self.admin, dict(self.filtros, predio="x")),
            (self.admin, dict(fechas, modalidad="otro")),
        ]:
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(self.ruta, filtros).status_code, 400)

    @override_settings(COSECHA_TRAZABILIDAD_ACTIVA=False)
    def test_tarifa_parcial_y_ubicacion_ausente(self):
        from ..models import RegistroCosecha
        from .tests_trazabilidad import CompatibilidadCierreTests as C

        self.cuadrilla.modalidad_pago = "INDIVIDUAL"
        self.cuadrilla.save()
        self.huerto.tipo_unidad = "CAPACHO"
        self.huerto.tarifa_pago = 650
        self.huerto.save()
        C.aporte(self)
        registro = C.aporte(self)
        RegistroCosecha.objects.filter(pk=registro.pk).update(tarifa_aplicada=None)
        for modo in ("resumido", "detallado"):
            texto = self.texto(self.obtener(self.admin, **self.filtros, modalidad=modo))
            self.assertIn("$650", texto.split("Producción registrada")[0])
            self.assertIn("Sin ubicación histórica", texto)
        filtrado = self.texto(
            self.obtener(self.admin, desde=self.hoy, hasta=self.hoy, predio=self.huerto.predio_id)
        )
        self.assertIn("excluidas del filtro", filtrado)
        self.assertNotIn("$650", filtrado)
