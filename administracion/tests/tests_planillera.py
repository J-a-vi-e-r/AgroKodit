import uuid

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from ..forms import trabajadores_cosecha
from ..models import Cuartel, Huerto, Predio, RegistroCosecha, Tarifa, Trabajador
from ..services import registrar_cosecha
from . import CLAVE_PRUEBA


@override_settings(COSECHA_INTERVALO_SEGUNDOS=0)
class PlanilleraTests(TestCase):
    def setUp(self):
        self.usuario = User.objects.create_user(username="11111111-1", password=CLAVE_PRUEBA)
        self.perfil = Trabajador.objects.create(
            rut="11111111-1", usuario=self.usuario, cargo="Planillera/o"
        )
        predio = Predio.objects.create(nombre="Predio ficticio", ubicacion="Prueba")
        self.huerto = Huerto.objects.create(
            nombre="Huerto ficticio", predio=predio, tipo_unidad="CAJA", tarifa_pago=500
        )
        cuartel = Cuartel.objects.create(nombre="Cuartel ficticio", huerto=self.huerto, hectareas=1)
        # Autorización explícita para los registros individuales de esta prueba aislada.
        self.perfil.cuartel_asignado = cuartel
        self.perfil.save(update_fields=["cuartel_asignado"])
        usuario = User.objects.create_user(username="22222222-2", first_name="Cosechador de prueba")
        self.cosechador = Trabajador.objects.create(
            rut="22222222-2", usuario=usuario, cargo="Temporero/a", cuartel_asignado=cuartel
        )
        self.url = reverse("planillera")

    def test_get_conserva_modalidades_historicas_y_selector_autorizado(self):
        from datetime import timedelta

        from django.utils import timezone

        from ..models import Cuadrilla, JornadaCuadrilla, MiembroCuadrilla
        from ..servicios_cuadrillas import datos_modalidad

        hoy = timezone.localdate()
        referencias = {}
        cerradas_hoy = set()
        casos = (
            ("individual-sin-jornada", "INDIVIDUAL", None, False, 0),
            ("colectivo-sin-jornada", "COLECTIVO_BIN", None, False, 0),
            ("individual-abierta", "COLECTIVO_BIN", "INDIVIDUAL", False, 0),
            ("individual-cerrada", "COLECTIVO_BIN", "INDIVIDUAL", True, 0),
            ("colectivo-abierta", "INDIVIDUAL", "COLECTIVO_BIN", False, 0),
            ("colectivo-cerrada", "INDIVIDUAL", "COLECTIVO_BIN", True, 0),
            ("otra-fecha", "INDIVIDUAL", "COLECTIVO_BIN", True, -1),
        )
        for i, (nombre, actual, historica, cerrada, dias) in enumerate(casos):
            huerto = Huerto.objects.create(
                nombre=nombre, predio=self.huerto.predio, tipo_unidad="BIN", tarifa_pago=700 + i
            )
            cuartel = Cuartel.objects.create(nombre=nombre, huerto=huerto, hectareas=1)
            grupo = Cuadrilla.objects.create(
                nombre=nombre, cuartel=cuartel, planillera=self.usuario, modalidad_pago=actual
            )
            cuenta = User.objects.create_user(username=nombre, first_name=nombre)
            trabajador = Trabajador.objects.create(
                rut="caso-" + str(i), usuario=cuenta, cargo="Temporero/a", cuartel_asignado=cuartel
            )
            MiembroCuadrilla.objects.create(trabajador=trabajador, cuadrilla=grupo)
            if historica:
                fecha = hoy + timedelta(days=dias)
                JornadaCuadrilla.objects.create(
                    pk=uuid.uuid5(grupo.pk, fecha.isoformat()),
                    cuadrilla=grupo,
                    fecha=fecha,
                    modalidad_pago=historica,
                    cerrada_en=timezone.now() if cerrada else None,
                )
            efectiva = historica if historica and dias == 0 else actual
            esperado = {"cuadrilla_nombre": nombre}
            if efectiva == "COLECTIVO_BIN":
                esperado.update(
                    tipo_unidad="CAPACHO", unidad="Capachos (aporte a cuadrilla)", aporte=True
                )
            self.assertEqual(datos_modalidad(trabajador), esperado)
            if cerrada and dias == 0:
                cerradas_hoy.add(trabajador.pk)
            else:
                referencias[trabajador.pk] = (trabajador, esperado, huerto, cuartel)
        pendiente = User.objects.create_user(username="pendiente-lote")
        sin_cuartel = Trabajador.objects.create(
            rut="sin-cuartel", usuario=pendiente, cargo="Temporero/a"
        )
        self.client.force_login(self.usuario)
        respuesta = self.client.get(self.url)
        datos = respuesta.context["datos_trabajadores"]
        self.assertTrue(cerradas_hoy.isdisjoint(datos))
        self.assertEqual(list(datos), sorted([self.cosechador.pk, *referencias]))
        self.assertNotIn(sin_cuartel.pk, datos)
        self.assertNotIn("cuadrilla_nombre", datos[self.cosechador.pk])
        self.assertEqual(datos[self.cosechador.pk]["tipo_unidad"], "CAJA")
        self.assertNotIn("tarifa", datos[self.cosechador.pk])
        for rut, (trabajador, esperado, huerto, cuartel) in referencias.items():
            original = {
                "qr_uuid": str(trabajador.qr_uuid),
                "cuartel": cuartel.nombre,
                "huerto": huerto.nombre,
                "predio": huerto.predio.nombre,
                "ultima": None,
                "unidad": "Bines",
                "tipo_unidad": "BIN",
            }
            original.update(esperado)
            self.assertEqual(datos[rut], original)
        self.assertEqual(
            [t.pk for t in respuesta.context["formulario"].fields["trabajador"].queryset], list(datos)
        )

    def test_post_revalida_asignacion_despues_de_preparar_get(self):
        from ..models import Cuadrilla, MiembroCuadrilla

        self.huerto.tipo_unidad = "BIN"
        self.huerto.save()
        grupo = Cuadrilla.objects.create(
            nombre="Lote fresco",
            cuartel=self.cosechador.cuartel_asignado,
            planillera=self.usuario,
            modalidad_pago="COLECTIVO_BIN",
        )
        MiembroCuadrilla.objects.create(trabajador=self.cosechador, cuadrilla=grupo)
        self.client.force_login(self.usuario)
        pagina = self.client.get(self.url)
        self.assertTrue(pagina.context["datos_trabajadores"][self.cosechador.pk]["aporte"])
        otra = User.objects.create_user(username="nueva-responsable-lote")
        Cuadrilla.objects.filter(pk=grupo.pk).update(planillera=otra)
        respuesta = self.client.post(
            self.url,
            {
                "trabajador": self.cosechador.pk,
                "trabajador_qr": str(self.cosechador.qr_uuid),
                "cantidad": 1,
                "entrega_uuid": str(pagina.context["formulario"].initial["entrega_uuid"]),
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(respuesta.status_code, 400)
        self.assertEqual(respuesta.json()["codigo"], "trabajador_no_autorizado")
        with self.assertRaises(PermissionDenied):
            self.registrar(cantidad=1)
        self.assertEqual(RegistroCosecha.objects.count(), 0)
        self.assertEqual(Tarifa.objects.count(), 0)

    def registrar(self, **cambios):
        datos = dict(usuario=self.usuario, trabajador_rut=self.cosechador.pk, cantidad=2)
        datos.update(cambios)
        return registrar_cosecha(**datos)

    def test_sin_cuadrilla_solo_cuarteles_autorizados_por_perfil_o_grupo(self):
        from ..models import Cuadrilla, MiembroCuadrilla

        otro = Cuartel.objects.create(nombre="Cuartel ajeno ficticio", huerto=self.huerto, hectareas=1)
        self.cosechador.cuartel_asignado = otro
        self.cosechador.save()
        self.assertEqual(list(trabajadores_cosecha(self.usuario)), [])
        with self.assertRaises(PermissionDenied):
            self.registrar()
        grupo = Cuadrilla.objects.create(
            nombre="Cuadrilla autorizada",
            cuartel=otro,
            planillera=self.usuario,
            modalidad_pago="INDIVIDUAL",
        )
        self.assertEqual(list(trabajadores_cosecha(self.usuario)), [self.cosechador])
        self.assertTrue(self.registrar()[1])
        self.assertFalse(MiembroCuadrilla.objects.filter(trabajador=self.cosechador).exists())

    def test_cuadrilla_ajena_no_se_autoriza_por_coincidir_cuartel(self):
        from ..models import Cuadrilla, MiembroCuadrilla

        otra = User.objects.create_user(username="planillera-ajena-ficticia")
        grupo = Cuadrilla.objects.create(
            nombre="Ajena",
            cuartel=self.cosechador.cuartel_asignado,
            planillera=otra,
            modalidad_pago="INDIVIDUAL",
        )
        MiembroCuadrilla.objects.create(cuadrilla=grupo, trabajador=self.cosechador)
        self.assertEqual(list(trabajadores_cosecha(self.usuario)), [])
        with self.assertRaises(PermissionDenied):
            self.registrar()
        self.assertEqual(RegistroCosecha.objects.count(), 0)

    def test_anonimo_y_otros_roles_no_registran(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
        for cargo in ("Temporero/a", "Recursos Humanos", "Jefe/a de Cuadrilla", "Administrador"):
            self.perfil.cargo = cargo
            self.perfil.save()
            self.client.force_login(self.usuario)
            with self.subTest(cargo=cargo):
                self.assertEqual(self.client.post(self.url, {}).status_code, 403)
                with self.assertRaises(PermissionDenied):
                    self.registrar()
        self.assertEqual(RegistroCosecha.objects.count(), 0)

    def test_servicio_rechaza_cantidades_invalidas(self):
        for cantidad in (0, -1, "nan", "inf", "-inf", "", "texto"):
            with self.subTest(cantidad=cantidad), self.assertRaises(ValidationError):
                self.registrar(cantidad=cantidad)
        self.assertFalse(RegistroCosecha.objects.exists())
        self.assertFalse(Tarifa.objects.exists())

    def test_servicio_rechaza_sin_cuartel_o_cosechador_inactivo(self):
        self.cosechador.cuartel_asignado = None
        self.cosechador.save()
        with self.assertRaises(ValidationError):
            self.registrar()
        usuario = self.cosechador.usuario
        usuario.is_active = False
        usuario.save()
        with self.assertRaises(ValidationError):
            self.registrar()
        self.assertFalse(RegistroCosecha.objects.exists())

    def test_registra_cuatro_unidades_y_conserva_tarifa(self):
        for unidad, _ in Huerto.UNIDADES_COSECHA:
            self.huerto.tipo_unidad = unidad
            self.huerto.save()
            registro, creado = self.registrar(cantidad=1 if unidad == "CAPACHO" else 2.5)
            self.assertTrue(creado)
            registro.refresh_from_db()
            self.assertEqual(registro.unidad_aplicada, unidad)
            self.assertEqual(registro.tarifa_aplicada, 500)
            self.assertEqual(registro.cuartel_id, self.cosechador.cuartel_asignado_id)
            self.assertIsNotNone(registro.fecha)
            registro.tarifa.full_clean()
        self.huerto.tarifa_pago = 900
        self.huerto.save()
        registro.refresh_from_db()
        self.assertEqual(registro.tarifa_aplicada, 500)

    def test_reintento_uuid_no_duplica_y_detecta_conflictos(self):
        identificador = uuid.uuid4()
        primero, _ = self.registrar(entrega_uuid=identificador)
        segundo, creado = self.registrar(entrega_uuid=str(identificador))
        self.assertFalse(creado)
        self.assertEqual(primero.pk, segundo.pk)
        self.assertEqual(RegistroCosecha.objects.count(), 1)
        with self.assertRaises(ValidationError):
            self.registrar(entrega_uuid=identificador, cantidad=3)
