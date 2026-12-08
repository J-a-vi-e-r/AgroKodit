"""Navegación propia y retorno público; solo fixtures SQLite del runner aislado."""
from pathlib import Path
import re

from django.test import TestCase, override_settings
from django.urls import reverse

from . import tests_opciones_usuario as opciones


class NavegacionCompartidaTests(TestCase):
    def setUp(self):
        opciones.OpcionesUsuarioTests.setUp(self)

    def perfil(self, rol):
        self.client.force_login(self.admin if rol == 'admin' else self.usuarios[rol])
        respuesta = self.client.get(reverse('mi_perfil'))
        self.assertEqual(respuesta.status_code, 200)
        return respuesta.content.decode()

    def nav(self, texto, etiqueta):
        resultado = re.search(r'<nav[^>]*aria-label="' + re.escape(etiqueta) + r'"[^>]*>.*?</nav>', texto, re.S)
        self.assertIsNotNone(resultado, etiqueta)
        return resultado.group(0)

    def test_rrhh_conserva_navegacion_en_perfil_y_menu_solo_movil(self):
        pagina = self.perfil('rrhh')
        for etiqueta in ('Secciones de Recursos Humanos', 'Accesos de Recursos Humanos'):
            nav = self.nav(pagina, etiqueta)
            self.assertIn('href="' + reverse('recursos_humanos') + '"', nav)
            self.assertIn('href="' + reverse('invitaciones') + '"', nav)
        self.assertIn('d-lg-none', self.nav(pagina, 'Accesos de Recursos Humanos'))

    def test_jefe_conserva_tres_destinos_absolutos_en_perfil(self):
        pagina = self.perfil('jefe')
        for etiqueta in ('Secciones del jefe de cuadrilla', 'Accesos del jefe de cuadrilla'):
            nav = self.nav(pagina, etiqueta)
            for seccion in ('resumen', 'integrantes', 'registros'):
                self.assertIn('href="' + reverse('jefe_cuadrilla') + '?seccion=' + seccion + '"', nav)
        self.assertIn('d-lg-none', self.nav(pagina, 'Accesos del jefe de cuadrilla'))

    def test_planillera_en_perfil_tiene_enlaces_y_conserva_menu_de_jornada(self):
        pagina = self.perfil('planillera')
        for etiqueta in ('Secciones de planillera',):
            nav = self.nav(pagina, etiqueta)
            self.assertIn('href="' + reverse('planillera') + '"', nav)
            self.assertIn('href="' + reverse('planillera') + '?pestana=cuadrillas"', nav)
        respuesta = self.client.get(reverse('planillera'))
        for identificador in ('sincronizarEntregas', 'respaldarPendientes', 'prepararJornada'):
            self.assertContains(respuesta, 'id="' + identificador + '"', count=1)

    def test_admin_y_temporero_no_reciben_navegacion_de_otros_roles(self):
        for rol in ('admin', 'temporero'):
            pagina = self.perfil(rol)
            self.assertNotIn('aria-label="Secciones del jefe de cuadrilla"', pagina)
            self.assertNotIn('aria-label="Secciones de Recursos Humanos"', pagina)
        self.assertIn('href="' + reverse('historial_temporero') + '"', pagina)

    def test_perfil_anonimo_y_acceso_directo_no_cambian_permisos(self):
        self.assertEqual(self.client.get(reverse('mi_perfil')).status_code, 302)
        self.client.force_login(self.usuarios['temporero'])
        for ruta in ('recursos_humanos', 'jefe_cuadrilla', 'cuadrillas'):
            self.assertNotEqual(self.client.get(reverse(ruta)).status_code, 200)

    def test_politica_retorno_desde_perfil_y_apertura_directa(self):
        self.perfil('rrhh')
        for parametros in ({'volver': reverse('mi_perfil')}, {}):
            respuesta = self.client.get(reverse('politica_privacidad'), parametros)
            self.assertEqual(respuesta.context['url_regreso'], reverse('mi_perfil'))
            self.assertContains(respuesta, 'id="volverPrivacidad"', count=1)
            self.assertIn('no-store', respuesta['Cache-Control'])
        self.assertContains(self.client.get(reverse('mi_perfil')), '?volver=')

    def test_politica_no_acepta_destinos_externos_acciones_o_parametros(self):
        for destino in ('https://ajeno.example/', '//ajeno.example/', '/\\ajeno.example/', '/admin/',
                        reverse('logout'), '/inexistente/', reverse('mi_perfil') + '?usuario_id=1'):
            with self.subTest(destino=destino):
                respuesta = self.client.get(reverse('politica_privacidad'), {'volver': destino})
                self.assertEqual(respuesta.context['url_regreso'], reverse('login'))
                self.assertContains(respuesta, 'id="volverPrivacidad"')
        for nombre in ('login', 'registro_invitacion'):
            destino = reverse(nombre)
            self.assertEqual(self.client.get(reverse('politica_privacidad'), {'volver': destino}).context['url_regreso'], destino)

    def test_politica_demo_conserva_retorno_y_textos_ficticios(self):
        from django.conf import settings
        from copy import deepcopy
        plantillas = deepcopy(settings.TEMPLATES)
        plantillas[0]['DIRS'] = [Path(__file__).resolve().parents[2] / 'herramientas/locales/plantillas_demo']
        with override_settings(TEMPLATES=plantillas):
            respuesta = self.client.get(reverse('politica_privacidad'))
            self.assertContains(respuesta, 'id="volverPrivacidad"', count=1)
            self.assertContains(respuesta, 'no acredita cumplimiento legal')
