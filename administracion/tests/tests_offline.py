"""Regresión de operaciones sin conexión con datos ficticios."""

import json
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.core import signing
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from ..models import RegistroCosecha
from ..services import identificador_offline
from . import CLAVE_PRUEBA, tests_planillera


@override_settings(COSECHA_INTERVALO_SEGUNDOS=30)
class OfflineTests(TestCase):
    def setUp(self):
        tests_planillera.PlanilleraTests.setUp(self)
        self.huerto.tipo_unidad = "CAPACHO"
        self.huerto.save()
        self.client.force_login(self.usuario)
        self.ahora = timezone.now().replace(microsecond=123000) - timedelta(hours=1)
        with patch("administracion.offline_views.timezone.now", return_value=self.ahora):
            self.paquete = self.client.post("/planillera/offline/preparar/").json()
        self.entrega = {
            "firma": self.paquete["firma"],
            "qr": str(self.cosechador.qr_uuid),
            "uuid": str(uuid.uuid4()),
            "cantidad": 1,
            "fecha": (self.ahora + timedelta(minutes=1)).isoformat(),
        }

    def enviar(self, **cambios):
        return self.client.post(
            "/planillera/offline/sincronizar/",
            json.dumps(dict(self.entrega, **cambios)),
            content_type="application/json",
        )

    def test_datos_minimos_firmados_sin_rut_nombres_ni_credenciales(self):
        texto = json.dumps(self.paquete)
        for prohibido in (self.cosechador.pk, self.usuario.username, "password", "csrf"):
            self.assertNotIn(prohibido, texto)
        self.assertEqual(self.paquete["jornada"]["trabajadores"][0]["nombre"], "Cosechador de prueba")
        self.assertEqual(self.paquete["jornada"]["trabajadores"][0]["huerto"], "Huerto ficticio")
        self.assertNotIn("tarifa", texto)
        self.assertEqual(
            signing.loads(self.paquete["firma"], salt="agrokodit.jornada.v1"), self.paquete["jornada"]
        )
        self.assertTrue(self.paquete["jornada"]["trabajadores"][0]["control"])
        self.assertEqual(len(self.paquete["jornada"]["trabajadores"]), 1)

    def test_busqueda_offline_descarga_huella_por_jornada_sin_rut_completo(self):
        import hashlib

        from ..qr_views import clave_rut_busqueda

        jornada = self.paquete["jornada"]
        fila = jornada["trabajadores"][0]
        esperado = hashlib.sha256(
            (jornada["busqueda_sal"] + ":" + clave_rut_busqueda(self.cosechador.pk)).encode()
        ).hexdigest()
        self.assertEqual(fila["rut_busqueda"], esperado)
        self.assertNotIn(self.cosechador.pk, json.dumps(self.paquete))
        otra = self.client.post("/planillera/offline/preparar/").json()["jornada"]
        self.assertNotEqual(jornada["busqueda_sal"], otra["busqueda_sal"])

    def test_catalogo_contiene_alcance_explicito_sin_ampliar_asignaciones(self):
        jornada = self.paquete["jornada"]
        self.assertEqual(jornada["regla_autorizacion"], 2)
        self.assertEqual(
            jornada["cuarteles_autorizados"],
            [identificador_offline(self.cosechador.cuartel_asignado_id)],
        )
        self.perfil.cuartel_asignado = None
        self.perfil.save()
        descargado = self.client.post("/planillera/offline/preparar/").json()["jornada"]
        self.assertEqual(descargado["trabajadores"], [])
        self.assertEqual(descargado["cuarteles_autorizados"], [])
        self.cosechador.refresh_from_db()
        self.assertEqual(
            identificador_offline(self.cosechador.cuartel_asignado_id),
            jornada["cuarteles_autorizados"][0],
        )

    def test_pendiente_antes_autorizado_no_se_guarda_si_se_revoca_el_cuartel(self):
        self.perfil.cuartel_asignado = None
        self.perfil.save()
        uuid_original = self.entrega["uuid"]
        firma_original = self.entrega["firma"]
        respuesta = self.enviar()
        self.assertEqual(respuesta.status_code, 409)
        self.assertTrue(respuesta.json()["conflicto"])
        self.assertIsNone(respuesta.json()["actual"])
        self.assertEqual((self.entrega["uuid"], self.entrega["firma"]), (uuid_original, firma_original))
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_firma_antigua_no_evade_permisos_y_uuid_confirmado_no_duplica(self):
        antigua = dict(self.paquete["jornada"])
        antigua.pop("regla_autorizacion")
        antigua.pop("cuarteles_autorizados")
        firma = signing.dumps(antigua, salt="agrokodit.jornada.v1", compress=True)
        self.assertEqual(self.enviar(firma=firma).status_code, 200)
        original = RegistroCosecha.objects.get().entrega_uuid
        self.perfil.cuartel_asignado = None
        self.perfil.save()
        self.assertEqual(self.enviar(firma=firma).status_code, 200)
        self.assertEqual(RegistroCosecha.objects.get().entrega_uuid, original)
        nueva = self.enviar(
            firma=firma, uuid=str(uuid.uuid4()), fecha=(self.ahora + timedelta(minutes=3)).isoformat()
        )
        self.assertEqual(nueva.status_code, 409)
        self.assertEqual(RegistroCosecha.objects.count(), 1)

    def test_registro_hora_original_tarifa_y_reintento_sin_duplicar(self):
        primero = self.enviar()
        self.assertEqual(primero.status_code, 200)
        self.assertTrue(primero.json()["creado"])
        registro = RegistroCosecha.objects.get()
        self.assertEqual(registro.registrada_en.isoformat(), self.entrega["fecha"])
        self.assertEqual(
            (registro.unidad_aplicada, registro.tarifa_aplicada, registro.cantidad), ("CAPACHO", 500, 1)
        )
        self.huerto.tarifa_pago = 700
        self.huerto.save()
        repetido = self.enviar()
        self.assertEqual(repetido.status_code, 200)
        self.assertFalse(repetido.json()["creado"])
        self.assertEqual(RegistroCosecha.objects.count(), 1)

    def test_sesion_expirada_no_es_confirmacion_y_puede_reintentar_despues(self):
        self.client.logout()
        self.assertEqual(self.enviar().status_code, 401)
        self.assertEqual(RegistroCosecha.objects.count(), 0)
        self.client.force_login(self.usuario)
        self.assertEqual(self.enviar().status_code, 200)

    def test_cambio_tarifa_no_escribe_ni_pierde_identificador(self):
        self.huerto.tarifa_pago = 700
        self.huerto.save()
        respuesta = self.enviar()
        self.assertEqual(respuesta.status_code, 409)
        self.assertNotIn("tarifa", respuesta.json()["actual"])
        self.assertNotIn("tarifa", respuesta.json()["anterior"])
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_cambio_cuartel_desactivacion_y_otra_planillera_no_escriben(self):
        self.cosechador.cuartel_asignado = None
        self.cosechador.save()
        self.assertEqual(self.enviar().status_code, 409)
        self.cosechador.usuario.is_active = False
        self.cosechador.usuario.save()
        self.assertEqual(self.enviar().status_code, 409)
        self.client.force_login(self.cosechador.usuario)
        self.assertEqual(self.enviar().status_code, 401)
        self.cosechador.usuario.is_active = True
        self.cosechador.usuario.save()
        self.client.force_login(self.cosechador.usuario)
        self.assertEqual(self.enviar().status_code, 403)
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_caducidad_no_impide_sincronizar_entrega_capturada_dentro_del_plazo(self):
        with patch(
            "administracion.offline_views.timezone.now", return_value=self.ahora + timedelta(days=3)
        ):
            self.assertEqual(self.enviar().status_code, 401)
            self.assertFalse(RegistroCosecha.objects.exists())
            self.client.force_login(self.usuario)
            self.assertEqual(self.enviar().status_code, 200)
            self.assertEqual(self.enviar().status_code, 200)
            self.assertEqual(RegistroCosecha.objects.count(), 1)
            self.assertEqual(
                self.enviar(
                    uuid=str(uuid.uuid4()), fecha=(self.ahora + timedelta(hours=25)).isoformat()
                ).status_code,
                409,
            )

    def test_firma_uuid_cantidad_y_fecha_invalidos_no_escriben(self):
        for cambios in (
            {"firma": "alterada"},
            {"cantidad": 2},
            {"cantidad": True},
            {"uuid": 123},
            {"fecha": "2026-01-01"},
            {"uuid": "invalido"},
            {"fecha": (self.ahora - timedelta(minutes=1)).isoformat()},
        ):
            with self.subTest(cambios=cambios):
                self.assertIn(self.enviar(**cambios).status_code, (400, 409))
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_intervalo_por_hora_captura_y_entregas_fuera_de_orden(self):
        self.assertEqual(self.enviar().status_code, 200)
        momento = self.ahora + timedelta(minutes=1)
        self.assertEqual(
            self.enviar(
                uuid=str(uuid.uuid4()), fecha=(momento + timedelta(seconds=29)).isoformat()
            ).status_code,
            409,
        )
        self.assertEqual(
            self.enviar(
                uuid=str(uuid.uuid4()), fecha=(momento + timedelta(seconds=60)).isoformat()
            ).status_code,
            200,
        )
        self.assertEqual(
            self.enviar(
                uuid=str(uuid.uuid4()), fecha=(momento + timedelta(seconds=30)).isoformat()
            ).status_code,
            200,
        )
        self.assertEqual(RegistroCosecha.objects.count(), 3)

    def test_uuid_no_se_reutiliza_para_cambiar_fecha(self):
        self.assertEqual(self.enviar().status_code, 200)
        self.assertEqual(
            self.enviar(fecha=(self.ahora + timedelta(minutes=3)).isoformat()).status_code, 409
        )
        self.assertEqual(RegistroCosecha.objects.count(), 1)

    def test_sincronizar_otro_dia_conserva_fecha_local_de_cosecha(self):
        captura = timezone.now() - timedelta(days=1)
        with patch(
            "administracion.offline_views.timezone.now", return_value=captura - timedelta(minutes=1)
        ):
            paquete = self.client.post("/planillera/offline/preparar/").json()
        self.assertEqual(self.enviar(firma=paquete["firma"], fecha=captura.isoformat()).status_code, 200)
        registro = RegistroCosecha.objects.get()
        self.assertEqual(registro.fecha, timezone.localdate(captura))
        self.assertEqual(
            registro.registrada_en, captura.replace(microsecond=captura.microsecond // 1000 * 1000)
        )
        self.assertFalse(self.enviar(firma=paquete["firma"], fecha=captura.isoformat()).json()["creado"])
        self.assertEqual(RegistroCosecha.objects.count(), 1)

    def test_csrf_en_preparacion_y_sincronizacion(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.usuario)
        for url in ("preparar", "sincronizar"):
            self.assertEqual(cliente.post("/planillera/offline/" + url + "/").status_code, 403)
        token = cliente.get("/planillera/offline/estado/").json()["csrf"]
        self.assertEqual(
            cliente.post("/planillera/offline/preparar/", HTTP_X_CSRFTOKEN=token).status_code, 200
        )

    def test_login_sin_recordar_no_autoriza_descarga_automatica(self):
        cliente = Client()
        cliente.post("/accounts/login/", {"username": self.usuario.username, "password": CLAVE_PRUEBA})
        datos = cliente.get("/planillera/offline/estado/").json()
        self.assertFalse(datos["preparar"])
        self.assertIs(datos["actualizar"], False)
        self.assertTrue(cliente.session.get_expire_at_browser_close())
        self.assertEqual(cliente.post("/planillera/offline/preparar/").status_code, 200)
        self.assertTrue(cliente.get("/planillera/offline/estado/").json()["actualizar"])

    def test_actualizar_no_extiende_plazo_offline_de_24_horas(self):
        cliente = Client()
        with patch("django.utils.timezone.now", return_value=self.ahora):
            cliente.post(
                "/accounts/login/",
                {"username": self.usuario.username, "password": CLAVE_PRUEBA, "mantener_sesion": "on"},
            )
        self.client = cliente
        limite = self.client.session["jornada_offline_hasta"]
        with patch(
            "administracion.offline_views.timezone.now", return_value=self.ahora + timedelta(hours=23)
        ):
            renovada = self.client.post("/planillera/offline/preparar/")
        self.assertEqual(renovada.status_code, 200)
        self.assertEqual(renovada.json()["jornada"]["hasta"], limite)
        with patch(
            "administracion.offline_views.timezone.now", return_value=self.ahora + timedelta(hours=25)
        ):
            vencida = self.client.post("/planillera/offline/preparar/")
        self.assertEqual(vencida.status_code, 401)
        self.assertFalse(RegistroCosecha.objects.exists())

    def preparar_cuadrilla_individual(self):
        from ..models import Cuadrilla, MiembroCuadrilla

        grupo = Cuadrilla.objects.create(nombre="Prueba offline", planillera=self.usuario,
                                        cuartel=self.cosechador.cuartel_asignado, modalidad_pago="INDIVIDUAL")
        MiembroCuadrilla.objects.create(trabajador=self.cosechador, cuadrilla=grupo)
        with patch("administracion.offline_views.timezone.now", return_value=self.ahora):
            self.entrega["firma"] = self.client.post("/planillera/offline/preparar/").json()["firma"]
        return grupo

    def test_envio_individual_evitar_lecturas_repetidas(self):
        from pymongo.collection import Collection
        from ..models import MiembroCuadrilla, Cuartel, Huerto

        self.preparar_cuadrilla_individual()
        with patch.object(Collection, "aggregate", autospec=True, side_effect=Collection.aggregate) as lecturas:
            self.assertEqual(self.enviar().status_code, 200)
        tablas = [llamada.args[0].name for llamada in lecturas.call_args_list]
        self.assertLessEqual(tablas.count(MiembroCuadrilla._meta.db_table), 3)
        for modelo in (Cuartel, Huerto):
            self.assertLessEqual(tablas.count(modelo._meta.db_table), 1)

    def test_cambio_tarifa_tras_reserva_no_reutiliza_precio_inicial(self):
        from contextlib import contextmanager
        from ..servicios_cuadrillas import reservar_jornada

        self.preparar_cuadrilla_individual()

        @contextmanager
        def cambiar_precio(jornada):
            with reservar_jornada(jornada):
                self.huerto.tarifa_pago += 100
                self.huerto.save(update_fields=["tarifa_pago"])
                yield

        with patch("administracion.servicios_cuadrillas.reservar_jornada", cambiar_precio):
            self.assertEqual(self.enviar().status_code, 409)
        self.assertFalse(RegistroCosecha.objects.exists())

    @override_settings(COSECHA_TRAZABILIDAD_ACTIVA=True, COSECHA_INTERVALO_SEGUNDOS=60)
    def test_fallo_de_confirmacion_revierte_y_permite_reintento_firmado(self):
        from ..models import JornadaCuadrilla, TrazabilidadCosecha

        self.preparar_cuadrilla_individual()
        with patch("administracion.trazabilidad.confirmar", side_effect=RuntimeError("ensayo")):
            self.assertEqual(self.enviar().status_code, 500)
        self.assertFalse(RegistroCosecha.objects.exists())
        self.assertFalse(TrazabilidadCosecha.objects.exists())
        self.assertIsNone(JornadaCuadrilla.objects.get().bloqueo)
        self.cosechador.refresh_from_db()
        self.assertIsNone(self.cosechador.ultima_entrega_uuid)
        for creado in (True, False):
            self.assertEqual(self.enviar().json(), {"confirmado": self.entrega["uuid"], "creado": creado})
        self.assertEqual(RegistroCosecha.objects.count(), 1)
        self.assertEqual(TrazabilidadCosecha.objects.get().estado, "CONFIRMADO")

    def test_envio_firmado_no_recorre_todos_los_usuarios_activos(self):
        from pymongo.collection import Collection

        with patch.object(Collection, "aggregate", autospec=True, side_effect=Collection.aggregate) as lecturas:
            self.assertEqual(self.enviar().status_code, 200)
        tablas = [llamada.args[0].name for llamada in lecturas.call_args_list]
        self.assertIn(RegistroCosecha._meta.db_table, tablas)
        self.assertLessEqual(tablas.count("auth_user"), 2)

    @override_settings(COSECHA_INTERVALO_SEGUNDOS=60)
    def test_dos_capachos_legitimos_y_reintentos_conservan_tarifa(self):
        precio = self.huerto.tarifa_pago
        for segundos in (60, 121):
            clave = str(uuid.uuid4())
            datos = dict(uuid=clave, fecha=(self.ahora + timedelta(seconds=segundos)).isoformat())
            self.assertEqual(self.enviar(**datos).json(), {"creado": True, "confirmado": clave})
            self.assertEqual(self.enviar(**datos).json(), {"creado": False, "confirmado": clave})
        self.huerto.tarifa_pago += 100
        self.huerto.save()
        self.assertEqual(self.enviar(**datos).json(), {"creado": False, "confirmado": clave})
        self.assertEqual(list(RegistroCosecha.objects.values_list("tarifa_aplicada", flat=True)), [precio, precio])

    def test_catalogo_acotado_con_cuadrillas_y_revalidacion_firmada(self):
        from django.contrib.auth.models import User
        from pymongo.collection import Collection

        from ..models import Cuadrilla, MiembroCuadrilla, Trabajador
        from ..servicios_cuadrillas import obtener_jornada

        url = "/planillera/offline/preparar/"
        for i in range(12):
            grupo = Cuadrilla.objects.create(
                nombre=f"Equipo {i}", cuartel=self.cosechador.cuartel_asignado,
                planillera=self.usuario, modalidad_pago="INDIVIDUAL",
            )
            persona = Trabajador.objects.create(
                rut=f"1900000{i}-2", usuario=User.objects.create_user(username=f"persona{i}"),
                cargo="Temporero/a", cuartel_asignado=grupo.cuartel,
            )
            MiembroCuadrilla.objects.create(trabajador=persona, cuadrilla=grupo)
            jornada = obtener_jornada(grupo, crear=True)

        def preparar(**datos):
            with patch.object(Collection, "aggregate", autospec=True, side_effect=Collection.aggregate) as lecturas:
                respuesta = self.client.post(url, datos)
            self.assertEqual(respuesta.status_code, 200)
            self.assertGreater(lecturas.call_count, 0)
            self.assertLessEqual(lecturas.call_count, 30)
            return respuesta.json()

        inicial = preparar()
        self.assertEqual(len(inicial["jornada"]["trabajadores"]), 13)
        self.assertTrue(preparar(firma=inicial["firma"])["sin_cambios"])
        self.huerto.tarifa_pago += 1
        self.huerto.save()
        nuevo = preparar(firma=inicial["firma"])
        self.assertEqual(nuevo["jornada"]["hasta"], inicial["jornada"]["hasta"])
        self.assertNotEqual(nuevo["jornada"]["trabajadores"][0]["control"],
                            inicial["jornada"]["trabajadores"][0]["control"])
        jornada.cerrada_en = timezone.now()
        jornada.save(update_fields=["cerrada_en"])
        cerrado = preparar(firma=nuevo["firma"])
        self.assertEqual(len(cerrado["jornada"]["trabajadores"]), 12)
        self.assertNotIn(str(persona.qr_uuid), json.dumps(cerrado["jornada"]))

    def test_actualizar_catalogo_revalida_asignacion_modalidad_y_cuenta(self):
        from django.contrib.auth.models import User

        from ..models import Cuadrilla, MiembroCuadrilla

        url = "/planillera/offline/preparar/"
        grupo = Cuadrilla.objects.create(
            nombre="Grupo", cuartel=self.cosechador.cuartel_asignado,
            planillera=self.usuario, modalidad_pago="INDIVIDUAL",
        )
        MiembroCuadrilla.objects.create(trabajador=self.cosechador, cuadrilla=grupo)

        def actualizar(anterior):
            return self.client.post(url, {"firma": anterior["firma"]}).json()

        asignado = actualizar(self.paquete)
        self.assertEqual(asignado["jornada"]["trabajadores"][0]["cuadrilla"], str(grupo.pk))
        grupo.modalidad_pago = "COLECTIVO_BIN"
        grupo.save()
        self.huerto.tipo_unidad = "BIN"
        self.huerto.save()
        colectivo = actualizar(asignado)
        self.assertEqual(colectivo["jornada"]["trabajadores"][0]["modalidad"], "COLECTIVO_BIN")
        self.cosechador.usuario.is_active = False
        self.cosechador.usuario.save()
        self.assertEqual(actualizar(colectivo)["jornada"]["trabajadores"], [])
        self.cosechador.usuario.is_active = True
        self.cosechador.usuario.save()
        grupo.planillera = User.objects.create_user(username="otra")
        grupo.save()
        revocado = actualizar(colectivo)["jornada"]
        self.assertEqual(revocado["trabajadores"], [])
        self.assertEqual(revocado["cuadrillas"], [])
