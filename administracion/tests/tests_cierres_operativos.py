import uuid

from django.core.exceptions import PermissionDenied
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .. import reportes_jornada as r
from ..models import ActividadAdministrativa, BinCuadrilla, ReporteJornada
from ..servicios_cuadrillas import cerrar_jornada, obtener_jornada, resumen_jornada
from . import tests_cuadrillas, tests_jefe_cuadrilla


@override_settings(COSECHA_REPORTES_ACTIVOS=True, COSECHA_INTERVALO_SEGUNDOS=0,
                   ACTIVIDAD_ADMIN_ACTIVA=True, COSECHA_TRAZABILIDAD_ACTIVA=True)
class CierresTests(TransactionTestCase):
    def setUp(self):
        tests_jefe_cuadrilla.JefeCuadrillaTests.setUp(self)
        self.huerto.tarifa_pago = 12000
        self.huerto.save()
        self.bin = tests_cuadrillas.CuadrillaTests.bin(self)[0]
        self.j = obtener_jornada(self.cuadrilla)
        self.url = reverse('finalizar_jornada_reporte', args=[self.j.pk])

    def aporte(self, persona=None):
        return tests_cuadrillas.CuadrillaTests.aporte(self, persona)[0]

    def datos(self, usuario):
        return dict(revision=r.preparar_revision(usuario, self.j.pk)[2], confirmar='on',
                    otros_dispositivos='on', pendientes_dispositivo=0)

    def test_prohibido_cierre_planillera(self):
        self.aporte()
        with self.assertRaises(PermissionDenied):
            cerrar_jornada(usuario=self.usuario, cuadrilla_id=self.cuadrilla.pk, confirmado=True)
        from django.contrib.auth.models import User
        from ..models import Trabajador
        rrhh = User.objects.create_user(username='personal-ficticio')
        Trabajador.objects.create(usuario=rrhh, rut='66666666-6', cargo='Recursos Humanos')
        for usuario in [self.usuario, self.otro_jefe, self.cosechador.usuario, rrhh]:
            self.client.force_login(usuario)
            self.assertEqual(self.client.post(self.url, self.datos(self.jefe)).status_code, 403)
        self.client.force_login(self.usuario)
        self.assertEqual(self.client.post(reverse('planillera'), dict(accion='cerrar')).status_code, 403)
        self.assertNotContains(self.client.get(reverse('planillera')), 'Finalizar jornada')
        self.j.refresh_from_db()
        self.assertIsNone(self.j.cerrada_en)

    def test_reparto_y_doble_cierre(self):
        for persona in [self.cosechador]*6 + [self.otro]*4:
            self.aporte(persona)
        antes = resumen_jornada(self.j)
        self.assertEqual(antes['estado'], 'Provisional')
        datos = self.datos(self.jefe)
        for _ in range(2):
            self.assertTrue(self.client.post(self.url, datos).json()['cerrada'])
        self.j.refresh_from_db()
        despues = resumen_jornada(self.j)
        self.assertEqual(despues['estado'], 'Confirmado')
        self.assertEqual(despues['reparto'], antes['reparto'])
        self.assertEqual(sorted(f['monto'] for f in despues['reparto']), [4800, 7200])
        self.assertEqual(despues['total'], 12000)
        self.assertEqual(self.j.cerrada_por_id, self.jefe.pk)
        self.assertEqual(ReporteJornada.objects.count(), 1)
        self.assertEqual(ActividadAdministrativa.objects.filter(accion='cierre').count(), 1)

    def test_panel_revision_multiple_y_administrador(self):
        self.aporte()
        res = self.client.get(reverse('cierres'))
        self.assertContains(res, '1 capacho')
        self.assertNotContains(res, '12.000')
        self.assertNotContains(res, self.ajena.nombre)
        self.client.force_login(self.admin)
        panel = self.client.get(reverse('cierres'))
        self.assertContains(panel, '12.000')
        revision = next(f['revision'] for f in panel.context['filas'] if f['grupo'] == self.cuadrilla)
        datos = dict(self.datos(self.admin), revision=revision)
        self.assertEqual(self.client.post(self.url, datos).status_code, 409)
        self.assertEqual(self.client.post(self.url, dict(datos, motivo='Ausencia')).status_code, 200)
        self.assertEqual(ReporteJornada.objects.get().responsable_id, self.admin.pk)
        self.client.force_login(self.jefe)
        self.assertContains(self.client.get(reverse('cierres')), 'PDF del cierre')
        self.assertEqual(self.client.get(reverse('reporte_jornada_pdf', args=[self.j.pk])).status_code, 200)

    def test_revision_desactualizada(self):
        datos = self.datos(self.jefe)
        self.aporte()
        self.assertEqual(self.client.post(self.url, datos).status_code, 409)
        self.assertEqual(self.client.post(self.url, dict(self.datos(self.jefe), pendientes_dispositivo=1)).status_code, 409)
        self.assertFalse(ReporteJornada.objects.exists())

    def paquete_bin(self):
        self.client.force_login(self.usuario)
        paquete = self.client.post('/planillera/offline/preparar/').json()
        for grupo in paquete['jornada']['cuadrillas']:
            self.assertFalse({'tarifa', 'tarifa_pago', 'tarifa_bin', 'monto'} & grupo.keys())
        return dict(tipo='bin', firma=paquete['firma'], uuid=str(uuid.uuid4()), cantidad=1,
                    cuadrilla=str(self.cuadrilla.pk), fecha=timezone.now().isoformat())

    def enviar(self, datos):
        return self.client.post('/planillera/offline/sincronizar/', datos, content_type='application/json')

    def test_bin_offline_acuse_y_conflicto(self):
        self.aporte()
        datos = self.paquete_bin()
        for creado in [True, False]:
            respuesta = self.enviar(datos)
            self.assertEqual(respuesta.status_code, 200)
            self.assertEqual(respuesta.json(), dict(confirmado=datos['uuid'], creado=creado))
        bin_ = BinCuadrilla.objects.get(pk=datos['uuid'])
        self.assertEqual(bin_.tarifa_aplicada, 12000)
        self.assertEqual(bin_.registrada_en.isoformat(timespec='milliseconds'),
                         timezone.datetime.fromisoformat(datos['fecha']).isoformat(timespec='milliseconds'))
        self.assertEqual(ActividadAdministrativa.objects.filter(accion='bin', entidad=datos['uuid']).count(), 1)
        self.client.force_login(self.jefe)
        self.assertTrue(self.client.post(self.url, self.datos(self.jefe)).json()['cerrada'])
        self.client.force_login(self.usuario)
        self.assertFalse(self.enviar(datos).json()['creado'])
        otro = self.enviar(dict(datos, uuid=str(uuid.uuid4())))
        self.assertEqual(otro.status_code, 409)
        self.assertIn('cerrada', otro.json()['error'])
        self.assertEqual(BinCuadrilla.objects.count(), 2)

    def test_bin_offline_firma_tarifa_y_cuenta(self):
        datos = self.paquete_bin()
        self.assertEqual(self.enviar(dict(datos, firma='alterada')).status_code, 400)
        self.assertEqual(self.enviar(dict(datos, cuadrilla=str(uuid.uuid4()))).status_code, 403)
        self.huerto.tarifa_pago = 40000
        self.huerto.save()
        self.assertEqual(self.enviar(datos).status_code, 409)
        self.client.force_login(self.jefe)
        self.assertEqual(self.enviar(datos).status_code, 403)
        self.assertEqual(BinCuadrilla.objects.count(), 1)

    def test_bin_online_confirmacion_y_reenvio(self):
        self.client.force_login(self.usuario)
        datos = dict(accion='bin', entrega_uuid=str(uuid.uuid4()), cuadrilla=self.cuadrilla.pk,
                     fecha_operativa=timezone.localdate().isoformat())
        def post():
            return self.client.post(reverse('planillera'), datos, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(post().status_code, 400)
        datos['confirmar_bin'] = 'si'
        for nuevo in (True, False):
            self.assertEqual(post().json(), dict(confirmado=datos['entrega_uuid'], creado=nuevo))
        self.assertEqual(BinCuadrilla.objects.count(), 2)

    def test_multiple_individual_sin_bin_y_colectiva_cambiada(self):
        from ..models import AsignacionJefeCuadrilla, MiembroCuadrilla
        self.aporte()
        self.ajena.modalidad_pago = 'INDIVIDUAL'
        self.ajena.save()
        AsignacionJefeCuadrilla.objects.filter(cuadrilla=self.ajena).update(jefe=self.jefe)
        MiembroCuadrilla.objects.filter(trabajador=self.otro).update(cuadrilla=self.ajena)
        self.aporte(self.otro)
        individual = obtener_jornada(self.ajena)
        self.assertFalse(BinCuadrilla.objects.filter(jornada=individual).exists())
        panel = self.client.get(reverse('cierres'))
        tokens = {f['jornada'].pk: f['revision'] for f in panel.context['filas']}
        self.aporte()
        for j, codigo in [(individual, 200), (self.j, 409)]:
            res = self.client.post(reverse('finalizar_jornada_reporte', args=[j.pk]),
                                   dict(self.datos(self.jefe), revision=tokens[j.pk]))
            self.assertEqual(res.status_code, codigo)
            j.refresh_from_db()
            self.assertEqual(bool(j.cerrada_en), codigo == 200)
        self.assertEqual(ReporteJornada.objects.count(), 1)

    def test_cierre_historico_de_planillera(self):
        self.aporte()
        self.client.post(self.url, self.datos(self.jefe))
        reporte = ReporteJornada.objects.get()
        datos = r.datos_reporte(reporte)
        datos.pop('rol_cierre')
        datos.update(responsable_id=r.identificador_offline(self.usuario.pk), responsable='Titular histórica')
        texto = r._canonical(datos)
        self.j.refresh_from_db()
        self.j.cerrada_por = self.usuario
        self.j.save()
        reporte.responsable = self.usuario
        reporte.instantanea = texto
        reporte.huella = r._huella(texto)
        reporte.save()
        self.client.force_login(self.usuario)
        self.assertEqual(self.client.get(reverse('reporte_jornada_pdf', args=[self.j.pk])).status_code, 200)
        reporte.refresh_from_db()
        self.assertEqual(r.datos_reporte(reporte), datos)

    @override_settings(REPORTES_PDF_ACTIVOS=True)
    def test_identificacion_registros_y_documentos_por_rol(self):
        from .lectura_pdf import texto_pdf
        self.usuario.first_name = 'Ana'
        self.usuario.last_name = 'Soto'
        self.usuario.save()
        self.aporte()
        self.assertContains(self.client.get(reverse('jefe_cuadrilla')), 'Ana Soto · Planillera/o', count=2)
        self.client.force_login(self.usuario)
        previo = self.client.get(reverse('revisar_cierre_jornada', args=[self.j.pk]), {'formato':'pdf'})
        self.assertEqual(previo.status_code, 200)
        self.assertNotIn('$', texto_pdf(b''.join(previo)))
        self.assertFalse(ReporteJornada.objects.exists())
        self.client.force_login(self.jefe)
        self.assertTrue(self.client.post(self.url, self.datos(self.jefe)).json()['cerrada'])
        for cuenta in [self.jefe, self.usuario, self.admin]:
            self.client.force_login(cuenta)
            self.assertContains(self.client.get(reverse('reportes_jornada')), 'Jefe ficticio')
            pdf = self.client.get(reverse('reporte_jornada_pdf', args=[self.j.pk]))
            self.assertEqual(pdf.status_code, 200)
            texto = ' '.join(texto_pdf(b''.join(pdf)).split())
            self.assertIn('Jefe ficticio', texto)
            if cuenta != self.usuario:
                self.assertGreaterEqual(texto.count('Ana Soto'), 2)
            if cuenta != self.admin:
                self.assertNotIn('$', texto)

    @override_settings(REPORTES_PDF_ACTIVOS=False)
    def test_cierre_sin_pdf_moderno(self):
        from .lectura_pdf import texto_pdf
        self.aporte()
        respuesta = self.client.post(self.url, self.datos(self.jefe))
        self.assertEqual(respuesta.json()['aviso'], '')
        texto = texto_pdf(b''.join(self.client.get(respuesta.json()['pdf_url'])))
        self.assertNotIn('$', texto)
        self.assertIn('Jefe ficticio', texto)
        self.assertIn('BINES COMPLETADOS', texto)

    def test_bin_sesion_y_reasignacion(self):
        datos = self.paquete_bin()
        self.client.logout()
        self.assertEqual(self.enviar(datos).status_code, 401)
        self.client.force_login(self.usuario)
        self.cuadrilla.planillera = self.otro_jefe
        self.cuadrilla.save()
        self.assertEqual(self.enviar(datos).status_code, 403)
        self.assertFalse(BinCuadrilla.objects.filter(pk=datos['uuid']).exists())
