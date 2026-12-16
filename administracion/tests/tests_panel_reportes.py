from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ..models import ActividadAdministrativa, Trabajador
from . import tests_jefe_cuadrilla, tests_trazabilidad


@override_settings(
    COSECHA_REPORTES_ACTIVOS=True,
    REPORTES_PDF_ACTIVOS=True,
    PANEL_REPORTES_ACTIVO=True,
    COSECHA_TRAZABILIDAD_ACTIVA=True,
)
class PanelTests(TransactionTestCase):
    def setUp(self):
        tests_jefe_cuadrilla.JefeCuadrillaTests.setUp(self)
        self.hoy = timezone.localdate()
        self.panel = reverse("panel_reportes")
        self.resultados = reverse("resultados_reportes")
        self.pdf = reverse("documento_pdf")
        self.fechas = dict(desde=self.hoy, hasta=self.hoy)
        self.filtros = dict(self.fechas, cuadrilla=self.cuadrilla.pk)

    @override_settings(COSECHA_INTERVALO_SEGUNDOS=0)
    def test_tarifas_historicas_en_actividad_consulta_y_pdf(self):
        from pymongo.collection import Collection
        from ..models import Asistencia, Cuadrilla, Cuartel, RegistroCosecha
        from .lectura_pdf import texto_pdf

        self.cuadrilla.modalidad_pago = 'INDIVIDUAL'
        self.cuadrilla.save()
        self.huerto.tipo_unidad = 'CAPACHO'
        for precio in (1200, 1500):
            self.huerto.tarifa_pago = precio
            self.huerto.save()
            tests_jefe_cuadrilla.JefeCuadrillaTests.entrega(self)
        Asistencia.objects.create(trabajador=self.cosechador, cuadrilla=self.cuadrilla,
                                  responsable=self.jefe, fecha=self.hoy, estado='P')
        self.client.force_login(self.cosechador.usuario)
        with patch.object(Collection, 'aggregate', autospec=True, side_effect=Collection.aggregate) as actividad:
            contexto = self.client.get(reverse('historial_temporero')).context
        dia = contexto['historial']
        self.assertEqual(dia['confirmada'], 2700)
        self.assertEqual(dia['produccion'], [{'unidad': 'CAPACHO', 'cantidad': 2}])
        self.assertIn(self.hoy, contexto['calendario']['dias_actividad'])
        params = dict(self.fechas, modalidad='detallado')
        with patch.object(Collection, 'aggregate', autospec=True, side_effect=Collection.aggregate) as consulta:
            datos = self.client.get(self.resultados, params).json()
        self.assertEqual(dict(datos['cifras'])['Ganancias confirmadas'], '$2.700')
        pdf = self.client.get(self.pdf, params, HTTP_X_CONSULTA=datos['firma'])
        texto = texto_pdf(pdf.content)
        for valor in ('Presente', '1.200', '1.500', '2.700'):
            self.assertIn(valor, texto)
        tablas = [llamada.args[0].name for llamada in actividad.call_args_list]
        self.assertEqual(tablas.count(RegistroCosecha._meta.db_table), 1)
        tablas = [llamada.args[0].name for llamada in consulta.call_args_list]
        self.assertNotIn(Cuartel._meta.db_table, tablas)
        self.assertEqual(tablas.count(Cuadrilla._meta.db_table), 1)

    def test_roles(self):
        with override_settings(PANEL_REPORTES_ACTIVO=False):
            for ruta in (self.panel, self.resultados):
                self.assertEqual(self.client.get(ruta).status_code, 404)
        rr = User.objects.create_user(username="rr")
        Trabajador.objects.create(usuario=rr, rut="77777777-7", cargo="Recursos Humanos")
        self.client.force_login(rr)
        for ruta in (self.panel, self.resultados, self.pdf):
            self.assertEqual(self.client.get(ruta, self.fechas).status_code, 403)
        self.client.force_login(self.otro_jefe)
        self.assertEqual(self.client.get(self.resultados, self.filtros).status_code, 404)
        self.client.force_login(self.cosechador.usuario)
        self.assertEqual(self.client.get(self.resultados, self.filtros).status_code, 400)
        self.assertNotContains(self.client.get(self.panel), 'id="cuadrilla"')
        for actor in (self.admin, self.usuario, self.jefe, self.cosechador.usuario):
            self.client.force_login(actor)
            self.assertContains(self.client.get(self.panel), "Consultar resultados")
            for modo in ("resumido", "detallado"):
                params = self.fechas if actor == self.cosechador.usuario else self.filtros
                r = self.client.get(self.resultados, dict(params, modalidad=modo))
                self.assertEqual(r.status_code, 200)
                self.assertIn("no-store", r["Cache-Control"])
                if actor in (self.usuario, self.jefe):
                    for dato in ("$", "Ganancias", "Tarifa", "Observación"):
                        self.assertNotIn(dato, str(r.json()))

    def test_limites(self):
        self.client.force_login(self.admin)
        for cambios in (
            dict(desde=self.hoy - timedelta(days=31)),
            dict(hasta=self.hoy + timedelta(days=1)),
            dict(hasta=self.hoy - timedelta(days=1)),
            dict(modalidad="detallado"),
            dict(cuadrilla="abc"),
            dict(monto=10),
            dict(desde=[self.hoy, self.hoy]),
        ):
            self.assertEqual(
                self.client.get(self.resultados, dict(self.fechas, **cambios)).status_code, 400
            )
        for filtro in (
            {},
            {"predio": self.huerto.predio_id},
            {"huerto": self.huerto.pk},
            {"cuartel": self.cuadrilla.cuartel_id},
        ):
            r = self.client.get(
                self.resultados, dict(filtro, desde=self.hoy - timedelta(days=30), hasta=self.hoy)
            )
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["vacio"])

    @override_settings(ACTIVIDAD_ADMIN_ACTIVA=True)
    def test_vigencia(self):
        self.client.force_login(self.admin)
        with patch("administracion.pdf_roles.componer", side_effect=AssertionError):
            resultado = self.client.get(self.resultados, self.filtros).json()
        cab = dict(HTTP_X_CONSULTA=resultado["firma"])
        for tipo in ("vista", "descarga"):
            r = self.client.get(self.pdf, self.filtros, HTTP_X_DOCUMENTO=tipo, **cab)
            self.assertEqual(r.status_code, 200)
            self.assertTrue(b"".join(r).startswith(b"%PDF"))
            self.assertIn("no-store", r["Cache-Control"])
            self.assertIn("inline" if tipo == "vista" else "attachment", r["Content-Disposition"])
        acciones = ActividadAdministrativa.objects.filter(modulo="reportes").values_list(
            "accion", flat=True
        )
        self.assertCountEqual(acciones, ["consultar"] + ["solicitar", "generar", "respuesta"] * 2)
        tests_trazabilidad.CompatibilidadCierreTests.aporte(self)
        self.assertEqual(self.client.get(self.pdf, self.filtros, **cab).status_code, 409)
