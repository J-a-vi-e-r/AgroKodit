"""Revisión offline con Django/Djongo instalados y colecciones lectoras; red bloqueada."""
from contextlib import ExitStack, redirect_stdout, redirect_stderr
from copy import deepcopy
from datetime import datetime, timezone
from io import StringIO
import os
import re
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid


def setUpModule():
    global protecciones, revision, backend, tarifas
    protecciones = ExitStack()
    for nombre in ('socket.socket.connect', 'socket.socket.connect_ex', 'socket.create_connection',
                   'socket.getaddrinfo', 'pymongo.MongoClient'):
        protecciones.enter_context(patch(nombre, side_effect=AssertionError('Sin red')))
    protecciones.enter_context(patch('asyncio.get_event_loop', return_value=SimpleNamespace(is_running=lambda: False)))
    protecciones.enter_context(patch.dict(os.environ, {'DJANGO_SETTINGS_MODULE': ''}))
    from django.conf import settings
    if settings.configured:
        raise RuntimeError('Ejecutar esta suite en un proceso independiente sin settings previos.')
    from herramientas.locales.iniciar_ensayo_offline import configuracion
    settings.configure(**configuracion('ficticio.aislado.mongodb.net', 'ensayador-ficticio', 'clave-ficticia'))
    import django
    django.setup()
    from django.db import connections
    backend = connections['default']  # Solo db_type; nunca ensure_connection sobre este backend.
    from herramientas.locales import revisar_ensayo_offline
    from administracion import tarifas_automaticas
    revision, tarifas = revisar_ensayo_offline, tarifas_automaticas


def tearDownModule():
    protecciones.close()


def coincide(fila, filtro):
    for k, esperado in filtro.items():
        valor = fila.get(k)
        if not isinstance(esperado, dict):
            if valor != esperado:
                return False
            continue
        for op, argumento in esperado.items():
            if op == '$in' and valor not in argumento:
                return False
            if op == '$exists' and (k in fila) != argumento:
                return False
            if op == '$ne' and valor == argumento:
                return False
            if op == '$regex' and (not isinstance(valor, str) or re.search(argumento, valor) is None):
                return False
            if op == '$gt' and (valor is None or valor <= argumento):
                return False
    return True


def tipo(valor):
    from bson.binary import Binary
    from bson.int64 import Int64
    if valor is None: return 'null'
    if isinstance(valor, bool): return 'bool'
    if isinstance(valor, Int64): return 'long'
    if isinstance(valor, int): return 'int'
    if isinstance(valor, float): return 'double'
    if isinstance(valor, datetime): return 'date'
    if isinstance(valor, (uuid.UUID, Binary)): return 'binData'
    return 'string' if isinstance(valor, str) else 'object'


class Coleccion:
    def __init__(self, nombre=''):
        self.nombre = nombre
        self.filas, self.indices = [], []

    def find(self, filtro, proyeccion=None):
        if proyeccion is None:
            assert self.nombre == '__schema__'
            return [deepcopy(f) for f in self.filas if coincide(f, filtro)]
        # Las cuentas nunca se recuperan completas ni se recupera su hash.
        assert proyeccion and proyeccion.get('password') != 1
        campos = [k for k, v in proyeccion.items() if v]
        return [{k: f[k] for k in campos if k in f} for f in self.filas if coincide(f, filtro)]

    def find_one(self, filtro, proyeccion=None, sort=None):
        if proyeccion is None:
            assert self.nombre == '__schema__'
            return next((deepcopy(f) for f in self.filas if coincide(f, filtro)), None)
        filas = self.find(filtro, proyeccion)
        if sort:
            k, sentido = sort[0]
            filas.sort(key=lambda f: f.get(k, -1), reverse=sentido == -1)
        return filas[0] if filas else None

    def list_indexes(self):
        return deepcopy(self.indices)

    def aggregate(self, etapas):
        assert len(etapas) == 1 and set(etapas[0]) == {'$group'}
        if not self.filas: return []
        return [{clave: list({tipo(f[columna['$addToSet']['$type'][1:]])
                             if columna['$addToSet']['$type'][1:] in f else 'missing'
                             for f in self.filas})
                 for clave, columna in etapas[0]['$group'].items() if clave != '_id'}]


class Base(dict):
    name = 'agrokodit_ensayo'

    def list_collection_names(self):
        return list(self)


class RevisionOfflineTests(unittest.TestCase):
    def setUp(self):
        self.base = Base(__schema__=Coleccion('__schema__'))
        for modelo in revision.modelos_necesarios():
            tabla = modelo._meta.db_table
            self.base[tabla] = Coleccion()
            campos = list(modelo._meta.concrete_fields)
            meta = {'_id': 'meta-' + tabla, 'name': tabla,
                    'fields': {c.column: {'type_code': c.db_type(backend)} for c in campos}}
            automaticos = [c.column for c in campos if c.get_internal_type() in ('AutoField', 'BigAutoField')]
            if automaticos:
                meta['auto'] = {'field_names': automaticos, 'seq': 20}
            self.base['__schema__'].filas.append(meta)
            for c in campos:
                if c.primary_key or c.unique:
                    self.base[tabla].indices.append({'name': 'uq_' + c.column, 'key': {c.column: 1}, 'unique': True})
        self.base['administracion_tarifa'].indices.append({'name': tarifas.INDICE,
            'key': {tarifas.CAMPO: 1}, 'unique': True, 'partialFilterExpression': tarifas.PARCIAL})
        from django.contrib.auth.models import User
        from administracion.models import Trabajador, Predio, Huerto, Cuartel
        self.poner(User, id=1, username='ficticio_planillera', is_active=True, is_staff=False,
                   is_superuser=False, password='pbkdf2_sha256$150000$solo-ficticio$no-es-una-clave-real')
        self.poner(User, id=2, username='ficticio_cosechador', is_active=True, is_staff=False,
                   is_superuser=False, password='pbkdf2_sha256$150000$solo-ficticio$no-es-una-clave-real')
        self.poner(Trabajador, rut='99000111-1', usuario_id=1, cargo='Planillera/o', cuartel_asignado_id=1)
        self.poner(Trabajador, rut='99000112-K', usuario_id=2, cargo='Temporero/a', cuartel_asignado_id=1)
        self.poner(Predio, id=1)
        self.poner(Huerto, id=1, predio_id=1, tipo_unidad='CAPACHO', tarifa_pago=500)
        self.poner(Cuartel, id=1, huerto_id=1)
        self.conexion = SimpleNamespace(vendor='djongo', connection=self.base,
            settings_dict={'NAME': self.base.name}, ensure_connection=lambda: None)
        self.patches = ExitStack()
        self.addCleanup(self.patches.close)
        self.patches.enter_context(patch.object(tarifas, 'connections', {'default': self.conexion}))

    def poner(self, modelo, **datos):
        fila = {}
        for c in modelo._meta.concrete_fields:
            t = c.db_type(backend)
            fila[c.column] = (None if c.null else uuid.uuid4() if c.get_internal_type() == 'UUIDField'
                else 1 if t in ('int', 'long') else False if t == 'bool' else datetime(2026, 1, 1)
                if t == 'date' else 1.0 if t == 'double' else '')
        fila.update(datos)
        fila['_id'] = uuid.uuid4().hex
        self.base[modelo._meta.db_table].filas.append(fila)
        return fila

    def revisar(self):
        antes = deepcopy(self.base)
        resultado = revision.revisar(self.base, backend)
        self.assertEqual([(k, v.filas, v.indices) for k, v in self.base.items()],
                         [(k, v.filas, v.indices) for k, v in antes.items()])
        return resultado

    def test_completo_sin_escrituras(self):
        self.assertEqual(self.revisar(), [])

    def poner_relaciones_uuid(self):
        from administracion.models import Cuadrilla, MiembroCuadrilla, JornadaCuadrilla, RegistroCosecha
        grupo, jornada = uuid.uuid4(), uuid.uuid4()
        self.poner(Cuadrilla, id=grupo, cuartel_id=1, planillera_id=1)
        self.poner(MiembroCuadrilla, trabajador_id='99000112-K', cuadrilla_id=grupo)
        self.poner(JornadaCuadrilla, id=jornada, cuadrilla_id=grupo)
        self.poner(RegistroCosecha, id=1, trabajador_id='99000112-K', cuartel_id=1,
                   tarifa_id=1, jornada_cuadrilla_id=jornada)

    def test_regresion_relaciones_uuid_aceptan_el_bson_generado_por_djongo(self):
        from bson import BSON
        from administracion.models import MiembroCuadrilla
        self.poner_relaciones_uuid()
        campo = MiembroCuadrilla._meta.get_field('cuadrilla')
        preparado = campo.get_db_prep_value(uuid.uuid4(), backend)
        self.assertEqual(BSON.encode({'valor': preparado})[4], 0x05)  # BinData real de PyMongo.
        self.assertEqual(revision.revisar_campos(self.base, backend, revision.modelos_necesarios()), [])

    def test_regresion_inventario_completo_del_estado_aportado_sin_escrituras(self):
        from administracion.models import Tarifa
        self.poner_relaciones_uuid()
        for tabla in ('django_session', 'administracion_datoscuenta'):
            del self.base[tabla]
        self.base['__schema__'].filas = [m for m in self.base['__schema__'].filas
            if m['name'] not in ('django_session', 'administracion_datoscuenta')]
        meta = next(m for m in self.base['__schema__'].filas if m['name'] == 'administracion_tarifa')
        meta['fields']['id'] = {'type_code': 'int'}
        meta['fields'].pop('clave_automatica')
        meta['auto']['seq'] = 8
        self.base['administracion_tarifa'].indices.pop()
        for numero in range(1, 9):
            fila = self.poner(Tarifa, id=numero, nombre='FICTICIA LEGADA', precio=500, activa=False)
            fila.pop('clave_automatica')
        self.base['auth_user'].filas[0]['password'] = '!'
        resultado = self.revisar()
        self.assertEqual(len(resultado), 4, resultado)
        self.assertTrue(any(m.startswith('Faltan colecciones:') for m in resultado))
        self.assertIn('Campo/metadatos incompatibles: administracion_tarifa.clave_automatica', resultado)
        self.assertTrue(any('0020' in m for m in resultado))
        self.assertTrue(any(m.startswith('No hay Planillera') for m in resultado))
        self.assertFalse(any('Tipos BSON/' in m for m in resultado))

    def test_relaciones_uuid_conservan_nullabilidad_y_rechazo_de_tipos_incorrectos(self):
        self.poner_relaciones_uuid()
        registro = self.base['administracion_registrocosecha'].filas[0]
        miembro = self.base['administracion_miembrocuadrilla'].filas[0]
        for modo in ('null', 'missing'):
            with self.subTest(opcional=modo):
                registro.pop('jornada_cuadrilla_id', None)
                if modo == 'null': registro['jornada_cuadrilla_id'] = None
                self.assertEqual(revision.revisar_campos(self.base, backend, revision.modelos_necesarios()), [])
        for modo in ('null', 'missing', 'objeto'):
            with self.subTest(obligatoria=modo):
                miembro.pop('cuadrilla_id', None)
                if modo != 'missing': miembro['cuadrilla_id'] = None if modo == 'null' else {}
                motivos = revision.revisar_campos(self.base, backend, revision.modelos_necesarios())
                self.assertEqual(motivos, [
                    'Tipos BSON/campos ausentes incompatibles: administracion_miembrocuadrilla.cuadrilla_id'])

    def test_binData_no_se_admite_en_relaciones_numericas_o_rut(self):
        from administracion.models import RegistroCosecha
        registro = self.poner(RegistroCosecha, id=1, trabajador_id='99000112-K', cuartel_id=1, tarifa_id=1)
        for campo in ('trabajador_id', 'cuartel_id'):
            with self.subTest(campo=campo):
                anterior = registro[campo]
                registro[campo] = uuid.uuid4()
                motivos = revision.revisar_campos(self.base, backend, revision.modelos_necesarios())
                self.assertEqual(motivos, [
                    'Tipos BSON/campos ausentes incompatibles: administracion_registrocosecha.' + campo])
                registro[campo] = anterior

    def test_revision_informa_dependencias_ausentes_sin_ocultar_otros_componentes(self):
        for faltante, explicacion in (('__schema__', 'Catálogo de tarifas no verificado'),
                                     ('administracion_tarifa', 'Catálogo de tarifas no verificado'),
                                     ('auth_group', 'Cuentas/asignaciones no verificadas')):
            with self.subTest(faltante=faltante):
                anterior = self.base.pop(faltante)
                motivos = self.revisar()
                self.assertTrue(any(m.startswith('Faltan colecciones:') and faltante in m for m in motivos))
                self.assertTrue(any(m.startswith(explicacion) for m in motivos))
                self.base[faltante] = anterior

    def test_nuevas_marcas_ficticias_requieren_rut_y_nombre_explicitos(self):
        from administracion.personal import normalizar_rut
        for rut, marca, _ in revision.CUENTAS_OFFLINE:
            self.assertEqual(normalizar_rut(rut), rut)
            self.assertLessEqual(len(rut), 12)
            self.assertFalse(revision.marca_ficticia(rut))
            self.assertFalse(revision.marca_ficticia(rut, 'No identificado como ficticio'))
            self.assertTrue(revision.marca_ficticia(rut, marca))
        for cuenta, persona, (rut, marca, cargo) in zip(self.base['auth_user'].filas,
                self.base['administracion_trabajador'].filas, revision.CUENTAS_OFFLINE):
            cuenta.update(username=rut, first_name=marca)
            persona.update(rut=rut, cargo=cargo)
        self.assertEqual(self.revisar(), [])

    def test_claves_privadas_rechazan_entrada_sin_terminal(self):
        from herramientas.locales import preparar_ensayo_offline as p
        with patch.object(p.sys, 'stdin', SimpleNamespace(isatty=lambda: False)), \
                patch.object(p.getpass, 'getpass') as entrada, self.assertRaises(p.e.ErrorEjecucion):
            p.solicitar_claves()
        entrada.assert_not_called()

    def test_claves_privadas_no_permiten_fallback_con_eco(self):
        from herramientas.locales import preparar_ensayo_offline as p
        import warnings
        def advertir(*args):
            warnings.warn('Entrada privada no disponible', p.getpass.GetPassWarning)
        with patch.object(p.sys, 'stdin', SimpleNamespace(isatty=lambda: True)), \
                patch.object(p.getpass, 'getpass', side_effect=advertir), \
                self.assertRaises(p.getpass.GetPassWarning):
            p.solicitar_claves()

    def test_claves_privadas_validas_y_confirmacion_sin_exponer_valores(self):
        from herramientas.locales import preparar_ensayo_offline as p
        import secrets
        claves = [secrets.token_urlsafe(24), secrets.token_urlsafe(24)]
        with patch.object(p.sys, 'stdin', SimpleNamespace(isatty=lambda: True)), \
                patch.object(p.getpass, 'getpass', side_effect=[claves[0], claves[0], claves[1], claves[1]]), \
                redirect_stdout(StringIO()) as salida:
            resultado = p.solicitar_claves()
        self.assertTrue(resultado == claves)
        self.assertTrue(all(c not in salida.getvalue() for c in claves))
        with patch.object(p.sys, 'stdin', SimpleNamespace(isatty=lambda: True)), \
                patch.object(p.getpass, 'getpass', side_effect=claves), self.assertRaises(p.e.ErrorEjecucion) as error:
            p.solicitar_claves()
        self.assertTrue(all(c not in str(error.exception) for c in claves))

    def test_tarifa_legada_sin_clave_y_perfiles_id_int_long(self):
        from bson.int64 import Int64
        from administracion.models import Tarifa
        fila = self.poner(Tarifa, id=Int64(7), precio=15000, activa=False)
        del fila['clave_automatica']
        meta = next(m for m in self.base['__schema__'].filas if m['name'] == 'administracion_tarifa')
        for tipo_id in ('int', 'long'):
            with self.subTest(tipo_id=tipo_id):
                meta['fields']['id']['type_code'] = tipo_id
                meta['auto']['seq'] = Int64(20)
                self.assertEqual(self.revisar(), [])

    def test_coleccion_faltante(self):
        del self.base['django_session']
        self.assertIn('django_session', ' '.join(self.revisar()))

    def test_metadatos_antiguos_del_trabajador_no_se_reparan(self):
        meta = next(m for m in self.base['__schema__'].filas if m['name'] == 'administracion_trabajador')
        del meta['fields']['rut']
        meta['fields']['id'] = {'type_code': 'long'}
        self.assertIn('administracion_trabajador.rut', ' '.join(self.revisar()))

    def test_campos_ausentes_nulos_y_tipo_erroneo(self):
        fila = self.base['administracion_huerto'].filas[0]
        for modo in ('ausente', 'nulo', 'tipo'):
            with self.subTest(modo=modo):
                fila.pop('tarifa_pago', None)
                if modo != 'ausente': fila['tarifa_pago'] = None if modo == 'nulo' else 'no-numero'
                self.assertIn('administracion_huerto.tarifa_pago', ' '.join(self.revisar()))

    def test_entrega_uuid_indice_ausente_no_unico_sparse_parcial_y_collation(self):
        indices = self.base['administracion_registrocosecha'].indices
        original = next(i for i in indices if i['key'] == {'entrega_uuid': 1})
        for cambio in ({'unique': False}, {'sparse': True}, {'partialFilterExpression': {}},
                       {'collation': {'locale': 'es'}}):
            with self.subTest(cambio=cambio):
                original.update(cambio)
                self.assertIn('administracion_registrocosecha.entrega_uuid', ' '.join(self.revisar()))
                original.clear(); original.update(name='uq_entrega_uuid', key={'entrega_uuid': 1}, unique=True)
        indices.remove(original)
        self.assertIn('administracion_registrocosecha.entrega_uuid', ' '.join(self.revisar()))

    def test_tarifas_0020_incompletas(self):
        self.base['administracion_tarifa'].indices.pop()
        self.assertIn('0020', ' '.join(self.revisar()))

    def test_clave_automatica_incoherente(self):
        from administracion.models import Tarifa
        datos = tarifas.datos_tarifa(1, 'CAPACHO', 500)
        self.poner(Tarifa, id=7, **datos)
        self.assertEqual(self.revisar(), [])
        self.base['administracion_tarifa'].filas[0]['precio'] = 700
        self.assertIn('incompatibles', ' '.join(self.revisar()))

    def test_contador_insuficiente(self):
        meta = next(m for m in self.base['__schema__'].filas if m['name'] == 'auth_user')
        meta['auto']['seq'] = 0
        self.assertIn('Contador incompatible: auth_user', self.revisar())

    def test_cuentas_inactivas_privilegiadas_o_sin_password_utilizable(self):
        cuenta = self.base['auth_user'].filas[0]
        for campo, valor in (('is_active', False), ('is_staff', True), ('is_superuser', True), ('password', '!')):
            with self.subTest(campo=campo):
                antes = deepcopy(cuenta); cuenta[campo] = valor
                self.assertIn('No hay Planillera', ' '.join(self.revisar()))
                cuenta.clear(); cuenta.update(antes)

    def test_grupo_administrador_no_es_candidato(self):
        from django.contrib.auth.models import Group, User
        self.poner(Group, id=1, name='Administrador AgroKODIT')
        self.poner(User.groups.through, id=1, user_id=1, group_id=1)
        self.assertIn('No hay Planillera', ' '.join(self.revisar()))

    def test_no_presume_que_cualquier_cuenta_es_ficticia(self):
        self.base['auth_user'].filas[0]['username'] = 'cuenta-no-identificada-como-ficticia'
        self.assertIn('No hay Planillera', ' '.join(self.revisar()))

    def test_miembro_colectivo_o_individual_queda_fuera_de_esta_ficha(self):
        from administracion.models import MiembroCuadrilla
        self.poner(MiembroCuadrilla, trabajador_id='99000112-K', cuadrilla_id=uuid.uuid4())
        self.assertIn('No hay pareja', ' '.join(self.revisar()))

    def test_cuartel_ajeno_relaciones_faltantes_y_tarifa_invalida(self):
        for tabla, campo, valor in (('administracion_trabajador', 'cuartel_asignado_id', 9),
                ('administracion_cuartel', 'huerto_id', 9), ('administracion_huerto', 'predio_id', 9),
                ('administracion_huerto', 'tipo_unidad', 'BIN'), ('administracion_huerto', 'tarifa_pago', -1)):
            with self.subTest(tabla=tabla, campo=campo):
                fila = self.base[tabla].filas[0]; anterior = fila[campo]; fila[campo] = valor
                self.assertIn('No hay pareja', ' '.join(self.revisar()))
                fila[campo] = anterior

    def test_cuartel_autorizado_por_cuadrilla_de_la_planillera(self):
        from administracion.models import Cuadrilla
        self.base['administracion_trabajador'].filas[0]['cuartel_asignado_id'] = None
        self.poner(Cuadrilla, nombre='FICTICIA', cuartel_id=1, planillera_id=1, modalidad_pago='INDIVIDUAL')
        self.assertEqual(self.revisar(), [])

    def test_bloqueo_reciente_del_trabajador(self):
        self.base['administracion_trabajador'].filas[1]['ultima_entrega_en'] = datetime.now(timezone.utc)
        self.assertIn('No hay pareja', ' '.join(self.revisar()))

    def test_cosecha_reciente_sin_reserva(self):
        from administracion.models import RegistroCosecha
        self.poner(RegistroCosecha, id=1, trabajador_id='99000112-K', cuartel_id=1, tarifa_id=1,
                   registrada_en=datetime.utcnow())
        self.assertIn('No hay pareja', ' '.join(self.revisar()))

    def test_qr_bson_legacy_y_standard(self):
        from bson.binary import Binary, STANDARD, PYTHON_LEGACY
        fila = self.base['administracion_trabajador'].filas[1]
        for formato in (PYTHON_LEGACY, STANDARD):
            fila['qr_uuid'] = Binary.from_uuid(uuid.uuid4(), formato)
            self.assertEqual(self.revisar(), [])

    def test_destino_fisico_ajeno_no_lee_colecciones(self):
        self.base.name = 'agrokodit_db'
        with patch.object(self.base, 'list_collection_names', side_effect=AssertionError('No leer')), \
                self.assertRaises(revision.ensayo.ErrorEjecucion):
            revision.revisar(self.base, backend)

    def test_opcion_cli_exclusiva_no_arranca_web(self):
        with patch.object(sys, 'argv', ['probar_migraciones_atlas.py', '--revisar-offline']), \
                patch.object(revision, 'main', return_value=7) as ejecutar:
            self.assertEqual(revision.ensayo.main(), 7)
            ejecutar.assert_called_once_with()
        with patch.object(sys, 'argv', ['probar_migraciones_atlas.py', '--revisar-offline', '--ejecutar']), \
                redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
            revision.ensayo.main()
        self.assertEqual(error.exception.code, 2)

    def test_salida_no_incluye_identificadores_nombres_ni_hashes(self):
        class Conexiones(dict):
            def close_all(self): pass
        falso = SimpleNamespace(configured=False, configure=lambda **kw: None)
        for motivos, codigo in (([], 0), (['Falta estructura compatible.'], 1)):
            with patch.object(revision.ensayo, 'revisar_entorno'), \
                    patch.object(revision.ensayo, 'leer_variables', return_value=('ficticio.aislado.mongodb.net', 'ensayador-ficticio', 'clave-ficticia')), \
                    patch('django.conf.settings', falso), patch('django.setup'), \
                    patch('django.db.connections', Conexiones(default=self.conexion)), \
                    patch.object(revision.ensayo, 'revisar_conexion', return_value=self.base), \
                    patch.object(revision, 'revisar', return_value=motivos), redirect_stdout(StringIO()) as salida:
                self.assertEqual(revision.main(), codigo)
            texto = salida.getvalue()
            for secreto in ('99000111', 'ficticio_planillera', 'pbkdf2_sha256', 'clave-ficticia', 'ensayador-ficticio'):
                self.assertNotIn(secreto, texto)

    def test_modo_faltan_variables_no_intenta_conectar(self):
        falso = SimpleNamespace(configured=False)
        with patch.object(revision.ensayo, 'revisar_entorno'), patch('django.conf.settings', falso), \
                patch.dict(os.environ, {'AGROKODIT_ENSAYO_HOST': '', 'AGROKODIT_ENSAYO_USER': '',
                                        'AGROKODIT_ENSAYO_PASSWORD': ''}), \
                patch.object(revision.ensayo, 'revisar_conexion') as conectar, redirect_stdout(StringIO()) as salida:
            self.assertEqual(revision.main(), 2)
        conectar.assert_not_called()
        self.assertIn('NO SE PUDO VERIFICAR', salida.getvalue())
        self.assertIn('AGROKODIT_ENSAYO_PASSWORD', salida.getvalue())

    def test_errores_conexion_y_permisos_saneados_antes_de_leer_datos(self):
        from pymongo.errors import OperationFailure, ServerSelectionTimeoutError
        class Conexiones(dict):
            def close_all(self): pass
        for error in (OperationFailure('secreto-no-imprimir', code=18),
                      OperationFailure('secreto-no-imprimir', code=13),
                      ServerSelectionTimeoutError('secreto-no-imprimir')):
            with self.subTest(tipo=type(error).__name__), \
                    patch.object(revision.ensayo, 'revisar_entorno'), \
                    patch.object(revision.ensayo, 'leer_variables', return_value=('ficticio.aislado.mongodb.net', 'ficticio', 'clave-ficticia')), \
                    patch('django.conf.settings', SimpleNamespace(configured=False, configure=lambda **kw: None)), \
                    patch('django.setup'), patch('django.db.connections', Conexiones(default=self.conexion)), \
                    patch.object(revision.ensayo, 'revisar_conexion', side_effect=error), \
                    patch.object(revision, 'revisar') as leer, redirect_stdout(StringIO()) as salida:
                self.assertEqual(revision.main(), 2)
            leer.assert_not_called()
            self.assertIn('NO SE PUDO VERIFICAR', salida.getvalue())
            self.assertNotIn('secreto-no-imprimir', salida.getvalue())

    def test_modo_verificar_conexion_existente_conserva_su_recorrido(self):
        class Conexiones(dict):
            def close_all(self): pass
        with patch.object(sys, 'argv', ['probar_migraciones_atlas.py', '--verificar-conexion']), \
                patch.object(revision.ensayo, 'revisar_entorno'), \
                patch.object(revision.ensayo, 'leer_variables', return_value=('ficticio.aislado.mongodb.net', 'ficticio', 'clave-ficticia')), \
                patch('django.conf.settings', SimpleNamespace(configured=False, configure=lambda **kw: None)), \
                patch('django.setup'), patch('django.db.connections', Conexiones(default=self.conexion)), \
                patch.object(revision.ensayo, 'seleccionar_modo') as seleccionar, \
                patch.object(revision, 'main') as nuevo:
            revision.ensayo.main()
        nuevo.assert_not_called()
        self.assertTrue(seleccionar.call_args.args[3])
        self.assertEqual(seleccionar.call_args.args[4:], (False, False, False))

    def test_preparacion_cli_delega_en_conjunto_sin_arrancar_servidor(self):
        from herramientas.locales import preparar_ensayo_offline as p
        class Conexiones(dict):
            def close_all(self): pass
        with patch.object(revision.ensayo, 'revisar_entorno'), \
                patch.object(revision.ensayo, 'leer_variables', return_value=('ficticio.aislado.mongodb.net', 'ficticio', 'clave-ficticia')), \
                patch('django.conf.settings', SimpleNamespace(configured=False, configure=lambda **kw: None)), \
                patch('django.setup'), patch('django.db.connections', Conexiones(default=self.conexion)), \
                patch.object(revision.ensayo, 'revisar_conexion', return_value=self.base), \
                patch.object(p, 'preparar_conjunto') as conjunto, patch.object(revision, 'preparar_web') as parcial, \
                redirect_stdout(StringIO()) as salida:
            self.assertEqual(revision.main(preparar=True), 0)
        conjunto.assert_called_once_with(self.conexion, 'ficticio.aislado.mongodb.net', 'ficticio')
        parcial.assert_not_called()
        self.assertIn('PREPARACIÓN CONJUNTA CORRECTA', salida.getvalue())

    def test_error_al_cerrar_no_anuncia_listo_ni_expone_error(self):
        class Conexiones(dict):
            def close_all(self): raise RuntimeError('secreto-no-imprimir')
        with patch.object(revision.ensayo, 'revisar_entorno'), \
                patch.object(revision.ensayo, 'leer_variables', return_value=('ficticio.aislado.mongodb.net', 'ficticio', 'clave-ficticia')), \
                patch('django.conf.settings', SimpleNamespace(configured=False, configure=lambda **kw: None)), \
                patch('django.setup'), patch('django.db.connections', Conexiones(default=self.conexion)), \
                patch.object(revision.ensayo, 'revisar_conexion', return_value=self.base) as identidad, \
                patch.object(revision, 'revisar', return_value=[]), redirect_stdout(StringIO()) as salida:
            self.assertEqual(revision.main(), 2)
        self.assertEqual(identidad.call_count, 2)
        self.assertIn('NO SE PUDO VERIFICAR', salida.getvalue())
        self.assertNotIn('LISTO PARA ENSAYO', salida.getvalue())
        self.assertNotIn('secreto-no-imprimir', salida.getvalue())

    def base_ddl(self):
        from tests_ejecutor_migraciones import ColeccionSimulada, BaseSimulada
        class ColeccionDDL(ColeccionSimulada):
            @property
            def filas(self): return self.documentos
            def coincide(self, fila, filtro): return coincide(fila, filtro)
            def aggregate(self, pipeline): return Coleccion.aggregate(self, pipeline)
            def find_one(self, filtro, proyeccion=None, sort=None):
                filas = self.find(filtro, proyeccion)
                if sort:
                    campo, sentido = sort[0]
                    filas.sort(key=lambda f: f.get(campo, -1), reverse=sentido == -1)
                return filas[0] if filas else None
        class BaseDDL(BaseSimulada):
            def create_collection(self, nombre):
                self.assert_ausente(nombre)
                self.colecciones[nombre] = ColeccionDDL()
            def assert_ausente(self, nombre):
                if nombre in self.colecciones: raise AssertionError('No recrear')
        base = BaseDDL()
        objetivos = {'django_session', 'administracion_datoscuenta'}
        for nombre, datos in self.base.items():
            if nombre in objetivos: continue
            coleccion = ColeccionDDL()
            coleccion.documentos = deepcopy(datos.filas)
            coleccion.indices = deepcopy(datos.indices)
            base.colecciones[nombre] = coleccion
        base['__schema__'].documentos = [d for d in base['__schema__'].documentos if d['name'] not in objetivos]
        base['__schema__'].indices = [{'name': '_id_', 'key': {'_id': 1}},
            {'name': 'name_1', 'key': {'name': 1}, 'unique': True}]
        return base

    def ejecutar_ddl(self, base):
        from djongo.base import DjongoClient
        with patch.object(revision.ensayo, 'revisar_conexion', return_value=base), \
                patch.object(backend, 'connection', base), \
                patch.object(backend, 'client_connection', SimpleNamespace()), \
                patch.object(backend, 'djongo_connection', DjongoClient(base)), \
                patch.object(backend, 'ensure_connection'), \
                patch.object(tarifas, 'connections', {'default': backend}), redirect_stdout(StringIO()):
            revision.preparar_web(backend, 'ficticio.aislado.mongodb.net', 'ensayador-ficticio')

    def test_ddl_real_djongo_crea_solo_dos_estructuras_sin_historial(self):
        base = self.base_ddl()
        antes = deepcopy(base)
        self.ejecutar_ddl(base)
        self.assertEqual(set(base.list_collection_names()) - set(antes.list_collection_names()),
                         {'django_session', 'administracion_datoscuenta'})
        for tabla in antes.list_collection_names():
            self.assertEqual(base[tabla].indices, antes[tabla].indices)
            actuales = base[tabla].documentos
            if tabla == '__schema__':
                actuales = [d for d in actuales if d['name'] not in ('django_session', 'administracion_datoscuenta')]
            self.assertEqual(actuales, antes[tabla].documentos)
        self.assertNotIn('django_migrations', base.list_collection_names())
        self.assertEqual(base['django_session'].documentos, [])
        self.assertEqual(base['administracion_datoscuenta'].documentos, [])
        with self.assertRaises(revision.ensayo.ErrorEjecucion):
            self.ejecutar_ddl(base)  # Una segunda ejecución no repara ni repite.

    def test_ddl_historial_o_restos_parciales_impiden_escrituras(self):
        for estado in ('historial', 'coleccion', 'metadatos', 'metadatos_historial'):
            with self.subTest(estado=estado):
                base = self.base_ddl()
                if estado == 'historial': base.create_collection('django_migrations')
                if estado == 'coleccion': base.create_collection('django_session')
                if estado == 'metadatos':
                    base['__schema__'].documentos.append({'_id': 'parcial', 'name': 'django_session', 'fields': {}})
                if estado == 'metadatos_historial':
                    base['__schema__'].documentos.append({'_id': 'historial-parcial', 'name': 'django_migrations', 'fields': {}})
                antes = deepcopy(base)
                with self.assertRaises(revision.ensayo.ErrorEjecucion): self.ejecutar_ddl(base)
                self.assertEqual(base.list_collection_names(), antes.list_collection_names())
                for tabla in antes.list_collection_names():
                    self.assertEqual(base[tabla].documentos, antes[tabla].documentos)
                    self.assertEqual(base[tabla].indices, antes[tabla].indices)

    def test_ddl_fallo_entre_etapas_conserva_primera_sin_continuar_ni_revertir(self):
        base = self.base_ddl()
        editor_real = backend.schema_editor
        llamadas = []
        def editor(**opciones):
            llamadas.append(1)
            if len(llamadas) == 2: raise RuntimeError('Fallo ficticio entre etapas')
            return editor_real(**opciones)
        with patch.object(backend, 'schema_editor', side_effect=editor), self.assertRaises(RuntimeError):
            self.ejecutar_ddl(base)
        self.assertIn('django_session', base.list_collection_names())
        self.assertNotIn('administracion_datoscuenta', base.list_collection_names())
        self.assertNotIn('django_migrations', base.list_collection_names())

    def test_cli_preparacion_es_explicita_y_excluye_revision(self):
        with patch.object(sys, 'argv', ['probar_migraciones_atlas.py', '--preparar-web-offline']), \
                patch.object(revision, 'main', return_value=7) as ejecutar:
            self.assertEqual(revision.ensayo.main(), 7)
        ejecutar.assert_called_once_with(preparar=True)
        with patch.object(sys, 'argv', ['probar_migraciones_atlas.py', '--preparar-web-offline', '--revisar-offline']), \
                redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
            revision.ensayo.main()
        self.assertEqual(error.exception.code, 2)

    def test_ddl_operacion_modificada_no_escribe_ni_la_primera_coleccion(self):
        from django.db import migrations
        from django.db.migrations.loader import MigrationLoader
        cargador = MigrationLoader(None)
        migracion = cargador.disk_migrations[('administracion', '0021_datos_cuenta')]
        for cambio in ('operacion_extra', 'otra_tabla'):
            with self.subTest(cambio=cambio):
                base = self.base_ddl()
                antes = deepcopy(base)
                operaciones = deepcopy(migracion.operations)
                if cambio == 'operacion_extra':
                    operaciones.append(migrations.RunPython(lambda apps, editor: None))
                else:
                    operaciones[0].options['db_table'] = 'otra_tabla_no_autorizada'
                with patch.object(migracion, 'operations', operaciones), \
                        patch('django.db.migrations.loader.MigrationLoader', return_value=cargador), \
                        self.assertRaises(revision.ensayo.ErrorEjecucion):
                    self.ejecutar_ddl(base)
                self.assertEqual(base.list_collection_names(), antes.list_collection_names())
                for tabla in antes.list_collection_names():
                    self.assertEqual(base[tabla].documentos, antes[tabla].documentos)
                    self.assertEqual(base[tabla].indices, antes[tabla].indices)


if __name__ == '__main__':
    unittest.main()
