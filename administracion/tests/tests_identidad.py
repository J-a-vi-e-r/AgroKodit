"""Regresiones de identidad con cuentas ficticias en MongoDB local."""
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.test import RequestFactory, TestCase
from django.urls import reverse
from pymongo.collection import Collection

from ..models import Trabajador
from ..permisos import (
    autorizacion_fresca, contexto_lectura_administrativa, es_administrador,
    es_administrador_lectura, ids_administradores, panel_usuario,
)
from .apoyo_administrador import administrador_ficticio


class IdentidadTests(TestCase):
    def setUp(self):
        self.admin = administrador_ficticio(User.objects.create_user('gestor'))
        self.otro = User.objects.create_user('operador', is_superuser=True, is_staff=True)
        self.otro.groups.add(Group.objects.create(name='Otro'))
        self.perfil = Trabajador.objects.create(usuario=self.otro, rut='11111111-1', cargo='Planillera/o')
        self.request = RequestFactory().get('/')
        self.request.user = self.admin

    def test_una_consulta_y_solo_para_el_actor(self):
        original = Collection.aggregate
        with contexto_lectura_administrativa(self.request):
            with patch.object(Collection, 'aggregate', autospec=True, side_effect=original) as consultas:
                self.assertTrue(es_administrador_lectura(self.admin))
                self.assertTrue(es_administrador_lectura(self.admin))
                self.assertEqual(consultas.call_count, 1)
            self.assertFalse(es_administrador_lectura(self.otro))

    def test_revocacion_en_la_peticion_y_cuenta_inactiva(self):
        with contexto_lectura_administrativa(self.request):
            self.assertTrue(es_administrador_lectura(self.admin))
            self.admin.groups.clear()
            self.assertFalse(es_administrador_lectura(self.admin))
            administrador_ficticio(self.admin)
            self.assertTrue(es_administrador_lectura(self.admin))
            User.objects.filter(pk=self.admin.pk).update(is_active=False)
            self.assertFalse(es_administrador(self.admin))

    def test_cambio_de_cargo_incluso_si_falla_el_servicio(self):
        self.request.user = self.otro

        @autorizacion_fresca
        def cambiar():
            Trabajador.objects.filter(pk=self.perfil.pk).update(cargo='Recursos Humanos')
            raise RuntimeError

        with contexto_lectura_administrativa(self.request):
            self.assertEqual(panel_usuario(self.otro), 'planillera')
            with self.assertRaises(RuntimeError):
                cambiar()
            self.assertEqual(panel_usuario(self.otro), 'recursos_humanos')

    def test_revalidacion_entre_peticiones(self):
        self.client.force_login(self.otro)
        url = reverse('sesion_estado')
        self.assertEqual(self.client.get(url).json()['destino'], reverse('planillera'))
        administrador_ficticio(self.otro)
        self.assertEqual(self.client.get(url).json()['destino'], reverse('inicio'))
        self.otro.groups.clear()
        Trabajador.objects.filter(pk=self.perfil.pk).update(cargo='Recursos Humanos')
        self.assertEqual(self.client.get(url).json()['destino'], reverse('recursos_humanos'))
        User.objects.filter(pk=self.otro.pk).update(is_active=False)
        self.assertEqual(self.client.get(url).status_code, 401)

    def test_lista_de_miembros_incluye_inactivos_y_se_invalida(self):
        User.objects.filter(pk=self.admin.pk).update(is_active=False)
        original = Collection.aggregate
        with contexto_lectura_administrativa(self.request):
            with patch.object(Collection, 'aggregate', autospec=True, side_effect=original) as consultas:
                self.assertEqual(ids_administradores(), [self.admin.pk])
                self.assertEqual(ids_administradores(), [self.admin.pk])
                self.assertEqual(consultas.call_count, 1)
            self.assertFalse(es_administrador_lectura(self.admin))
            self.admin.groups.clear()
            self.assertEqual(ids_administradores(), [])

    def test_perfil_actualizado_desde_otra_instancia(self):
        self.request.user = self.otro
        with contexto_lectura_administrativa(self.request):
            self.assertEqual(panel_usuario(self.otro), 'planillera')
            perfil = Trabajador.objects.get(pk=self.perfil.pk)
            perfil.cargo = 'Jefe/a de Cuadrilla'
            perfil.save(update_fields=['cargo'])
            self.assertEqual(panel_usuario(self.otro), 'jefe_cuadrilla')
