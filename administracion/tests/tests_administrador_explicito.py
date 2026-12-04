"""La misma regla de negocio en URL, servicios y navegación; nunca conecta a Atlas."""
from django.contrib import admin
from django.contrib.auth.models import AnonymousUser, Group, Permission, User
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from ..models import Predio, Trabajador
from ..permisos import (GRUPO_ADMINISTRADOR, es_administrador, exigir_administrador,
                       ids_administradores, panel_usuario)
from ..integridad import eliminar_geografico, guardar_desde_admin
from ..personal import AltaPersonalForm, PersonalForm, personal_visible, pendiente_de_asignacion
from ..servicios_cuadrillas import guardar_cuadrilla
from .apoyo_administrador import administrador_ficticio


class AdministradorExplicitoTests(TestCase):
    def setUp(self):
        self.admin = administrador_ficticio(User.objects.create_user(
            username='admin-explicito', password='Solo-prueba-2026!', is_staff=False))
        self.staff = User.objects.create_user(username='staff-no-admin', is_staff=True)
        self.superusuario = User.objects.create_superuser('super-no-admin', '', 'Solo-prueba-2026!')
        self.roles = {}
        for numero, cargo in enumerate(('Recursos Humanos', 'Jefe/a de Cuadrilla', 'Planillera/o', 'Temporero/a'), 1):
            usuario = User.objects.create_user(username='rol-' + str(numero), password='Solo-prueba-2026!', is_staff=True)
            Trabajador.objects.create(rut='ficticio-' + str(numero), usuario=usuario, cargo=cargo)
            self.roles[cargo] = usuario
        self.etiquetado = User.objects.create_user(username='cargo-administrador', is_staff=True)
        Trabajador.objects.create(rut='ficticio-admin', usuario=self.etiquetado, cargo='Administrador')

    def test_matriz_sin_concesiones_por_banderas_cargo_ni_grupo_parecido(self):
        grupo_falso = Group.objects.create(name=GRUPO_ADMINISTRADOR + ' suplente')
        self.staff.groups.add(grupo_falso)
        for usuario in (AnonymousUser(), self.staff, self.superusuario, self.etiquetado, *self.roles.values()):
            with self.subTest(usuario=str(usuario)):
                self.assertFalse(es_administrador(usuario))
                with self.assertRaises(PermissionDenied):
                    exigir_administrador(usuario)
        self.assertTrue(es_administrador(self.admin))
        self.assertFalse(self.admin.is_staff or self.admin.is_superuser)

    def test_retirada_de_grupo_e_inactivacion_se_observan_sin_recrear_usuario(self):
        self.assertTrue(es_administrador(self.admin))
        self.admin.groups.clear()
        self.assertFalse(es_administrador(self.admin))
        administrador_ficticio(self.admin)
        self.assertTrue(es_administrador(self.admin))
        User.objects.filter(pk=self.admin.pk).update(is_active=False)
        self.assertTrue(self.admin.is_active)  # objeto deliberadamente antiguo
        self.assertFalse(es_administrador(self.admin))

    def test_permiso_django_no_sustituye_la_pertenencia(self):
        permiso = Permission.objects.filter(codename='change_user').first()
        self.staff.user_permissions.add(permiso)
        self.assertTrue(self.staff.has_perm('auth.change_user'))
        self.assertFalse(es_administrador(self.staff))

    def test_consultas_sin_join_y_sin_cache_compartida(self):
        with CaptureQueriesContext(connection) as consultas:
            self.assertTrue(es_administrador(self.admin))
        self.assertEqual(len(consultas), 3)
        self.assertTrue(all('JOIN' not in c['sql'].upper() for c in consultas))
        self.assertFalse(es_administrador(self.staff))

    def test_acceso_por_url_y_operacion_protegida_no_tienen_efectos_para_ajenos(self):
        url = reverse('crear_predio')
        self.assertEqual(self.client.get(reverse('predios')).status_code, 302)
        for usuario in (self.staff, self.superusuario, self.etiquetado, *self.roles.values()):
            self.client.force_login(usuario)
            for ruta in ('predios', 'huertos', 'cuarteles'):
                with self.subTest(usuario=usuario.pk, ruta=ruta):
                    self.assertEqual(self.client.get(reverse(ruta)).status_code, 302)
            respuesta = self.client.post(url, {'nombre': 'No crear', 'ubicacion': 'Ficticia'})
            self.assertEqual(respuesta.status_code, 302)
            self.assertEqual(self.client.get(reverse('cuadrillas')).status_code, 403)
        self.assertFalse(Predio.objects.exists())
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('predios')).status_code, 200)
        self.assertEqual(self.client.post(url, {'nombre': 'Predio ficticio', 'ubicacion': 'Solo ensayo'}).status_code, 302)
        self.assertEqual(Predio.objects.count(), 1)

    def test_llamadas_directas_a_servicios_rechazan_staff_sin_grupo(self):
        objeto = Predio.objects.create(nombre='Conservar', ubicacion='Ficticia')
        for usuario in (AnonymousUser(), self.staff, self.superusuario, *self.roles.values()):
            with self.subTest(usuario=str(usuario)):
                with self.assertRaises(PermissionDenied):
                    eliminar_geografico(usuario=usuario, objeto=objeto)
                with self.assertRaises(PermissionDenied):
                    guardar_desde_admin(usuario=usuario, objeto=objeto)
                with self.assertRaises(PermissionDenied):
                    guardar_cuadrilla(usuario=usuario, datos={})
        self.assertTrue(Predio.objects.filter(pk=objeto.pk).exists())

    def test_retirada_bloquea_url_y_servicio_con_usuario_precargado(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('predios')).status_code, 200)
        self.admin.groups.clear()
        self.assertEqual(self.client.get(reverse('predios')).status_code, 302)
        with self.assertRaises(PermissionDenied):
            guardar_cuadrilla(usuario=self.admin, datos={})

    def test_login_next_y_navegacion_de_cada_rol_aunque_sea_staff(self):
        destinos = {'Recursos Humanos': 'recursos_humanos', 'Jefe/a de Cuadrilla': 'jefe_cuadrilla',
                    'Planillera/o': 'planillera', 'Temporero/a': 'inicio'}
        for cargo, usuario in self.roles.items():
            with self.subTest(cargo=cargo):
                self.assertEqual(panel_usuario(usuario), destinos[cargo])
                self.client.logout()
                datos = {'username': usuario.username, 'password': 'Solo-prueba-2026!', 'next': '/predios/'}
                self.assertEqual(self.client.post(reverse('login'), datos).url, reverse(destinos[cargo]))
                datos['next'] = reverse(destinos[cargo])
                self.assertEqual(self.client.post(reverse('login'), datos).url, reverse(destinos[cargo]))
                html = self.client.get(reverse(destinos[cargo]))
                self.assertEqual(html.status_code, 200)
                self.assertNotContains(html, 'id="sidebar"')
        self.client.logout()
        respuesta = self.client.post(reverse('login'), {'username': self.admin.username,
            'password': 'Solo-prueba-2026!', 'next': '/predios/'})
        self.assertEqual(respuesta.url, reverse('predios'))
        self.assertContains(self.client.get(reverse('inicio')), 'Panel de Control Principal')

    def test_staff_sin_perfil_no_obtiene_el_panel_administrativo(self):
        self.client.force_login(self.staff)
        self.assertNotContains(self.client.get(reverse('inicio')), 'Panel de Control Principal')

    def test_rrhh_no_puede_gestionar_administrador_sin_staff(self):
        perfil = Trabajador.objects.create(rut='admin-ficticio', usuario=self.admin, cargo='Temporero/a')
        self.assertFalse(pendiente_de_asignacion(perfil))
        self.assertNotIn(perfil.pk, list(personal_visible(self.roles['Recursos Humanos']).values_list('pk', flat=True)))
        self.assertIn(self.admin.pk, ids_administradores())

    def test_etiquetas_del_listado_no_consultan_grupos_por_cada_pendiente(self):
        self.client.force_login(self.admin)
        def medir():
            with CaptureQueriesContext(connection) as consultas:
                respuesta = self.client.get(reverse('trabajadores'))
            self.assertEqual(respuesta.status_code, 200)
            return sum('"auth_group"' in c['sql'] or '"auth_user_groups"' in c['sql'] for c in consultas)
        inicial = medir()
        for n in range(8):
            cuenta = User.objects.create_user(username='pendiente-ficticio-' + str(n))
            Trabajador.objects.create(rut='pendiente-' + str(n), usuario=cuenta)
        self.assertEqual(medir(), inicial)

    def test_formularios_ordinarios_rechazan_grupos_y_permisos_manipulados(self):
        usuario = self.roles['Recursos Humanos']
        for campo in ('groups', 'user_permissions', 'is_staff', 'is_superuser'):
            with self.subTest(campo=campo):
                datos = {'rut': '12345678-5', 'nombre': 'Persona', 'apellido': 'Ficticia',
                         'password': 'Solo-prueba-diferente-2026!', 'cargo': 'Temporero/a',
                         'cuartel_id': '', campo: '1'}
                self.assertFalse(AltaPersonalForm(datos, usuario=usuario).is_valid())
                self.assertFalse(PersonalForm(datos, usuario=usuario).is_valid())
        self.assertFalse(es_administrador(usuario))

    def test_django_admin_conserva_reglas_propias_y_limite_de_gestion_de_cuentas(self):
        request = RequestFactory().get('/admin/')
        request.user = self.admin
        self.assertFalse(admin.site.has_permission(request))  # grupo de negocio no implica staff
        request.user = self.staff
        self.assertTrue(admin.site.has_permission(request))
        request.user = self.superusuario
        self.assertTrue(admin.site.has_permission(request))
        gestion = admin.site._registry[User]
        self.assertTrue(gestion.has_change_permission(request, self.staff))
        campos = [c for _, opciones in gestion.get_fieldsets(request, self.staff) for c in opciones['fields']]
        self.assertIn('groups', campos)  # límite explícito: este acceso privilegiado puede conceder el grupo
        self.staff.user_permissions.add(Permission.objects.get(codename='change_user', content_type__app_label='auth'))
        request.user = User.objects.get(pk=self.staff.pk)
        self.assertTrue(gestion.has_change_permission(request, request.user))
        self.assertIn('groups', gestion.get_form(request, request.user).base_fields)
        self.assertFalse(es_administrador(request.user))  # todavía no se autoasignó el grupo
