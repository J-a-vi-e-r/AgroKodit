"""Regresiones de cierres y trazas. Ejecutar solo en una base de pruebas."""

import uuid
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .. import reportes_jornada as informes
from ..estadisticas import produccion
from ..models import (
    Asistencia,
    BinCuadrilla,
    JornadaCuadrilla,
    MiembroCuadrilla,
    RegistroCosecha,
    ReporteJornada,
    Trabajador,
    TrazabilidadCosecha,
)
from ..services import registrar_cosecha
from ..servicios_cuadrillas import obtener_jornada, registrar_bin


@override_settings(
    COSECHA_REPORTES_ACTIVOS=True, COSECHA_TRAZABILIDAD_ACTIVA=True, COSECHA_INTERVALO_SEGUNDOS=0
)
class CompatibilidadCierreTests(TransactionTestCase):
    def setUp(self):
        from .tests_cuadrillas import CuadrillaTests

        CuadrillaTests.setUp(self)
        self.hoy = timezone.localdate()

    def bin(self):
        return registrar_bin(
            usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, entrega_uuid=uuid.uuid4()
        )[0]

    def aporte(self, cantidad=1):
        return registrar_cosecha(
            usuario=self.usuario,
            trabajador_rut=self.cosechador.pk,
            cantidad=cantidad,
            entrega_uuid=uuid.uuid4(),
        )[0]

    def finalizar(self):
        jornada = obtener_jornada(self.cuadrilla)
        from .tests_cuadrillas import jefe_cierre
        self.responsable = jefe_cierre(self)
        token = informes.preparar_revision(self.responsable, jornada.pk)[2]
        return informes.finalizar_con_reporte(
            usuario=self.responsable,
            jornada_id=jornada.pk,
            token=token,
            confirmado=True,
            pendientes_dispositivo=0,
            otros_dispositivos_revisados=True,
        )

    def test_ubicacion_del_bin_no_se_reconstruye(self):
        with override_settings(COSECHA_TRAZABILIDAD_ACTIVA=False):
            antiguo = self.bin()
        nuevo = self.bin()
        self.huerto.nombre = "Cambio posterior"
        self.huerto.save()
        nuevo.refresh_from_db()
        self.assertEqual(nuevo.ubicacion_historica["huerto"], "Huerto ficticio")
        self.assertEqual(str(nuevo.ubicacion_historica["cuartel_id"]), str(self.cuadrilla.cuartel_id))
        self.assertIsNone(BinCuadrilla.objects.get(pk=antiguo.pk).ubicacion_historica)
        filas = produccion("general", None, self.hoy, self.hoy)["filas"]
        self.assertEqual(
            {f["nombre"]: f["cantidad"] for f in filas},
            {"Huerto ficticio": "1", "Sin ubicación histórica": "1"},
        )

    def test_datos_individuales_y_tarifa_historica(self):
        self.cuadrilla.modalidad_pago = "INDIVIDUAL"
        self.cuadrilla.save()
        for i, unidad in enumerate(("CAPACHO", "KG", "CAJA", "BIN")):
            self.huerto.tipo_unidad = unidad
            self.huerto.tarifa_pago = 500 + i
            self.huerto.save()
            self.aporte(1 if i != 1 else 2.5)
        self.bin()
        datos = informes.datos_reporte(self.finalizar())
        self.assertEqual(
            {r["unidad"]: r["tarifa"] for r in datos["entregas"]},
            {"CAPACHO": 500, "KG": 501, "CAJA": 502, "BIN": 503},
        )
        self.assertEqual(float(datos["total"]), 2757.5)
        self.assertEqual(str(datos["responsable_id"]), str(self.responsable.pk))
        self.assertTrue(all(str(e["planillera_id"]) == str(self.usuario.pk) for e in datos["entregas"]))

    @override_settings(REPORTES_PDF_ACTIVOS=True)
    def test_offline_firmado_reintento_y_permisos(self):
        from unittest.mock import patch

        from ..pdf_roles import componer
        from .lectura_pdf import comprobar_operativo, texto_pdf

        self.huerto.tarifa_pago = 876543
        self.huerto.save()
        espia = patch("administracion.pdf_roles.componer", wraps=componer)
        compositor = espia.start()
        self.addCleanup(espia.stop)
        paquete = self.client.post(reverse("offline_preparar")).json()
        envio = dict(
            firma=paquete["firma"],
            uuid=str(uuid.uuid4()),
            cantidad=1,
            qr=str(self.cosechador.qr_uuid),
            fecha=timezone.now().isoformat(timespec="milliseconds"),
        )
        self.assertEqual(RegistroCosecha.objects.count(), 0)
        for creado in (True, False):
            respuesta = self.client.post(
                reverse("offline_sincronizar"), envio, content_type="application/json"
            )
            self.assertEqual(respuesta.json(), {"confirmado": envio["uuid"], "creado": creado})
            fila = RegistroCosecha.objects.get()
            self.assertEqual(str(fila.entrega_uuid), envio["uuid"])
            self.assertEqual(TrazabilidadCosecha.objects.get().estado, "CONFIRMADO")
            if creado:
                original = fila.pk
            self.assertEqual(fila.pk, original)
        self.bin()
        j = obtener_jornada(self.cuadrilla)
        previo = self.client.get(reverse("revisar_cierre_jornada", args=[j.pk]), {"formato": "pdf"})
        self.assertEqual(previo.status_code, 200)
        comprobar_operativo(self, previo.content, compositor.call_args.args[0])
        reporte = self.finalizar()
        url = reverse("reporte_jornada_pdf", args=[reporte.pk])
        propio = self.client.get(url)
        self.assertEqual(propio.status_code, 200)
        datos = compositor.call_args.args[0]
        comprobar_operativo(self, propio.content, datos)
        # Control negativo real en el PDF y, por separado, en datos no impresos.
        fuga = dict(datos, contexto=datos["contexto"] + ["876.543"])
        with self.assertRaises(AssertionError):
            comprobar_operativo(self, componer(fuga), datos)
        with self.assertRaises(AssertionError):
            comprobar_operativo(self, propio.content, dict(datos, tarifa=876543))
        for rol in ["Recursos Humanos", "Jefe de Cuadrilla", "Temporero/a", "Planillera/o"]:
            user = User.objects.create_user(username=rol)
            Trabajador.objects.create(usuario=user, cargo=rol, rut=rol[:6])
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, 404 if rol == "Planillera/o" else 403)
        admin = User.objects.create_user(username="admin")
        admin.groups.add(Group.objects.get_or_create(name="Administrador AgroKODIT")[0])
        self.client.force_login(admin)
        self.assertContains(self.client.get(reverse("reportes_jornada")), self.cuadrilla.nombre)
        texto = texto_pdf(self.client.get(url).content)
        self.assertIn("Tarifa", texto)
        self.assertIn("876.543", texto)

    def test_cierre_no_atribuye_entregas_ajenas_o_sin_traza(self):
        self.bin()
        self.aporte()
        with override_settings(COSECHA_TRAZABILIDAD_ACTIVA=False):
            registrar_cosecha(usuario=self.usuario, trabajador_rut=self.otro.pk, cantidad=1)
        nueva = User.objects.create_user(username="nueva")
        Trabajador.objects.create(usuario=nueva, cargo="Planillera/o", rut="44444444-4")
        self.cuadrilla.planillera = nueva
        self.cuadrilla.save()
        anterior = self.usuario
        self.usuario = nueva
        datos = informes.datos_reporte(self.finalizar())
        self.assertEqual(str(datos["responsable_id"]), str(self.responsable.pk))
        self.assertCountEqual(
            [str(f["planillera_id"]) for f in datos["entregas"]], [str(anterior.pk), "None"]
        )
        self.assertEqual(str(datos["bines"][0]["planillera_id"]), str(anterior.pk))
        pdf = informes.generar_pdf(datos, planillera=nueva)
        from .lectura_pdf import texto_pdf

        extraido = texto_pdf(pdf)
        for texto in ("Cosechador de prueba", "Otra persona", "10.001", "Ganancia", "Tarifa", "$"):
            self.assertNotIn(texto, extraido)

    def test_fallos_revierten_entrega_y_cierre(self):
        with patch("administracion.trazabilidad.confirmar", side_effect=RuntimeError("ensayo")):
            with self.assertRaises(RuntimeError):
                self.aporte()
        self.assertFalse(RegistroCosecha.objects.exists())
        self.assertFalse(TrazabilidadCosecha.objects.exists())
        self.aporte()
        self.bin()
        from django.db.models.query import QuerySet

        actualizar = QuerySet.update

        def fallo(qs, **valores):
            if qs.model is JornadaCuadrilla and "cerrada_en" in valores:
                raise RuntimeError("ensayo")
            return actualizar(qs, **valores)

        with patch.object(QuerySet, "update", fallo), self.assertRaises(RuntimeError):
            self.finalizar()
        self.assertFalse(ReporteJornada.objects.exists())
        self.assertIsNone(obtener_jornada(self.cuadrilla).cerrada_en)
        self.assertEqual(self.finalizar().estado, "CONFIRMADO")

    def test_colectivo_con_aportes_desiguales(self):
        self.huerto.tarifa_pago = 12000
        self.huerto.save()
        jefe = User.objects.create_user(username="jefe")
        marca = Asistencia.objects.create(
            trabajador=self.cosechador,
            cuadrilla=self.cuadrilla,
            responsable=jefe,
            fecha=self.hoy,
            estado="P",
        )
        personas = [self.cosechador, self.otro]
        for n in (4, 5):
            user = User.objects.create_user(username=str(n))
            persona = Trabajador.objects.create(
                usuario=user, cargo="Temporero/a", rut=str(n), cuartel_asignado=self.cuadrilla.cuartel
            )
            MiembroCuadrilla.objects.create(cuadrilla=self.cuadrilla, trabajador=persona)
            personas.append(persona)
        for _ in range(10):
            self.bin()
        for persona, n in zip(personas, [40, 30, 20, 10]):
            for _ in range(n):
                registrar_cosecha(
                    usuario=self.usuario,
                    trabajador_rut=persona.pk,
                    cantidad=1,
                    entrega_uuid=uuid.uuid4(),
                )
        datos = informes.datos_reporte(self.finalizar())
        montos = {f["trabajador_qr"]: int(f["monto"]) for f in datos["reparto"]}
        self.assertEqual([montos[str(t.qr_uuid)] for t in personas], [48000, 36000, 24000, 12000])
        self.assertEqual(int(datos["total"]), 120000)
        self.assertEqual(Asistencia.objects.get().pk, marca.pk)
        self.assertEqual(TrazabilidadCosecha.objects.filter(estado="CONFIRMADO").count(), 100)

    def test_actividad_propia_y_privacidad(self):
        from ..models import TrazabilidadCosecha

        url = reverse("registros_planillera")
        self.aporte()
        self.bin()
        resultado = self.client.get(url)
        self.assertIn("no-store", resultado["Cache-Control"])
        self.assertEqual(len(resultado.json()["filas"]), 2)
        resumen = self.client.get(reverse("resumen_cuadrilla_planillera", args=[self.cuadrilla.pk]))
        self.assertEqual(resumen.status_code, 200)
        panel = self.client.get(reverse("planillera"))
        for campo in ("tarifa", "monto", "ganancia", "reparto", "$"):
            self.assertNotIn(campo, str(resultado.json()).lower())
            self.assertNotIn(campo, str(resumen.json()).lower())
            self.assertNotIn(campo, str(panel.context["resumen_cuadrilla"]).lower())
            self.assertNotIn(campo, str(panel.context["datos_trabajadores"]).lower())
        self.assertEqual(self.client.get(url, {"fecha": "2099-04-30"}).status_code, 400)
        with override_settings(COSECHA_TRAZABILIDAD_ACTIVA=False):
            self.assertEqual(len(self.client.get(url).json()["filas"]), 1)
        TrazabilidadCosecha.objects.update(planillera_identificador="otra")
        self.assertEqual(len(self.client.get(url).json()["filas"]), 1)
        self.client.force_login(self.cosechador.usuario)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(
            self.client.get(
                reverse("resumen_cuadrilla_planillera", args=[self.cuadrilla.pk])
            ).status_code,
            403,
        )
