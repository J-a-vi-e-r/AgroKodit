import uuid
from datetime import datetime, timezone
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.test import TransactionTestCase, override_settings
from django.urls import reverse

from .. import actividad
from ..models import ActividadAdministrativa as Evento
from ..models import Predio, Trabajador
from .apoyo_administrador import administrador_ficticio


@override_settings(ACTIVIDAD_ADMIN_ACTIVA=True)
class ActividadTests(TransactionTestCase):
    def setUp(self):
        self.admin = administrador_ficticio(User.objects.create_user(username="admin-prueba"))
        self.client.force_login(self.admin)
        self.url = reverse("actividad")

    def test_permisos_y_bandera(self):
        with override_settings(ACTIVIDAD_ADMIN_ACTIVA=False):
            antes = Evento.objects.count()
            actividad.registrar(self.admin, "sesiones", "inicio", self.admin.pk)
            self.assertEqual(Evento.objects.count(), antes)
            self.assertEqual(self.client.get(self.url).status_code, 404)
        respuesta = self.client.get(self.url)
        self.assertContains(respuesta, "Registro de actividad")
        self.assertIn("no-store", respuesta["Cache-Control"])
        self.assertEqual(self.client.post(self.url).status_code, 405)
        for cargo in ["Planillera/o", "Temporero/a", "Jefe/a de Cuadrilla", "Recursos Humanos"]:
            cuenta = User.objects.create_user(username=cargo)
            Trabajador.objects.create(usuario=cuenta, rut=cargo[:6], cargo=cargo)
            self.client.force_login(cuenta)
            self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_rollback_y_reenvio(self):
        from django.db import connection, transaction

        atomic = transaction.atomic
        if connection.vendor == "mongodb":
            from django_mongodb_backend.transaction import atomic
        clave = uuid.uuid4()
        with self.assertRaises(RuntimeError), atomic():
            actividad.registrar(self.admin, "jornadas", "cierre", clave)
            raise RuntimeError("abortar")
        self.assertFalse(Evento.objects.filter(accion="cierre").exists())
        for _ in range(2):
            actividad.registrar(self.admin, "jornadas", "cierre", clave)
        self.assertEqual(Evento.objects.filter(accion="cierre").count(), 1)

    def test_fallo_posterior_no_revierte_predio(self):
        with (
            self.assertLogs("administracion.actividad", level="ERROR") as logs,
            patch.object(Evento, "save", side_effect=DatabaseError("secreto que no debe registrarse")),
        ):
            self.client.post(reverse("crear_predio"), {"nombre": "Prueba", "ubicacion": "Sur"})
        self.assertEqual(Predio.objects.filter(nombre="Prueba").count(), 1)
        self.assertNotIn("secreto", str(logs.output))
        self.assertFalse(Evento.objects.filter(modulo="predios").exists())

    def test_cargo_asignacion_y_rol_historico(self):
        from ..models import Cuartel, Huerto
        from ..personal import editar_personal, establecer_estado

        p = Predio.objects.create(nombre="Sur", ubicacion="Centro")
        h = Huerto.objects.create(nombre="Manzanos", predio=p)
        c = Cuartel.objects.create(huerto=h, nombre="Sur", hectareas=2)
        rr = User.objects.create_user(username="gestion")
        responsable = Trabajador.objects.create(usuario=rr, rut="11111111-1", cargo="Recursos Humanos")
        t = Trabajador.objects.create(
            usuario=User.objects.create_user(username="persona"), rut="22222222-2", cargo="Temporero/a"
        )
        for _ in range(2):
            editar_personal(
                usuario=rr,
                trabajador=t,
                datos=dict(
                    cargo="Planillera/o", predio_id=str(p.pk), huerto_id=str(h.pk), cuartel_id=str(c.pk)
                ),
            )
            t.refresh_from_db()
        establecer_estado(usuario=rr, trabajador=t, activo=False)
        responsable.cargo = "Temporero/a"
        responsable.save()
        eventos = Evento.objects.filter(responsable=str(rr.pk))
        self.assertCountEqual(
            eventos.values_list("accion", flat=True), ["cargo", "asignar", "desactivar"]
        )
        for evento in eventos:
            self.assertEqual(evento.rol, "Recursos Humanos")
            self.assertEqual(evento.entidad, str(t.usuario_id))
            self.assertNotIn(t.rut, str(vars(evento)))

    def test_intervalo_chile(self):
        Evento.objects.filter(accion="inicio").update(
            fecha=datetime(2026, 1, 1, 2, 59, tzinfo=timezone.utc)
        )
        r = self.client.get(self.url, {"desde": "2025-12-31", "hasta": "2025-12-31"})
        self.assertEqual(r.context["pagina"].paginator.count, 1)
        self.assertEqual(
            self.client.get(self.url, {"desde": "2026-01-01"}).context["pagina"].paginator.count, 0
        )
        self.assertEqual(self.client.get(self.url, {"desde": "2026-02-30"}).status_code, 400)

    def test_invitacion_y_consumo(self):
        from ..autorregistro import registrar
        from ..invitaciones import emitir_invitacion
        from .tests_autorregistro import CONFIGURACION, datos

        with override_settings(**CONFIGURACION):
            invitacion, codigo = emitir_invitacion(usuario=self.admin, rut="12345678-5")
            registrar(datos(codigo))
            with self.assertRaises(ValidationError):
                registrar(datos(codigo))
        eventos = Evento.objects.filter(modulo="invitaciones")
        self.assertCountEqual(eventos.values_list("accion", flat=True), ["emitir", "consumir"])
        for fila in eventos:
            self.assertEqual(fila.entidad, str(invitacion.pk))
            for secreto in [codigo, invitacion.codigo_hash, invitacion.rut, datos(codigo)["password1"]]:
                self.assertNotIn(secreto, str(vars(fila)))

    def test_reintento_de_escritura_y_acuse_perdido(self):
        original = Evento.save
        for confirmado in (False, True):
            llamadas = []

            def intermitente(fila, **kwargs):
                llamadas.append(fila.pk)
                if len(llamadas) == 1:
                    if confirmado:
                        original(fila, **kwargs)
                    raise DatabaseError("error de prueba")
                return original(fila, **kwargs)

            with patch.object(Evento, "save", intermitente):
                actividad.registrar(self.admin, "personal", "crear", uuid.uuid4())
            self.assertEqual(len(set(llamadas)), 1)
            self.assertEqual(Evento.objects.filter(pk=llamadas[0]).count(), 1)

    def test_tarifa_y_geografia(self):
        from ..models import Huerto

        p = Predio.objects.create(nombre="Fundo", ubicacion="Sur")
        h = Huerto.objects.create(nombre="Huerto", predio=p)
        for monto in (-1, 700, 700):
            self.client.post(
                reverse("inicio"),
                dict(
                    actualizar_tarifa="1",
                    huerto_id=str(h.pk),
                    tipo_unidad="CAPACHO",
                    tarifa_pago=str(monto),
                ),
            )
        self.assertEqual(Evento.objects.filter(modulo="tarifas").count(), 1)
        self.client.post(reverse("eliminar_predio", args=[p.pk]))
        self.assertFalse(Evento.objects.filter(accion="eliminar").exists())
        self.client.post(reverse("editar_predio", args=[p.pk]), dict(nombre="Fundo 2", ubicacion="Sur"))
        self.assertEqual(Evento.objects.get(accion="editar").entidad, str(p.pk))

    def test_cuadrilla_y_asignacion_repetidas(self):
        from .tests_asignaciones_rrhh import AsignacionesRRHHTests
        from .tests_gestion_cuadrillas import GestionCuadrillasTests

        AsignacionesRRHHTests.setUp(self)
        for _ in range(2):
            self.client.post(self.asignar, self.datos)
        fila = Evento.objects.get(modulo="personal", accion="asignar")
        self.assertEqual(fila.entidad, str(self.pendiente.usuario_id))
        self.assertEqual(fila.rol, "Recursos Humanos")
        self.client.force_login(self.admin)
        datos = GestionCuadrillasTests.datos(self, operacion_uuid=str(uuid.uuid4()))
        for _ in range(2):
            self.client.post(reverse("cuadrillas"), datos)
        self.assertEqual(Evento.objects.filter(modulo="cuadrillas", accion="crear").count(), 1)
        datos["nombre"] = "Cuadrilla editada"
        for _ in range(2):
            self.client.post(reverse("editar_cuadrilla", args=[datos["operacion_uuid"]]), datos)
        self.assertEqual(Evento.objects.filter(modulo="cuadrillas", accion="editar").count(), 1)

    @override_settings(REPORTES_PDF_ACTIVOS=False)
    def test_cierre_y_pdf(self):
        self._comprobar_cierre("administracion.reportes_jornada.generar_pdf")

    @override_settings(REPORTES_PDF_ACTIVOS=True)
    def test_cierre_y_pdf_por_rol(self):
        self._comprobar_cierre("administracion.pdf_roles.componer")

    @override_settings(COSECHA_REPORTES_ACTIVOS=True, COSECHA_INTERVALO_SEGUNDOS=0)
    def _comprobar_cierre(self, generador):
        from .tests_reportes_jornada import ReportesJornadaTests

        ReportesJornadaTests.setUp(self)
        url = reverse("finalizar_jornada_reporte", args=[self.jornada.pk])
        datos = dict(
            revision=ReportesJornadaTests.revision(self),
            confirmar="on",
            otros_dispositivos="on",
            pendientes_dispositivo=0,
        )
        for _ in range(2):
            self.assertEqual(self.client.post(url, datos).status_code, 200)
        self.assertEqual(Evento.objects.get(accion="cierre").responsable, str(self.responsable.pk))
        self.assertEqual(Evento.objects.filter(accion="validar_pdf").count(), 1)
        self.client.force_login(self.admin)
        pdf = reverse("reporte_jornada_pdf", args=[self.jornada.pk])
        with (
            patch(generador, side_effect=RuntimeError),
            self.assertLogs("administracion.reportes_views", level="ERROR"),
        ):
            self.assertEqual(self.client.get(pdf).status_code, 503)
        self.assertFalse(Evento.objects.filter(accion="generar").exists())
        respuesta = self.client.get(pdf)
        self.assertEqual(Evento.objects.filter(accion="solicitar").count(), 2)
        self.assertEqual(Evento.objects.get(accion="generar").responsable, str(self.admin.pk))
        self.assertFalse(Evento.objects.filter(accion="respuesta").exists())
        self.assertTrue(b"".join(respuesta).startswith(b"%PDF"))
        list(respuesta)
        self.assertEqual(Evento.objects.filter(accion="respuesta").count(), 1)

    def test_paginacion_filtros_y_fallo(self):
        for _ in range(26):
            actividad.registrar(self.admin, "predios", "crear", uuid.uuid4())
        params = dict(modulo="predios", accion="crear", responsable=str(self.admin.pk))
        primera = self.client.get(self.url, params)
        self.assertEqual(len(primera.context["pagina"]), 25)
        self.assertContains(primera, "pagina=2")
        segunda = self.client.get(self.url, dict(params, pagina=2))
        self.assertEqual(len(segunda.context["pagina"]), 1)
        with patch.object(Evento.objects, "filter", side_effect=DatabaseError("sin conexión")):
            self.assertContains(self.client.get(self.url), "Reintentar", status_code=503)

    def test_alta_manual_repetida_y_salida(self):
        from ..personal import registrar_personal
        from .tests_recursos_humanos import RecursosHumanosTests

        RecursosHumanosTests.setUp(self)
        datos = RecursosHumanosTests.alta(self)
        trabajador = registrar_personal(usuario=self.rrhh, datos=datos)
        with self.assertRaises(ValidationError):
            registrar_personal(usuario=self.rrhh, datos=datos)
        evento = Evento.objects.get(modulo="personal", accion="crear")
        self.assertEqual(evento.entidad, str(trabajador.usuario_id))
        self.assertEqual(evento.rol, "Recursos Humanos")
        self.client.logout()
        self.assertEqual(
            Evento.objects.filter(accion="salida", responsable=str(self.rrhh.pk)).count(), 1
        )
