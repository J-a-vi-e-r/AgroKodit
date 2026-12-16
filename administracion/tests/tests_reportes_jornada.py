from django.test import TestCase, override_settings

from .. import reportes_jornada as reportes
from ..models import BinCuadrilla, RegistroCosecha, ReporteJornada
from ..servicios_cuadrillas import obtener_jornada


@override_settings(COSECHA_REPORTES_ACTIVOS=True, COSECHA_INTERVALO_SEGUNDOS=0)
class ReportesJornadaTests(TestCase):
    def setUp(self):
        from .tests_cuadrillas import CuadrillaTests

        CuadrillaTests.setUp(self)
        self.bin, _ = CuadrillaTests.bin(self)
        self.aporte, _ = CuadrillaTests.aporte(self)
        self.jornada = obtener_jornada(self.cuadrilla)
        from .tests_cuadrillas import jefe_cierre
        self.responsable = jefe_cierre(self)
        self.client.force_login(self.responsable)

    def revision(self):
        return reportes.preparar_revision(self.responsable, self.jornada.pk)[2]

    def finalizar(self, **cambios):
        datos = dict(
            usuario=self.responsable,
            jornada_id=self.jornada.pk,
            token=cambios.get("token") or self.revision(),
            confirmado=True,
            pendientes_dispositivo=0,
            otros_dispositivos_revisados=True,
        )
        datos.update(cambios)
        return reportes.finalizar_con_reporte(**datos)

    def test_instante_unico_conserva_tarifas_produccion_y_reparto(self):
        registro, bin = list(RegistroCosecha.objects.values()), list(BinCuadrilla.objects.values())
        reporte = self.finalizar()
        datos = reportes.datos_reporte(reporte)
        self.assertEqual(ReporteJornada.objects.count(), 1)
        self.assertEqual(
            (datos["entregas_registradas"], len(datos["bines"]), datos["total"]), (1, 1, "10001")
        )
        self.assertEqual((datos["entregas"][0]["tarifa"], datos["bines"][0]["tarifa"]), (0, 10001))
        self.assertEqual(datos["reparto"][0]["monto"], "10001")
        self.assertEqual(reporte.estado, "CONFIRMADO")
        self.assertEqual(registro, list(RegistroCosecha.objects.values()))
        self.assertEqual(bin, list(BinCuadrilla.objects.values()))
