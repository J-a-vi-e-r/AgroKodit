"""Tarjetas y detalles existentes: datos ficticios, autorización y consultas por lotes."""
from html.parser import HTMLParser
from collections import Counter

from django.contrib.auth.models import User
from django.db import connection
from django.db.models.signals import post_init
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from ..models import AsignacionJefeCuadrilla, Cuadrilla, MiembroCuadrilla, Trabajador
from ..personal import personal_visible
from .apoyo_administrador import administrador_ficticio
from . import tests_recursos_humanos as rrhh_pruebas


class TarjetasHTML(HTMLParser):
    def __init__(self, clase):
        super().__init__()
        self.clase = clase
        self.profundidad = 0
        self.tarjetas = []

    def handle_starttag(self, tag, attrs):
        if tag != 'div':
            return
        if self.profundidad:
            self.profundidad += 1
        elif self.clase in dict(attrs).get('class', '').split():
            self.profundidad = 1
            self.tarjetas.append('')

    def handle_endtag(self, tag):
        if tag == 'div' and self.profundidad:
            self.profundidad -= 1

    def handle_data(self, texto):
        if self.profundidad:
            self.tarjetas[-1] += texto


class TarjetasDetallesTests(TestCase):
    def setUp(self):
        rrhh_pruebas.RecursosHumanosTests.setUp(self)

    def test_detalle_rrhh_no_materializa_la_poblacion_completa(self):
        ruta = reverse('detalle_personal', args=[self.cosechador.pk])
        self.client.force_login(self.rrhh)
        muestras = []
        for adicionales in (0, 80):
            for i in range(adicionales):
                cuenta = User.objects.create_user(username='detalle-poblacion-' + str(i))
                Trabajador.objects.create(rut='poblacion-' + str(i), usuario=cuenta)
            recuperados = Counter()
            def contar(sender, **kwargs):
                recuperados[sender] += 1
            post_init.connect(contar, sender=Trabajador)
            post_init.connect(contar, sender=User)
            try:
                with CaptureQueriesContext(connection) as consultas:
                    respuesta = self.client.get(ruta)
            finally:
                post_init.disconnect(contar, sender=Trabajador)
                post_init.disconnect(contar, sender=User)
            self.assertEqual(respuesta.status_code, 200)
            self.assertTrue(all(q['sql'].lstrip().upper().startswith('SELECT') for q in consultas))
            # Perfil del actor, candidato acotado y objeto final, nunca los ajenos.
            self.assertLessEqual(recuperados[Trabajador], 3)
            self.assertLessEqual(recuperados[User], 2)
            muestras.append((respuesta.json(), dict(recuperados), len(consultas)))
        self.assertEqual(muestras[0], muestras[1])

    def test_detalle_acotado_equivale_al_alcance_completo_de_cada_gestor(self):
        adicionales = []
        for i, (cargo, banderas) in enumerate((
                (' TEMPORERO ', {}), (' Jefe de Cuadrilla/a ', {}), ('Planillera/o', {}),
                ('Temporero/a', {'is_active': False}), ('Temporero/a', {'is_staff': True}),
                ('Temporero/a', {'is_superuser': True}), ('Cargo desconocido', {}))):
            cuenta = User.objects.create_user(username='alcance-detalle-' + str(i), **banderas)
            adicionales.append(Trabajador.objects.create(rut='alcance-' + str(i), usuario=cuenta, cargo=cargo))
        cuenta = User.objects.create_user(username='administrador-sin-staff-detalle')
        administrador_ficticio(cuenta)
        adicionales.append(Trabajador.objects.create(rut='admin-grupo', usuario=cuenta))
        objetivos = [self.cosechador, self.perfil_admin, self.perfil_par, *adicionales]
        for gestor in (self.admin, self.rrhh):
            permitidos = set(personal_visible(gestor).values_list('pk', flat=True))
            self.client.force_login(gestor)
            for pk in [p.pk for p in objetivos] + ['no-existe', '']:
                with self.subTest(gestor=gestor.pk, objetivo=pk):
                    self.assertEqual(set(personal_visible(gestor, rut=pk).values_list('pk', flat=True)),
                                     {pk} if pk in permitidos else set())
                    if not pk:  # La URL exige un segmento no vacío; el helper tampoco lo amplía.
                        continue
                    with CaptureQueriesContext(connection) as consultas:
                        respuesta = self.client.get(reverse('detalle_personal', args=[pk]))
                    self.assertEqual(respuesta.status_code, 200 if pk in permitidos else 404)
                    self.assertTrue(all(q['sql'].lstrip().upper().startswith('SELECT') for q in consultas))
                    if pk in permitidos:
                        persona = next(p for p in objetivos if p.pk == pk)
                        self.assertEqual(respuesta.json()['cargo'], persona.cargo)
                        self.assertEqual(respuesta.json()['estado'], 'Activo' if persona.usuario.is_active else 'Inactivo')
                        self.assertIn('no-store', respuesta['Cache-Control'])

    def test_detalle_administrador_sin_trabajador_y_retirada_de_autorizacion(self):
        from ..permisos import GRUPO_ADMINISTRADOR
        self.perfil_admin.delete()
        self.client.force_login(self.admin)
        ruta = reverse('detalle_personal', args=[self.cosechador.pk])
        self.assertEqual(self.client.get(ruta).status_code, 200)
        self.admin.groups.remove(self.admin.groups.get(name=GRUPO_ADMINISTRADOR))
        self.assertEqual(self.client.get(ruta).status_code, 403)

    def test_detalle_revalida_restricciones_de_la_cuenta_en_cada_get(self):
        from ..permisos import GRUPO_ADMINISTRADOR
        ruta = reverse('detalle_personal', args=[self.cosechador.pk])
        self.assertEqual(self.client.get(ruta).status_code, 200)
        User.objects.filter(pk=self.cosechador.usuario_id).update(is_staff=True)
        self.assertEqual(self.client.get(ruta).status_code, 404)
        User.objects.filter(pk=self.cosechador.usuario_id).update(is_staff=False, is_active=False)
        self.assertEqual(self.client.get(ruta).json()['estado'], 'Inactivo')
        administrador_ficticio(self.cosechador.usuario)
        self.assertEqual(self.client.get(ruta).status_code, 404)
        self.cosechador.usuario.groups.remove(self.cosechador.usuario.groups.get(name=GRUPO_ADMINISTRADOR))
        self.assertEqual(self.client.get(ruta).status_code, 200)
        User.objects.filter(pk=self.rrhh.pk).update(is_active=False)
        self.assertEqual(self.client.get(ruta).status_code, 302)


    def test_personal_utiliza_un_unico_modal_sin_duplicar_detalles(self):
        jefe, _ = rrhh_pruebas.RecursosHumanosTests.crear_jefe_con_supervision(self)
        for gestor, ruta in ((self.admin, 'trabajadores'), (self.rrhh, 'recursos_humanos')):
            self.client.force_login(gestor)
            respuesta = self.client.get(reverse(ruta))
            self.assertContains(respuesta, 'id="modalDetallePersonal"', count=1)
            self.assertNotContains(respuesta, 'id="modalDetallesTrabajador')
            self.assertNotContains(respuesta, 'class="detalle-lista supervision-jefe"')
            self.assertNotContains(respuesta, '<template class="contenido-detalle-personal"')
            self.assertContains(respuesta, 'data-detalle-personal=', count=len(respuesta.context['lista_trabajadores']))
            detalle = self.client.get(reverse('detalle_personal', args=[jefe.pk]))
            self.assertEqual(detalle.status_code, 200)
            self.assertEqual(detalle.json()['nombre'], 'Jefe con dos cuadrillas')


    def test_detalle_respeta_permisos_por_url_y_no_se_cachea(self):
        ruta = reverse('detalle_personal', args=[self.cosechador.pk])
        for gestor in (self.admin, self.rrhh):
            self.client.force_login(gestor)
            respuesta = self.client.get(ruta)
            self.assertEqual(respuesta.status_code, 200)
            self.assertIn('no-store', respuesta['Cache-Control'])
            self.assertEqual(self.client.post(ruta).status_code, 405)
        self.client.force_login(self.rrhh)
        self.assertEqual(self.client.get(reverse('detalle_personal', args=[self.perfil_admin.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('detalle_personal', args=[self.perfil_par.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('detalle_personal', args=['no-existe'])).status_code, 404)
        for cargo in ('Temporero/a', 'Planillera/o', 'Jefe/a de Cuadrilla'):
            self.cosechador.cargo = cargo
            self.cosechador.save(update_fields=['cargo'])
            self.client.force_login(self.cosechador.usuario)
            self.assertEqual(self.client.get(ruta).status_code, 403)
        staff = User.objects.create_user(username='staff-sin-rol-detalles', is_staff=True, is_superuser=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(ruta).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(ruta).status_code, 302)

    def test_detalle_limita_campos_y_conserva_datos_vacios_y_caracteres(self):
        nombre = '<img src=x onerror=alert(1)> & Nombre'
        User.objects.filter(pk=self.cosechador.usuario_id).update(first_name=nombre, last_name='')
        self.client.force_login(self.admin)
        ruta = reverse('detalle_personal', args=[self.cosechador.pk])
        datos = self.client.get(ruta).json()
        self.assertEqual(set(datos), {'nombre', 'rut', 'cargo', 'estado', 'tipo',
                                     'supervision_disponible', 'cuadrillas', 'ubicacion'})
        self.assertEqual(datos['nombre'], nombre)
        self.assertEqual(datos['rut'], self.cosechador.rut_formateado)
        self.assertEqual(datos['ubicacion'], {'predio': self.cuadrilla.cuartel.huerto.predio.nombre,
            'huerto': self.cuadrilla.cuartel.huerto.nombre, 'cuartel': self.cuadrilla.cuartel.nombre})
        User.objects.filter(pk=self.cosechador.usuario_id).update(first_name='', is_active=False)
        Trabajador.objects.filter(pk=self.cosechador.pk).update(cuartel_asignado=None)
        datos = self.client.get(ruta).json()
        self.assertEqual(datos['nombre'], 'Nombre no registrado')
        self.assertEqual(datos['estado'], 'Inactivo')
        self.assertEqual(set(datos['ubicacion'].values()), {'Sin asignar'})
        self.assertEqual(datos['cuadrillas'], [])

    def test_detalle_no_consulta_por_cada_cuadrilla_y_se_renueva(self):
        jefe, _ = rrhh_pruebas.RecursosHumanosTests.crear_jefe_con_supervision(self)
        ruta = reverse('detalle_personal', args=[jefe.pk])
        self.client.force_login(self.admin)
        with CaptureQueriesContext(connection) as pocas:
            primera = self.client.get(ruta)
        self.assertEqual(len(primera.json()['cuadrillas']), 2)
        for i in range(20):
            grupo = Cuadrilla.objects.create(nombre='Detalle grupo ' + str(i),
                cuartel=self.cuadrilla.cuartel, planillera=self.usuario, modalidad_pago='INDIVIDUAL')
            AsignacionJefeCuadrilla.objects.create(cuadrilla=grupo, jefe=jefe.usuario)
        with CaptureQueriesContext(connection) as muchas:
            segunda = self.client.get(ruta)
        self.assertEqual(len(segunda.json()['cuadrillas']), 22)
        self.assertEqual(len(pocas), len(muchas))
        self.assertTrue(all(q['sql'].lstrip().upper().startswith('SELECT') for q in muchas))
        self.assertFalse(any(' JOIN ' in q['sql'].upper() for q in muchas))
        from ..permisos import GRUPO_ADMINISTRADOR
        self.admin.groups.remove(self.admin.groups.get(name=GRUPO_ADMINISTRADOR))
        self.assertEqual(self.client.get(ruta).status_code, 403)

    def test_jefe_tres_cuadrillas_dos_cuarteles_y_lista_solo_en_modal(self):
        jefe, segunda = rrhh_pruebas.RecursosHumanosTests.crear_jefe_con_supervision(self)
        tercera = Cuadrilla.objects.create(nombre='Tercera del mismo sector',
            cuartel=self.cuadrilla.cuartel, planillera=self.usuario, modalidad_pago='INDIVIDUAL')
        AsignacionJefeCuadrilla.objects.create(cuadrilla=tercera, jefe=jefe.usuario)
        for gestor in (self.rrhh, self.admin):
            self.client.force_login(gestor)
            with CaptureQueriesContext(connection) as consultas:
                respuesta = self.client.get(self.url)
            perfil = next(p for p in respuesta.context['lista_trabajadores'] if p.pk == jefe.pk)
            self.assertEqual((perfil.cantidad_cuadrillas_personal, perfil.cantidad_cuarteles_personal), (3, 2))
            parser = TarjetasHTML('personal-tarjeta')
            parser.feed(respuesta.content.decode())
            tarjeta = next(t for t in parser.tarjetas if 'Jefe con dos cuadrillas' in t)
            self.assertIn('3 cuadrillas', tarjeta)
            self.assertIn('2 cuarteles', tarjeta)
            for grupo in (self.cuadrilla, segunda, tercera):
                self.assertNotIn(grupo.nombre, tarjeta)
                detalle = self.client.get(reverse('detalle_personal', args=[jefe.pk])).json()
                self.assertIn(grupo.nombre, [g['nombre'] for g in detalle['cuadrillas']])
            self.assertEqual(detalle['tipo'], 'jefe')
            self.assertTrue(all(q['sql'].lstrip().upper().startswith('SELECT') for q in consultas))
            self.assertFalse(any(' JOIN ' in q['sql'].upper() for q in consultas))

    def test_detalles_de_personal_respetan_alcance_rrhh_y_conservan_filtros(self):
        for parametros in ({'estado': 'todos'}, {'estado': 'inactivos'}, {'asignacion': 'pendientes'}):
            respuesta = self.client.get(self.url, parametros)
            self.assertNotContains(respuesta, 'data-detalle-personal="' + reverse('detalle_personal', args=[self.perfil_admin.pk]) + '"')
            self.assertEqual(respuesta.context['filtro_estado'], parametros.get('estado', 'todos'))
            self.assertEqual(respuesta.context['filtro_asignacion'], parametros.get('asignacion', 'todos'))
        self.client.force_login(self.cosechador.usuario)
        self.assertEqual(self.client.get(reverse('trabajadores')).status_code, 403)

    def test_cuadrilla_vacia_y_muchos_integrantes_no_crean_consultas_por_persona(self):
        self.client.force_login(self.admin)
        vacia = Cuadrilla.objects.create(nombre='Cuadrilla sin integrantes', cuartel=self.cuadrilla.cuartel,
            planillera=self.usuario, modalidad_pago='INDIVIDUAL')
        with CaptureQueriesContext(connection) as pequenas:
            primero = self.client.get(reverse('cuadrillas'))
        self.assertContains(primero, 'Sin trabajadores asignados.')
        for i in range(20):
            usuario = User.objects.create_user(username=f'tarjeta-{i}', first_name=f'Persona ficticia {i}')
            persona = Trabajador.objects.create(rut=f'tarjeta-{i}', usuario=usuario,
                cuartel_asignado=self.cuadrilla.cuartel)
            MiembroCuadrilla.objects.create(trabajador=persona, cuadrilla=self.cuadrilla)
        with CaptureQueriesContext(connection) as grandes:
            segundo = self.client.get(reverse('cuadrillas'))
        self.assertEqual(len(grandes), len(pequenas))
        self.assertContains(segundo, 'id="modalDetalleCuadrilla"', count=1)
        self.assertContains(segundo, 'class="contenido-detalle-cuadrilla"', count=2)
        self.assertContains(segundo, 'Persona ficticia 19', count=1)
        self.assertContains(segundo, self.cuadrilla.cuartel.huerto.predio.nombre)
        self.assertTrue(all(q['sql'].lstrip().upper().startswith('SELECT') for q in grandes))
        self.assertFalse(any(' JOIN ' in q['sql'].upper() for q in grandes))
        self.assertEqual(MiembroCuadrilla.objects.filter(cuadrilla=vacia).count(), 0)

    def test_modal_sin_nombres_no_expone_rut_como_nombre_y_acciones_siguen(self):
        User.objects.filter(pk=self.usuario.pk).update(first_name='', last_name='')
        self.client.force_login(self.admin)
        respuesta = self.client.get(reverse('cuadrillas'))
        self.assertContains(respuesta, 'Nombre no registrado')
        self.assertContains(respuesta, 'editar-cuadrilla')
        self.assertContains(respuesta, 'aria-controls="modalDetalleCuadrilla"')
        self.assertContains(respuesta, 'tabindex="0" aria-label="Lista de integrantes"')
        self.assertContains(self.client.get(reverse('trabajadores')), 'Ver e imprimir QR')
        self.client.force_login(self.rrhh)
        self.assertEqual(self.client.get(reverse('cuadrillas')).status_code, 403)
