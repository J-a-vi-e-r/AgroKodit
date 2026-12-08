from .apoyo_administrador import administrador_ficticio
"""Presentación por perfil, conservando formularios y carcasas públicas sin datos."""
from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from . import tests_planillera as planillera
from ..models import AsignacionJefeCuadrilla, Cuadrilla, MiembroCuadrilla, Trabajador


class PerfilesResponsivosTests(TestCase):
    def setUp(self):
        planillera.PlanilleraTests.setUp(self)
        self.jefe = User.objects.create_user(username='jefe-visual')
        Trabajador.objects.create(rut='33333333-3', usuario=self.jefe, cargo='Jefe/a de Cuadrilla')
        self.rrhh = User.objects.create_user(username='rrhh-visual')
        Trabajador.objects.create(rut='44444444-4', usuario=self.rrhh, cargo='Recursos Humanos')
        self.admin = User.objects.create_user(username='admin-visual', is_staff=True)
        administrador_ficticio(self.admin)
        grupo = Cuadrilla.objects.create(nombre='Cuadrilla ficticia', cuartel=self.cosechador.cuartel_asignado,
                                        planillera=self.usuario, modalidad_pago='INDIVIDUAL')
        MiembroCuadrilla.objects.create(cuadrilla=grupo, trabajador=self.cosechador)
        AsignacionJefeCuadrilla.objects.create(cuadrilla=grupo, jefe=self.jefe)

    def test_estilos_solo_en_los_tres_perfiles_sin_afectar_administracion_rrhh(self):
        for usuario, ruta in ((self.cosechador.usuario, 'inicio'), (self.cosechador.usuario, 'mi_qr'),
                              (self.cosechador.usuario, 'historial_temporero'), (self.usuario, 'planillera'),
                              (self.jefe, 'jefe_cuadrilla')):
            self.client.force_login(usuario)
            self.assertContains(self.client.get(reverse(ruta)), 'css/perfiles.css?v=perfiles-3', count=1)
        for usuario, ruta in ((self.admin, 'inicio'), (self.rrhh, 'recursos_humanos')):
            self.client.force_login(usuario)
            self.assertNotContains(self.client.get(reverse(ruta)), 'css/perfiles.css')

    def test_formulario_unico_y_campos_de_seguridad_siguen_presentes(self):
        self.client.force_login(self.usuario)
        respuesta = self.client.get(reverse('planillera'))
        for identificador in ('formRegistroCosecha', 'id_trabajador', 'id_trabajador_qr',
                              'lectorQR', 'resumenHuerto', 'contadorPendientes'):
            self.assertContains(respuesta, f'id="{identificador}"', count=1)
        self.assertContains(respuesta, 'csrfmiddlewaretoken')
        self.assertContains(respuesta, 'registro-distribucion')
        for accion in ('sincronizarEntregas', 'respaldarPendientes', 'prepararJornada'):
            self.assertContains(respuesta, f'id="{accion}"', count=1)

    def test_qr_se_reutiliza_sin_generar_otra_identidad(self):
        self.client.force_login(self.cosechador.usuario)
        original = self.cosechador.qr_uuid
        for ruta in ('inicio', 'mi_qr'):
            respuesta = self.client.get(reverse(ruta))
            self.assertContains(respuesta, 'id="miCodigoQR"', count=1)
            self.assertContains(respuesta, 'qr-codigo')
        self.cosechador.refresh_from_db()
        self.assertEqual(original, self.cosechador.qr_uuid)
        self.assertEqual(self.client.get(reverse('mi_qr_datos')).json()['qr'], str(original))

    def test_carcasa_offline_incluye_estilos_publicos_sin_consultar_personas(self):
        with CaptureQueriesContext(connection) as consultas:
            respuesta = self.client.get(reverse('offline_pantalla'))
        self.assertEqual(len(consultas), 0)
        self.assertFalse(respuesta.cookies)
        self.assertContains(respuesta, 'css/perfiles.css?v=perfiles-3')
        self.assertNotContains(respuesta, self.cosechador.pk)
        worker = self.client.get(reverse('pwa_service_worker')).content.decode()
        self.assertIn('css/perfiles.css', worker)
        self.assertIn('?v=perfiles-3', worker)
        self.assertNotIn('indexedDB.deleteDatabase', worker)

    def test_jefe_conserva_secciones_consulta_y_filtros(self):
        self.client.force_login(self.jefe)
        respuesta = self.client.get(reverse('jefe_cuadrilla'))
        self.assertContains(respuesta, 'name="cuadrilla"')
        self.assertContains(respuesta, 'name="fecha"')
        self.assertContains(respuesta, 'integrantes-jefe')
        self.assertContains(respuesta, 'registros-jefe')
        for seccion in ('resumen', 'integrantes', 'registros'):
            self.assertContains(respuesta, f'data-panel-enlace="{seccion}"')

    def test_ubicacion_temporero_visible_y_tarifa_solo_informativa(self):
        self.client.force_login(self.cosechador.usuario)
        respuesta = self.client.get(reverse('inicio'))
        self.assertContains(respuesta, '<dl class="ubicacion-datos mb-0">', html=False)
        self.assertContains(respuesta, 'id="tituloUbicacion"', count=1)
        self.assertContains(respuesta, self.cosechador.cuartel_asignado.nombre)
        self.assertNotContains(respuesta, '<details class="ubicacion-temporero"')

    def test_ubicacion_temporero_sin_asignacion_conserva_estado_vacio(self):
        self.cosechador.cuartel_asignado = None
        self.cosechador.save(update_fields=['cuartel_asignado'])
        MiembroCuadrilla.objects.filter(trabajador=self.cosechador).delete()
        self.client.force_login(self.cosechador.usuario)
        self.assertContains(self.client.get(reverse('inicio')), 'Sin ubicación asignada.')
