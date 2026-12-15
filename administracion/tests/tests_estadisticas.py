from datetime import datetime, timezone

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone as local

from ..models import Asistencia, BinCuadrilla, JornadaCuadrilla, RegistroCosecha, Tarifa


class EstadisticasTests(TestCase):
    def setUp(self):
        from .tests_jefe_cuadrilla import JefeCuadrillaTests

        JefeCuadrillaTests.setUp(self)
        self.client.force_login(self.admin)
        self.url = reverse("estadisticas")
        self.hoy = local.localdate()
        self.persona = dict(nivel="personal", id=self.cosechador.pk)
        self.c = self.cuadrilla.cuartel

    def test_permisos(self):
        from django.contrib.auth.models import User

        from ..models import Trabajador

        rrhh = User.objects.create_user(username="rrhh-serie")
        Trabajador.objects.create(usuario=rrhh, rut="66666666-6", cargo="Recursos Humanos")
        for user in (rrhh, self.usuario, self.jefe, self.cosechador.usuario):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url, self.persona).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_intervalos(self):
        for params in [
            dict(fin="2099-01-01"),
            dict(periodo="mes", fin="2025-02-29"),
            dict(periodo="rango", inicio="2026-03-01", fin="2026-01-01"),
            dict(periodo="9"),
            dict(nivel="general", id="otro"),
        ]:
            self.assertEqual(self.client.get(self.url, params).status_code, 400)
        for pk in ("x", "f" * 24):
            self.assertEqual(self.client.get(self.url, dict(nivel="huerto", id=pk)).status_code, 404)
        r = self.client.get(self.url, dict(fin="2026-01-02"))
        self.assertEqual(r.json()["inicio"], "2025-12-27")
        self.assertIn("no-store", r["Cache-Control"])
        self.assertEqual(r.json()["filas"], [])

    def test_marcas(self):
        self.assertEqual(
            self.client.get(self.url, dict(**self.persona, periodo="asistencia")).json()["marcas"][0][
                "estado"
            ],
            "",
        )
        for grupo, estado in [(self.cuadrilla, "P"), (self.ajena, "A")]:
            Asistencia.objects.create(
                cuadrilla=grupo,
                estado=estado,
                trabajador=self.cosechador,
                fecha=self.hoy,
                responsable=self.jefe,
            )
        r = self.client.get(self.url, dict(**self.persona, periodo="asistencia")).json()
        self.assertCountEqual([m["estado"] for m in r["marcas"]], ["P", "A"])
        self.assertFalse(RegistroCosecha.objects.exists())

    def entrega(self, **kw):
        return RegistroCosecha.objects.create(
            trabajador=self.cosechador,
            cuartel=self.c,
            tarifa=Tarifa.objects.create(nombre="Prueba", precio=300),
            **kw,
        )

    def test_ubicacion_y_fecha(self):
        for u in ("KG", "CAJA"):
            self.entrega(
                cantidad=2,
                unidad_aplicada=u,
                tarifa_aplicada=175,
                registrada_en=datetime(2026, 1, 1, 2, 59, tzinfo=timezone.utc),
            )
        self.cosechador.cuartel_asignado = None
        self.cosechador.save()
        for nivel, pk in [
            ("huerto", self.c.huerto_id),
            ("cuartel", self.c.pk),
            ("personal", self.cosechador.pk),
        ]:
            filas = self.client.get(self.url, dict(nivel=nivel, id=pk, fin="2025-12-31")).json()["filas"]
            self.assertCountEqual([f["unidad"] for f in filas], ["KG", "CAJA"])
            self.assertTrue(all(f["fecha"] == "2025-12-31" for f in filas))
            if nivel == "personal":
                self.assertTrue(all(float(f["monto"]) == 350 for f in filas))

    def test_colectiva(self):
        import uuid

        j = JornadaCuadrilla.objects.create(id=uuid.uuid4(), cuadrilla=self.cuadrilla, fecha=self.hoy)
        self.entrega(cantidad=1, unidad_aplicada="CAPACHO", tarifa_aplicada=0, jornada_cuadrilla=j)
        BinCuadrilla.objects.create(jornada=j, planillera=self.usuario, tarifa_aplicada=601)
        filas = self.client.get(self.url).json()["filas"]
        self.assertCountEqual([f["unidad"] for f in filas], ["CAPACHO", "BIN_GRUPO"])
        personal = self.client.get(self.url, self.persona).json()["filas"]
        self.assertEqual(len(personal), 1)
        self.assertEqual(personal[0]["reparto"], 601)
        self.assertIsNone(personal[0]["monto"])

    def test_mes_bisiesto_y_rango(self):
        mes = self.client.get(self.url, dict(periodo="mes", fin="2024-02-03")).json()
        self.assertEqual((mes["inicio"], mes["fin"]), ("2024-02-01", "2024-02-29"))
        rango = dict(periodo="rango", inicio="2024-01-01", fin="2024-12-31")
        self.assertEqual(self.client.get(self.url, rango).status_code, 200)
        rango["fin"] = "2025-01-01"
        self.assertEqual(self.client.get(self.url, rango).status_code, 400)

    def test_reparto_una_vez_por_participante(self):
        import uuid

        from ..servicios_cuadrillas import resumen_jornada

        j = JornadaCuadrilla.objects.create(id=uuid.uuid4(), cuadrilla=self.cuadrilla, fecha=self.hoy)
        tarifa = Tarifa.objects.create(nombre="Colectiva", precio=601)
        for t in [self.cosechador, self.otro, self.cosechador]:
            RegistroCosecha.objects.create(
                trabajador=t,
                cuartel=self.c,
                tarifa=tarifa,
                cantidad=1,
                unidad_aplicada="CAPACHO",
                tarifa_aplicada=0,
                jornada_cuadrilla=j,
            )
        BinCuadrilla.objects.create(jornada=j, planillera=self.usuario, tarifa_aplicada=601)
        total = 0
        for parte in resumen_jornada(j)["reparto"]:
            params = dict(nivel="personal", id=parte["trabajador_id"])
            filas = self.client.get(self.url, params).json()["filas"]
            self.assertEqual([f["reparto"] for f in filas if f["participacion"]], [parte["monto"]])
            total += sum(f["reparto"] or 0 for f in filas)
        self.assertEqual(total, 601)

    def test_informacion_parcial_no_es_cero(self):
        r = self.entrega(cantidad=1, unidad_aplicada="KG", tarifa_aplicada=999)
        RegistroCosecha.objects.filter(pk=r.pk).update(unidad_aplicada=None)
        self.entrega(cantidad=2, unidad_aplicada="CAJA", tarifa_aplicada=125)
        datos = self.client.get(self.url, self.persona).json()
        self.assertEqual(datos["incompletas_por_dia"], {str(self.hoy): ["*"]})
        self.assertEqual(
            datos["ganancias"][str(self.hoy)], dict(confirmada="250", provisional=None, parcial=True)
        )

    def test_ganancia_mixta_del_dia(self):
        import uuid

        j = JornadaCuadrilla.objects.create(id=uuid.uuid4(), cuadrilla=self.cuadrilla, fecha=self.hoy)
        for _ in range(2):
            self.entrega(cantidad=1, unidad_aplicada="CAPACHO", tarifa_aplicada=0, jornada_cuadrilla=j)
        BinCuadrilla.objects.create(jornada=j, planillera=self.usuario, tarifa_aplicada=601)
        self.entrega(cantidad=2.75, unidad_aplicada="KG", tarifa_aplicada=200)
        d = self.client.get(self.url, self.persona).json()["ganancias"][str(self.hoy)]
        self.assertEqual(d, dict(confirmada="550", provisional="601", parcial=False))
        self.assertNotIn("ganancias", self.client.get(self.url).json())
