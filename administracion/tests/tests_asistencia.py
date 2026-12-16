from datetime import timedelta
from unittest.mock import patch

from django.db import DatabaseError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from ..models import JornadaCuadrilla, MiembroCuadrilla
from ..servicios_cuadrillas import obtener_jornada


class AsistenciaTests(TestCase):
    def setUp(self):
        from .tests_jefe_cuadrilla import JefeCuadrillaTests

        JefeCuadrillaTests.setUp(self)
        self.url = reverse("asistencia_jefe", args=[self.cuadrilla.pk])
        self.hoy = timezone.localdate()
        self.fecha = self.hoy.isoformat()

    def test_correcciones_del_mismo_estado_en_un_lote(self):
        from pymongo.collection import Collection
        from ..models import Asistencia

        self.assertEqual(self.client.post(self.url, self.formulario()).status_code, 302)
        datos = self.formulario()
        datos.update(dict.fromkeys(self.campos, "A"))
        with patch.object(Collection, "update_many", autospec=True, side_effect=Collection.update_many) as cambios:
            self.assertEqual(self.client.post(self.url, datos).status_code, 302)
        self.assertEqual(Asistencia.objects.filter(estado="A", responsable=self.jefe).count(), 2)
        self.assertEqual(cambios.call_count, 1)

    def formulario(self):
        contexto = self.client.get(self.url).context
        self.campos = [fila["campo"] for fila in contexto["filas"] if fila["editable"]]
        return {"fecha": self.fecha, "version": contexto["version"], **dict.fromkeys(self.campos, "P")}

    def test_parcial_completo_correccion_y_reenvio(self):
        from ..models import Asistencia

        datos = self.formulario()
        self.assertEqual(len(self.campos), 2)
        self.assertEqual(self.client.get(self.url).context["conteo"]["pendientes"], 2)
        datos[self.campos[1]] = ""
        for _ in range(2):
            self.assertEqual(self.client.post(self.url, datos).status_code, 302)
        self.assertEqual(Asistencia.objects.get().responsable_id, self.jefe.pk)
        self.assertFalse(JornadaCuadrilla.objects.exists())
        datos = self.formulario()
        datos[self.campos[0]] = "A"
        self.assertEqual(self.client.post(self.url, datos).status_code, 302)
        self.assertEqual(Asistencia.objects.count(), 2)
        self.assertEqual(
            self.client.get(self.url).context["conteo"],
            dict(total=2, presentes=1, ausentes=1, pendientes=0),
        )

    def test_ajenos_manipulacion_y_csrf(self):
        from ..models import Asistencia

        datos = self.formulario()
        for cambio in [{"m_falsa": "P"}, {self.campos[1]: "X"}, {self.campos[0]: ["P", "A"]}]:
            self.assertEqual(self.client.post(self.url, {**datos, **cambio}).status_code, 400)
        cli = Client(enforce_csrf_checks=True)
        cli.force_login(self.jefe)
        self.assertEqual(cli.post(self.url, datos).status_code, 403)
        for usuario, codigo in [(self.otro_jefe, 404), (self.admin, 403), (self.usuario, 403)]:
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(self.url).status_code, codigo)
            self.assertEqual(self.client.post(self.url, datos).status_code, codigo)
        self.assertFalse(Asistencia.objects.exists())

    def test_fechas_e_historia_sin_membresia_actual(self):
        from ..models import Asistencia

        datos = self.formulario()
        futuro = (self.hoy + timedelta(days=1)).isoformat()
        self.assertEqual(self.client.get(self.url, {"fecha": futuro}).status_code, 400)
        for fecha in [futuro, "ayer", (self.hoy - timedelta(days=1)).isoformat()]:
            self.assertEqual(self.client.post(self.url, dict(datos, fecha=fecha)).status_code, 400)
        self.assertFalse(Asistencia.objects.exists())
        self.client.post(self.url, datos)
        MiembroCuadrilla.objects.all().delete()
        with patch("django.utils.timezone.localdate", return_value=self.hoy + timedelta(days=1)):
            r = self.client.get(self.url, {"fecha": self.fecha})
            self.assertEqual(r.context["conteo"]["presentes"], 2)
            self.assertNotContains(r, "Guardar asistencia")
            self.assertEqual(self.client.post(self.url, datos).status_code, 400)

    def test_conflicto_y_cierre(self):
        from ..models import Asistencia

        datos = self.formulario()
        self.client.post(self.url, datos)
        datos[self.campos[0]] = "A"
        self.assertEqual(self.client.post(self.url, datos).status_code, 409)
        vigente = self.formulario()
        vigente[self.campos[0]] = "A"
        jornada = obtener_jornada(self.cuadrilla, crear=True)
        jornada.cerrada_en = timezone.now()
        jornada.save()
        self.assertEqual(self.client.post(self.url, vigente).status_code, 409)
        self.assertEqual(Asistencia.objects.filter(estado="P").count(), 2)

    def test_retiro_y_fallo_antes_de_confirmar(self):
        from ..models import Asistencia

        datos = self.formulario()
        with patch.object(Asistencia.objects, "bulk_create", side_effect=DatabaseError):
            self.assertEqual(self.client.post(self.url, datos).status_code, 503)
        self.assertFalse(Asistencia.objects.exists())
        MiembroCuadrilla.objects.filter(trabajador=self.otro).delete()
        self.assertEqual(self.client.post(self.url, datos).status_code, 400)
        self.assertFalse(Asistencia.objects.exists())

    def test_rollback_despues_de_cambiar_una_marca(self):
        from ..models import Asistencia

        datos = self.formulario()
        datos[self.campos[1]] = ""
        self.assertEqual(self.client.post(self.url, datos).status_code, 302)
        datos = self.formulario()
        datos[self.campos[0]] = "A"
        with patch.object(Asistencia.objects, "bulk_create", side_effect=DatabaseError):
            self.assertEqual(self.client.post(self.url, datos).status_code, 503)
        self.assertEqual(Asistencia.objects.get().estado, "P")
        self.assertEqual(self.client.post(self.url, datos).status_code, 302)
        self.assertEqual(Asistencia.objects.count(), 2)

    def test_produccion_y_cierre_con_ausencia(self):
        import uuid

        from ..models import Asistencia
        from ..services import registrar_cosecha
        from ..servicios_cuadrillas import (
            cerrar_jornada,
            registrar_bin,
            resumen_jornada,
        )

        datos = self.formulario()
        self.assertEqual(self.client.post(self.url, datos).status_code, 302)
        for t in (self.cosechador, self.otro):
            registrar_cosecha(
                usuario=self.usuario, trabajador_rut=t.pk, cantidad=1, entrega_uuid=uuid.uuid4()
            )
        registrar_bin(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, entrega_uuid=uuid.uuid4())
        jornada = obtener_jornada(self.cuadrilla)
        antes = resumen_jornada(jornada)["reparto"]
        datos = self.formulario()
        datos[self.campos[0]] = "A"
        self.assertEqual(self.client.post(self.url, datos).status_code, 302)
        self.assertContains(self.client.get(self.url), "Ausente con producción")
        final = cerrar_jornada(usuario=self.jefe, cuadrilla_id=self.cuadrilla.pk, confirmado=True)
        self.assertEqual(resumen_jornada(final)["reparto"], antes)
        self.assertEqual(Asistencia.objects.filter(estado="A").count(), 1)
        self.assertNotContains(self.client.get(self.url), "Guardar asistencia")

    def test_inactivo_y_cambio_de_cuartel(self):
        from ..models import Asistencia

        datos = self.formulario()
        self.otro.usuario.is_active = False
        self.otro.usuario.save()
        self.assertEqual(self.client.post(self.url, datos).status_code, 400)
        self.assertEqual(self.client.get(self.url).context["conteo"]["total"], 1)
        self.cosechador.cuartel_asignado = None
        self.cosechador.save()
        self.assertNotContains(self.client.get(self.url), "Guardar asistencia")
        self.assertFalse(Asistencia.objects.exists())

    def test_corregir_a_pendiente_y_resumen(self):
        from ..models import Asistencia

        datos = self.formulario()
        self.client.post(self.url, datos)
        datos = self.formulario()
        datos[self.campos[0]] = ""
        self.assertEqual(self.client.post(self.url, datos).status_code, 302)
        panel = self.client.get(reverse("jefe_cuadrilla"))
        self.assertEqual(panel.context["asistencia"]["conteo"]["pendientes"], 1)
        self.assertEqual(
            panel.context["asistencia"]["conteo"], self.client.get(self.url).context["conteo"]
        )
        self.assertEqual(Asistencia.objects.count(), 2)
