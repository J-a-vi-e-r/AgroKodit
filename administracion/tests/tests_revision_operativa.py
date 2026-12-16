import uuid
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from pymongo.collection import Collection

from .. import documentos
from ..models import ActividadAdministrativa, ReporteJornada
from .apoyo_administrador import administrador_ficticio
from . import tests_jefe_cuadrilla, tests_reportes_jornada


@override_settings(ACTIVIDAD_ADMIN_ACTIVA=True, COSECHA_INTERVALO_SEGUNDOS=0, COSECHA_REPORTES_ACTIVOS=True)
class RevisionOperativaTests(TransactionTestCase):
    def test_homonimos_y_filtro_exacto(self):
        admin = administrador_ficticio(User.objects.create_user(username='admin-local'))
        self.client.force_login(admin)
        cuentas = [User.objects.create_user(username=f'persona-{i}', first_name='Ana María', last_name='Soto')
                   for i in range(2)]
        for i in range(12):
            ActividadAdministrativa.objects.create(responsable=str(cuentas[i % 2].pk), rol='Planillera/o',
                modulo='personal', accion='editar', entidad=str(uuid.uuid4()))
        url = reverse('actividad')
        with patch.object(Collection, 'aggregate', autospec=True, side_effect=Collection.aggregate) as consultas:
            r = self.client.get(url, {'nombre': 'ana soto'})
        self.assertContains(r, 'Ana María Soto', count=12)
        self.assertContains(r, 'Filtrar por responsable', count=12)
        self.assertLessEqual(sum(c.args[0].name == 'auth_user' for c in consultas.call_args_list), 5)
        clave = str(cuentas[0].pk)
        r = self.client.get(url, {'responsable': clave})
        self.assertEqual(r.context['pagina'].paginator.count, 6)
        self.assertNotContains(r, str(cuentas[1].pk))
        cuentas[0].delete()
        r = self.client.get(url, {'responsable': clave})
        self.assertContains(r, 'Cuenta sin nombre verificable')
        self.assertNotContains(r, 'Ana María Soto')

    @override_settings(COSECHA_TRAZABILIDAD_ACTIVA=True)
    def test_cierre_verificado_y_autoria_de_bin(self):
        from ..pdf_roles import componer
        from .lectura_pdf import texto_pdf

        apoyo = tests_reportes_jornada.ReportesJornadaTests
        apoyo.setUp(self)
        self.usuario.first_name, self.usuario.last_name = 'Ana', 'Soto'
        self.usuario.save()
        self.revision = lambda: apoyo.revision(self)
        reporte = apoyo.finalizar(self)
        admin = administrador_ficticio(User.objects.create_user(username='admin-local'))
        self.client.force_login(admin)
        url = reverse('actividad')
        r = self.client.get(url, {'accion': 'cierre'})
        self.assertContains(r, 'Cuadrilla ficticia')
        self.assertContains(r, '1 capacho')
        self.assertContains(r, '1 bin')
        fecha = self.jornada.fecha
        doc = documentos.preparar(admin, documentos.ADMIN, self.cuadrilla, fecha, fecha, modalidad='detallado')
        tabla = next(t for t in doc['tablas'] if t[0] == 'Bines completados')
        self.assertEqual(tabla[3][0][-1], 'Ana Soto · Planillera/o')
        aportes = next(t for t in doc['tablas'] if t[0] == 'Detalle de entregas')
        self.assertEqual(aportes[3][0][-1], 'Ana Soto · Planillera/o')
        texto = ' '.join(texto_pdf(componer(doc)).split())
        self.assertGreaterEqual(texto.count('Ana Soto'), 2)
        self.assertIn('Responsable local', texto)
        ReporteJornada.objects.filter(pk=reporte.pk).update(huella='0' * 64)
        self.assertNotContains(self.client.get(url, {'accion': 'cierre'}), 'Cuadrilla ficticia')

    def test_enlaces_y_seleccion_autorizada(self):
        tests_jefe_cuadrilla.JefeCuadrillaTests.setUp(self)
        fecha = timezone.localdate().isoformat()
        r = self.client.get(reverse('asistencia_jefe', args=[self.cuadrilla.pk]), {'fecha': fecha})
        self.assertContains(r, f'seccion=integrantes&amp;cuadrilla={self.cuadrilla.pk}&amp;fecha={fecha}')
        self.client.force_login(self.usuario)
        r = self.client.get(reverse('planillera'), {'pestana': 'registros', 'grupo': self.ajena.pk})
        self.assertEqual(r.context['cuadrilla_actual'].pk, self.ajena.pk)
        self.assertContains(r, "id=\"grupoRegistro\"")
        self.assertContains(r, f'name="cuadrilla" value="{self.ajena.pk}"')

        r = self.client.get(reverse('planillera'), {'pestana': 'cuadrillas', 'cuadrilla': uuid.uuid4()})
        self.assertIsNone(r.context['cuadrilla_actual'])
        self.assertNotContains(r, 'class="formBinCuadrilla"')
        self.assertContains(r, 'Selecciona otra antes de registrar')

    @override_settings(OBSERVACIONES_ACTIVAS=True)
    def test_observacion_devuelve_solo_version_confirmada(self):
        tests_jefe_cuadrilla.JefeCuadrillaTests.setUp(self)
        url = reverse('observacion', args=[self.cuadrilla.pk])
        datos = dict(fecha=timezone.localdate(), texto='  Primera  ', version=0)
        uno = self.client.post(url, datos).json()
        self.assertEqual((uno['version'], uno['texto']), (1, 'Primera'))
        self.assertEqual(self.client.post(url, datos).status_code, 409)
        dos = self.client.post(url, dict(datos, version=1, texto='Cambio')).json()
        self.assertEqual((dos['version'], dos['texto']), (2, 'Cambio'))
        retiro = self.client.post(url, dict(datos, version=2, accion='retirar')).json()
        self.assertEqual((retiro['version'], retiro['texto']), (3, ''))

    def test_repetir_tarifa_sin_cambios(self):
        tests_jefe_cuadrilla.JefeCuadrillaTests.setUp(self)
        self.client.force_login(self.admin)
        url = reverse('inicio')
        self.assertContains(self.client.get(url), f'id="tarifa-{self.huerto.pk}"')
        for _ in range(2):
            r = self.client.post(url, dict(actualizar_tarifa=1, huerto_id=str(self.huerto.pk),
                                           tipo_unidad='BIN', tarifa_pago=12345))
            self.assertEqual(r.status_code, 302)
        self.assertEqual(ActividadAdministrativa.objects.filter(accion='tarifa').count(), 1)
