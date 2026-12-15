import uuid
from datetime import datetime, timedelta
from datetime import timezone as tz
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .. import documentos, reportes_jornada
from ..models import Cuadrilla, MiembroCuadrilla, RegistroCosecha, ReporteJornada
from ..pdf_roles import componer
from ..presentacion_jornada import cronologia, descripcion, ubicacion
from ..servicios_cuadrillas import obtener_jornada, registrar_bin
from ..views import _resumen_operativo
from . import tests_trazabilidad as base
from .lectura_pdf import comprobar_operativo, texto_pdf


@override_settings(
    COSECHA_REPORTES_ACTIVOS=True,
    COSECHA_TRAZABILIDAD_ACTIVA=True,
    REPORTES_PDF_ACTIVOS=True,
    COSECHA_INTERVALO_SEGUNDOS=0,
)
class PrevencionTests(TransactionTestCase):
    aporte = base.CompatibilidadCierreTests.aporte
    bin = base.CompatibilidadCierreTests.bin
    finalizar = base.CompatibilidadCierreTests.finalizar

    def setUp(self):
        reloj = patch("django.utils.timezone.now")
        self.reloj = reloj.start()
        self.addCleanup(reloj.stop)
        self.reloj.return_value = datetime(2026, 12, 15, 2, 59, tzinfo=tz.utc)
        base.CompatibilidadCierreTests.setUp(self)

    def test_cierre_y_medianoche(self):
        grupo = Cuadrilla.objects.create(
            nombre="Segunda", planillera=self.usuario, cuartel=self.cuadrilla.cuartel
        )
        MiembroCuadrilla.objects.filter(trabajador=self.otro).update(cuadrilla=grupo)
        self.otro.usuario.first_name = "Cosechador segundo"
        self.otro.usuario.save()

        def buscar(valor):
            return self.client.post("/planillera/buscar-trabajador/", {"consulta": valor}).json()

        def qr():
            return self.client.get(
                "/planillera/identificar-qr/", {"identificador": self.cosechador.qr_uuid}
            )

        def enviar(dato):
            return self.client.post(
                reverse("offline_sincronizar"), dato, content_type="application/json"
            )

        paquete = self.client.post(reverse("offline_preparar")).json()
        cerrado, abierto = [
            dict(
                firma=paquete["firma"],
                uuid=str(uuid.uuid4()),
                cantidad=1,
                qr=str(w.qr_uuid),
                fecha=timezone.now().isoformat(timespec="milliseconds"),
            )
            for w in (self.cosechador, self.otro)
        ]
        self.assertEqual(qr().status_code, 200)
        self.assertEqual(len(buscar("Cosechador")["trabajadores"]), 2)
        self.assertEqual(len(buscar(self.cosechador.pk)["trabajadores"]), 1)
        self.aporte()
        self.bin()
        informe = self.finalizar()
        self.assertEqual(qr().status_code, 409)
        self.assertIn("14/12/2026", buscar(self.cosechador.pk)["mensaje"])
        self.assertEqual([r["trabajador"] for r in buscar("Cosechador")["trabajadores"]], [self.otro.pk])
        self.assertEqual(
            len(self.client.post(reverse("offline_preparar")).json()["jornada"]["trabajadores"]), 1
        )
        self.reloj.return_value += timedelta(minutes=1)
        self.assertEqual(qr().status_code, 200)
        self.assertEqual(len(buscar("Cosechador")["trabajadores"]), 2)
        with self.assertRaises(ValidationError):
            registrar_bin(
                usuario=self.usuario,
                cuadrilla_id=self.cuadrilla.pk,
                entrega_uuid=uuid.uuid4(),
                fecha_operativa="2026-12-14",
            )
        self.assertIsNone(obtener_jornada(self.cuadrilla))
        conflicto = enviar(cerrado)
        self.assertEqual(conflicto.status_code, 409)
        self.assertEqual(conflicto.json()["codigo"], "jornada_cerrada")
        self.assertTrue(enviar(abierto).json()["creado"])
        self.assertFalse(enviar(abierto).json()["creado"])
        self.assertEqual(RegistroCosecha.objects.get(entrega_uuid=abierto["uuid"]).fecha, self.hoy)
        guardado = ReporteJornada.objects.get(pk=informe.pk)
        self.assertEqual((guardado.instantanea, guardado.huella), (informe.instantanea, informe.huella))

    def test_cronologia_y_captura(self):
        self.aporte()
        self.reloj.return_value += timedelta(seconds=1)
        self.bin()
        self.reloj.return_value += timedelta(seconds=1)
        self.aporte()
        filas = _resumen_operativo(self.cuadrilla)["operaciones"]
        self.assertEqual([f.get("bin", False) for f in filas], [False, True, False])
        filas.append(dict(hora=None, uuid="sin hora"))
        self.assertEqual(cronologia(filas, "hora")[-1]["uuid"], "sin hora")
        self.assertIsNone(filas[-1]["hora"])
        for estado in ("Captura", "Al cierre"):
            for modo in ("resumido", "detallado"):
                doc = documentos.preparar(
                    self.usuario, documentos.PLANILLA, self.cuadrilla, self.hoy, self.hoy, modalidad=modo
                )
                self.assertIn(estado, str(doc["contexto"]))
                self.assertNotIn("parcial", str(doc["contexto"]).lower())
                if estado == "Al cierre":
                    self.assertIn("coincide", str(doc["contexto"]))
                self.assertIn(self.huerto.nombre, str(doc["contexto"]))
                comprobar_operativo(self, componer(doc), doc)
            if estado == "Captura":
                self.finalizar()

    def test_orden_ambos_generadores(self):
        self.reloj.return_value -= timedelta(hours=1)
        self.aporte()
        self.bin()
        self.reloj.return_value += timedelta(minutes=20)
        self.aporte()
        self.bin()
        # Distinguir la hora de emisión y cierre de la segunda operación.
        self.reloj.return_value += timedelta(minutes=2)
        for preliminar in (True, False):
            if preliminar:
                datos = reportes_jornada.construir_instantanea(obtener_jornada(self.cuadrilla))
            else:
                datos = reportes_jornada.datos_reporte(self.finalizar())
            original = repr(datos)
            clasico = reportes_jornada.generar_pdf(datos, preliminar=preliminar, planillera=self.usuario)
            self.assertEqual(repr(datos), original)
            actual = componer(
                documentos.preparar(
                    self.usuario,
                    documentos.PLANILLA,
                    self.cuadrilla,
                    self.hoy,
                    self.hoy,
                    modalidad="detallado",
                )
            )
            for pdf in (clasico, actual):
                texto = texto_pdf(pdf)
                self.assertIn(self.huerto.nombre, texto)
                self.assertEqual(texto.count("22:59"), 2)
                self.assertEqual(texto.count("23:19"), 2)
                self.assertLess(texto.index("22:59"), texto.index("23:19"))
                self.assertLess(texto.rindex("22:59"), texto.rindex("23:19"))

    def test_lugares_al_cierre(self):
        lugar = dict(predio="Fundo", huerto="Valle", cuartel="Sur")
        captura = ubicacion(lugar)
        self.assertEqual(descripcion({captura}, lugar).count("Valle"), 1)
        self.assertIn("parcial", descripcion({captura, ()}, lugar))
        distinto = descripcion({captura}, dict(lugar, cuartel="Norte"))
        for nombre in ("Norte", "Sur"):
            self.assertIn(nombre, distinto)

    def test_evidencia_parcial_y_empates(self):
        self.assertEqual(descripcion({()}), "Sin ubicación histórica")
        lugares = {ubicacion({"predio": "Uno"}), ubicacion({"predio": "Dos"})}
        self.assertIn("Varias", descripcion(lugares))
        self.assertIn("parcial", descripcion(lugares))
        originales = [dict(uuid=k, hora="2026-12-14T19:00:00Z") for k in ("b", "a")]
        self.assertEqual(cronologia(originales, "hora")[0]["uuid"], "a")
        self.assertEqual(originales[0]["uuid"], "b")
