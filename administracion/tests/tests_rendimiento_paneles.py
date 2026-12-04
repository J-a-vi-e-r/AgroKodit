from .apoyo_administrador import administrador_ficticio
"""Mediciones locales orientativas, sin red ni datos personales reales."""
import json
from pathlib import Path
from statistics import median
from tempfile import gettempdir
from time import perf_counter
from unittest.mock import patch
import uuid

from django.contrib.auth.models import User
from django.db import connection
from django.template.backends.django import Template
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from ..models import (AsignacionJefeCuadrilla, Cuartel, Cuadrilla, Huerto, JornadaCuadrilla,
                      MiembroCuadrilla, Predio, RegistroCosecha, Tarifa, Trabajador)


class RendimientoPanelesTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username='rend-admin', is_staff=True)
        administrador_ficticio(self.admin)
        self.roles = {'admin': self.admin}
        for i, (rol, cargo) in enumerate((('rrhh', 'Recursos Humanos'), ('jefe', 'Jefe/a de Cuadrilla'), ('planillera', 'Planillera/o')), 1):
            usuario = User.objects.create_user(username='rend-' + rol, first_name='Perfil ficticio ' + rol)
            Trabajador.objects.create(rut=str(10000000 + i) + '-1', usuario=usuario, cargo=cargo,
                                      qr_uuid=uuid.UUID(int=i))
            self.roles[rol] = usuario
        self.predio = Predio.objects.create(nombre='Predio de prueba', ubicacion='Ficticia')
        self.grupos = []
        tarifa = Tarifa.objects.create(nombre='Tarifa ficticia', tipo_unidad='capacho', precio=600)
        for n in range(6):
            huerto = Huerto.objects.create(nombre='Huerto ficticio ' + str(n), predio=self.predio,
                                           tipo_unidad='CAPACHO', tarifa_pago=600)
            cuartel = Cuartel.objects.create(nombre='Cuartel ficticio ' + str(n), huerto=huerto, hectareas=1)
            grupo = Cuadrilla.objects.create(pk=uuid.UUID(int=100+n), nombre='Cuadrilla ficticia ' + str(n),
                cuartel=cuartel, planillera=self.roles['planillera'], modalidad_pago='INDIVIDUAL')
            self.grupos.append(grupo)
            AsignacionJefeCuadrilla.objects.create(cuadrilla=grupo, jefe=self.roles['jefe'])
            jornada = JornadaCuadrilla.objects.create(pk=uuid.uuid5(grupo.pk, timezone.localdate().isoformat()),
                cuadrilla=grupo, fecha=timezone.localdate(), modalidad_pago='INDIVIDUAL')
            for k in range(5):
                i = n*5+k
                usuario = User.objects.create_user(username='rend-persona-' + str(i), first_name='Persona ficticia ' + str(i))
                persona = Trabajador.objects.create(rut=str(20000000+i) + '-1', usuario=usuario,
                    cargo='Temporero/a', cuartel_asignado=cuartel, qr_uuid=uuid.UUID(int=200+i))
                MiembroCuadrilla.objects.create(trabajador=persona, cuadrilla=grupo)
                RegistroCosecha.objects.create(entrega_uuid=uuid.UUID(int=300+i), trabajador=persona,
                    cuartel=cuartel, tarifa=tarifa, cantidad=1, unidad_aplicada='CAPACHO', tarifa_aplicada=600,
                    jornada_cuadrilla=jornada)
                if i == 0:
                    self.roles['temporero'] = usuario

    def medir(self, ruta, ajax=False):
        datos = {'consultas': 0, 'consultas_autorizacion': 0, 'bd_ms': 0, 'plantilla_ms': 0, 'bd_plantilla_ms': 0}
        profundidad = 0
        render_original = Template.render

        def render(plantilla, *args, **kwargs):
            nonlocal profundidad
            exterior = profundidad == 0
            profundidad += 1
            inicio = perf_counter()
            try:
                return render_original(plantilla, *args, **kwargs)
            finally:
                profundidad -= 1
                if exterior:
                    datos['plantilla_ms'] += (perf_counter()-inicio)*1000

        def ejecutar(execute, sql, params, many, context):
            normal = sql.upper()
            if (' FROM "AUTH_GROUP" ' in normal or ' FROM "AUTH_USER_GROUPS" ' in normal
                    or (normal.startswith('SELECT (1) AS ') and ' FROM "AUTH_USER" ' in normal
                        and '"IS_ACTIVE" IN' in normal)):
                datos['consultas_autorizacion'] += 1
            inicio = perf_counter()
            try:
                return execute(sql, params, many, context)
            finally:
                tiempo = (perf_counter()-inicio)*1000
                datos['consultas'] += 1
                datos['bd_ms'] += tiempo
                if profundidad:
                    datos['bd_plantilla_ms'] += tiempo
                self.assertNotIn(' JOIN ', sql.upper())
                self.assertTrue(sql.lstrip().upper().startswith('SELECT'), 'Un GET no debe escribir datos.')

        inicio = perf_counter()
        with patch.object(Template, 'render', render), connection.execute_wrapper(ejecutar):
            respuesta = self.client.get(ruta, **({'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'} if ajax else {}))
        self.assertEqual(respuesta.status_code, 200)
        datos['total_ms'] = (perf_counter()-inicio)*1000
        datos['python_vista_ms'] = datos['total_ms']-datos['plantilla_ms']-(datos['bd_ms']-datos['bd_plantilla_ms'])
        datos['plantilla_sin_bd_ms'] = datos['plantilla_ms']-datos['bd_plantilla_ms']
        return datos

    def test_medicion_de_los_cinco_roles_y_gestiones_sin_escrituras(self):
        resultados = {}
        modelos = (User, Predio, Huerto, Cuartel, Trabajador, Cuadrilla, MiembroCuadrilla,
                   AsignacionJefeCuadrilla, RegistroCosecha, Tarifa, JornadaCuadrilla)
        def estado():
            datos = {m.__name__: list(m.objects.order_by('pk').values()) for m in modelos}
            # force_login actualiza last_login como preparación de cada perfil, fuera del GET.
            for cuenta in datos['User']:
                cuenta.pop('last_login')
            return datos
        antes = estado()
        for rol, ruta, nombre in (
            ('admin', reverse('inicio'), 'administrador'), ('admin', reverse('predios'), 'predios'),
            ('admin', reverse('huertos'), 'huertos'), ('admin', reverse('cuarteles'), 'cuarteles'),
            ('admin', reverse('trabajadores'), 'trabajadores'), ('admin', reverse('cuadrillas'), 'cuadrillas'),
            ('admin', reverse('editar_cuadrilla', args=[self.grupos[0].pk]), 'editar_cuadrilla'),
            ('rrhh', reverse('recursos_humanos'), 'rrhh'), ('jefe', reverse('jefe_cuadrilla'), 'jefe'),
            ('planillera', reverse('planillera'), 'planillera'), ('temporero', reverse('inicio'), 'temporero'),
        ):
            self.client.force_login(self.roles[rol])
            self.medir(ruta, ajax=nombre == 'editar_cuadrilla')  # Calentar antes de medir tres veces.
            muestras = [self.medir(ruta, ajax=nombre == 'editar_cuadrilla') for _ in range(3)]
            resultados[nombre] = {campo: round(median(m[campo] for m in muestras), 2) for campo in muestras[0]}
        self.assertEqual(antes, estado())
        # Límites con esta muestra fija; no imponer umbrales de tiempo dependientes del equipo.
        for nombre, limite in {'administrador': 6, 'cuarteles': 10, 'trabajadores': 24,
                'cuadrillas': 25, 'editar_cuadrilla': 21, 'rrhh': 26, 'planillera': 120}.items():
            # Mantener los techos funcionales y exigir una sola resolución por GET.
            autorizacion = resultados[nombre]['consultas_autorizacion']
            self.assertLessEqual(resultados[nombre]['consultas'] - autorizacion, limite, nombre)
            self.assertLessEqual(autorizacion, 4 if nombre in ('trabajadores', 'rrhh') else 3, nombre)
        # Solo métricas agregadas en el directorio temporal; sin RUT, cuentas ni contenidos.
        salida = Path(gettempdir())/'agrokodit-metricas-paneles.json'
        salida.write_text(json.dumps(resultados, indent=2), encoding='utf-8')
        print('\nMétricas locales (medianas; SQLite en memoria): '+json.dumps(resultados))

    def test_get_planillera_relaciones_no_crecen_por_trabajador(self):
        self.client.force_login(self.roles['planillera'])
        tablas = ('administracion_miembrocuadrilla', 'administracion_cuadrilla',
                  'administracion_jornadacuadrilla')
        muestras = []
        for cantidad in (30, 150):
            if cantidad == 150:
                for i in range(30, cantidad):
                    grupo = self.grupos[i % len(self.grupos)]
                    usuario = User.objects.create_user(username='lote-' + str(i))
                    persona = Trabajador.objects.create(rut='lote-' + str(i), usuario=usuario,
                        cargo='Temporero/a', cuartel_asignado_id=grupo.cuartel_id)
                    MiembroCuadrilla.objects.create(trabajador=persona, cuadrilla=grupo)
            consultas = dict.fromkeys(tablas, 0)
            def contar(execute, sql, params, many, context):
                self.assertNotIn(' JOIN ', sql.upper())
                self.assertTrue(sql.lstrip().upper().startswith('SELECT'))
                for tabla in tablas:
                    if 'FROM "' + tabla + '"' in sql:
                        consultas[tabla] += 1
                return execute(sql, params, many, context)
            with connection.execute_wrapper(contar):
                respuesta = self.client.get(reverse('planillera'))
            self.assertEqual(respuesta.status_code, 200)
            self.assertEqual(len(respuesta.context['datos_trabajadores']), cantidad)
            self.assertEqual(consultas, dict(zip(tablas, (2, 3, 2))))
            muestras.append(consultas)
        self.assertEqual(muestras[0], muestras[1])

    def test_listados_y_resumenes_conservan_datos_y_ganancias(self):
        self.client.force_login(self.admin)
        filas = self.client.get(reverse('cuadrillas')).context['filas_cuadrillas']
        self.assertEqual(len(filas), 6)
        miembros = set()
        for fila in filas:
            self.assertEqual(fila['jefe'].pk, self.roles['jefe'].pk)
            self.assertEqual(fila['cuadrilla'].planillera_id, self.roles['planillera'].pk)
            self.assertEqual(len(fila['miembros']), 5)
            miembros.update(m.trabajador_id for m in fila['miembros'])
            self.assertTrue(all(m.trabajador.usuario.first_name.startswith('Persona ficticia') for m in fila['miembros']))
        self.client.force_login(self.roles['rrhh'])
        personal = self.client.get(reverse('recursos_humanos')).context['lista_trabajadores']
        self.assertEqual(len(personal), 32)
        self.assertNotIn(self.roles['rrhh'].pk, {t.usuario_id for t in personal})
        self.client.force_login(self.roles['planillera'])
        pagina = self.client.get(reverse('planillera'))
        self.assertEqual(set(pagina.context['datos_trabajadores']), miembros)
        self.assertTrue(all(d['tarifa'] == 600 and d['tipo_unidad'] == 'CAPACHO' for d in pagina.context['datos_trabajadores'].values()))
        self.assertEqual({c.pk for c in pagina.context['formulario_bin'].fields['cuadrilla'].queryset}, {c.pk for c in self.grupos})
        self.client.force_login(self.roles['jefe'])
        self.assertEqual(len(self.client.get(reverse('jefe_cuadrilla')).context['asignadas']), 6)
        self.client.force_login(self.roles['temporero'])
        pagina = self.client.get(reverse('inicio'))
        self.assertEqual((pagina.context['ganancia_hoy'], pagina.context['ganancia_semana']), (600, 600))
        self.assertEqual(pagina.context['produccion_hoy'][0]['cantidad'], 1)

    def test_personal_cuarteles_compartidos_y_catalogo_del_formulario_separado(self):
        for gestor, ruta in ((self.admin, reverse('trabajadores')),
                             (self.roles['rrhh'], reverse('recursos_humanos'))):
            self.client.force_login(gestor)
            tablas = dict.fromkeys(('administracion_cuartel', 'administracion_huerto', 'administracion_predio'), 0)
            def contar(execute, sql, params, many, context):
                self.assertTrue(sql.lstrip().upper().startswith('SELECT'))
                self.assertNotIn(' JOIN ', sql.upper())
                for tabla in tablas:
                    if 'FROM "' + tabla + '"' in sql:
                        tablas[tabla] += 1
                return execute(sql, params, many, context)
            with connection.execute_wrapper(contar):
                respuesta = self.client.get(ruta)
            self.assertEqual(respuesta.status_code, 200)
            # Un lote de ubicaciones/asignaciones y otro para todas las opciones.
            self.assertEqual(tablas, {'administracion_cuartel': 2,
                                     'administracion_huerto': 2, 'administracion_predio': 3})
            perfiles = {p.usuario_id: p for p in respuesta.context['lista_trabajadores']}
            self.assertEqual(perfiles[self.roles['jefe'].pk].cantidad_cuadrillas_personal, 6)
            self.assertEqual(perfiles[self.roles['planillera'].pk].cantidad_cuarteles_personal, 6)

    def test_personal_render_y_consultas_acotados_a_la_pagina(self):
        self.client.force_login(self.admin)
        ruta = reverse('trabajadores')
        primero = self.client.get(ruta)
        medida_inicial = self.medir(ruta)
        ids = [p.pk for p in primero.context['lista_trabajadores']]
        self.assertEqual(len(ids), 25)
        for n in range(200):
            cuenta = User.objects.create_user(username='ampliacion-' + str(n), first_name='Persona adicional')
            Trabajador.objects.create(rut=str(30000000+n)+'-1', usuario=cuenta,
                                      cuartel_asignado=self.grupos[0].cuartel, cargo='Temporero/a')
        segundo = self.client.get(ruta)
        medida_final = self.medir(ruta)
        self.assertEqual([p.pk for p in segundo.context['lista_trabajadores']], ids)
        self.assertEqual(segundo.context['cantidad_resultados_personal'],
                         primero.context['cantidad_resultados_personal'] + 200)
        self.assertEqual(medida_final['consultas'], medida_inicial['consultas'])
        self.assertContains(segundo, 'id="modalOpciones', count=25)
        self.assertContains(segundo, 'id="modalDetallePersonal"', count=1)
        # El HTML de la misma pagina no crece con formularios de las otras.
        self.assertLess(len(segundo.content), len(primero.content) * 1.1)

    def test_pagina_posterior_conserva_qr_y_relaciones_sin_escribir(self):
        self.client.force_login(self.admin)
        antes = list(Trabajador.objects.order_by('rut').values('rut', 'qr_uuid', 'cuartel_asignado_id'))
        respuesta = self.client.get(reverse('trabajadores'), {'pagina': 2})
        esperados = list(Trabajador.objects.order_by('rut'))[25:50]
        self.assertEqual([p.pk for p in respuesta.context['lista_trabajadores']], [p.pk for p in esperados])
        for p in respuesta.context['lista_trabajadores']:
            self.assertIn('cuartel_asignado', p._state.fields_cache)
            self.assertEqual(p.qr_uuid, next(x['qr_uuid'] for x in antes if x['rut']==p.pk))
        self.assertEqual(list(Trabajador.objects.order_by('rut').values('rut', 'qr_uuid', 'cuartel_asignado_id')), antes)

    def test_get_cuadrillas_candidatos_se_cargan_por_lotes(self):
        self.client.force_login(self.admin)
        medidas=[]
        for inicio,fin in ((0,20),(20,200)):
            for n in range(inicio,fin):
                cuenta=User.objects.create_user(username='candidato-get-'+str(n),first_name='Candidato ficticio')
                Trabajador.objects.create(rut=str(40000000+n)+'-1',usuario=cuenta,cargo='Temporero/a')
            medidas.append(self.medir(reverse('cuadrillas')))
            respuesta=self.client.get(reverse('cuadrillas'))
            candidatos=respuesta.context['creacion']['candidatos']
            self.assertEqual(len(candidatos),fin)
            for candidato in candidatos:
                self.assertIn('usuario',candidato['trabajador']._state.fields_cache)
                self.assertIn('cuartel_asignado',candidato['trabajador']._state.fields_cache)
            self.assertEqual(len(respuesta.context['filas_cuadrillas']),6)
        self.assertEqual(medidas[0]['consultas'],medidas[1]['consultas'])
        self.assertEqual(medidas[0]['consultas_autorizacion'],medidas[1]['consultas_autorizacion'])

    def test_autorizaciones_y_estados_se_renuevan_en_cada_peticion(self):
        self.client.force_login(self.roles['planillera'])
        antes = self.client.get(reverse('planillera')).context['datos_trabajadores']
        self.assertEqual(len(antes), 30)
        User.objects.filter(pk=self.roles['temporero'].pk).update(is_active=False)
        despues = self.client.get(reverse('planillera')).context['datos_trabajadores']
        self.assertEqual(len(despues), 29)
        otra = User.objects.create_user(username='otra-planillera-local')
        Trabajador.objects.create(rut='99999999-9', usuario=otra, cargo='Planillera/o')
        Cuadrilla.objects.filter(pk=self.grupos[1].pk).update(planillera=otra)
        pagina = self.client.get(reverse('planillera'))
        self.assertEqual(len(pagina.context['datos_trabajadores']), 24)
        self.assertNotIn(self.grupos[1].pk, {c.pk for c in pagina.context['formulario_bin'].fields['cuadrilla'].queryset})

    def test_recursos_selectivos_sin_retirar_controles_de_cuenta_qr_y_pwa(self):
        for rol, ruta in (('admin', 'cuadrillas'), ('rrhh', 'recursos_humanos'), ('jefe', 'jefe_cuadrilla'),
                          ('planillera', 'planillera'), ('temporero', 'inicio')):
            self.client.force_login(self.roles[rol])
            pagina = self.client.get(reverse(ruta))
            for nombre in ('mi_qr.js', 'navegacion.js', 'tema.js', 'pwa/registro.js'):
                self.assertContains(pagina, nombre)
            if rol == 'admin':
                self.assertContains(pagina, 'confirmar_eliminacion.js')
            else:
                self.assertNotContains(pagina, 'confirmar_eliminacion.js')
            if rol == 'planillera':
                self.assertContains(pagina, 'interfaz_movil.js')
            else:
                self.assertNotContains(pagina, 'interfaz_movil.js')
        pagina = self.client.get(reverse('offline_pantalla'))
        self.assertContains(pagina, 'interfaz_movil.js')
        self.assertContains(pagina, 'jornada_offline.js')
        self.assertNotContains(pagina, 'confirmar_eliminacion.js')
        pagina = self.client.get(reverse('mi_qr_publico'))
        self.assertContains(pagina, 'mi_qr.js')
        self.assertNotContains(pagina, 'interfaz_movil.js')
