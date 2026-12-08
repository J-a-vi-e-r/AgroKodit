"""Preparación acotada y reanudable; el CLI siempre valida credenciales exclusivas de ensayo."""
from copy import deepcopy
from datetime import datetime, timezone
import getpass
from hashlib import sha256
from importlib import import_module
import os
from pathlib import Path
import sys
import uuid
import warnings

from bson import BSON, json_util
import probar_migraciones_atlas as e
from herramientas.locales import revisar_ensayo_offline as r


WEB = ('django_session', 'administracion_datoscuenta')
INCREMENTOS = {'auth_user': 2, 'administracion_predio': 1,
               'administracion_huerto': 1, 'administracion_cuartel': 1}


def huella(coleccion, filtro=None):
    filas = sorted(sha256(BSON.encode(d)).digest() for d in coleccion.find(filtro or {}))
    return {'cantidad': len(filas), 'huella': sha256(b''.join(filas)).hexdigest()}


def indices(coleccion):
    return sorted(list(coleccion.list_indexes()), key=lambda i: i['name'])


def especificaciones_web(conexion):
    from django.db import migrations
    from django.db.migrations.loader import MigrationLoader
    cargador = MigrationLoader(None)
    estado = cargador.project_state([('administracion', '0020_tarifa_clave_automatica')])
    actuales = {m._meta.db_table: m for m in r.modelos_necesarios()}
    def firma(modelo):
        return [(c.column, c.db_type(conexion), c.primary_key, c.null, c.unique, c.db_index,
                 getattr(c, 'max_length', None), getattr(c, 'db_constraint', None))
                for c in modelo._meta.concrete_fields]
    resultado = []
    for app, nombre, modelo, tabla in (
            ('sessions', '0001_initial', 'Session', WEB[0]),
            ('administracion', '0021_datos_cuenta', 'DatosCuenta', WEB[1])):
        migracion = cargador.disk_migrations[(app, nombre)]
        futuro = migracion.mutate_state(estado)
        nuevo = futuro.apps.get_model(app, modelo)
        e.exigir(len(migracion.operations) == 1 and isinstance(migracion.operations[0], migrations.CreateModel)
                  and nuevo._meta.db_table == tabla and firma(nuevo) == firma(actuales[tabla]),
                  'La operación web no coincide con el modelo revisado.')
        resultado.append((tabla, migracion, estado, nuevo))
        estado = futuro
    return resultado


def verificar_web(base, conexion, especificacion):
    tabla, _, _, modelo = especificacion
    presente = tabla in base.list_collection_names()
    metas = list(base['__schema__'].find({'name': tabla}))
    if not presente:
        e.exigir(not metas, 'Hay metadatos web parciales; no reparar automáticamente.')
        return False
    campos = {c.column: {'type_code': c.db_type(conexion)} for c in modelo._meta.concrete_fields}
    lista = indices(base[tabla])
    pk = modelo._meta.pk.column
    e.exigir(len(metas) == 1 and set(metas[0]) == {'_id', 'name', 'fields'} and metas[0]['fields'] == campos
              and base[tabla].count_documents({}) == 0 and r.indice_unico(lista, pk)
              and len(lista) == (3 if tabla == WEB[0] else 2),
              'Estructura web parcial o ya utilizada; detener sin reparar.')
    if tabla == WEB[0]:
        e.exigir(any(list(i['key'].items()) == [('expire_date', 1)] and not i.get('unique')
                      and not i.get('sparse') and 'partialFilterExpression' not in i
                      and 'expireAfterSeconds' not in i for i in lista), 'Índice de sesiones inesperado.')
    return True


def solicitar_claves():
    from django.contrib.auth.models import User
    from django.contrib.auth.password_validation import validate_password, MinimumLengthValidator
    e.exigir(sys.stdin.isatty(), 'Se requiere terminal interactiva para introducir contraseñas sin eco.')
    claves = []
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)
        for numero, (rut, marca, _) in enumerate(r.CUENTAS_OFFLINE, 1):
            clave = getpass.getpass('Contraseña privada de la cuenta ficticia ' + str(numero) + ': ')
            repetida = getpass.getpass('Repetir contraseña: ')
            e.exigir(clave == repetida, 'Las contraseñas no coinciden; todavía no se escribió en MongoDB.')
            try:
                validate_password(clave, User(username=rut, first_name=marca))
                validate_password(clave, password_validators=[MinimumLengthValidator(10)])
            except Exception:
                raise e.ErrorEjecucion('La contraseña no cumple los validadores; no se escribió en MongoDB.') from None
            claves.append(clave)
    return claves


def documentos(ref, claves=None):
    from django.contrib.auth.models import User
    from administracion.models import Predio, Huerto, Cuartel, Trabajador
    from administracion.autorregistro import _documento
    ids = ref['ids']
    predio = Predio(id=ids['administracion_predio'][0], nombre='Predio FICTICIO offline v1', ubicacion='Solo ensayo')
    huerto = Huerto(id=ids['administracion_huerto'][0], nombre='Huerto FICTICIO offline v1',
                    predio_id=predio.pk, tipo_unidad='CAPACHO', tarifa_pago=500)
    cuartel = Cuartel(id=ids['administracion_cuartel'][0], nombre='Cuartel FICTICIO offline v1',
                      huerto_id=huerto.pk, hectareas=1)
    instancias = [(Predio._meta.db_table, predio), (Huerto._meta.db_table, huerto), (Cuartel._meta.db_table, cuartel)]
    for n, (rut, marca, cargo) in enumerate(r.CUENTAS_OFFLINE):
        cuenta = User(id=ids['auth_user'][n], username=rut, first_name=marca, last_name='DEMOSTRACION',
                      email='', is_active=True, is_staff=False, is_superuser=False,
                      date_joined=ref['fecha'].replace(tzinfo=timezone.utc))
        if claves is not None:
            cuenta.set_password(claves[n])
        trabajador = Trabajador(rut=rut, usuario_id=cuenta.pk, cargo=cargo,
            qr_uuid=uuid.UUID(ref['qr'][n]), cuartel_asignado_id=cuartel.pk)
        instancias += [('auth_user', cuenta), ('administracion_trabajador', trabajador)]
    return [(tabla, _documento(instancia)) for tabla, instancia in instancias]


def filtro_nuevos(ref, tabla):
    if tabla in ref['ids']:
        return {'id': {'$in': ref['ids'][tabla]}}
    if tabla == 'administracion_trabajador':
        return {'rut': {'$in': [c[0] for c in r.CUENTAS_OFFLINE]}}
    return {'_id': {'$in': []}}


def fixture_presente(base, ref):
    from django.contrib.auth.hashers import identify_hasher
    esperados = documentos(ref)
    presentes = 0
    for tabla, doc in esperados:
        campo = 'rut' if tabla == 'administracion_trabajador' else 'id'
        actual = base[tabla].find_one({campo: doc[campo]})
        if actual is None:
            continue
        presentes += 1
        actual.pop('_id', None)
        if tabla == 'auth_user':
            try:
                identify_hasher(actual.pop('password'))
            except Exception:
                raise e.ErrorEjecucion('La cuenta dedicada tiene contraseña no verificable; no se restablece.') from None
            doc.pop('password')
        e.exigir(actual == doc, 'Un ficticio dedicado difiere de la referencia; no sobrescribir.')
    e.exigir(presentes in (0, len(esperados)), 'Altas ficticias parciales; detenerse sin borrar ni reparar.')
    return bool(presentes)


def conservar(base, ref):
    desde = {m['name']: deepcopy(m) for m in ref['metadatos']}
    listo = fixture_presente(base, ref)
    for tabla, original in ref['tablas'].items():
        nuevos = filtro_nuevos(ref, tabla)
        consulta = {'$nor': [nuevos]}
        e.exigir(huella(base[tabla], consulta) == original['datos'], 'Cambió un documento anterior; detenerse.')
        actuales = indices(base[tabla])
        if tabla == 'administracion_tarifa':
            actuales = [i for i in actuales if i['name'] != 'tarifa_auto_clave_unica']
        e.exigir(actuales == original['indices'], 'Cambió un índice anterior; detenerse.')
    for tabla, meta in desde.items():
        actual = base['__schema__'].find_one({'name': tabla})
        if tabla == 'administracion_tarifa' and actual and 'clave_automatica' in actual.get('fields', {}):
            meta['fields']['clave_automatica'] = {'type_code': 'string'}
        if listo and tabla in INCREMENTOS:
            meta['auto']['seq'] += INCREMENTOS[tabla]
        e.exigir(actual == meta, 'Cambió un descriptor o contador fuera de las etapas autorizadas.')
    nombres = set(base.list_collection_names())
    e.exigir(set(ref['tablas']) <= nombres and nombres <= set(ref['tablas']) | {'__schema__', *WEB},
              'Cambió la lista de colecciones o apareció historial.')
    meta_nombres = [m['name'] for m in base['__schema__'].find({}, {'name': 1})]
    e.exigir(len(meta_nombres) == len(set(meta_nombres))
              and set(meta_nombres) <= set(desde) | set(WEB), 'Aparecieron metadatos imprevistos.')
    return listo


def referencia(base, identidad, ruta):
    if ruta.exists():
        ref = json_util.loads(ruta.read_text(encoding='utf-8'))
        e.exigir(ref.get('version') == 1 and ref.get('identidad') == identidad
                  and set(ref.get('ids', {})) == set(INCREMENTOS), 'Referencia local ajena o incompatible.')
        for tabla, incremento in INCREMENTOS.items():
            inicial = next(m for m in ref['metadatos'] if m['name'] == tabla)['auto']['seq']
            e.exigir(ref['ids'][tabla] == list(range(inicial + 1, inicial + incremento + 1)),
                      'La referencia contiene reservas de identificadores inesperadas.')
        e.exigir(ref.get('cuentas_ficticias') == [
            {'rut_ficticio': rut, 'marca': marca, 'cargo': cargo} for rut, marca, cargo in r.CUENTAS_OFFLINE],
            'Las marcas ficticias de la referencia no coinciden con esta versión.')
        return ref
    e.exigir(not set(WEB).intersection(base.list_collection_names()), 'Falta referencia para estructuras ya creadas.')
    meta = list(base['__schema__'].find({}))
    e.exigir(not any(m['name'] in (*WEB, 'django_migrations') for m in meta), 'Hay restos previos sin referencia.')
    tarifa = next(m for m in meta if m['name'] == 'administracion_tarifa')
    e.exigir(tarifa['auto']['seq'] == 8 and base['administracion_tarifa'].count_documents({}) == 8
              and 'clave_automatica' not in tarifa['fields']
              and base['administracion_tarifa'].count_documents({'clave_automatica': {'$exists': True}}) == 0
              and not any(i['name'] == 'tarifa_auto_clave_unica' or list(i['key'].items()) == [('clave_automatica', 1)]
                          for i in base['administracion_tarifa'].list_indexes()),
              'Tarifas distintas del estado aportado; no iniciar una preparación nueva.')
    ids = {}
    for tabla, incremento in INCREMENTOS.items():
        contador = next(m for m in meta if m['name'] == tabla)['auto']['seq']
        e.exigir(isinstance(contador, int) and not isinstance(contador, bool)
                  and 0 <= contador <= 2147483647 - incremento, 'Contador de altas incompatible.')
        ids[tabla] = list(range(contador + 1, contador + incremento + 1))
    # Un identificador libre puede tener referencias huérfanas: no adjudicarlas a las altas nuevas.
    from django.apps import apps
    nombres = set(base.list_collection_names())
    for modelo in apps.get_models(include_auto_created=True):
        if modelo._meta.db_table not in nombres:
            continue
        for campo in modelo._meta.concrete_fields:
            if campo.is_relation and campo.remote_field.model._meta.db_table in ids:
                reservas = ids[campo.remote_field.model._meta.db_table]
                e.exigir(not base[modelo._meta.db_table].find_one({campo.column: {'$in': reservas}}, {'_id': 1}),
                          'Hay referencias anteriores a identificadores reservados; no crear ficticios ni conceder pertenencias.')
    ruts = [c[0] for c in r.CUENTAS_OFFLINE]
    e.exigir(not base['auth_user'].find_one({'username': {'$in': ruts}}, {'_id': 1})
              and not base['administracion_trabajador'].find_one({'rut': {'$in': ruts}}, {'_id': 1}),
              'Identidad dedicada ocupada sin referencia; no modificar ni duplicar cuentas.')
    ahora = datetime.utcnow()
    ref = {'version': 1, 'identidad': identidad, 'fecha': ahora.replace(microsecond=ahora.microsecond // 1000 * 1000),
           'metadatos': meta, 'ids': ids, 'qr': [str(uuid.uuid4()), str(uuid.uuid4())],
           'cuentas_ficticias': [{'rut_ficticio': rut, 'marca': marca, 'cargo': cargo}
                                 for rut, marca, cargo in r.CUENTAS_OFFLINE],
           'tablas': {n: {'datos': huella(base[n]), 'indices': indices(base[n])}
                      for n in base.list_collection_names() if n != '__schema__'}}
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open('x', encoding='utf-8') as archivo:
        archivo.write(json_util.dumps(ref))
    return ref


def crear_web(base, conexion, especificacion):
    if verificar_web(base, conexion, especificacion):
        return
    tabla, migracion, estado, _ = especificacion
    print('PREPARANDO estructura: ' + tabla)
    with conexion.schema_editor(atomic=False) as editor:
        migracion.apply(estado.clone(), editor)
    e.exigir(verificar_web(base, conexion, especificacion), 'No se verificó la estructura web creada.')


def crear_ficticios(base, ref, claves):
    from pymongo.read_concern import ReadConcern
    from pymongo.write_concern import WriteConcern
    from pymongo import ReadPreference
    filas = documentos(ref, claves)
    def alta(sesion):
        for tabla, incremento in INCREMENTOS.items():
            anterior = ref['ids'][tabla][0] - 1
            resultado = base['__schema__'].update_one(
                {'name': tabla, 'auto.seq': anterior, 'auto.field_names': ['id']},
                {'$inc': {'auto.seq': incremento}}, session=sesion)
            e.exigir(resultado.matched_count == 1, 'Cambió un contador; altas abortadas.')
        for tabla, doc in filas:
            base[tabla].insert_one(deepcopy(doc), session=sesion)
    with base.client.start_session() as sesion:
        sesion.with_transaction(alta, read_concern=ReadConcern('snapshot'),
            write_concern=WriteConcern('majority'), read_preference=ReadPreference.PRIMARY, max_commit_time_ms=5000)


def preparar_conjunto(conexion, host, usuario, ruta=None):
    base = e.revisar_conexion(conexion, host, usuario)
    e.exigir(base.name == 'agrokodit_ensayo' and 'django_migrations' not in base.list_collection_names(),
              'Se exige exclusivamente el ensayo sin historial.')
    identidad = sha256((host + '\0' + usuario + '\0agrokodit_ensayo').encode()).hexdigest()
    if ruta is None:
        e.exigir(bool(os.environ.get('LOCALAPPDATA')), 'Falta LOCALAPPDATA para la referencia privada.')
        ruta = Path(os.environ['LOCALAPPDATA']) / 'AgroKODIT/ensayo_offline' / ('preparacion-v1-' + identidad[:16] + '.json')
    ruta = Path(ruta)
    e.exigir(not ruta.resolve().is_relative_to(Path(e.__file__).resolve().parent),
              'La referencia privada debe guardarse fuera del repositorio.')
    pendientes = r.revisar_campos(base, conexion, [m for m in r.modelos_necesarios() if m._meta.db_table not in WEB])
    e.exigir(set(pendientes) <= {'Campo/metadatos incompatibles: administracion_tarifa.clave_automatica'},
              'Estado previo incompatible: ' + '; '.join(pendientes))
    from administracion.autorregistro import _comprobar_cuentas_mongo
    _comprobar_cuentas_mongo(base)
    e.exigir(r.indice_unico(indices(base['__schema__']), 'name'), 'Falta el índice único de metadatos.')
    from django.contrib.auth.models import User
    from administracion.models import Trabajador, Predio, Huerto, Cuartel
    for modelo in (User, Trabajador, Predio, Huerto, Cuartel):
        e.exigir(not base[modelo._meta.db_table].options().get('validator'),
                  'Hay un validador de colección no ensayado; no iniciar escrituras.')
        permitidas = {(c.column, 1) for c in modelo._meta.concrete_fields if c.primary_key or c.unique}
        for indice in base[modelo._meta.db_table].list_indexes():
            if not indice.get('unique') or list(indice['key'].items()) == [('_id', 1)]:
                continue
            claves_indice = list(indice['key'].items())
            legado_sparse = (modelo is Trabajador and claves_indice == [('id', 1)]
                             and indice.get('sparse') is True and 'partialFilterExpression' not in indice)
            e.exigir(legado_sparse or (len(claves_indice) == 1 and claves_indice[0] in permitidas),
                      'Hay un índice único de cuentas no contemplado; no iniciar escrituras.')
    saludo = base.command('hello')
    wire = saludo.get('maxWireVersion')
    e.exigir(type(saludo.get('logicalSessionTimeoutMinutes')) is int and saludo['logicalSessionTimeoutMinutes'] > 0
              and type(wire) is int and ((saludo.get('setName') and wire >= 7)
                                        or (saludo.get('msg') == 'isdbgrid' and wire >= 8)),
              'No se pudieron verificar requisitos de transacciones nativas.')
    web = especificaciones_web(conexion)
    for especificacion in web:
        verificar_web(base, conexion, especificacion)
    ref = referencia(base, identidad, ruta)
    completo = conservar(base, ref)
    modulo = import_module('administracion.migrations.0020_tarifa_clave_automatica')
    indices_clave = [i for i in base['administracion_tarifa'].list_indexes()
                     if i['name'] == modulo.INDICE or list(i['key'].items()) == [(modulo.CAMPO, 1)]]
    e.exigir(not indices_clave or (len(indices_clave) == 1 and indices_clave[0]['name'] == modulo.INDICE
                                  and modulo._indice_correcto(indices_clave[0])), 'Índice de tarifas inesperado; no sustituir.')
    claves = None if completo else solicitar_claves()  # Antes de cualquier escritura en MongoDB.
    e.exigir(e.revisar_conexion(conexion, host, usuario) is base, 'Cambió la conexión.')
    meta_tarifa = base['__schema__'].find_one({'name': 'administracion_tarifa'})
    if not indices_clave or meta_tarifa['fields'].get(modulo.CAMPO) != {'type_code': 'string'}:
        print('PREPARANDO estructura 0020; conservando las ocho tarifas anteriores.')
        from django.db.migrations.loader import MigrationLoader
        estado = MigrationLoader(None).project_state([('administracion', '0019_invitacion_trabajador')])
        modulo.preparar(estado.apps, type('EditorEnsayo', (), {'connection': conexion})())
    e.exigir(not r.revisar_tarifas(base), 'No se verificó la estructura final de tarifas.')
    conservar(base, ref)
    for especificacion in web:
        e.exigir(e.revisar_conexion(conexion, host, usuario) is base, 'Cambió la conexión.')
        crear_web(base, conexion, especificacion)
        conservar(base, ref)
    if not completo:
        e.exigir(e.revisar_conexion(conexion, host, usuario) is base, 'Cambió la conexión.')
        crear_ficticios(base, ref, claves)
    e.exigir(conservar(base, ref), 'Faltan las altas dedicadas al terminar.')
    motivos = r.revisar(base, conexion)
    e.exigir(not motivos, 'Revisión final incompleta: ' + '; '.join(motivos))
    print('VERIFICADO: legado, contadores autorizados, estructuras y ficticios completos.')
    print('Referencia privada, sin contraseñas: ' + str(ruta))
