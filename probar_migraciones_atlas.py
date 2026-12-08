"""Ensayos manuales independientes, exclusivamente en agrokodit_ensayo."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
from importlib import import_module
from io import StringIO
import os
import re
import secrets
from pathlib import Path
import sys
import uuid
from copy import deepcopy
from itertools import islice

BASE = 'agrokodit_ensayo'
ANTERIOR = '0010_auto_20261011_2326'
MIGRACIONES = ('0011_registrocosecha_datos_entrega', '0012_tarifa_unidades_cosecha')
MIGRACION_HORA = '0013_hora_y_control_entregas'
MIGRACIONES_QR_CUADRILLAS = ('0014_trabajador_qr', '0015_cuadrillas')
MIGRACION_TRAZA = '0016_trazabilidad_cosecha'
MIGRACION_JEFE = '0017_asignacion_jefe_cuadrilla'
MIGRACION_REPORTE = '0018_reporte_jornada'
MIGRACION_INVITACION = '0019_invitacion_trabajador'
TABLA_INVITACION = 'administracion_invitaciontrabajador'
TABLA_REPORTE = 'administracion_reportejornada'
TABLA_JEFE = 'administracion_asignacionjefecuadrilla'
TABLA_INDICE_JORNADA = 'administracion_registrocosecha'
CLAVE_INDICE_JORNADA = [('jornada_cuadrilla_id', 1)]
NOMBRE_INDICE_JORNADA = 'registrocosecha_jornada_cuadrilla_idx'
MARCA_AUTORREGISTRO = 'autorregistro_ensayo_v1'
# Identidad técnica ficticia fija: una reejecución no elige otra persona.
CUERPO_AUTORREGISTRO = '99000181'


class ErrorEjecucion(RuntimeError):
    """Mensajes seguros del ejecutor; nunca incluir errores crudos del servidor."""


class Revision0018NoLista(ErrorEjecucion):
    """Incompatibilidad comprobada mediante lecturas, sin intentar repararla."""


class Revision0019NoLista(ErrorEjecucion):
    """El ensayo de invitaciones no puede continuar con el estado leído."""


class RevisionAutorregistroNoLista(ErrorEjecucion):
    """Estado incompatible; no reparar ni repetir altas automáticamente."""


def exigir(condicion, mensaje):
    if not condicion:
        raise ErrorEjecucion(mensaje)


def revisar_entorno():
    esperado = Path(__file__).resolve().parent / '.venv' / 'Scripts' / 'python.exe'
    exigir(Path(sys.executable).resolve() == esperado.resolve(), 'Utiliza exclusivamente el Python de .venv.')
    exigir(not {'agrokodit.settings', 'agrokodit.datos', 'agrokodit.settings_pruebas'} & set(sys.modules),
           'Ya se cargó otra configuración. Cierra este proceso.')
    exigir(not os.environ.get('DJANGO_SETTINGS_MODULE'),
           'DJANGO_SETTINGS_MODULE debe estar vacío: este ejecutor configura Django de forma independiente.')
    import django
    import djongo
    exigir(django.get_version() == '3.1.12' and djongo.__version__ == '1.3.7',
           'Las versiones no coinciden con Django 3.1.12 y Djongo 1.3.7.')


def leer_variables():
    valores = tuple(os.environ.get('AGROKODIT_ENSAYO_' + nombre, '') for nombre in ('HOST', 'USER', 'PASSWORD'))
    host, usuario, clave = valores
    exigir(all(valores), 'Faltan variables AGROKODIT_ENSAYO_HOST, AGROKODIT_ENSAYO_USER o AGROKODIT_ENSAYO_PASSWORD.')
    exigir(re.fullmatch(r'[a-zA-Z0-9-]+\.[a-zA-Z0-9-]+\.mongodb\.net', host) is not None,
           'El host debe ser un nombre Atlas sin URI, ruta ni credenciales.')
    exigir(usuario.strip() == usuario and usuario not in ('agrokodit_tester',),
           'Utiliza el usuario exclusivo del ensayo, no el de la base de pruebas anterior.')
    return host, usuario, clave


def revisar_destino(destino, host, usuario):
    exigir(destino.get('ENGINE') == 'djongo' and destino.get('NAME') == BASE,
           'El motor o nombre de base no corresponde a las pruebas.')
    cliente = destino.get('CLIENT', {})
    exigir(cliente.get('username') == usuario and cliente.get('authSource') == 'admin',
           'La identidad de pruebas configurada no es la esperada.')
    exigir(cliente.get('host') == f'mongodb+srv://{host}/{BASE}' and cliente.get('tls') is True,
           'El destino de conexión no coincide exactamente con el host y base de pruebas.')


def preparar_configuracion_django(host, usuario, clave):
    # No importar ningún settings ni reutilizar credenciales de otras bases.
    return {
        'SECRET_KEY': secrets.token_urlsafe(48), 'DEBUG': False, 'USE_TZ': True,
        'TIME_ZONE': 'America/Santiago', 'DEFAULT_AUTO_FIELD': 'django.db.models.AutoField',
        'COSECHA_INTERVALO_SEGUNDOS': 30,
        'INSTALLED_APPS': ['django.contrib.auth', 'django.contrib.contenttypes', 'administracion'],
        'DATABASES': {'default': {'ENGINE': 'djongo', 'NAME': BASE, 'ENFORCE_SCHEMA': False,
            'CLIENT': {'host': f'mongodb+srv://{host}/{BASE}', 'username': usuario, 'password': clave,
                       'authSource': 'admin', 'tls': True, 'retryWrites': False,
                       'serverSelectionTimeoutMS': 5000, 'connectTimeoutMS': 5000, 'socketTimeoutMS': 5000}}},
    }


def validar_aislamiento(estado, usuario):
    exigir(estado.get('authenticatedUsers') == [{'user': usuario, 'db': 'admin'}],
           'La identidad autenticada no coincide con el usuario exclusivo del ensayo.')
    exigir(estado.get('authenticatedUserRoles') == [{'role': 'readWrite', 'db': BASE}],
           'Se exige exclusivamente readWrite en agrokodit_ensayo, sin roles adicionales.')
    privilegios = estado.get('authenticatedUserPrivileges')
    exigir(isinstance(privilegios, list) and bool(privilegios), 'No se informaron privilegios efectivos suficientes.')
    acciones_generales = set()
    for privilegio in privilegios:
        exigir(isinstance(privilegio, dict), 'Formato de privilegio no reconocido.')
        recurso, acciones = privilegio.get('resource'), privilegio.get('actions')
        exigir(isinstance(recurso, dict) and set(recurso) == {'db', 'collection'}
               and recurso['db'] == BASE and isinstance(recurso['collection'], str),
               'Privilegios sobre otras bases, globales o de clúster: ensayo rechazado.')
        exigir(isinstance(acciones, list) and bool(acciones) and all(isinstance(a, str) for a in acciones),
               'Formato de acciones autorizadas no reconocido.')
        if recurso['collection'] == '':
            acciones_generales.update(acciones)
    exigir({'find', 'insert', 'update', 'createCollection', 'createIndex', 'listCollections', 'listIndexes'} <= acciones_generales,
           'Faltan privilegios efectivos necesarios para preparar y verificar el ensayo.')


def revisar_conexion(conexion, host, usuario):
    # Se verifica el mismo cliente que Django empleará para escribir, no otro cliente.
    revisar_destino(conexion.settings_dict, host, usuario)
    conexion.ensure_connection()
    exigir(conexion.connection.name == BASE, 'La base seleccionada físicamente no es la de pruebas.')
    try:
        respuesta = conexion.client_connection.admin.command('connectionStatus', showPrivileges=True)
    except Exception as error:
        # El cliente es perezoso: puede autenticar recién al ejecutar este comando.
        # Conservar la excepción como causa, sin imprimir sus argumentos sensibles.
        raise ErrorEjecucion('Al autenticar o consultar connectionStatus: ' + informar_error(error)) from error
    exigir(isinstance(respuesta, dict) and isinstance(respuesta.get('authInfo'), dict),
           'connectionStatus no devolvió authInfo con el formato esperado; no se autoriza ninguna escritura.')
    estado = respuesta['authInfo']
    validar_aislamiento(estado, usuario)
    return conexion.connection


def exigir_base_vacia(base):
    # No intentar limpiar ni reparar una ejecución anterior o una base con contenido.
    for nombre in base.list_collection_names():
        exigir(base[nombre].count_documents({}) == 0,
               'La base contiene documentos previos. Se cancela sin limpiar ni migrar; revisar su estado manualmente.')


def obtener_estado_anterior():
    from django.db.migrations.loader import MigrationLoader
    # Sin conexión al cargador: solo leer los archivos y construir su estado.
    return MigrationLoader(None).project_state([('administracion', ANTERIOR)])


def describir_esquema(estado, conexion):
    esquema = {}
    for modelo in estado.apps.get_models(include_auto_created=True):
        meta = modelo._meta
        exigir(meta.managed and not meta.proxy and not meta.constraints and not meta.indexes,
               'El esquema contiene opciones no soportadas por este preparador controlado.')
        exigir(meta.db_table not in ('__schema__', 'django_migrations') and meta.db_table not in esquema,
               'El estado previo contiene una colección reservada o repetida.')
        campos, indices, automaticos, relaciones = {}, {}, [], {}
        def indice(claves, unico, nombre):
            claves = tuple(claves)
            if claves not in indices or unico:
                indices[claves] = {'key': list(claves), 'unique': unico, 'name': nombre}
        for campo in meta.local_fields:
            tipo = campo.db_type(conexion)
            exigir(tipo in ('int', 'long', 'string', 'bool', 'date', 'double', 'decimal', 'binData'),
                   'Tipo de campo no soportado; no se preparó el esquema.')
            campos[campo.column] = {'type_code': tipo}
            if campo.is_relation:
                relaciones[campo.column] = (campo.remote_field.model._meta.db_table, campo.target_field.column)
            if campo.get_internal_type() in ('AutoField', 'BigAutoField', 'SmallAutoField'):
                automaticos.append(campo.column)
            if campo.primary_key:
                indice([(campo.column, 1)], True, '__primary_key__')
            elif campo.unique:
                indice([(campo.column, 1)], True, 'ensayo_uq_' + campo.column)
            elif campo.db_index:
                indice([(campo.column, 1)], False, 'ensayo_ix_' + campo.column)
        for nombres in meta.unique_together:
            columnas = [meta.get_field(nombre).column for nombre in nombres]
            indice([(columna, 1) for columna in columnas], True, 'ensayo_uq_' + '_'.join(columnas))
        metadatos = {'name': meta.db_table, 'fields': campos}
        if automaticos:
            metadatos['auto'] = {'field_names': automaticos, 'seq': 0}
        esquema[meta.db_table] = {'metadatos': metadatos, 'indices': list(indices.values()), 'relaciones': relaciones}
    exigir(bool(esquema), 'El estado 0010 está vacío.')
    return esquema


def preparar_esquema(base, esquema):
    # Se crea un esquema equivalente, no se afirma haber ejecutado su historia.
    exigir_base_vacia(base)
    reservadas = set(esquema) | {'__schema__', 'django_migrations'}
    exigir(not reservadas.intersection(base.list_collection_names()),
           'Hay colecciones de esquema previas. No se sobrescriben ni eliminan.')
    base.create_collection('__schema__')
    base['__schema__'].create_index('name', unique=True)
    base['__schema__'].create_index('auto')
    for nombre, definicion in esquema.items():
        base.create_collection(nombre)
        for indice in definicion['indices']:
            base[nombre].create_index(indice['key'], name=indice['name'], unique=indice['unique'])
        base['__schema__'].insert_one(definicion['metadatos'].copy())


def verificar_esquema(base, esquema):
    exigir('django_migrations' not in base.list_collection_names(), 'No debe existir historial de migraciones en este ensayo.')
    indices_metadata = list(base['__schema__'].list_indexes())
    exigir(any(list(i['key'].items()) == [('name', 1)] and i.get('unique')
               and not i.get('sparse') and 'partialFilterExpression' not in i for i in indices_metadata),
           'Falta el índice único completo de nombres en __schema__.')
    exigir(any(list(i['key'].items()) == [('auto', 1)] for i in indices_metadata),
           'Falta el índice de contadores de __schema__.')
    for nombre, definicion in esquema.items():
        actual = base['__schema__'].find_one({'name': nombre}, {'_id': 0})
        exigir(actual == definicion['metadatos'], 'Los metadatos o contadores no coinciden con el estado 0010.')
        exigir(base[nombre].count_documents({}) == 0, 'Aparecieron documentos antes de crear los datos ficticios; detenerse.')
        for columna, (tabla, destino) in definicion.get('relaciones', {}).items():
            exigir(tabla in esquema and destino in esquema[tabla]['metadatos']['fields']
                   and actual['fields'][columna] == esquema[tabla]['metadatos']['fields'][destino],
                   'Una relación del esquema anterior tiene un destino o tipo incompatible.')
        indices = list(base[nombre].list_indexes())
        for esperado in definicion['indices']:
            exigir(any(list(i['key'].items()) == esperado['key'] and bool(i.get('unique')) == esperado['unique']
                       and not i.get('sparse') and 'partialFilterExpression' not in i for i in indices),
                   'Un índice requerido no coincide con el estado 0010.')


def ensayar_migracion(nombre, estado, conexion):
    exigir(nombre in MIGRACIONES + (MIGRACION_HORA,) + MIGRACIONES_QR_CUADRILLAS + (MIGRACION_TRAZA, MIGRACION_JEFE, MIGRACION_REPORTE, MIGRACION_INVITACION), 'La operación solicitada no pertenece a los ensayos permitidos.')
    modulo = import_module('administracion.migrations.' + nombre)
    with conexion.schema_editor(atomic=False) as editor:
        nuevo = modulo.Migration(nombre, 'administracion').apply(estado, editor)
    return nuevo


def crear_datos_antiguos(estado):
    modelos = estado.apps
    modelo = lambda nombre: modelos.get_model('administracion', nombre)
    Usuario = modelos.get_model('auth', 'User')
    # Las cuentas son ficticias y tienen contraseña inutilizable: no sirven para entrar.
    persona = Usuario.objects.create(username='ficticio_cosechador', password='!', is_active=True)
    planillera = Usuario.objects.create(username='ficticio_planillera', password='!', is_active=True)
    predio = modelo('Predio').objects.create(nombre='Predio FICTICIO', ubicacion='Solo pruebas')
    huerto = modelo('Huerto').objects.create(nombre='Huerto FICTICIO', predio=predio, tipo_unidad='CAJA', tarifa_pago=500)
    cuartel = modelo('Cuartel').objects.create(nombre='Cuartel FICTICIO', huerto=huerto, hectareas=1)
    trabajador = modelo('Trabajador').objects.create(rut='11111111-1', usuario=persona, cargo='Temporero/a', cuartel_asignado=cuartel)
    modelo('Trabajador').objects.create(rut='22222222-2', usuario=planillera, cargo='Planillera/o')
    tarifa = modelo('Tarifa').objects.create(nombre='Tarifa FICTICIA anterior', tipo_unidad='kilo', precio=150)
    Registro = modelo('RegistroCosecha')
    antiguos = []
    for cantidad in (2, 3):
        registro = Registro.objects.create(trabajador=trabajador, cuartel=cuartel, tarifa=tarifa, cantidad=cantidad)
        antiguos.append({campo: getattr(registro, campo) for campo in
                         ('pk', 'trabajador_id', 'cuartel_id', 'tarifa_id', 'cantidad', 'fecha')})
    return {'antiguos': antiguos, 'planillera_id': planillera.pk, 'rut': trabajador.pk, 'huerto_id': huerto.pk}


def comprobar_historico(datos, base):
    from administracion.models import RegistroCosecha
    identificadores = []
    for esperado in datos['antiguos']:
        registro = RegistroCosecha.objects.get(pk=esperado['pk'])
        exigir(all(getattr(registro, campo) == valor for campo, valor in esperado.items()),
               'Una relación, fecha o cantidad antigua cambió durante la migración.')
        exigir(registro.unidad_aplicada is None and registro.tarifa_aplicada is None,
               'Se asignaron valores históricos desconocidos; se detiene la prueba.')
        identificadores.append(uuid.UUID(str(registro.entrega_uuid)).hex)
    exigir(len(set(identificadores)) == len(identificadores), 'Los UUID antiguos no son distintos.')
    coleccion = base[RegistroCosecha._meta.db_table]
    campo = RegistroCosecha._meta.get_field('entrega_uuid').column
    indices = list(coleccion.list_indexes())
    exigir(any(list(i['key'].items()) == [(campo, 1)] and i.get('unique')
               and not i.get('sparse') and 'partialFilterExpression' not in i for i in indices),
           'No existe un índice UUID único completo.')


def comprobar_duplicado(datos, base):
    from administracion.models import RegistroCosecha
    from pymongo.errors import DuplicateKeyError
    coleccion = base[RegistroCosecha._meta.db_table]
    primero = coleccion.find_one({'id': datos['antiguos'][0]['pk']})
    segundo = coleccion.find_one({'id': datos['antiguos'][1]['pk']})
    exigir(primero is not None and segundo is not None, 'No se localizaron las entregas ficticias para probar el índice.')
    uuid_anterior = segundo['entrega_uuid']
    try:
        # Se intenta cambiar SOLO el UUID de otra entrega ficticia ya creada.
        coleccion.update_one({'_id': segundo['_id']}, {'$set': {'entrega_uuid': primero['entrega_uuid']}})
    except DuplicateKeyError:
        conservado = coleccion.find_one({'_id': segundo['_id']}, {'entrega_uuid': 1})
        exigir(conservado['entrega_uuid'] == uuid_anterior, 'El rechazo de duplicados alteró la entrega ficticia.')
    else:
        raise ErrorEjecucion('El índice aceptó un UUID duplicado. Se detiene sin reparar ni borrar datos.')


def comprobar_servicio(datos, modificar_huerto=True, base=None):
    from django.contrib.auth.models import User
    from administracion.models import Huerto, RegistroCosecha
    from administracion.services import registrar_cosecha
    persona = User.objects.get(pk=datos['planillera_id'])
    huerto = Huerto.objects.get(pk=datos['huerto_id'])
    unidad_original, tarifa_original = huerto.tipo_unidad, huerto.tarifa_pago
    cantidad_anterior = RegistroCosecha.objects.count()
    cuartel_id = datos.get('cuartel_id')
    if cuartel_id is None:
        cuartel_id = datos['antiguos'][0]['cuartel_id']
    identificador = uuid.uuid4()
    registro, creado = registrar_cosecha(usuario=persona, trabajador_rut=datos['rut'], cantidad=2.5, entrega_uuid=identificador)
    exigir(creado, 'La entrega nueva no fue creada.')
    registro.refresh_from_db()
    exigir(uuid.UUID(str(registro.entrega_uuid)) == identificador and registro.cantidad == 2.5
           and registro.unidad_aplicada == unidad_original and registro.tarifa_aplicada == tarifa_original
           and registro.trabajador_id == datos['rut']
           and registro.cuartel_id == cuartel_id,
           'La nueva entrega no conserva UUID, cantidad, unidad o tarifa esperados.')
    if modificar_huerto:
        huerto.tarifa_pago = tarifa_original + 400
        huerto.tipo_unidad = 'BIN'
        huerto.save(update_fields=['tarifa_pago', 'tipo_unidad'])
    registro.refresh_from_db()
    exigir(registro.unidad_aplicada == unidad_original and registro.tarifa_aplicada == tarifa_original,
           'Cambiar el huerto modificó el histórico de una entrega.')
    repetido, creado = registrar_cosecha(usuario=persona, trabajador_rut=datos['rut'], cantidad=2.5, entrega_uuid=identificador)
    exigir(not creado and repetido.pk == registro.pk, 'Un reintento de sincronización creó otra entrega.')
    exigir(RegistroCosecha.objects.count() == cantidad_anterior + 1, 'El número final de entregas no coincide.')
    if base is None:
        from django.db import connection
        base = connection.connection
    contador = base['__schema__'].find_one({'name': RegistroCosecha._meta.db_table})
    exigir(contador['auto']['field_names'] == ['id'] and contador['auto']['seq'] >= registro.pk,
           'El contador de Djongo no avanzó correctamente al guardar la entrega.')


def recuperar_datos_ficticios():
    # Solo reutilizar las identidades y terrenos creados por este ejecutor.
    from django.contrib.auth.models import User
    from administracion.models import Trabajador, RegistroCosecha
    planillera = User.objects.get(username='ficticio_planillera')
    persona = User.objects.get(username='ficticio_cosechador')
    perfil = Trabajador.objects.get(usuario_id=planillera.pk)
    trabajador = Trabajador.objects.get(usuario_id=persona.pk)
    exigir(planillera.is_active and persona.is_active
           and perfil.rut == '22222222-2' and perfil.cargo.strip().casefold() == 'planillera/o'
           and trabajador.rut == '11111111-1' and trabajador.cargo == 'Temporero/a',
           'Los usuarios ficticios existentes no coinciden con el ensayo o no están activos.')
    exigir(trabajador.cuartel_asignado_id is not None, 'El cosechador ficticio no tiene cuartel asignado.')
    cuartel = trabajador.cuartel_asignado
    huerto = cuartel.huerto
    exigir(cuartel.nombre == 'Cuartel FICTICIO' and huerto.nombre == 'Huerto FICTICIO'
           and huerto.predio.nombre == 'Predio FICTICIO',
           'Los terrenos no corresponden a los datos ficticios esperados.')
    return {'planillera_id': planillera.pk, 'rut': trabajador.pk, 'cuartel_id': cuartel.pk,
            'huerto_id': huerto.pk, 'tabla_registros': RegistroCosecha._meta.db_table}


def verificar_estado_existente(base, datos):
    exigir('django_migrations' not in base.list_collection_names(), 'Se detectó un historial inesperado; detenerse.')
    nombre = datos['tabla_registros']
    metadatos = base['__schema__'].find_one({'name': nombre})
    exigir(isinstance(metadatos, dict), 'Faltan los metadatos del esquema ya ensayado.')
    esperados = {'entrega_uuid': 'string', 'unidad_aplicada': 'string', 'tarifa_aplicada': 'int'}
    exigir(all(metadatos.get('fields', {}).get(campo, {}).get('type_code') == tipo
               for campo, tipo in esperados.items()), 'No están preparados los campos nuevos de RegistroCosecha.')
    contador = metadatos.get('auto', {})
    exigir(contador.get('field_names') == ['id'] and isinstance(contador.get('seq'), int) and contador['seq'] >= 0,
           'Falta el contador válido de registros; no se intenta repararlo.')
    exigir(any(list(indice['key'].items()) == [('entrega_uuid', 1)] and indice.get('unique')
               and not indice.get('sparse') and 'partialFilterExpression' not in indice
               for indice in base[nombre].list_indexes()),
           'Falta el índice UUID único completo; no se crea automáticamente.')


def ejecutar_solo_servicio(conexion, host, usuario):
    base = ejecutar_fase('Solo etapa 10: identidad, destino y permisos',
                         lambda: revisar_conexion(conexion, host, usuario))
    datos = ejecutar_fase('Reutilizar datos ficticios existentes (solo lectura)', recuperar_datos_ficticios)
    ejecutar_fase('Verificar campos, índice UUID y contador (solo lectura)', lambda: verificar_estado_existente(base, datos))
    ejecutar_fase('10. Registrar entrega y reintentar sin duplicarla',
                  lambda: comprobar_servicio(datos, modificar_huerto=False, base=base))
    print('Etapa 10 completada: una entrega ficticia nueva; su reintento no agregó otra. No se repitieron migraciones ni se modificó el huerto.')


def capturar_estado(base):
    # Comparación en memoria exclusivamente dentro de la base ficticia autorizada.
    # No guardar ni imprimir documentos. Detenerse si el volumen no es el esperado.
    copia = {}
    total = 0
    for nombre in base.list_collection_names():
        documentos = list(islice(base[nombre].find({}), 10001 - total))
        total += len(documentos)
        exigir(total <= 10000, 'El ensayo contiene demasiados documentos para esta comprobación controlada.')
        copia[nombre] = {
            'documentos': deepcopy(documentos),
            'indices': sorted(list(base[nombre].list_indexes()), key=lambda indice: indice['name']),
        }
    return copia


def verificar_conservacion_0013(antes, despues, estado_previo):
    exigir(set(antes) == set(despues), 'Cambió la lista de colecciones durante 0013.')
    Registro = estado_previo.apps.get_model('administracion', 'RegistroCosecha')
    Trabajador = estado_previo.apps.get_model('administracion', 'Trabajador')
    nuevos = {
        Registro._meta.db_table: {'registrada_en': 'date'},
        Trabajador._meta.db_table: {'ultima_entrega_en': 'date', 'ultima_entrega_uuid': 'string'},
    }
    for nombre, copia in antes.items():
        esperado = deepcopy(copia['documentos'])
        for documento in esperado:
            for campo in nuevos.get(nombre, {}):
                documento.setdefault(campo, None)
            if nombre == '__schema__' and documento.get('name') in nuevos:
                campos = documento.setdefault('fields', {})
                for campo, tipo in nuevos[documento['name']].items():
                    exigir(campo not in campos or campos[campo].get('type_code') == tipo,
                           'Un metadato previo de hora/control es incompatible.')
                    campos.setdefault(campo, {'type_code': tipo})
        # Comparar por _id: el orden natural de una colección no es una garantía.
        esperados = {d['_id']: d for d in esperado}
        actuales = {d['_id']: d for d in despues[nombre]['documentos']}
        exigir(esperados == actuales, '0013 cambió datos anteriores o no preparó correctamente los campos nuevos.')
        exigir(copia['indices'] == despues[nombre]['indices'], '0013 modificó índices existentes.')


def ejecutar_solo_hora(conexion, host, usuario):
    base = ejecutar_fase('0013: comprobar identidad, destino y privilegios',
                         lambda: revisar_conexion(conexion, host, usuario))
    datos = ejecutar_fase('Comprobar las identidades ficticias existentes (solo lectura)', recuperar_datos_ficticios)
    ejecutar_fase('Comprobar campos, UUID y contador previos (solo lectura)', lambda: verificar_estado_existente(base, datos))
    from django.db.migrations.loader import MigrationLoader
    # Solo cargar el estado del grafo; NO ejecutar las operaciones 0001–0012.
    previo = MigrationLoader(None).project_state([('administracion', MIGRACIONES[-1])])
    antes = ejecutar_fase('Capturar datos, metadatos, contadores e índices en memoria', lambda: capturar_estado(base))
    ejecutar_fase('Revalidar permisos antes de escribir', lambda: revisar_conexion(conexion, host, usuario))
    ejecutar_fase('Aplicar únicamente las operaciones 0013', lambda: ensayar_migracion(MIGRACION_HORA, previo.clone(), conexion))
    despues = ejecutar_fase('Leer el estado posterior (solo lectura)', lambda: capturar_estado(base))
    ejecutar_fase('Verificar conservación de registros, relaciones, UUID, tarifas e índices',
                  lambda: verificar_conservacion_0013(antes, despues, previo))
    print('0013 validada: horas antiguas desconocidas en NULL; datos y valores conocidos conservados. Sin ejecutar 0011/0012, crear entregas ni registrar historial ficticio.')


def indice_completo(indices, claves, unico=True):
    return any(list(indice['key'].items()) == claves and bool(indice.get('unique')) == unico
               and not indice.get('sparse') and 'partialFilterExpression' not in indice for indice in indices)


def verificar_estado_0013(copia, estado, conexion):
    esquema = describir_esquema(estado, conexion)
    exigir('django_migrations' not in copia, 'El ensayo no admite historial de migraciones registrado.')
    exigir(set(esquema) <= set(copia) and '__schema__' in copia, 'Faltan colecciones del estado posterior a 0013.')
    metadatos = {documento['name']: documento for documento in copia['__schema__']['documentos']}
    exigir(len(metadatos) == len(copia['__schema__']['documentos']) and set(metadatos) == set(esquema),
           'El esquema contiene metadatos ausentes, repetidos o de un ensayo parcial.')
    exigir(indice_completo(copia['__schema__']['indices'], [('name', 1)]), 'Falta el índice único de metadatos.')
    exigir(indice_completo(copia['__schema__']['indices'], [('auto', 1)], False), 'Falta el índice anterior de contadores.')
    for nombre, definicion in esquema.items():
        actual = metadatos[nombre]
        exigir(actual.get('fields') == definicion['metadatos']['fields'], 'Los campos no corresponden exactamente al estado 0013; no se reparan.')
        for esperado in definicion['indices']:
            exigir(indice_completo(copia[nombre]['indices'], esperado['key'], esperado['unique']), 'Falta un índice requerido del estado 0013.')
        if 'auto' in definicion['metadatos']:
            contador = actual.get('auto', {})
            columnas = definicion['metadatos']['auto']['field_names']
            exigir(contador.get('field_names') == columnas and type(contador.get('seq')) is int,
                   'Un contador anterior es incompatible.')
            valores = [documento.get(campo) for documento in copia[nombre]['documentos'] for campo in columnas]
            exigir(all(type(valor) is int for valor in valores) and contador['seq'] >= max([0] + valores),
                   'Un contador anterior está por debajo de los identificadores existentes.')
        for columna, (tabla, destino) in definicion['relaciones'].items():
            existentes = {documento.get(destino) for documento in copia[tabla]['documentos']}
            exigir(all(documento.get(columna) is None or documento[columna] in existentes for documento in copia[nombre]['documentos']),
                   'Hay relaciones anteriores sin destino; se cancela antes de escribir.')
    Registro = estado.apps.get_model('administracion', 'RegistroCosecha')
    Trabajador = estado.apps.get_model('administracion', 'Trabajador')
    registros = copia[Registro._meta.db_table]['documentos']
    trabajadores = copia[Trabajador._meta.db_table]['documentos']
    usuarios = copia[estado.apps.get_model('auth', 'User')._meta.db_table]['documentos']
    exigir({'ficticio_planillera', 'ficticio_cosechador'} <= {documento.get('username') for documento in usuarios},
           'No están las identidades ficticias del ensayo anterior; no se continúa.')
    exigir(bool(registros) and bool(trabajadores), 'Faltan los datos ficticios del ensayo anterior.')
    exigir(all('registrada_en' in documento and 'jornada_cuadrilla_id' not in documento for documento in registros)
           and all('ultima_entrega_en' in documento and 'ultima_entrega_uuid' in documento and 'qr_uuid' not in documento for documento in trabajadores),
           'Faltan campos de 0013 o hay cambios parciales de 0014/0015; no se continúa.')
    try:
        identificadores = [uuid.UUID(str(documento['entrega_uuid'])) for documento in registros]
    except (KeyError, ValueError, TypeError, AttributeError):
        raise ErrorEjecucion('Hay UUID anteriores ausentes o incompatibles.') from None
    exigir(len(set(identificadores)) == len(identificadores), 'Hay UUID anteriores repetidos.')
    posteriores = {'administracion_cuadrilla', 'administracion_miembrocuadrilla', 'administracion_jornadacuadrilla', 'administracion_bincuadrilla'}
    exigir(not posteriores & set(copia), 'Existen colecciones de 0015; revisar el intento anterior sin repetirlo.')
    # No ejecutar dependencias: solo justificar en memoria el punto de partida real.
    primera = import_module('administracion.migrations.' + MIGRACIONES_QR_CUADRILLAS[0]).Migration
    segunda = import_module('administracion.migrations.' + MIGRACIONES_QR_CUADRILLAS[1]).Migration
    exigir(primera.dependencies == [('administracion', MIGRACION_HORA)] and
           ('administracion', MIGRACIONES_QR_CUADRILLAS[0]) in segunda.dependencies,
           'Las dependencias de las operaciones nuevas cambiaron.')


def verificar_cambios_migracion(antes, despues, estado, nombre, conexion):
    trabajadores = estado.apps.get_model('administracion', 'Trabajador')._meta.db_table
    registros = estado.apps.get_model('administracion', 'RegistroCosecha')._meta.db_table
    qr = nombre == MIGRACIONES_QR_CUADRILLAS[0]
    nuevas = set() if qr else {estado.apps.get_model('administracion', modelo)._meta.db_table
                               for modelo in ('Cuadrilla', 'MiembroCuadrilla', 'JornadaCuadrilla', 'BinCuadrilla')}
    exigir(set(despues) == set(antes) | nuevas, 'La operación creó o eliminó colecciones no previstas.')
    tabla, campo = (trabajadores, 'qr_uuid') if qr else (registros, 'jornada_cuadrilla_id')
    for coleccion, datos in antes.items():
        actuales = {documento['_id']: documento for documento in despues[coleccion]['documentos']}
        esperados = deepcopy(datos['documentos'])
        for documento in esperados:
            if coleccion == tabla:
                if qr:
                    valor = actuales.get(documento['_id'], {}).get(campo)
                    exigir(isinstance(valor, uuid.UUID) and valor.version == 4, 'Un trabajador no recibió un QR aleatorio válido.')
                    documento[campo] = valor
                else:
                    documento[campo] = None
            if coleccion == '__schema__' and documento.get('name') == tabla:
                documento['fields'][campo] = {'type_code': 'string'}
        if coleccion == '__schema__':
            actuales = {clave: documento for clave, documento in actuales.items() if documento.get('name') not in nuevas}
        exigir({documento['_id']: documento for documento in esperados} == actuales,
               'Una operación modificó registros, relaciones, tarifas, UUID o contadores anteriores.')
        indices = despues[coleccion]['indices']
        exigir(all(indice in indices for indice in datos['indices']), 'Cambió o desapareció un índice anterior.')
        extras = [indice for indice in indices if indice not in datos['indices']]
        exigir(not extras or (qr and coleccion == tabla and all(
            list(indice['key'].items()) == [('qr_uuid', 1)] and indice.get('unique') and not indice.get('sparse') and 'partialFilterExpression' not in indice for indice in extras)),
            'Apareció un índice no previsto en una colección anterior.')
    if qr:
        valores = [documento['qr_uuid'] for documento in despues[trabajadores]['documentos']]
        exigir(len(valores) == len(set(valores)) and indice_completo(despues[trabajadores]['indices'], [('qr_uuid', 1)]),
               'Los QR o su índice único no quedaron preparados.')
    else:
        esquema = describir_esquema(estado, conexion)
        metadata = {documento['name']: documento for documento in despues['__schema__']['documentos']}
        exigir(set(metadata) == {documento['name'] for documento in antes['__schema__']['documentos']} | nuevas,
               'Aparecieron metadatos inesperados.')
        for coleccion in nuevas:
            exigir(not despues[coleccion]['documentos'] and metadata[coleccion]['fields'] == esquema[coleccion]['metadatos']['fields'],
                   'Una colección nueva tiene campos o datos no previstos.')
            for indice in esquema[coleccion]['indices']:
                exigir(indice_completo(despues[coleccion]['indices'], indice['key'], indice['unique']), 'Falta un índice de las cuadrillas nuevas.')


def verificar_conservacion_final(antes, despues, adicionales=()):
    exigir(set(antes) == set(despues) and 'django_migrations' not in despues, 'Cambió la lista de colecciones o apareció historial.')
    permitidas = {'auth_user'} | {'administracion_' + modelo for modelo in (
        'predio', 'huerto', 'cuartel', 'trabajador', 'tarifa', 'registrocosecha', 'cuadrilla', 'miembrocuadrilla', 'jornadacuadrilla', 'bincuadrilla')}
    permitidas.update(adicionales)
    for nombre, datos in antes.items():
        actuales = {documento['_id']: documento for documento in despues[nombre]['documentos']}
        for original in datos['documentos']:
            esperado = deepcopy(original)
            if nombre == '__schema__' and 'auto' in esperado:
                actual = actuales.get(original['_id'], {}).get('auto', {}).get('seq')
                tabla = original['name']
                nuevas_filas = tabla in permitidas and len(despues[tabla]['documentos']) > len(antes[tabla]['documentos'])
                if nuevas_filas:
                    exigir(type(actual) is int and actual >= esperado['auto']['seq'] and actual >= max(
                        [0] + [documento[campo] for documento in despues[tabla]['documentos'] for campo in esperado['auto']['field_names']]),
                        'Un contador retrocedió o no cubre los identificadores nuevos.')
                    esperado['auto']['seq'] = actual
            exigir(actuales.get(original['_id']) == esperado, 'El ensayo alteró o eliminó un documento anterior.')
        if nombre not in permitidas:
            exigir(len(actuales) == len(datos['documentos']), 'Se insertaron documentos en una colección ajena al ensayo.')
        exigir(datos['indices'] == despues[nombre]['indices'], 'Las pruebas funcionales cambiaron índices.')


def comprobar_rechazo_unico(base, tabla, filtro, campo, valor):
    from pymongo.errors import DuplicateKeyError
    exigir(indice_completo(list(base[tabla].list_indexes()), [(campo, 1)]), 'Falta el índice único antes de probar duplicados.')
    anterior = base[tabla].find_one(filtro)
    exigir(anterior is not None and anterior[campo] != valor, 'Faltan datos ficticios distintos para probar el índice.')
    try:
        base[tabla].update_one(filtro, {'$set': {campo: valor}})
    except DuplicateKeyError:
        exigir(base[tabla].find_one(filtro) == anterior, 'El rechazo de duplicados alteró un documento ficticio.')
    else:
        raise ErrorEjecucion('El índice aceptó un duplicado ficticio; detenerse sin limpiar ni reparar.')


def comprobar_qr_cuadrillas(base):
    from datetime import timedelta
    from unittest.mock import patch
    from django.contrib.auth.models import User
    from django.core.exceptions import PermissionDenied, ValidationError
    from django.utils import timezone
    from administracion.models import Predio, Huerto, Cuartel, Trabajador, MiembroCuadrilla, RegistroCosecha, BinCuadrilla
    from administracion.services import registrar_cosecha
    from administracion.servicios_cuadrillas import guardar_cuadrilla, registrar_bin, obtener_jornada, resumen_jornada, cerrar_jornada, ganancias_cuadrilla
    prefijo = 'ensayo_qr_' + uuid.uuid4().hex[:12]
    admin = User.objects.create(username=prefijo + '_admin', password='!', is_active=True, is_staff=True)
    plan = User.objects.create(username=prefijo + '_plan', password='!', is_active=True)
    Trabajador.objects.create(rut='P' + uuid.uuid4().hex[:8] + '-0', usuario=plan, cargo='Planillera/o')
    predio = Predio.objects.create(nombre=prefijo, ubicacion='Datos ficticios, sin información personal')
    grupos, personas, huertos = {}, {}, {}
    for modo, unidad, precio, numero in (('colectiva', 'BIN', 10001, 2), ('capacho', 'CAPACHO', 500, 1), ('caja', 'CAJA', 700, 1)):
        huerto = Huerto.objects.create(nombre=prefijo + modo, predio=predio, tipo_unidad=unidad, tarifa_pago=precio)
        cuartel = Cuartel.objects.create(nombre=prefijo + modo, huerto=huerto, hectareas=1)
        personas[modo] = []
        for indice in range(numero):
            usuario = User.objects.create(username=prefijo + modo + str(indice), password='!', is_active=True)
            trabajador = Trabajador.objects.create(rut='T' + uuid.uuid4().hex[:8] + '-0', usuario=usuario, cargo='Temporero/a', cuartel_asignado=cuartel)
            personas[modo].append(trabajador)
        grupos[modo] = guardar_cuadrilla(usuario=admin, datos={
            'nombre': prefijo + modo, 'cuartel': cuartel.pk, 'planillera': plan.pk,
            'modalidad_pago': 'COLECTIVO_BIN' if modo == 'colectiva' else 'INDIVIDUAL',
            'trabajadores': [trabajador.pk for trabajador in personas[modo]],
        })
        exigir(grupos[modo].planillera_id == plan.pk and grupos[modo].cuartel_id == cuartel.pk
               and all(MiembroCuadrilla.objects.get(trabajador_id=trabajador.pk).cuadrilla_id == grupos[modo].pk for trabajador in personas[modo]),
               'Las relaciones de la cuadrilla, sus integrantes o planillera no coinciden.')
        huertos[modo] = huerto
    for accion in (
        lambda: registrar_bin(usuario=admin, cuadrilla_id=grupos['colectiva'].pk, entrega_uuid=uuid.uuid4()),
        lambda: registrar_cosecha(usuario=admin, trabajador_qr=personas['capacho'][0].qr_uuid, cantidad=1, entrega_uuid=uuid.uuid4()),
    ):
        try:
            accion()
        except PermissionDenied:
            pass
        else:
            raise ErrorEjecucion('Un usuario sin rol de planillera pudo registrar producción.')
    # Reloj ficticio de la jornada: prueba el intervalo real sin dormir ni cambiar la configuración.
    momento = timezone.localtime().replace(hour=12, minute=0, second=0, microsecond=0)
    entregas = []
    for modo, indice, cantidad, segundos in (('colectiva', 0, 1, 0), ('colectiva', 0, 1, 60), ('colectiva', 1, 1, 0), ('capacho', 0, 1, 0), ('caja', 0, 2.5, 0)):
        trabajador = personas[modo][indice]
        clave = uuid.uuid4()
        with patch('administracion.services.timezone.now', return_value=momento + timedelta(seconds=segundos)):
            registro, creado = registrar_cosecha(usuario=plan, trabajador_qr=trabajador.qr_uuid, cantidad=cantidad, entrega_uuid=clave)
            repetido, nuevo = registrar_cosecha(usuario=plan, trabajador_qr=trabajador.qr_uuid, cantidad=cantidad, entrega_uuid=clave)
            exigir(creado and not nuevo and repetido.pk == registro.pk, 'El servicio duplicó una entrega ficticia.')
            if modo == 'colectiva' and indice == 0 and segundos == 0:
                try:
                    registrar_cosecha(usuario=plan, trabajador_qr=trabajador.qr_uuid, cantidad=1, entrega_uuid=uuid.uuid4())
                except ValidationError as error:
                    exigir(getattr(error, 'code', None) == 'cooldown', 'El segundo escaneo se rechazó por un motivo distinto al intervalo.')
                else:
                    raise ErrorEjecucion('El servicio aceptó un segundo escaneo inmediato con UUID diferente.')
        exigir(registro.trabajador_id == trabajador.pk and registro.cuartel_id == grupos[modo].cuartel_id and registro.registrada_en is not None,
               'La entrega no conservó sus relaciones, fecha u hora.')
        entregas.append(registro)
    bines = []
    for modo, grupo in grupos.items():
        clave = uuid.uuid4()
        bin, creado = registrar_bin(usuario=plan, cuadrilla_id=grupo.pk, entrega_uuid=clave)
        repetido, nuevo = registrar_bin(usuario=plan, cuadrilla_id=grupo.pk, entrega_uuid=clave)
        exigir(creado and not nuevo and repetido.pk == bin.pk and bin.planillera_id == plan.pk, 'Se duplicó un bin o se perdió su planillera.')
        exigir(bin.tarifa_aplicada == (10001 if modo == 'colectiva' else 0), 'Los bines individuales generaron pago o se perdió la tarifa colectiva.')
        bines.append(bin)
    jornada = obtener_jornada(grupos['colectiva'])
    antes = resumen_jornada(jornada)
    exigir(antes['total'] == 10001 and antes['capachos'] == 3 and not antes['cerrada'], 'El reparto provisional no corresponde a los aportes.')
    exigir(ganancias_cuadrilla(personas['colectiva'][0], jornada.fecha, jornada.fecha) == 0, 'Se confirmó un pago colectivo sin cerrar.')
    cerrada = cerrar_jornada(usuario=plan, cuadrilla_id=grupos['colectiva'].pk, confirmado=True)
    exigir(cerrada.cerrada_en is not None and cerrada.cerrada_por_id == plan.pk,
           'No se conservaron la confirmación de cierre ni su planillera.')
    montos = {fila['trabajador_id']: fila['monto'] for fila in resumen_jornada(obtener_jornada(grupos['colectiva']))['reparto']}
    exigir(montos == {personas['colectiva'][0].pk: 6667, personas['colectiva'][1].pk: 3334}, 'El reparto proporcional o su redondeo no coincide.')
    exigir(ganancias_cuadrilla(personas['colectiva'][0], jornada.fecha, jornada.fecha) == 6667,
           'El cierre colectivo no habilitó exactamente el reparto esperado.')
    for modo, esperado in (('capacho', 500), ('caja', 1750)):
        resumen = resumen_jornada(obtener_jornada(grupos[modo]))
        exigir(not resumen['colectiva'] and resumen['total'] == 0 and resumen['total_individual'] == esperado and resumen['cantidad_bines'] == 1,
               'La producción individual se sumó como un segundo pago.')
        exigir(ganancias_cuadrilla(personas[modo][0], jornada.fecha, jornada.fecha) == esperado,
               'El pago individual se bloqueó por falta de cierre.')
    # Cambiar únicamente asignaciones y terrenos creados en esta ejecución.
    trabajador = personas['colectiva'][0]
    qr = trabajador.qr_uuid
    trabajador.cuartel_asignado_id = grupos['capacho'].cuartel_id
    trabajador.save(update_fields=['cuartel_asignado'])
    MiembroCuadrilla.objects.filter(trabajador_id=trabajador.pk).update(cuadrilla_id=grupos['capacho'].pk)
    trabajador.refresh_from_db()
    exigir(trabajador.qr_uuid == qr and Trabajador.objects.get(qr_uuid=qr).pk == trabajador.pk, 'El QR cambió o dejó de identificar al trabajador.')
    huertos['colectiva'].tarifa_pago = 20000
    huertos['colectiva'].save(update_fields=['tarifa_pago'])
    exigir(resumen_jornada(obtener_jornada(grupos['colectiva']))['total'] == 10001, 'Cambiar la tarifa alteró el dinero histórico.')
    for registro in entregas:
        previo = (registro.entrega_uuid, registro.unidad_aplicada, registro.tarifa_aplicada, registro.jornada_cuadrilla_id)
        registro.refresh_from_db()
        exigir(previo == (registro.entrega_uuid, registro.unidad_aplicada, registro.tarifa_aplicada, registro.jornada_cuadrilla_id), 'Se alteró una tarifa, UUID o relación histórica.')
    comprobar_rechazo_unico(base, Trabajador._meta.db_table, {'rut': personas['colectiva'][1].pk}, 'qr_uuid', qr)
    comprobar_rechazo_unico(base, RegistroCosecha._meta.db_table, {'id': entregas[1].pk}, 'entrega_uuid', entregas[0].entrega_uuid)
    comprobar_rechazo_unico(base, BinCuadrilla._meta.db_table, {'id': bines[1].pk}, 'id', bines[0].pk)


def ejecutar_solo_qr_cuadrillas(conexion, host, usuario):
    base = ejecutar_fase('0014/0015: identidad, destino y privilegios efectivos', lambda: revisar_conexion(conexion, host, usuario))
    from django.db.migrations.loader import MigrationLoader
    estado = MigrationLoader(None).project_state([('administracion', MIGRACION_HORA)])
    antes = ejecutar_fase('Capturar el esquema y datos anteriores (solo lectura)', lambda: capturar_estado(base))
    ejecutar_fase('Comprobar equivalencia real posterior a 0013 y dependencias (solo lectura)', lambda: verificar_estado_0013(antes, estado, conexion))
    for nombre in MIGRACIONES_QR_CUADRILLAS:
        ejecutar_fase('Revalidar el aislamiento antes de ' + nombre, lambda: revisar_conexion(conexion, host, usuario))
        nuevo = ejecutar_fase('Aplicar únicamente las operaciones de ' + nombre, lambda nombre=nombre: ensayar_migracion(nombre, estado.clone(), conexion))
        despues = ejecutar_fase('Capturar el resultado (solo lectura)', lambda: capturar_estado(base))
        ejecutar_fase('Verificar conservación y estructura de ' + nombre, lambda: verificar_cambios_migracion(antes, despues, nuevo, nombre, conexion))
        antes, estado = despues, nuevo
    ejecutar_fase('Revalidar permisos antes de las pruebas ficticias', lambda: revisar_conexion(conexion, host, usuario))
    ejecutar_fase('QR, relaciones, reintentos, índices únicos y ambos tipos de pago', lambda: comprobar_qr_cuadrillas(base))
    final = ejecutar_fase('Capturar el resultado funcional (solo lectura)', lambda: capturar_estado(base))
    ejecutar_fase('Confirmar conservación de todos los documentos e índices anteriores', lambda: verificar_conservacion_final(antes, final))
    print('0014/0015 comprobadas: QR permanentes, cuadrillas y ambos pagos. Los datos ficticios nuevos permanecen en agrokodit_ensayo; sin historial inventado ni limpieza.')


def ejecutar_fase(nombre, accion):
    print(nombre, flush=True)
    # Los errores SQL/driver pueden incluir opciones de conexión: no volcar sus textos.
    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        resultado = accion()
    print('  OK', flush=True)
    return resultado


def ejecutar(conexion, host, usuario):
    # Ninguna escritura puede preceder a estas comprobaciones.
    base = ejecutar_fase('1. Destino, identidad y privilegios efectivos', lambda: revisar_conexion(conexion, host, usuario))
    ejecutar_fase('2. Base sin documentos previos', lambda: exigir_base_vacia(base))
    estado = obtener_estado_anterior()
    esquema = describir_esquema(estado, conexion)
    ejecutar_fase('3. Preparar esquema equivalente a 0010 con PyMongo', lambda: preparar_esquema(base, esquema))
    ejecutar_fase('4. Verificar campos, índices y contadores iniciales', lambda: verificar_esquema(base, esquema))
    datos = ejecutar_fase('5. Crear exclusivamente datos ficticios antiguos', lambda: crear_datos_antiguos(estado))
    for nombre in MIGRACIONES:
        # Volver a validar permisos antes de cada migración de la prueba.
        ejecutar_fase('6. Validar nuevamente el aislamiento', lambda: revisar_conexion(conexion, host, usuario))
        estado = ejecutar_fase('7. Ensayar operaciones de ' + nombre, lambda nombre=nombre: ensayar_migracion(nombre, estado, conexion))
    ejecutar_fase('8. UUID, histórico, relaciones e índice', lambda: comprobar_historico(datos, base))
    ejecutar_fase('9. Rechazo físico de UUID duplicados', lambda: comprobar_duplicado(datos, base))
    ejecutar_fase('10. Registro mediante el servicio y reintento', lambda: comprobar_servicio(datos))
    exigir('django_migrations' not in base.list_collection_names(), 'Se detectó historial inesperado; detenerse.')
    print('Ensayo completado. Los datos ficticios permanecen solo en agrokodit_ensayo; no se creó historial de migraciones.')


def comprobar_trazabilidad_ensayo():
    # Solo se llama tras verificar el aislamiento, con datos nuevos y claramente ficticios.
    from datetime import timedelta
    from unittest.mock import patch
    from django.contrib.auth.models import User
    from django.test import override_settings
    from django.utils import timezone
    from django.core.exceptions import ValidationError
    from administracion.models import Predio, Huerto, Cuartel, Trabajador, RegistroCosecha, TrazabilidadCosecha
    from administracion.services import registrar_cosecha
    import json
    sufijo = uuid.uuid4().hex
    plan = User.objects.create_user(username='ensayo0016_plan_' + sufijo)
    Trabajador.objects.create(rut='P' + sufijo[:10], usuario=plan, cargo='Planillera/o')
    predio = Predio.objects.create(nombre='Predio FICTICIO 0016', ubicacion='Solo ensayo')
    huerto = Huerto.objects.create(nombre='Huerto FICTICIO 0016', predio=predio, tipo_unidad='CAPACHO', tarifa_pago=500)
    cuartel = Cuartel.objects.create(nombre='Cuartel FICTICIO 0016', huerto=huerto, hectareas=1)
    personas = []
    for numero, nombre in enumerate(('Juan FICTICIO', 'Pedro FICTICIO')):
        usuario = User.objects.create_user(username='ensayo0016_' + str(numero) + sufijo, first_name=nombre)
        personas.append(Trabajador.objects.create(rut=str(numero) + sufijo[:10], usuario=usuario, cargo='Temporero/a', cuartel_asignado=cuartel))
    momento = timezone.now().replace(microsecond=0) - timedelta(minutes=2)
    with override_settings(COSECHA_TRAZABILIDAD_ACTIVA=True, COSECHA_INTERVALO_SEGUNDOS=60):
        for persona in personas:
            with patch('administracion.services.timezone.now', return_value=momento):
                registrar_cosecha(usuario=plan, trabajador_rut=persona.pk, cantidad=1)
        instantanea = {'cuartel_id': cuartel.pk, 'huerto_id': huerto.pk, 'predio_id': predio.pk,
                      'cuartel': cuartel.nombre, 'huerto': huerto.nombre, 'predio': predio.nombre,
                      'unidad': 'CAPACHO', 'tarifa': 500, 'cuadrilla': None}
        datos = dict(usuario=plan, trabajador_qr=personas[0].qr_uuid, cantidad=1, instantanea_offline=instantanea)
        try:
            registrar_cosecha(**datos, registrada_offline_en=momento + timedelta(seconds=59))
        except ValidationError:
            pass
        else:
            raise ErrorEjecucion('El ensayo aceptó dos entregas del mismo trabajador antes de 60 segundos.')
        clave = uuid.uuid4()
        registro, creado = registrar_cosecha(**datos, entrega_uuid=clave, registrada_offline_en=momento + timedelta(seconds=60))
        exigir(creado, 'No se creó la entrega legítima posterior.')
        detalle = TrazabilidadCosecha.objects.get(pk=clave)
        recibida = detalle.recibida_en
        exigir(detalle.planillera_identificador == plan.pk and detalle.estado == 'CONFIRMADO'
               and recibida > registro.registrada_en and json.loads(detalle.ubicacion_historica)['predio_id'] == predio.pk,
               'Falló la conservación de captura, recepción, autoría o ubicación.')
        repetido, nuevo = registrar_cosecha(**datos, entrega_uuid=clave, registrada_offline_en=momento + timedelta(seconds=60))
        detalle.refresh_from_db()
        exigir(not nuevo and repetido.pk == registro.pk and detalle.recibida_en == recibida,
               'El reintento duplicó la entrega o cambió su recepción original.')
        exigir(RegistroCosecha.objects.filter(trabajador_id__in=[p.pk for p in personas]).count() == 3,
               'El total de cosechas ficticias no coincide.')


def ejecutar_solo_trazabilidad(conexion, host, usuario):
    base = ejecutar_fase('0016: verificar destino, identidad y privilegios antes de escribir', lambda: revisar_conexion(conexion, host, usuario))
    from administracion.models import RegistroCosecha, Trabajador, Cuadrilla, MiembroCuadrilla, JornadaCuadrilla, BinCuadrilla, TrazabilidadCosecha, Predio, Huerto, Cuartel, Tarifa
    from django.contrib.auth.models import User
    from django.db.migrations.loader import MigrationLoader
    from django.test import override_settings
    from administracion.trazabilidad import comprobar_esquema
    nombres = base.list_collection_names()
    exigir('django_migrations' not in nombres, 'Este modo usa el ensayo sin historial; no lo inventa ni lo modifica.')
    for modelo in (User, Predio, Huerto, Cuartel, Tarifa, RegistroCosecha, Trabajador, Cuadrilla, MiembroCuadrilla, JornadaCuadrilla, BinCuadrilla):
        tabla = modelo._meta.db_table
        esquema = base['__schema__'].find_one({'name': tabla})
        exigir(tabla in nombres and esquema is not None and all(c.column in esquema.get('fields', {}) for c in modelo._meta.concrete_fields),
               'Falta verificar el esquema equivalente a 0015; no se reconstruye.')
    if TrazabilidadCosecha._meta.db_table not in nombres:
        copias = {}
        for nombre in nombres:
            exigir(base[nombre].count_documents({}) <= 10000, 'El ensayo excede el límite de revisión.')
            copias[nombre] = (list(base[nombre].find({})), base[nombre].index_information())
        estado = MigrationLoader(None).project_state([('administracion', '0015_cuadrillas')])
        ejecutar_fase('0016: crear exclusivamente la colección de trazabilidad', lambda: ensayar_migracion(MIGRACION_TRAZA, estado, conexion))
        for nombre, (documentos, indices) in copias.items():
            for anterior in documentos:
                exigir(base[nombre].find_one({'_id': anterior['_id']}) == anterior, 'Cambió un documento anterior; se detiene sin reparar.')
            exigir(base[nombre].count_documents({}) == len(documentos) + (1 if nombre == '__schema__' else 0),
                   'Cambió inesperadamente el número de documentos anteriores.')
            exigir(base[nombre].index_information() == indices, 'Cambió un índice anterior.')
    with override_settings(COSECHA_TRAZABILIDAD_ACTIVA=True):
        ejecutar_fase('0016: verificar metadatos e índice único antes de habilitar', comprobar_esquema)
    revisar_conexion(conexion, host, usuario)
    ejecutar_fase('0016: datos nuevos ficticios, Juan/Pedro, 60 segundos y reintento', comprobar_trazabilidad_ensayo)
    exigir('django_migrations' not in base.list_collection_names(), 'No debe aparecer historial inventado.')
    print('Ensayo 0016 completado; datos ficticios conservados, sin borrar ni repetir migraciones anteriores.')


def clave_equivalente(valor):
    # Djongo anterior puede conservar UUID como texto; comparar su identidad lógica.
    if isinstance(valor, (str, uuid.UUID)):
        try:
            return uuid.UUID(str(valor)).hex
        except ValueError:
            pass
    return valor


def diagnosticar_indices_previos(copia, esquema, estado_previo='0016'):
    faltantes = []
    for tabla, definicion in esquema.items():
        for esperado in definicion['indices']:
            actuales = copia[tabla]['indices']
            if indice_completo(actuales, esperado['key'], esperado['unique']):
                continue
            # No mostrar nombres ni filtros de índices recibidos del servidor: solo
            # columnas previstas por el modelo y propiedades suficientes para comparar.
            coincidentes = [i for i in actuales if list(i['key'].items()) == esperado['key']]
            diferencias = set()
            for indice in coincidentes:
                if bool(indice.get('unique')) != esperado['unique']:
                    diferencias.add('unicidad diferente')
                if indice.get('sparse'):
                    diferencias.add('sparse=True')
                if 'partialFilterExpression' in indice:
                    diferencias.add('filtro parcial presente')
            motivo = ', '.join(sorted(diferencias)) if coincidentes else 'ausente: no existe esa clave exacta'
            columnas = ', '.join(f'{campo}:{sentido}' for campo, sentido in esperado['key'])
            relacion = len(esperado['key']) == 1 and esperado['key'][0][0] in definicion.get('relaciones', {})
            origen = 'ForeignKey de Django, db_index=True' if relacion and not esperado['unique'] else 'clave primaria/unicidad del estado ' + estado_previo
            faltantes.append(f'{tabla} | ({columnas}) | {"único" if esperado["unique"] else "no único"}, completo | {motivo} | esperado por {origen}')
    return faltantes


def verificar_previo_0017(copia, estado, conexion):
    from django.db.migrations import CreateModel
    esquema = describir_esquema(estado, conexion)
    exigir('django_migrations' not in copia, 'Este ensayo exige el esquema equivalente sin historial inventado.')
    exigir(TABLA_JEFE not in copia, 'Ya existe la colección de 0017, completa o parcial. Detenerse sin repetir ni limpiar.')
    exigir(set(esquema) <= set(copia) and '__schema__' in copia, 'Faltan colecciones del estado posterior a 0016.')
    exigir(all(not copia[t]['documentos'] for t in set(copia) - set(esquema) - {'__schema__'}),
           'Hay colecciones ajenas con documentos; detenerse sin alterarlas.')
    documentos = copia['__schema__']['documentos']
    metadata = {d.get('name'): d for d in documentos}
    exigir(len(metadata) == len(documentos) and set(metadata) == set(esquema),
           'Los metadatos no equivalen al estado 0016 o contienen un intento parcial posterior.')
    exigir(indice_completo(copia['__schema__']['indices'], [('name', 1)])
           and indice_completo(copia['__schema__']['indices'], [('auto', 1)], False),
           'Faltan índices anteriores de metadatos o contadores.')
    faltantes = diagnosticar_indices_previos(copia, esquema)
    exigir(not faltantes, 'Índices previos incompletos; no se aplicó 0017:\n' + '\n'.join(faltantes))
    for tabla, definicion in esquema.items():
        campos = definicion['metadatos']['fields']
        exigir(metadata[tabla].get('fields') == campos, 'Los campos o tipos no corresponden al estado 0016.')
        filas = copia[tabla]['documentos']
        exigir(all(set(campos) <= set(fila) for fila in filas), 'Un documento previo carece de campos requeridos.')
        for indice in definicion['indices']:
            if indice['unique']:
                claves = [tuple(clave_equivalente(fila.get(campo)) for campo, _ in indice['key']) for fila in filas]
                exigir(len(claves) == len(set(claves)), 'Existen identificadores lógicos duplicados antes de 0017.')
        if 'auto' in definicion['metadatos']:
            esperado = definicion['metadatos']['auto']
            contador = metadata[tabla].get('auto', {})
            valores = [fila[campo] for fila in filas for campo in esperado['field_names']]
            exigir(contador.get('field_names') == esperado['field_names'] and
                   isinstance(contador.get('seq'), int) and not isinstance(contador['seq'], bool) and
                   all(isinstance(v, int) and not isinstance(v, bool) for v in valores) and
                   contador['seq'] >= max([0] + valores), 'Un contador anterior es incompatible o insuficiente.')
        for columna, (destino, campo) in definicion['relaciones'].items():
            existentes = {clave_equivalente(fila[campo]) for fila in copia[destino]['documentos']}
            exigir(all(fila[columna] is None or clave_equivalente(fila[columna]) in existentes for fila in filas),
                   'Hay una relación anterior sin destino; no se modifica ni repara.')
    for modelo in estado.apps.get_models():
        for campo in modelo._meta.concrete_fields:
            if campo.get_internal_type() == 'UUIDField':
                try:
                    for fila in copia[modelo._meta.db_table]['documentos']:
                        if fila[campo.column] is not None:
                            uuid.UUID(str(fila[campo.column]))
                except (ValueError, TypeError, AttributeError):
                    raise ErrorEjecucion('Hay UUID o QR anteriores inválidos; no se reparan automáticamente.') from None
    usuarios = copia[estado.apps.get_model('auth', 'User')._meta.db_table]['documentos']
    exigir({'ficticio_planillera', 'ficticio_cosechador'} <= {u.get('username') for u in usuarios},
           'Faltan las identidades ficticias del ensayo original; no se continúa.')
    migracion = import_module('administracion.migrations.' + MIGRACION_JEFE).Migration
    exigir(('administracion', MIGRACION_TRAZA) in migracion.dependencies and len(migracion.operations) == 1 and
           isinstance(migracion.operations[0], CreateModel) and migracion.operations[0].name == 'AsignacionJefeCuadrilla',
           '0017 dejó de ser exclusivamente la creación de asignaciones dependiente de 0016.')
    nuevo = migracion(MIGRACION_JEFE, 'administracion').mutate_state(estado)
    exigir(nuevo.apps.get_model('administracion', 'AsignacionJefeCuadrilla')._meta.db_table == TABLA_JEFE,
           '0017 utiliza un nombre de colección inesperado.')


def verificar_creacion_0017(antes, despues, nuevo, conexion):
    exigir(set(despues) == set(antes) | {TABLA_JEFE}, '0017 modificó la lista de colecciones fuera de lo previsto.')
    for tabla, datos in antes.items():
        actuales = despues[tabla]['documentos']
        if tabla == '__schema__':
            actuales = [d for d in actuales if d.get('name') != TABLA_JEFE]
        exigir({d['_id']: d for d in datos['documentos']} == {d['_id']: d for d in actuales},
               '0017 alteró documentos, UUID, QR, tarifas, relaciones o contadores anteriores.')
        exigir(datos['indices'] == despues[tabla]['indices'], '0017 cambió un índice anterior.')
    metadata = [d for d in despues['__schema__']['documentos'] if d.get('name') == TABLA_JEFE]
    esquema = describir_esquema(nuevo, conexion)[TABLA_JEFE]
    exigir(len(metadata) == 1 and metadata[0].get('fields') == esquema['metadatos']['fields'] and
           'auto' not in metadata[0] and not despues[TABLA_JEFE]['documentos'],
           'La colección nueva contiene campos, contadores o asignaciones no previstos.')
    for indice in esquema['indices']:
        exigir(indice_completo(despues[TABLA_JEFE]['indices'], indice['key'], indice['unique']),
               'Falta el índice único de cuadrilla o el índice no único de jefe.')


def comprobar_jefe_unico(base, cuadrilla_id, jefe_id):
    from pymongo.errors import DuplicateKeyError
    exigir(indice_completo(list(base[TABLA_JEFE].list_indexes()), [('cuadrilla_id', 1)]),
           'Falta el índice único completo antes de probar una asignación duplicada.')
    originales = list(base[TABLA_JEFE].find({}))
    coincidencias = [d for d in originales if clave_equivalente(d['cuadrilla_id']) == clave_equivalente(cuadrilla_id)]
    exigir(len(coincidencias) == 1 and coincidencias[0]['jefe_id'] != jefe_id,
           'Falta una asignación ficticia única y distinta para probar el índice.')
    copia = deepcopy(coincidencias[0])
    copia.pop('_id', None)
    copia['jefe_id'] = jefe_id
    try:
        base[TABLA_JEFE].insert_one(copia)
    except DuplicateKeyError:
        exigir({d['_id']: d for d in base[TABLA_JEFE].find({})} == {d['_id']: d for d in originales},
               'El intento duplicado cambió las asignaciones.')
    else:
        raise ErrorEjecucion('El índice permitió dos jefes para una cuadrilla. Detenerse sin limpiar.')


def comprobar_jefes_ensayo(base):
    from types import ModuleType
    from django.contrib.auth.models import User
    from django.contrib.messages.storage.cookie import CookieStorage
    from django.core.exceptions import PermissionDenied
    from django.http import Http404, HttpResponse
    from django.test import RequestFactory, override_settings
    from django.urls import include, path, resolve
    from administracion.models import AsignacionJefeCuadrilla, Cuartel, Huerto, Predio, Trabajador
    from administracion.panel_jefe import panel, cuadrillas_del_jefe
    from administracion.servicios_cuadrillas import guardar_cuadrilla
    from administracion.services import registrar_cosecha
    from administracion.views import gestion_cuadrillas

    sufijo = uuid.uuid4().hex
    def cuenta(prefijo, cargo=None, administrador=False):
        usuario = User.objects.create_user(username='ensayo0017_' + prefijo + '_' + sufijo,
                                          first_name=prefijo + ' FICTICIO 0017', is_staff=administrador)
        if cargo:
            Trabajador.objects.create(rut=uuid.uuid4().hex[:11], usuario=usuario, cargo=cargo)
        return usuario
    admin = cuenta('admin', administrador=True)
    plan = cuenta('planillera', 'Planillera/o')
    jefe = cuenta('jefe', 'Jefe/a de Cuadrilla')
    otro = cuenta('otro_jefe', 'Jefe de Cuadrilla/a')
    predio = Predio.objects.create(nombre='Predio FICTICIO 0017', ubicacion='Solo ensayo')
    huerto = Huerto.objects.create(nombre='Huerto FICTICIO 0017', predio=predio, tipo_unidad='CAPACHO', tarifa_pago=500)
    cuartel = Cuartel.objects.create(nombre='Cuartel FICTICIO 0017', huerto=huerto, hectareas=1)
    grupos, cargas = [], []
    for numero in range(3):
        trabajador = cuenta('integrante_' + str(numero), 'Temporero/a').trabajador
        trabajador.cuartel_asignado = cuartel
        trabajador.save(update_fields=['cuartel_asignado'])
        datos = {'nombre': 'Cuadrilla FICTICIA 0017 ' + str(numero) + ' ' + sufijo,
                 'cuartel': cuartel.pk, 'planillera': plan.pk, 'modalidad_pago': 'INDIVIDUAL',
                 'trabajadores': [trabajador.pk], 'jefe': (jefe if numero < 2 else otro).pk}
        grupos.append(guardar_cuadrilla(usuario=admin, datos=datos))
        cargas.append(datos)
    exigir(set(c.pk for c in cuadrillas_del_jefe(jefe)) == {g.pk for g in grupos[:2]},
           'El jefe no recibió exactamente sus dos cuadrillas.')
    # Probar el índice real sin tocar una asignación anterior al ensayo.
    comprobar_jefe_unico(base, grupos[0].pk, otro.pk)
    registrar_cosecha(usuario=plan, trabajador_rut=cargas[0]['trabajadores'][0], cantidad=1)
    # URLConf temporal: nunca importar configuración ni URLs de producción ni crear sesiones en MongoDB.
    rutas = ModuleType('urls_ensayo_jefes')
    rutas.urlpatterns = [path('accounts/login/', lambda r: HttpResponse(), name='login'),
                        path('accounts/logout/', lambda r: HttpResponse(), name='logout'),
                        path('', include('administracion.urls'))]
    fabrica = RequestFactory()
    with override_settings(ROOT_URLCONF=rutas, STATIC_URL='/static/',
            TEMPLATES=[{'BACKEND': 'django.template.backends.django.DjangoTemplates', 'APP_DIRS': True,
                        'OPTIONS': {'context_processors': ['django.template.context_processors.request',
                                   'django.contrib.auth.context_processors.auth']}}]):
        def solicitud(usuario, datos=None):
            peticion = fabrica.get('/jefe-cuadrilla/', datos or {})
            peticion.user = usuario
            peticion.resolver_match = resolve('/jefe-cuadrilla/')
            return peticion
        respuesta = panel(solicitud(jefe, {'cuadrilla': grupos[0].pk}))
        exigir(respuesta.status_code == 200 and grupos[0].nombre.encode() in respuesta.content and
               grupos[2].nombre.encode() not in respuesta.content, 'El panel no respeta el alcance del jefe.')
        try:
            panel(solicitud(jefe, {'cuadrilla': grupos[2].pk}))
        except Http404:
            pass
        else:
            raise ErrorEjecucion('El panel permitió consultar una cuadrilla ajena.')
        for usuario in (plan, admin):
            try:
                panel(solicitud(usuario))
            except PermissionDenied:
                pass
            else:
                raise ErrorEjecucion('Un cargo diferente pudo consultar el panel exclusivo del jefe.')
        # Probar la vista administrativa: cambiar, quitar y restaurar solo una asignación ficticia nueva.
        for valor in (jefe.pk, '', otro.pk):
            datos = dict(cargas[2], jefe=valor)
            peticion = fabrica.post('/cuadrillas/' + str(grupos[2].pk) + '/editar/', datos)
            peticion.user = admin
            peticion._messages = CookieStorage(peticion)
            respuesta = gestion_cuadrillas(peticion, cuadrilla_id=grupos[2].pk)
            exigir(respuesta.status_code == 302, 'El administrador no pudo gestionar la asignación ficticia.')
            actual = AsignacionJefeCuadrilla.objects.filter(cuadrilla_id=grupos[2].pk).first()
            exigir((actual.jefe_id if actual else '') == valor, 'La asignación no coincide con la edición administrativa.')


def planificar_indice_jornada(copia, estado, conexion):
    exigir(TABLA_INDICE_JORNADA in copia, 'No existe la colección de cosechas; no se crea ni reconstruye.')
    indices = copia[TABLA_INDICE_JORNADA]['indices']
    if indice_completo(indices, CLAVE_INDICE_JORNADA, False):
        verificar_previo_0017(copia, estado, conexion)
        return False
    exigir(not any(list(i['key'].items()) == CLAVE_INDICE_JORNADA for i in indices),
           'Existe un índice de jornada con otra definición. No se modifica ni reemplaza.')
    exigir(not any(i['name'] == NOMBRE_INDICE_JORNADA for i in indices),
           'El nombre previsto ya pertenece a otro índice. Detenerse sin modificarlo.')
    # Validar el plan exclusivamente en memoria: solo se añade el índice autorizado.
    # Cualquier otra diferencia de esquema, permisos o datos sigue impidiendo escribir.
    proyectada = deepcopy(copia)
    proyectada[TABLA_INDICE_JORNADA]['indices'].append({
        'name': NOMBRE_INDICE_JORNADA, 'key': dict(CLAVE_INDICE_JORNADA),
        'unique': False, 'sparse': False,
    })
    verificar_previo_0017(proyectada, estado, conexion)
    return True


def verificar_solo_indice_jornada(antes, despues, creado):
    exigir(set(antes) == set(despues), 'Cambió la lista de colecciones durante la operación del índice.')
    for tabla, datos in antes.items():
        exigir({d['_id']: d for d in datos['documentos']} ==
               {d['_id']: d for d in despues[tabla]['documentos']},
               'Cambió un documento, metadato o contador anterior; detenerse sin reparar.')
        actuales = despues[tabla]['indices']
        exigir(all(i in actuales for i in datos['indices']), 'Un índice anterior cambió o desapareció.')
        nuevos = [i for i in actuales if i not in datos['indices']]
        if tabla == TABLA_INDICE_JORNADA and creado:
            exigir(len(nuevos) == 1 and nuevos[0]['name'] == NOMBRE_INDICE_JORNADA and
                   indice_completo(nuevos, CLAVE_INDICE_JORNADA, False),
                   'El único índice nuevo no coincide exactamente con el autorizado.')
        else:
            exigir(not nuevos, 'Apareció un índice no autorizado.')


def ejecutar_indice_jornada(conexion, host, usuario):
    base = ejecutar_fase('Índice de jornada: destino, identidad y permisos efectivos',
                         lambda: revisar_conexion(conexion, host, usuario))
    from django.db.migrations.loader import MigrationLoader
    estado = MigrationLoader(None).project_state([('administracion', MIGRACION_TRAZA)])
    antes = ejecutar_fase('Índice de jornada: capturar todos los datos e índices (solo lectura)',
                          lambda: capturar_estado(base))
    crear = ejecutar_fase('Índice de jornada: validar que este sea el único cambio necesario',
                          lambda: planificar_indice_jornada(antes, estado, conexion))
    if not crear:
        print('El índice no único completo ya existe. No se escribió ni modificó nada; no se ejecutó 0017.')
        return
    ejecutar_fase('Índice de jornada: revalidar identidad y permisos antes de escribir',
                  lambda: revisar_conexion(conexion, host, usuario))
    actual = capturar_estado(base)
    ejecutar_fase('Índice de jornada: confirmar que no hubo cambios concurrentes',
                  lambda: verificar_solo_indice_jornada(antes, actual, creado=False))
    ejecutar_fase('Índice de jornada: crear solo el índice autorizado, no único y sin filtros',
                  lambda: base[TABLA_INDICE_JORNADA].create_index(
                      CLAVE_INDICE_JORNADA, name=NOMBRE_INDICE_JORNADA, unique=False, sparse=False))
    despues = ejecutar_fase('Índice de jornada: comprobar conservación de documentos e índices anteriores',
                            lambda: capturar_estado(base))
    verificar_solo_indice_jornada(antes, despues, creado=True)
    verificar_previo_0017(despues, estado, conexion)
    print('Índice de jornada confirmado en agrokodit_ensayo. Todos los documentos, metadatos, contadores e índices anteriores se conservaron. No se ejecutó 0017.')


def ejecutar_solo_jefe(conexion, host, usuario, solo_lectura=False):
    base = ejecutar_fase('0017: destino, identidad y privilegios efectivos', lambda: revisar_conexion(conexion, host, usuario))
    from django.db.migrations.loader import MigrationLoader
    cargador = MigrationLoader(None)
    anteriores = MIGRACIONES + (MIGRACION_HORA,) + MIGRACIONES_QR_CUADRILLAS + (MIGRACION_TRAZA,)
    plan = cargador.graph.forwards_plan(('administracion', MIGRACION_JEFE))
    exigir(all(('administracion', nombre) in plan for nombre in anteriores), 'Las dependencias 0011–0016 están incompletas.')
    estado = cargador.project_state([('administracion', MIGRACION_TRAZA)])
    antes = ejecutar_fase('0017: capturar datos, metadatos, contadores e índices (solo lectura)', lambda: capturar_estado(base))
    ejecutar_fase('0017: verificar equivalencia posterior a 0016 y ausencia de intentos parciales',
                  lambda: verificar_previo_0017(antes, estado, conexion))
    if solo_lectura:
        print('Revisión 0017 terminada sin escrituras. El destino y el esquema previo permiten preparar el ensayo.')
        return
    ejecutar_fase('0017: revalidar permisos antes de crear la colección', lambda: revisar_conexion(conexion, host, usuario))
    nuevo = ejecutar_fase('0017: ensayar únicamente su operación de creación',
                          lambda: ensayar_migracion(MIGRACION_JEFE, estado.clone(), conexion))
    despues = ejecutar_fase('0017: capturar el resultado de la operación (solo lectura)', lambda: capturar_estado(base))
    ejecutar_fase('0017: estructura nueva y conservación exacta de datos e índices anteriores',
                  lambda: verificar_creacion_0017(antes, despues, nuevo, conexion))
    ejecutar_fase('0017: revalidar permisos antes de los datos ficticios', lambda: revisar_conexion(conexion, host, usuario))
    ejecutar_fase('0017: un jefe por cuadrilla, varias cuadrillas, permisos y gestión administrativa',
                  lambda: comprobar_jefes_ensayo(base))
    final = ejecutar_fase('0017: capturar y comparar los datos posteriores (solo lectura)', lambda: capturar_estado(base))
    ejecutar_fase('0017: conservar documentos, UUID, QR, tarifas, trazas e índices anteriores',
                  lambda: verificar_conservacion_final(despues, final, adicionales=(TABLA_JEFE,)))
    print('Ensayo 0017 terminado. Solo se añadieron la colección y datos ficticios nuevos; sin repetir 0011–0016, inventar historial ni limpiar.')


def verificar_previo_0018(copia, estado, conexion, detallado=False):
    """Verificar el esquema real equivalente a 0017, sin inventar su historial."""
    from django.db.migrations import CreateModel
    from django.db.models.deletion import PROTECT
    def explicar(mensaje, detalle):
        # Solo nombres de tablas/campos definidos localmente; nunca valores de documentos.
        return mensaje + (' ' + detalle if detallado else '')

    exigir(TABLA_REPORTE not in copia, 'Ya existe la colección de 0018, completa o parcial. Detenerse sin repetir ni limpiar.')
    exigir('django_migrations' not in copia, 'El ensayo no admite historial inventado ni reconstruye migraciones previas.')
    esquema = describir_esquema(estado, conexion)
    exigir(TABLA_JEFE in esquema and set(esquema) <= set(copia) and '__schema__' in copia,
           explicar('Faltan colecciones del estado posterior a 0017.',
                    'Se requieren: ' + ', '.join(sorted((set(esquema) | {'__schema__'}) - set(copia)))))
    exigir(all(not copia[t]['documentos'] for t in set(copia) - set(esquema) - {'__schema__'}),
           'Existen colecciones ajenas con documentos; no se modifican.')
    documentos = copia['__schema__']['documentos']
    metadata = {d.get('name'): d for d in documentos}
    exigir(len(metadata) == len(documentos) and set(metadata) == set(esquema),
           'Los metadatos no equivalen a 0017 o contienen un intento parcial posterior.')
    exigir(indice_completo(copia['__schema__']['indices'], [('name', 1)]) and
           indice_completo(copia['__schema__']['indices'], [('auto', 1)], False), 'Faltan índices anteriores de metadatos.')
    faltantes = diagnosticar_indices_previos(copia, esquema, estado_previo='0017')
    exigir(not faltantes, explicar('Falta un índice previo completo; no se aplica 0018.', '\n' + '\n'.join(faltantes)))
    for tabla, definicion in esquema.items():
        campos = definicion['metadatos']['fields']
        filas = copia[tabla]['documentos']
        exigir(metadata[tabla].get('fields') == campos and all(set(campos) <= set(f) for f in filas),
               explicar('Los campos o tipos previos no corresponden al estado 0017.', 'Colección: ' + tabla))
        for indice in definicion['indices']:
            if indice['unique']:
                claves = [tuple(clave_equivalente(f.get(c)) for c, _ in indice['key']) for f in filas]
                exigir(len(claves) == len(set(claves)), explicar('Hay identificadores lógicos duplicados; no se reparan.',
                       'Colección: ' + tabla + '; clave esperada: ' + ', '.join(c for c, _ in indice['key'])))
        if 'auto' in definicion['metadatos']:
            esperado = definicion['metadatos']['auto']
            contador = metadata[tabla].get('auto', {})
            valores = [f[c] for f in filas for c in esperado['field_names']]
            exigir(contador.get('field_names') == esperado['field_names'] and type(contador.get('seq')) is int
                   and all(type(v) is int for v in valores) and contador['seq'] >= max([0] + valores),
                   explicar('Un contador anterior es incompatible o insuficiente.', 'Colección: ' + tabla))
        for columna, (destino, campo) in definicion['relaciones'].items():
            existentes = {clave_equivalente(f[campo]) for f in copia[destino]['documentos']}
            exigir(all(f[columna] is None or clave_equivalente(f[columna]) in existentes for f in filas),
                   explicar('Hay relaciones anteriores sin destino; no se modifican ni reparan.',
                            tabla + '.' + columna + ' debe referenciar ' + destino + '.' + campo))
    for modelo in estado.apps.get_models():
        for campo in modelo._meta.concrete_fields:
            if campo.get_internal_type() == 'UUIDField':
                try:
                    for fila in copia[modelo._meta.db_table]['documentos']:
                        if fila[campo.column] is not None:
                            uuid.UUID(str(fila[campo.column]))
                except (ValueError, TypeError, AttributeError):
                    raise ErrorEjecucion(explicar('Hay UUID o QR anteriores inválidos; no se reparan automáticamente.',
                                         'Campo: ' + modelo._meta.db_table + '.' + campo.column)) from None
    usuarios = copia[estado.apps.get_model('auth', 'User')._meta.db_table]['documentos']
    exigir({'ficticio_planillera', 'ficticio_cosechador'} <= {u.get('username') for u in usuarios},
           'No se reconocen las identidades ficticias del ensayo original.')
    migracion = import_module('administracion.migrations.' + MIGRACION_REPORTE).Migration
    exigir(('administracion', MIGRACION_JEFE) in migracion.dependencies and len(migracion.operations) == 1
           and isinstance(migracion.operations[0], CreateModel) and migracion.operations[0].name == 'ReporteJornada',
           '0018 dejó de crear exclusivamente ReporteJornada dependiente de 0017.')
    nuevo = migracion(MIGRACION_REPORTE, 'administracion').mutate_state(estado)
    modelo = nuevo.apps.get_model('administracion', 'ReporteJornada')
    exigir(modelo._meta.db_table == TABLA_REPORTE and modelo._meta.pk.column == 'jornada_id'
           and modelo._meta.pk.unique and modelo._meta.pk.target_field.get_internal_type() == 'UUIDField'
           and {f.column for f in modelo._meta.concrete_fields} ==
               {'jornada_id', 'responsable_id', 'creada_en', 'version', 'estado', 'instantanea', 'huella'}
           and modelo._meta.get_field('jornada').remote_field.on_delete is PROTECT
           and modelo._meta.get_field('responsable').remote_field.on_delete is PROTECT,
           'La definición de 0018 no coincide con el reporte histórico protegido esperado.')
    # Comprobar el SQL real que emitirá Djongo, sin ejecutarlo ni aceptar ALTER implícitos.
    with conexion.schema_editor(collect_sql=True, atomic=False) as editor:
        editor.create_model(modelo)
    exigir(bool(editor.collected_sql) and all(sql.lstrip().upper().startswith('CREATE TABLE ')
           and TABLA_REPORTE in sql for sql in editor.collected_sql),
           '0018 generaría operaciones fuera de la creación de su colección; ensayo detenido.')


def verificar_creacion_0018(antes, despues, nuevo, conexion):
    exigir(set(despues) == set(antes) | {TABLA_REPORTE}, '0018 creó o alteró colecciones fuera de lo previsto.')
    for tabla, datos in antes.items():
        actuales = despues[tabla]['documentos']
        if tabla == '__schema__':
            actuales = [d for d in actuales if d.get('name') != TABLA_REPORTE]
        exigir({d['_id']: d for d in datos['documentos']} == {d['_id']: d for d in actuales},
               '0018 alteró documentos, UUID, tarifas, trazabilidades o contadores anteriores.')
        exigir(datos['indices'] == despues[tabla]['indices'], '0018 modificó un índice anterior.')
    metadata = [d for d in despues['__schema__']['documentos'] if d.get('name') == TABLA_REPORTE]
    definicion = describir_esquema(nuevo, conexion)[TABLA_REPORTE]
    exigir(len(metadata) == 1 and metadata[0].get('fields') == definicion['metadatos']['fields']
           and 'auto' not in metadata[0] and not despues[TABLA_REPORTE]['documentos'],
           'La colección nueva contiene campos, contadores o reportes inesperados.')
    exigir(indice_completo(despues[TABLA_REPORTE]['indices'], [('jornada_id', 1)]),
           'Falta el índice único completo por jornada; no se crearán datos ficticios.')


def comprobar_reporte_unico(base, clave):
    from pymongo.errors import DuplicateKeyError
    coleccion = base[TABLA_REPORTE]
    exigir(indice_completo(list(coleccion.list_indexes()), [('jornada_id', 1)]), 'Falta el índice único del reporte.')
    anteriores = list(coleccion.find({}))
    exigir(len(anteriores) == 1 and clave_equivalente(anteriores[0].get('jornada_id')) == clave_equivalente(clave),
           'El reporte ficticio no es el único documento nuevo esperado.')
    candidato = deepcopy(anteriores[0])
    candidato.pop('_id')
    try:
        coleccion.insert_one(candidato)
    except DuplicateKeyError:
        exigir(list(coleccion.find({})) == anteriores, 'El rechazo de duplicados cambió el reporte ficticio.')
    else:
        raise ErrorEjecucion('El índice aceptó un segundo reporte; detenerse sin limpiar ni reparar.')


def comprobar_reportes_ensayo(base):
    """Solo crear datos nuevos identificables; no registrar sesiones ni tocar filas antiguas."""
    from types import ModuleType
    from django.contrib.auth.models import User
    from django.core.exceptions import PermissionDenied
    from django.http import Http404, HttpResponse
    from django.test import RequestFactory, override_settings
    from django.urls import include, path
    from administracion.models import Predio, Huerto, Cuartel, Trabajador, ReporteJornada, JornadaCuadrilla, RegistroCosecha, BinCuadrilla
    from administracion.services import registrar_cosecha
    from administracion.servicios_cuadrillas import guardar_cuadrilla, registrar_bin, obtener_jornada, resumen_jornada
    from administracion import reportes_jornada, reportes_views

    sufijo = uuid.uuid4().hex
    def cuenta(nombre, cargo=None, administrador=False):
        persona = User.objects.create_user(username='ensayo0018_' + nombre + '_' + sufijo,
            first_name=nombre + ' FICTICIO 0018', is_staff=administrador, password=None)
        if cargo:
            Trabajador.objects.create(rut=uuid.uuid4().hex[:11], usuario=persona, cargo=cargo)
        return persona

    admin = cuenta('administrador', administrador=True)
    plan = cuenta('planillera', 'Planillera/o')
    otra = cuenta('planillera_ajena', 'Planillera/o')
    predio = Predio.objects.create(nombre='Predio FICTICIO 0018 ' + sufijo, ubicacion='Solo ensayo')
    huerto = Huerto.objects.create(nombre='Huerto FICTICIO 0018', predio=predio, tipo_unidad='BIN', tarifa_pago=10001)
    cuartel = Cuartel.objects.create(nombre='Cuartel FICTICIO 0018', huerto=huerto, hectareas=1)
    personas = [cuenta('integrante_' + str(n), 'Temporero/a').trabajador for n in (1, 2)]
    for persona in personas:
        persona.cuartel_asignado = cuartel
        persona.save(update_fields=['cuartel_asignado'])
    grupo = guardar_cuadrilla(usuario=admin, datos={'nombre': 'Cuadrilla FICTICIA 0018 ' + sufijo,
        'cuartel': cuartel.pk, 'planillera': plan.pk, 'modalidad_pago': 'COLECTIVO_BIN',
        'trabajadores': [p.pk for p in personas]})
    rutas = ModuleType('urls_ensayo_reportes_0018')
    rutas.urlpatterns = [path('accounts/login/', lambda r: HttpResponse(), name='login'),
                        path('accounts/logout/', lambda r: HttpResponse(), name='logout'),
                        path('', include('administracion.urls'))]
    fabrica = RequestFactory()
    def peticion(persona, ruta='/reportes-jornada/'):
        solicitud = fabrica.get(ruta)
        solicitud.user = persona
        return solicitud
    # Activación temporal solo en este proceso de ensayo; no modificar settings principal.
    with override_settings(COSECHA_REPORTES_ACTIVOS=True, COSECHA_INTERVALO_SEGUNDOS=0,
            ROOT_URLCONF=rutas, STATIC_URL='/static/', LANGUAGE_CODE='es',
            TEMPLATES=[{'BACKEND': 'django.template.backends.django.DjangoTemplates', 'APP_DIRS': True,
                'OPTIONS': {'context_processors': ['django.template.context_processors.request',
                                                   'django.contrib.auth.context_processors.auth']}}]):
        # Sin esperar cooldown en los ficticios: este ensayo mide cierre y reporte, no cambia producción.
        originales = []
        for persona in (personas[0], personas[0], personas[1]):
            registro, creado = registrar_cosecha(usuario=plan, trabajador_qr=persona.qr_uuid, cantidad=1, entrega_uuid=uuid.uuid4())
            exigir(creado and registro.tarifa_aplicada == 0 and registro.unidad_aplicada == 'CAPACHO', 'No se guardó el aporte colectivo esperado.')
            originales.append(registro.entrega_uuid)
        bin, creado = registrar_bin(usuario=plan, cuadrilla_id=grupo.pk, entrega_uuid=uuid.uuid4())
        exigir(creado and bin.tarifa_aplicada == 10001, 'No se conservó la tarifa ficticia del bin.')
        jornada = obtener_jornada(grupo)
        datos_antes = resumen_jornada(jornada)
        exigir(sorted(f['monto'] for f in datos_antes['reparto']) == [3334, 6667], 'El reparto colectivo ficticio no corresponde a 2 y 1 aportes.')
        revision = reportes_views.revision(peticion(plan), jornada.pk)
        exigir(revision.status_code == 200, 'No se pudo revisar la jornada ficticia con Django real.')
        import json
        token = json.loads(revision.content)['token']
        preliminar = reportes_views.revision(peticion(plan, '/revision/?formato=pdf'), jornada.pk)
        jornada.refresh_from_db()
        exigir(preliminar.status_code == 200 and preliminar.content.startswith(b'%PDF-1.4')
               and jornada.cerrada_en is None and not ReporteJornada.objects.filter(pk=jornada.pk).exists(),
               'La descarga preliminar cerró la jornada o guardó un reporte.')
        cuerpo = {'revision': token, 'confirmar': 'on', 'otros_dispositivos': 'on', 'pendientes_dispositivo': '0'}
        solicitud = fabrica.post('/finalizar/', cuerpo)
        solicitud.user = plan
        respuesta = reportes_views.finalizar(solicitud, jornada.pk)
        exigir(respuesta.status_code == 200 and json.loads(respuesta.content).get('cerrada') is True,
               'Django no confirmó el cierre ficticio.')
        reporte = ReporteJornada.objects.get(pk=jornada.pk)
        copia = (reporte.instantanea, reporte.huella, reporte.creada_en)
        jornada.refresh_from_db()
        cierre = jornada.cerrada_en
        exigir(reporte.estado == 'CONFIRMADO' and reportes_jornada.datos_reporte(reporte)['total'] == '10001', 'El reporte guardado no corresponde al cierre confirmado.')
        for persona in (plan, admin):
            lista = reportes_views.lista(peticion(persona))
            exigir(lista.status_code == 200 and grupo.nombre.encode() in lista.content, 'El responsable o administrador no puede consultar el reporte.')
            for _ in range(2):
                pdf = reportes_views.pdf(peticion(persona), jornada.pk)
                exigir(pdf.status_code == 200 and pdf.content.startswith(b'%PDF-1.4') and
                       pdf['Content-Type'] == 'application/pdf' and 'no-store' in pdf['Cache-Control'], 'La descarga privada de PDF falló.')
        for persona in (otra, personas[0].usuario):
            try:
                reportes_views.pdf(peticion(persona), jornada.pk)
            except (Http404, PermissionDenied):
                pass
            else:
                raise ErrorEjecucion('Un usuario ajeno pudo descargar el reporte.')
        repeticion = reportes_views.finalizar(solicitud, jornada.pk)
        exigir(repeticion.status_code == 200, 'El reintento del cierre no se confirmó de forma idempotente.')
        reporte.refresh_from_db(); jornada.refresh_from_db()
        exigir((reporte.instantanea, reporte.huella, reporte.creada_en) == copia and jornada.cerrada_en == cierre,
               'El reintento o descarga cambió la primera instantánea o fecha de cierre.')
        exigir(RegistroCosecha.objects.filter(jornada_cuadrilla_id=jornada.pk).count() == 3 and
               BinCuadrilla.objects.filter(jornada_id=jornada.pk).count() == 1 and
               ReporteJornada.objects.filter(pk=jornada.pk).count() == 1 and
               set(RegistroCosecha.objects.filter(jornada_cuadrilla_id=jornada.pk).values_list('entrega_uuid', flat=True)) == set(originales),
               'Se duplicaron entregas, bines o reportes durante los reintentos.')
        exigir(resumen_jornada(jornada)['total'] == 10001 and
               sorted(f['monto'] for f in resumen_jornada(jornada)['reparto']) == [3334, 6667], 'El cierre o PDF alteró el reparto.')
        comprobar_reporte_unico(base, jornada.pk)
        exigir(not {'agrokodit.settings', 'agrokodit.datos', 'agrokodit.settings_pruebas'} & set(sys.modules), 'Se cargó una configuración no autorizada.')


def comprobar_revision_0018(conexion, host, usuario):
    """Solo lecturas y SQL recopilado en memoria; no aplicar operaciones de migración."""
    from django.conf import settings
    from django.db.migrations.loader import MigrationLoader
    exigir(set(settings.DATABASES) == {'default'} and not settings.DATABASE_ROUTERS
           and conexion.alias == 'default' and conexion.vendor == 'djongo',
           'La revisión exige una sola conexión Djongo sin rutas alternativas.')
    exigir(os.environ.get('AGROKODIT_ENSAYO_DB', BASE) == BASE,
           'La base solicitada no es agrokodit_ensayo.')
    base = revisar_conexion(conexion, host, usuario)
    cargador = MigrationLoader(None)
    anteriores = MIGRACIONES + (MIGRACION_HORA,) + MIGRACIONES_QR_CUADRILLAS + (MIGRACION_TRAZA, MIGRACION_JEFE)
    plan = cargador.graph.forwards_plan(('administracion', MIGRACION_REPORTE))
    if not all(('administracion', nombre) in plan for nombre in anteriores):
        raise Revision0018NoLista('Las dependencias locales de 0011 a 0017 están incompletas.')
    estado = cargador.project_state([('administracion', MIGRACION_JEFE)])
    antes = capturar_estado(base)
    try:
        verificar_previo_0018(antes, estado, conexion, detallado=True)
    except ErrorEjecucion as error:
        raise Revision0018NoLista(str(error)) from None
    # No aceptar una revisión que cambió mientras se leían datos o permisos.
    exigir(revisar_conexion(conexion, host, usuario) is base, 'Cambió la conexión durante la revisión.')
    exigir(capturar_estado(base) == antes,
           'El estado cambió durante las lecturas. Repite la revisión sin otro ensayo en ejecución.')


def revisar_reporte_0018():
    """Entrada independiente de lectura con diagnóstico seguro y códigos de salida."""
    conexiones = None
    resultado, motivo, codigo = 'LISTO PARA ENSAYO', 'Estado equivalente a 0017 y requisitos locales de 0018 verificados.', 0
    try:
        revisar_entorno()
        host, usuario, clave = leer_variables()
        configuracion = preparar_configuracion_django(host, usuario, clave)
        revisar_destino(configuracion['DATABASES']['default'], host, usuario)
        from django.conf import settings
        exigir(not settings.configured, 'Django ya estaba configurado; inicia un proceso independiente.')
        settings.configure(**configuracion)
        import django
        django.setup()
        from django.db import connections
        conexiones = connections
        comprobar_revision_0018(conexiones['default'], host, usuario)
    except Revision0018NoLista as error:
        resultado, motivo, codigo = 'NO LISTO', informar_error(error), 1
    except Exception as error:
        resultado, motivo, codigo = 'NO SE PUDO VERIFICAR', informar_error(error), 2
    finally:
        if conexiones is not None:
            try:
                conexiones.close_all()
            except Exception as error:
                resultado, motivo, codigo = 'NO SE PUDO VERIFICAR', 'No se pudo cerrar la conexión: ' + informar_error(error), 2
    print(resultado + ': ' + motivo)
    print('Modo de solo lectura: no aplica migraciones, escribe datos ni activa reportes.')
    if codigo == 0:
        print('Pendiente de ensayo autorizado: aplicar 0018, cerrar una jornada ficticia y comprobar el PDF con MongoDB real.')
    return codigo


def ejecutar_solo_reporte(conexion, host, usuario):
    base = ejecutar_fase('0018: destino, identidad y privilegios efectivos (solo lectura)', lambda: revisar_conexion(conexion, host, usuario))
    from django.db.migrations.loader import MigrationLoader
    from django.conf import settings
    exigir(set(settings.DATABASES) == {'default'} and not settings.DATABASE_ROUTERS
           and conexion.alias == 'default' and conexion.vendor == 'djongo', 'El ensayo requiere una sola conexión Djongo sin rutas alternativas.')
    exigir(os.environ.get('AGROKODIT_ENSAYO_DB', BASE) == BASE, 'La base solicitada no es agrokodit_ensayo.')
    cargador = MigrationLoader(None)
    anteriores = MIGRACIONES + (MIGRACION_HORA,) + MIGRACIONES_QR_CUADRILLAS + (MIGRACION_TRAZA, MIGRACION_JEFE)
    plan = cargador.graph.forwards_plan(('administracion', MIGRACION_REPORTE))
    exigir(all(('administracion', nombre) in plan for nombre in anteriores), 'Las dependencias anteriores a 0018 están incompletas.')
    estado = cargador.project_state([('administracion', MIGRACION_JEFE)])
    antes = ejecutar_fase('0018: capturar documentos, metadatos, contadores e índices (solo lectura)', lambda: capturar_estado(base))
    ejecutar_fase('0018: verificar equivalencia posterior a 0017 y ausencia de intentos parciales', lambda: verificar_previo_0018(antes, estado, conexion))
    ejecutar_fase('0018: revalidar identidad y permisos antes de escribir', lambda: exigir(revisar_conexion(conexion, host, usuario) is base, 'Cambió la conexión verificada.'))
    exigir(capturar_estado(base) == antes, 'El estado cambió después de la revisión; detenerse antes de migrar.')
    nuevo = ejecutar_fase('0018: aplicar exclusivamente su operación de creación', lambda: ensayar_migracion(MIGRACION_REPORTE, estado.clone(), conexion))
    despues = ejecutar_fase('0018: capturar la nueva estructura y verificar conservación', lambda: capturar_estado(base))
    ejecutar_fase('0018: colección, metadatos e índice único; anteriores intactos', lambda: verificar_creacion_0018(antes, despues, nuevo, conexion))
    ejecutar_fase('0018: revalidar identidad y permisos antes de crear ficticios', lambda: exigir(revisar_conexion(conexion, host, usuario) is base, 'Cambió la conexión verificada.'))
    ejecutar_fase('0018: cierre colectivo, PDF privado, permisos, reintentos e índice real', lambda: comprobar_reportes_ensayo(base))
    final = ejecutar_fase('0018: capturar y comparar la integridad final (solo lectura)', lambda: capturar_estado(base))
    ejecutar_fase('0018: conservar documentos históricos e índices anteriores', lambda: verificar_conservacion_final(despues, final, adicionales=(TABLA_REPORTE,)))
    print('Ensayo 0018 terminado en agrokodit_ensayo. Solo colección nueva y ficticios; sin repetir migraciones, inventar historial, limpiar ni activar producción.')


def verificar_previo_0019(copia, estado, conexion):
    """Estado equivalente a 0018, incluidos los ficticios anteriores; ninguna reparación."""
    from django.db.migrations import CreateModel
    from django.db.models.deletion import PROTECT
    exigir(TABLA_INVITACION not in copia and 'django_migrations' not in copia,
           'Ya existe 0019, completa o parcial, o un historial no previsto. Detenerse sin repetir ni limpiar.')
    esquema = describir_esquema(estado, conexion)
    exigir(TABLA_REPORTE in esquema and set(esquema) <= set(copia) and '__schema__' in copia,
           'Faltan colecciones del estado posterior a 0018.')
    exigir(all(not copia[t]['documentos'] for t in set(copia) - set(esquema) - {'__schema__'}),
           'Hay colecciones ajenas con documentos; no se alteran.')
    documentos = copia['__schema__']['documentos']
    metadata = {d['name']: d for d in documentos}
    exigir(len(metadata) == len(documentos) and set(metadata) == set(esquema),
           'Los metadatos no equivalen a 0018 o contienen un intento parcial de 0019.')
    exigir(indice_completo(copia['__schema__']['indices'], [('name', 1)]) and
           indice_completo(copia['__schema__']['indices'], [('auto', 1)], False), 'Faltan índices completos de metadatos.')
    faltantes = diagnosticar_indices_previos(copia, esquema, estado_previo='0018')
    exigir(not faltantes, 'Índices anteriores incompletos:\n' + '\n'.join(faltantes))
    for tabla, definicion in esquema.items():
        campos, filas = definicion['metadatos']['fields'], copia[tabla]['documentos']
        exigir(metadata[tabla].get('fields') == campos and all(set(campos) <= set(f) for f in filas),
               'Campos o tipos incompatibles con 0018: ' + tabla)
        for indice in definicion['indices']:
            if indice['unique']:
                claves = [tuple(clave_equivalente(f[c]) for c, _ in indice['key']) for f in filas]
                exigir(len(claves) == len(set(claves)), 'Hay identificadores lógicos duplicados en ' + tabla)
        if 'auto' in definicion['metadatos']:
            esperado, contador = definicion['metadatos']['auto'], metadata[tabla].get('auto', {})
            valores = [f[c] for f in filas for c in esperado['field_names']]
            exigir(contador.get('field_names') == esperado['field_names'] and isinstance(contador.get('seq'), int)
                   and not isinstance(contador['seq'], bool) and all(isinstance(v, int) and not isinstance(v, bool) for v in valores)
                   and contador['seq'] >= max([0] + valores), 'Contador previo incompatible: ' + tabla)
        else:
            exigir('auto' not in metadata[tabla], 'Contador inesperado en ' + tabla)
        for columna, (destino, campo) in definicion['relaciones'].items():
            existentes = {clave_equivalente(f[campo]) for f in copia[destino]['documentos']}
            exigir(all(f[columna] is None or clave_equivalente(f[columna]) in existentes for f in filas),
                   'Relación previa incompleta: ' + tabla + '.' + columna)
    for modelo in estado.apps.get_models():
        for campo in modelo._meta.concrete_fields:
            if campo.get_internal_type() == 'UUIDField':
                try:
                    for fila in copia[modelo._meta.db_table]['documentos']:
                        if fila[campo.column] is not None: uuid.UUID(str(fila[campo.column]))
                except (ValueError, TypeError, AttributeError):
                    raise ErrorEjecucion('Hay UUID/QR anteriores inválidos; no se modifican.') from None
    usuarios = copia['auth_user']['documentos']
    exigir({'ficticio_planillera', 'ficticio_cosechador'} <= {u.get('username') for u in usuarios},
           'No se reconocen las cuentas ficticias del ensayo original.')
    exigir(any(re.fullmatch(r'ensayo0018_administrador_[0-9a-f]{32}', u.get('username', ''))
               and u.get('is_staff') is True and u.get('is_active') is True for u in usuarios),
           'Falta el administrador ficticio activo de 0018; no se crea ni se modifica ninguna cuenta.')
    # Verificar la instantánea existente sin consultar vistas, recalcular pagos o activar PDF.
    from types import SimpleNamespace
    from django.core.exceptions import ValidationError
    from django.utils import timezone
    from administracion.reportes_jornada import datos_reporte
    jornadas = {clave_equivalente(j['id']): j for j in copia['administracion_jornadacuadrilla']['documentos']}
    exigir(bool(copia[TABLA_REPORTE]['documentos']), 'No hay un reporte previo del ensayo 0018 completado.')
    for fila in copia[TABLA_REPORTE]['documentos']:
        exigir(fila['estado'] == 'CONFIRMADO', 'Existe un reporte previo sin confirmar; revisar el ensayo anterior.')
        jornada = jornadas[clave_equivalente(fila['jornada_id'])]
        cierre = jornada['cerrada_en']
        if cierre is not None and timezone.is_naive(cierre): cierre = timezone.make_aware(cierre, timezone.utc)
        objeto = SimpleNamespace(**{c: fila[c] for c in ('instantanea', 'huella', 'version', 'responsable_id')},
            jornada=SimpleNamespace(pk=uuid.UUID(str(jornada['id'])), cerrada_en=cierre, cerrada_por_id=jornada['cerrada_por_id']))
        try:
            datos_reporte(objeto)
        except ValidationError:
            raise ErrorEjecucion('Un reporte anterior no supera la comprobación de integridad; no se modifica.') from None
    migracion = import_module('administracion.migrations.' + MIGRACION_INVITACION).Migration
    exigir(('administracion', MIGRACION_REPORTE) in migracion.dependencies and len(migracion.operations) == 1
           and isinstance(migracion.operations[0], CreateModel) and migracion.operations[0].name == 'InvitacionTrabajador',
           '0019 debe crear exclusivamente InvitacionTrabajador y depender de 0018.')
    nuevo = migracion(MIGRACION_INVITACION, 'administracion').mutate_state(estado)
    modelo = nuevo.apps.get_model('administracion', 'InvitacionTrabajador')
    exigir(modelo._meta.db_table == TABLA_INVITACION and modelo._meta.pk.get_internal_type() == 'UUIDField'
           and modelo._meta.get_field('codigo_hash').unique and modelo._meta.get_field('emisor').remote_field.on_delete is PROTECT
           and {f.column for f in modelo._meta.concrete_fields} == {'id', 'codigo_hash', 'rut', 'emisor_id', 'cargo',
               'creada_en', 'vence_en', 'estado', 'reserva_uuid', 'reservada_en', 'utilizada_en'}, 'La definición de 0019 cambió.')
    with conexion.schema_editor(collect_sql=True, atomic=False) as editor: editor.create_model(modelo)
    exigir(bool(editor.collected_sql) and all(s.lstrip().upper().startswith('CREATE TABLE ')
           and TABLA_INVITACION in s for s in editor.collected_sql), '0019 produciría SQL fuera de la colección autorizada.')


def preparar_revision_0019(conexion, host, usuario):
    from django.conf import settings
    from django.db.migrations.loader import MigrationLoader
    exigir(set(settings.DATABASES) == {'default'} and not settings.DATABASE_ROUTERS and conexion.alias == 'default'
           and conexion.vendor == 'djongo' and getattr(settings, 'COSECHA_REPORTES_ACTIVOS', False) is False,
           'Se exige una única conexión Djongo de ensayo, sin routers y con los reportes desactivados.')
    exigir(os.environ.get('AGROKODIT_ENSAYO_DB', BASE) == BASE, 'La base solicitada no es agrokodit_ensayo.')
    base = revisar_conexion(conexion, host, usuario)
    cargador = MigrationLoader(None)
    anteriores = MIGRACIONES + (MIGRACION_HORA,) + MIGRACIONES_QR_CUADRILLAS + (MIGRACION_TRAZA, MIGRACION_JEFE, MIGRACION_REPORTE)
    plan = cargador.graph.forwards_plan(('administracion', MIGRACION_INVITACION))
    exigir(all(('administracion', n) in plan for n in anteriores), 'Las dependencias de 0011 a 0018 están incompletas.')
    estado = cargador.project_state([('administracion', MIGRACION_REPORTE)])
    antes = capturar_estado(base)
    try:
        verificar_previo_0019(antes, estado, conexion)
    except ErrorEjecucion as error:
        raise Revision0019NoLista(str(error)) from None
    exigir(revisar_conexion(conexion, host, usuario) is base, 'Cambió la conexión durante la revisión.')
    exigir(capturar_estado(base) == antes, 'El estado cambió durante las lecturas; detenerse sin escribir.')
    return base, estado, antes


def verificar_conservacion_0019(antes, despues, creada=False):
    esperadas = set(antes) | ({TABLA_INVITACION} if creada else set())
    exigir(set(despues) == esperadas, 'Cambió la lista de colecciones fuera de lo previsto.')
    for tabla, datos in antes.items():
        actuales = despues[tabla]['documentos']
        if creada and tabla == '__schema__': actuales = [d for d in actuales if d.get('name') != TABLA_INVITACION]
        if tabla != TABLA_INVITACION:
            exigir({d['_id']: d for d in datos['documentos']} == {d['_id']: d for d in actuales},
                   'Cambió un documento, pago, cosecha, reporte o contador anterior: ' + tabla)
        exigir(datos['indices'] == despues[tabla]['indices'], 'Cambió un índice anterior: ' + tabla)


def verificar_creacion_0019(antes, despues, nuevo, conexion):
    verificar_conservacion_0019(antes, despues, creada=True)
    definicion = describir_esquema(nuevo, conexion)[TABLA_INVITACION]
    metadata = [d for d in despues['__schema__']['documentos'] if d.get('name') == TABLA_INVITACION]
    exigir(len(metadata) == 1 and set(metadata[0]) == {'_id', 'name', 'fields'}
           and metadata[0]['fields'] == definicion['metadatos']['fields'] and not despues[TABLA_INVITACION]['documentos'],
           'La colección de invitaciones no está vacía o sus metadatos no son los esperados.')
    indices = despues[TABLA_INVITACION]['indices']
    exigir(len(indices) == 3 and any(list(i['key'].items()) == [('_id', 1)] for i in indices)
           and all(indice_completo(indices, [(c, 1)]) for c in ('id', 'codigo_hash')),
           'Faltan los índices únicos completos de id/codigo_hash o hay índices adicionales.')


def comprobar_invitaciones_ensayo(base, antes, host, usuario):
    """Solo dos invitaciones nuevas: ningún usuario, cosecha o reporte se crea o modifica."""
    from concurrent.futures import ThreadPoolExecutor
    from datetime import timedelta
    from threading import Barrier
    import time
    from django.conf import settings
    from django.contrib.auth.models import User
    from django.core.exceptions import ValidationError
    from django.db import connections
    from django.utils import timezone
    from pymongo.errors import DuplicateKeyError
    from administracion import invitaciones
    from administracion.personal import normalizar_rut
    exigir(getattr(settings, 'COSECHA_REPORTES_ACTIVOS', False) is False, 'Los reportes deben permanecer apagados.')
    emisores = [u for u in antes['auth_user']['documentos'] if
        re.fullmatch(r'ensayo0018_administrador_[0-9a-f]{32}', u.get('username', ''))
        and u.get('is_staff') is True and u.get('is_active') is True]
    exigir(bool(emisores), 'Falta el emisor ficticio anterior; no se crean cuentas.')
    emisor = User.objects.get(pk=emisores[0]['id'])
    ocupados = {normalizar_rut(u.get('username'), comprobar=False) for u in antes['auth_user']['documentos']}
    ocupados.update(normalizar_rut(t.get('rut'), comprobar=False) for t in antes['administracion_trabajador']['documentos'])
    def rut_nuevo():
        for _ in range(20):
            cuerpo = str(10000000 + secrets.randbelow(80000000))
            resto = 11 - sum(int(c) * (2 + i % 6) for i, c in enumerate(reversed(cuerpo))) % 11
            rut = cuerpo + '-' + ('0' if resto == 11 else 'K' if resto == 10 else str(resto))
            if rut not in ocupados:
                ocupados.add(rut)
                return rut
        raise ErrorEjecucion('No se pudo seleccionar un RUT exclusivamente ficticio libre; no se reutilizan cuentas.')
    rut, otro_rut = rut_nuevo(), rut_nuevo()
    exigir(revisar_conexion(connections['default'], host, usuario) is base, 'Cambió la conexión antes de emitir invitaciones.')
    invitacion, codigo = invitaciones.emitir_invitacion(usuario=emisor, rut=rut)
    coleccion = base[TABLA_INVITACION]
    inicial = coleccion.find_one({'codigo_hash': invitacion.codigo_hash})
    exigir(inicial is not None and inicial['rut'] == rut and inicial['emisor_id'] == emisor.pk
           and inicial['codigo_hash'] == invitaciones.huella_codigo(codigo) and 'codigo' not in inicial,
           'La invitación ficticia no conservó su vínculo o almacenó un código en claro.')
    try:
        invitaciones.reservar_invitacion(codigo=codigo, rut=otro_rut)
    except ValidationError as error:
        exigir(error.messages == [invitaciones.NO_DISPONIBLE], 'La prueba del RUT falló por un motivo no esperado.')
    else:
        raise ErrorEjecucion('El código permitió reservar una identidad diferente; detenerse sin reparar.')
    exigir(coleccion.find_one({'codigo_hash': invitacion.codigo_hash}) == inicial, 'El intento con otro RUT modificó la invitación.')
    barrera = Barrier(2)
    def solicitud():
        conexion = connections['default']
        try:
            exigir(conexion.vendor == 'djongo' and conexion.alias == 'default', 'Un hilo seleccionó otra conexión.')
            revisar_conexion(conexion, host, usuario)
            barrera.wait(timeout=15)
            try:
                identificador, reserva = invitaciones.reservar_invitacion(codigo=codigo, rut=rut)
            except ValidationError as error:
                exigir(error.messages == [invitaciones.NO_DISPONIBLE], 'La solicitud concurrente falló por otro motivo.')
                return None
            revisar_conexion(conexion, host, usuario)
            invitaciones.confirmar_uso(invitacion_id=identificador, reserva_uuid=reserva)
            return identificador, reserva
        finally:
            conexion.close()
    # Cada hilo tiene su conexión Django real, verificada antes de la operación atómica.
    with ThreadPoolExecutor(max_workers=2) as ejecutor:
        futuros = [ejecutor.submit(solicitud) for _ in range(2)]
        resultados = [f.result(timeout=40) for f in futuros]
    ganadores = [r for r in resultados if r is not None]
    exigir(len(ganadores) == 1, 'La concurrencia no produjo exactamente un único uso correcto.')
    usada = coleccion.find_one({'codigo_hash': invitacion.codigo_hash})
    exigir(usada['estado'] == 'UTILIZADA' and usada['utilizada_en'] is not None
           and clave_equivalente(usada['reserva_uuid']) == clave_equivalente(ganadores[0][1]),
           'El único uso no corresponde a la reserva ganadora.')
    for accion in (lambda: invitaciones.reservar_invitacion(codigo=codigo, rut=rut),
                   lambda: invitaciones.confirmar_uso(invitacion_id=ganadores[0][0], reserva_uuid=ganadores[0][1])):
        try:
            accion()
        except ValidationError:
            pass
        else:
            raise ErrorEjecucion('La invitación pudo reutilizarse; no se intenta ninguna reparación.')
    exigir(coleccion.find_one({'codigo_hash': invitacion.codigo_hash}) == usada, 'El reintento alteró la primera recepción o uso.')
    exigir(revisar_conexion(connections['default'], host, usuario) is base, 'Cambió la conexión antes de probar caducidad.')
    caducada, codigo_caducado = invitaciones.emitir_invitacion(usuario=emisor, rut=otro_rut, vigencia=timedelta(seconds=1))
    time.sleep(max(0, (caducada.vence_en - timezone.now()).total_seconds()) + 0.02)
    anterior_caducada = coleccion.find_one({'codigo_hash': caducada.codigo_hash})
    try:
        invitaciones.reservar_invitacion(codigo=codigo_caducado, rut=otro_rut)
    except ValidationError as error:
        exigir(error.messages == [invitaciones.NO_DISPONIBLE], 'La caducidad falló por otra validación.')
    else:
        raise ErrorEjecucion('La invitación caducada se pudo reservar.')
    exigir(coleccion.find_one({'codigo_hash': caducada.codigo_hash}) == anterior_caducada, 'El rechazo por caducidad alteró datos.')
    candidato = deepcopy(usada)
    candidato.pop('_id')
    candidato['id'] = uuid.uuid4()
    exigir(revisar_conexion(connections['default'], host, usuario) is base, 'Cambió la conexión antes de probar el índice único.')
    try:
        coleccion.insert_one(candidato)
    except DuplicateKeyError:
        pass
    else:
        raise ErrorEjecucion('El índice permitió una huella duplicada; detenerse sin limpiar.')
    exigir(coleccion.count_documents({}) == 2 and coleccion.find_one({'codigo_hash': invitacion.codigo_hash}) == usada,
           'Se crearon invitaciones adicionales o cambió el primer uso.')


def ejecutar_solo_invitaciones(conexion, host, usuario, solo_lectura=False):
    base, estado, antes = preparar_revision_0019(conexion, host, usuario)
    if solo_lectura:
        return
    nuevo = ejecutar_fase('0019: crear exclusivamente InvitacionTrabajador',
                          lambda: ensayar_migracion(MIGRACION_INVITACION, estado.clone(), conexion))
    despues = capturar_estado(base)
    verificar_creacion_0019(antes, despues, nuevo, conexion)
    exigir(revisar_conexion(conexion, host, usuario) is base, 'Cambió la conexión antes de crear los ficticios.')
    exigir(capturar_estado(base) == despues, 'El estado cambió antes de crear invitaciones; no se escribe.')
    print('0019: dos solicitudes concurrentes, RUT, caducidad, uso único e índice real')
    # Evitar que errores del ORM o de hilos impriman RUT, códigos o parámetros SQL.
    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        comprobar_invitaciones_ensayo(base, antes, host, usuario)
    exigir(revisar_conexion(conexion, host, usuario) is base, 'Cambió la conexión durante el ensayo.')
    final = capturar_estado(base)
    verificar_conservacion_0019(despues, final)
    exigir(len(final[TABLA_INVITACION]['documentos']) == 2, 'El ensayo no dejó exactamente las dos invitaciones previstas.')


def modo_invitaciones_0019(solo_lectura):
    conexiones = None
    resultado = 'LISTO PARA ENSAYO' if solo_lectura else 'ENSAYO 0019 CORRECTO'
    motivo, codigo = 'Solo agrokodit_ensayo; datos anteriores conservados.', 0
    try:
        revisar_entorno()
        host, usuario, clave = leer_variables()
        configuracion = preparar_configuracion_django(host, usuario, clave)
        configuracion['COSECHA_REPORTES_ACTIVOS'] = False
        revisar_destino(configuracion['DATABASES']['default'], host, usuario)
        from django.conf import settings
        exigir(not settings.configured, 'Django ya estaba configurado; inicia un proceso independiente.')
        settings.configure(**configuracion)
        import django
        django.setup()
        from django.db import connections
        conexiones = connections
        ejecutar_solo_invitaciones(conexiones['default'], host, usuario, solo_lectura=solo_lectura)
    except Revision0019NoLista as error:
        resultado, motivo, codigo = 'NO LISTO', informar_error(error), 1
    except Exception as error:
        resultado, motivo, codigo = 'NO SE PUDO VERIFICAR' if solo_lectura else 'ENSAYO DETENIDO', informar_error(error), 2
    finally:
        if conexiones is not None:
            try:
                conexiones.close_all()
            except Exception as error:
                resultado, motivo, codigo = 'NO SE PUDO VERIFICAR', informar_error(error), 2
    print(resultado + ': ' + motivo)
    print('Sin migraciones previas, historial inventado, limpieza ni activación de PDF.')
    if solo_lectura:
        print('Modo solo lectura; --solo-0019 requiere autorización y ejecución separadas.')
    return codigo


def rut_autorregistro():
    resto = 11 - sum(int(c) * (2 + i % 6) for i, c in enumerate(reversed(CUERPO_AUTORREGISTRO))) % 11
    return CUERPO_AUTORREGISTRO + '-' + ('0' if resto == 11 else 'K' if resto == 10 else str(resto))


def firma_autorregistro(copia):
    import hashlib
    from bson.json_util import dumps, CANONICAL_JSON_OPTIONS
    def huella(valor):
        return hashlib.sha256(dumps(valor, json_options=CANONICAL_JSON_OPTIONS,
            sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
    resultado = {}
    for tabla, datos in copia.items():
        exigir(all('_id' in d for d in datos['documentos']), 'Hay documentos sin identidad física verificable.')
        filas = {huella(d['_id']): huella(d) for d in datos['documentos']}
        exigir(len(filas) == len(datos['documentos']), 'La captura contiene documentos repetidos.')
        # Mantener el orden de las columnas de cada índice compuesto.
        indices = [dict(i, key=list(i['key'].items())) for i in datos['indices']]
        resultado[tabla] = {'documentos': filas, 'indices': huella(indices)}
    return resultado


def referencia_autorregistro(host, usuario, antes, despues=None):
    import hashlib
    import json
    contenido = {'version': 1, 'ensayo': MARCA_AUTORREGISTRO, 'base': BASE,
        'destino': hashlib.sha256((host + '\0' + usuario).encode('utf-8')).hexdigest(),
        'estado': 'COMPLETO' if despues is not None else 'INICIADO', 'antes': firma_autorregistro(antes)}
    if despues is not None:
        contenido['despues'] = firma_autorregistro(despues)
    contenido['integridad'] = hashlib.sha256(json.dumps(contenido, sort_keys=True,
        separators=(',', ':')).encode('utf-8')).hexdigest()
    return contenido


def leer_referencia_autorregistro(ruta, host, usuario):
    import hashlib
    import json
    exigir(ruta.suffix.lower() == '.json' and not ruta.is_symlink(),
           'La referencia debe ser un archivo JSON normal, no un enlace.')
    if not ruta.exists():
        exigir(ruta.parent.is_dir(), 'La carpeta de la referencia debe existir; no se crean carpetas.')
        return None
    exigir(ruta.is_file() and ruta.stat().st_size <= 8000000, 'La referencia no es un archivo de tamaño válido.')
    try:
        datos = json.loads(ruta.read_text(encoding='utf-8'))
        exigir(isinstance(datos, dict), 'Formato de referencia incompatible.')
        huella = datos.pop('integridad')
        exigir(huella == hashlib.sha256(json.dumps(datos, sort_keys=True,
            separators=(',', ':')).encode('utf-8')).hexdigest(), 'La referencia local perdió su integridad.')
        esperados = {'version', 'ensayo', 'base', 'destino', 'estado', 'antes'}
        if datos['estado'] == 'COMPLETO':
            esperados.add('despues')
        exigir(set(datos) == esperados and datos['estado'] in ('INICIADO', 'COMPLETO')
               and datos['version'] == 1 and datos['ensayo'] == MARCA_AUTORREGISTRO and datos['base'] == BASE,
               'La referencia pertenece a otro ensayo o tiene formato incompatible.')
        exigir(datos['destino'] == hashlib.sha256((host + '\0' + usuario).encode('utf-8')).hexdigest(),
               'La referencia no corresponde al host y usuario de ensayo configurados.')
    except (ValueError, KeyError, TypeError):
        raise ErrorEjecucion('La referencia local no se pudo verificar; no se escribe ni se reemplaza.') from None
    return dict(datos, integridad=huella)


def verificar_previo_autorregistro(copia, estado, conexion):
    from django.core.exceptions import ValidationError
    from administracion import autorregistro, invitaciones
    from administracion.models import InvitacionTrabajador
    exigir(TABLA_INVITACION in copia, 'Falta 0019 en ensayo; este modo no aplica migraciones.')
    # Verificar el estado anterior completo sin ocultar otras colecciones o metadatos.
    previo = deepcopy(copia)
    del previo[TABLA_INVITACION]
    previo['__schema__']['documentos'] = [d for d in previo['__schema__']['documentos'] if d.get('name') != TABLA_INVITACION]
    verificar_previo_0019(previo, estado, conexion)
    esquema = describir_esquema(
        import_module('django.db.migrations.loader').MigrationLoader(None).project_state(
            [('administracion', MIGRACION_INVITACION)]), conexion)
    campos = esquema[TABLA_INVITACION]['metadatos']['fields']
    usuarios = {u['id'] for u in copia['auth_user']['documentos']}
    for fila in copia[TABLA_INVITACION]['documentos']:
        exigir(set(campos) <= set(fila) and fila['emisor_id'] in usuarios,
               'Invitaciones anteriores con campos o relaciones incompletas.')
        exigir(fila['estado'] in dict(InvitacionTrabajador.ESTADOS),
               'Existe una invitación anterior con estado desconocido.')
        objeto = InvitacionTrabajador(**{f.attname: fila[f.column] for f in InvitacionTrabajador._meta.concrete_fields})
        objeto._state.adding = False
        try:
            objeto.clean()
            uuid.UUID(str(fila['id']))
            if fila['reserva_uuid'] is not None:
                uuid.UUID(str(fila['reserva_uuid']))
        except (ValidationError, ValueError, TypeError, AttributeError):
            raise ErrorEjecucion('Una invitación anterior no supera su validación; no se modifica.') from None
    # Utilizar exactamente las comprobaciones que necesita el servicio real.
    invitaciones._comprobar_almacenamiento()
    autorregistro._comprobar_cuentas_mongo(conexion.connection)


def preparar_revision_autorregistro(conexion, host, usuario, ruta):
    from django.conf import settings
    from django.core.exceptions import ValidationError
    from django.db.migrations.loader import MigrationLoader
    exigir(set(settings.DATABASES) == {'default'} and not settings.DATABASE_ROUTERS
           and conexion.alias == 'default' and conexion.vendor == 'djongo'
           and not getattr(settings, 'COSECHA_REPORTES_ACTIVOS', False)
           and not getattr(settings, 'INVITACIONES_ACTIVAS', False)
           and not getattr(settings, 'AUTORREGISTRO_ACTIVO', False),
           'Se exige configuración independiente, una base de ensayo y funciones desactivadas.')
    exigir(os.environ.get('AGROKODIT_ENSAYO_DB', BASE) == BASE, 'La base solicitada no es agrokodit_ensayo.')
    base = revisar_conexion(conexion, host, usuario)
    exigir(base.client is conexion.client_connection, 'La sesión nativa utilizaría otro cliente.')
    antes = capturar_estado(base)
    estado = MigrationLoader(None).project_state([('administracion', MIGRACION_REPORTE)])
    try:
        verificar_previo_autorregistro(antes, estado, conexion)
        # Solo lectura: elegibilidad anunciada, no afirmar que ya se probó rollback.
        saludo = base.command('hello')
        exigir(isinstance(saludo, dict) and isinstance(saludo.get('logicalSessionTimeoutMinutes'), int)
               and not isinstance(saludo.get('logicalSessionTimeoutMinutes'), bool)
               and saludo['logicalSessionTimeoutMinutes'] > 0
               and isinstance(saludo.get('maxWireVersion'), int) and not isinstance(saludo.get('maxWireVersion'), bool)
               and ((saludo.get('setName') and saludo.get('maxWireVersion', 0) >= 7)
                    or (saludo.get('msg') == 'isdbgrid' and saludo.get('maxWireVersion', 0) >= 8)),
               'El servidor no anuncia los requisitos de sesiones/transacciones; falta verificar compatibilidad.')
        referencia = leer_referencia_autorregistro(ruta, host, usuario)
        if referencia is not None:
            exigir(referencia['estado'] == 'COMPLETO',
                   'Hay un intento iniciado sin completar. Revisar su estado; no repetir ni limpiar automáticamente.')
            exigir(firma_autorregistro(antes) == referencia['despues'],
                   'Los datos difieren de la referencia del ensayo completado; no repetir ni reparar.')
        else:
            from administracion.personal import normalizar_rut
            rut = rut_autorregistro()
            ocupados = [d.get('username') for d in antes['auth_user']['documentos']]
            ocupados += [d.get('rut') for t in ('administracion_trabajador', TABLA_INVITACION)
                         for d in antes[t]['documentos']]
            exigir(all(normalizar_rut(v, comprobar=False) != rut for v in ocupados),
                   'La identidad ficticia ya existe sin referencia completa; no crear otra ni reutilizarla.')
    except (ErrorEjecucion, ValidationError) as error:
        motivo = str(error) if isinstance(error, ErrorEjecucion) else 'La estructura del servicio requiere revisión.'
        raise RevisionAutorregistroNoLista(motivo) from None
    exigir(revisar_conexion(conexion, host, usuario) is base, 'Cambió el cliente durante las lecturas.')
    exigir(capturar_estado(base) == antes, 'Los datos cambiaron durante la revisión; no escribir.')
    return base, antes, referencia


def verificar_alta_autorregistro(antes, despues, emisor_id):
    """Solo tres documentos nuevos y un incremento del contador, sin cambios históricos."""
    exigir(set(antes) == set(despues), 'El alta cambió las colecciones existentes.')
    nuevas = {}
    for tabla, datos in antes.items():
        exigir(datos['indices'] == despues[tabla]['indices'], 'Cambió un índice anterior: ' + tabla)
        previas = {d['_id']: d for d in datos['documentos']}
        actuales = {d['_id']: d for d in despues[tabla]['documentos']}
        exigir(set(previas) <= set(actuales), 'Desapareció un documento anterior: ' + tabla)
        for identificador, fila in previas.items():
            actual = deepcopy(actuales[identificador])
            if tabla == '__schema__' and fila.get('name') == 'auth_user':
                exigir(actual.get('auto', {}).get('seq') == fila['auto']['seq'] + 1,
                       'El contador de usuarios no avanzó exactamente una cuenta.')
                actual['auto']['seq'] = fila['auto']['seq']
            exigir(actual == fila, 'Cambió un documento, cosecha, pago o tarifa anterior: ' + tabla)
        extra = [f for clave, f in actuales.items() if clave not in previas]
        esperado = 1 if tabla in ('auth_user', 'administracion_trabajador', TABLA_INVITACION) else 0
        exigir(len(extra) == esperado, 'Cantidad de altas inesperada: ' + tabla)
        if extra:
            nuevas[tabla] = extra[0]
    cuenta, trabajador, invitacion = (nuevas[t] for t in ('auth_user', 'administracion_trabajador', TABLA_INVITACION))
    exigir(cuenta['username'] == trabajador['rut'] == invitacion['rut'] == rut_autorregistro()
           and cuenta['first_name'] == 'Ensayo Autorregistro' and cuenta['last_name'] == 'Ficticio'
           and trabajador['usuario_id'] == cuenta['id'] and trabajador['cargo'] == 'Temporero/a'
           and trabajador['cuartel_asignado_id'] is None and cuenta['is_active'] is True
           and cuenta['is_staff'] is False and cuenta['is_superuser'] is False,
           'La cuenta ficticia no quedó completa o tiene asignaciones/permisos inesperados.')
    exigir(invitacion['emisor_id'] == emisor_id and invitacion['cargo'] == 'Temporero/a'
           and invitacion['estado'] == 'UTILIZADA' and invitacion['utilizada_en'] is not None
           and invitacion['reservada_en'] is not None and invitacion['reserva_uuid'] is not None
           and not ({'codigo', 'password', 'password1', 'password2'} & set(invitacion)),
           'La invitación no corresponde a un único uso completo.')
    try:
        exigir(uuid.UUID(str(trabajador['qr_uuid'])).version == 4, 'El QR no es una identidad aleatoria válida.')
        uuid.UUID(str(invitacion['reserva_uuid']))
    except (ValueError, TypeError, AttributeError):
        raise ErrorEjecucion('Hay identificadores ficticios inválidos.') from None
    return cuenta


def fase_autorregistro(nombre, accion):
    try:
        return ejecutar_fase(nombre, accion)
    except Exception as error:
        raise ErrorEjecucion(nombre + ': ' + informar_error(error)) from error


def diagnosticar_fallo_autorregistro(antes, actual):
    if firma_autorregistro(actual) == firma_autorregistro(antes):
        return 'No se observaron cambios en documentos, contadores ni índices.'
    anteriores = {d['_id'] for d in antes[TABLA_INVITACION]['documentos']}
    extras = [d for d in actual.get(TABLA_INVITACION, {}).get('documentos', []) if d['_id'] not in anteriores]
    if (len(extras) == 1 and extras[0].get('rut') == rut_autorregistro()
            and extras[0].get('estado') == 'PENDIENTE'
            and all(extras[0].get(c) is None for c in ('reserva_uuid', 'reservada_en', 'utilizada_en'))):
        sin_emision = deepcopy(actual)
        sin_emision[TABLA_INVITACION]['documentos'] = [d for d in sin_emision[TABLA_INVITACION]['documentos']
                                                     if d['_id'] != extras[0]['_id']]
        if firma_autorregistro(sin_emision) == firma_autorregistro(antes):
            return 'Quedó solo una invitación ficticia pendiente; no hay cuentas nuevas ni consumo.'
    emisores = [d['id'] for d in antes['auth_user']['documentos'] if
        re.fullmatch(r'ensayo0018_administrador_[0-9a-f]{32}', d.get('username', ''))]
    try:
        exigir(len(emisores) == 1, 'No se identifica un emisor único.')
        verificar_alta_autorregistro(antes, actual, emisores[0])
    except ErrorEjecucion:
        return 'Hay cambios parciales o inesperados; integridad no confirmada. No repetir ni reparar automáticamente.'
    return 'Existe un alta completa y su código consumido; el ensayo no terminó de verificarla. No repetir el alta.'


def probar_flujo_autorregistro(conexion, base, antes, host, usuario):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from unittest.mock import patch
    from django.contrib.auth import authenticate
    from django.contrib.auth.models import User
    from django.core.exceptions import ValidationError
    from django.db import connections
    from django.test import override_settings
    from administracion import autorregistro, invitaciones
    from administracion.models import Trabajador
    emisores = [d for d in antes['auth_user']['documentos'] if
        re.fullmatch(r'ensayo0018_administrador_[0-9a-f]{32}', d.get('username', ''))
        and d.get('is_staff') is True and d.get('is_active') is True]
    exigir(bool(emisores), 'No está el emisor ficticio autorizado anterior.')
    emisor = User.objects.get(pk=emisores[0]['id'])
    exigir(revisar_conexion(conexion, host, usuario) is base, 'Cambió la conexión antes de emitir.')
    invitacion, codigo = invitaciones.emitir_invitacion(usuario=emisor, rut=rut_autorregistro())
    clave = secrets.token_urlsafe(32) + '!9'
    datos = dict(codigo=codigo, rut=rut_autorregistro(), nombre='Ensayo Autorregistro',
                 apellido='Ficticio', password1=clave, password2=clave, privacidad='on')
    inicial = capturar_estado(base)
    # Verificar también que la emisión no alteró documentos ajenos.
    permitida = deepcopy(inicial)
    permitida[TABLA_INVITACION]['documentos'] = [d for d in inicial[TABLA_INVITACION]['documentos']
                                               if d['codigo_hash'] != invitacion.codigo_hash]
    exigir(firma_autorregistro(permitida) == firma_autorregistro(antes),
           'La emisión alteró datos fuera de su única invitación nueva.')

    class FalloControlado(RuntimeError):
        pass

    # Solo el proceso independiente de ensayo habilita temporalmente el servicio.
    with override_settings(INVITACIONES_ACTIVAS=True, AUTORREGISTRO_ACTIVO=True,
            PRIVACIDAD_RESPONSABLE='Entidad ficticia de ensayo', PRIVACIDAD_CONTACTO='ensayo@example.invalid',
            PRIVACIDAD_POLITICA_REVISADA=True,
            TEMPLATES=[{'BACKEND': 'django.template.backends.django.DjangoTemplates', 'APP_DIRS': True}]):
        def rechazo(intentar):
            try:
                intentar()
            except ValidationError:
                pass
            else:
                raise ErrorEjecucion('Una operación inválida no fue rechazada.')
            exigir(capturar_estado(base) == inicial, 'Un rechazo dejó cambios parciales.')

        fase_autorregistro('Autorregistro: código, RUT y permisos inválidos sin escrituras',
            lambda: [rechazo(lambda d=d: autorregistro.registrar(d)) for d in (
                dict(datos, codigo=('B' if codigo[0] == 'A' else 'A') + codigo[1:]),
                dict(datos, rut='12345678-5' if rut_autorregistro() != '12345678-5' else '99999999-9'),
                dict(datos, is_staff=True), dict(datos, password1='123', password2='123'))])
        documento = autorregistro._documento
        consumir = invitaciones.confirmar_uso

        def despues_usuario(objeto):
            if isinstance(objeto, Trabajador):
                raise FalloControlado()
            return documento(objeto)

        def antes_consumo(**argumentos):
            exigir(base['administracion_trabajador'].find_one({'rut': rut_autorregistro()},
                session=argumentos['sesion']) is not None, 'La prueba no alcanzó la creación del perfil.')
            raise FalloControlado()

        def despues_consumo(**argumentos):
            consumir(**argumentos)
            actual = base[TABLA_INVITACION].find_one({'codigo_hash': invitacion.codigo_hash},
                                                   session=argumentos['sesion'])
            exigir(actual and actual['estado'] == 'UTILIZADA', 'La prueba no alcanzó el consumo dentro de la transacción.')
            raise FalloControlado()

        for etiqueta, objetivo, fallo in (
            ('después de crear usuario', 'administracion.autorregistro._documento', despues_usuario),
            ('después de crear perfil', 'administracion.invitaciones.confirmar_uso', antes_consumo),
            ('después de consumir, antes del commit', 'administracion.invitaciones.confirmar_uso', despues_consumo)):
            exigir(revisar_conexion(conexion, host, usuario) is base, 'Cambió la conexión antes de probar rollback.')
            def abortar(objetivo=objetivo, fallo=fallo):
                with patch(objetivo, side_effect=fallo):
                    try:
                        autorregistro.registrar(datos)
                    except FalloControlado:
                        pass
                    else:
                        raise ErrorEjecucion('No se produjo el fallo inyectado previsto.')
                exigir(capturar_estado(base) == inicial,
                       'Rollback incompleto: quedó una cuenta, reserva, consumo o contador modificado.')
            fase_autorregistro('Autorregistro: rollback real ' + etiqueta, abortar)

        barrera = Barrier(2)
        def solicitud():
            local = connections['default']
            revisar_conexion(local, host, usuario)
            barrera.wait(timeout=15)
            try:
                autorregistro.registrar(datos)
                return True
            except ValidationError:
                return False
            # Djongo comparte MongoClient por base: no cerrarlo mientras el otro hilo trabaja.
            # El proceso independiente cierra el cliente principal al terminar ambos.

        def concurrentes():
            with ThreadPoolExecutor(max_workers=2) as ejecutor:
                futuros = [ejecutor.submit(solicitud) for _ in range(2)]
                resultados = [f.result(timeout=180) for f in futuros]
            exigir(sum(resultados) == 1, 'Dos solicitudes no produjeron exactamente un alta correcta.')
        exigir(revisar_conexion(conexion, host, usuario) is base, 'Cambió la conexión antes del alta concurrente.')
        fase_autorregistro('Autorregistro: dos solicitudes reales, una sola cuenta', concurrentes)
        final = capturar_estado(base)
        cuenta = verificar_alta_autorregistro(antes, final, emisor.pk)
        rechazo_uso = lambda: autorregistro.registrar(datos)
        try:
            rechazo_uso()
        except ValidationError:
            pass
        else:
            raise ErrorEjecucion('El código utilizado permitió otro registro.')
        exigir(capturar_estado(base) == final, 'El reintento cambió el primer uso.')
        persona = authenticate(username=rut_autorregistro(), password=clave)
        exigir(persona is not None and persona.pk == cuenta['id'] and not persona.is_staff
               and not persona.is_superuser, 'No se verificó la contraseña/login o existen privilegios adicionales.')
        # Consultar las tablas intermedias sin los JOIN de los managers M2M de Django.
        exigir(base['auth_user_groups'].count_documents({'user_id': persona.pk}) == 0
               and base['auth_user_user_permissions'].count_documents({'user_id': persona.pk}) == 0,
               'La cuenta recibió grupos o permisos que no corresponden a un temporero.')
        perfil = Trabajador.objects.get(usuario_id=persona.pk)
        exigir(perfil.cargo == 'Temporero/a' and perfil.cuartel_asignado_id is None,
               'Django no recupera correctamente el perfil creado por la transacción.')
        exigir(capturar_estado(base) == final, 'La autenticación de comprobación modificó datos.')
    return final


def ejecutar_autorregistro(conexion, host, usuario, ruta, solo_lectura):
    import json
    base, antes, referencia = ejecutar_fase('Autorregistro: identidad, permisos, estado 0019 y referencia',
        lambda: preparar_revision_autorregistro(conexion, host, usuario, ruta))
    if referencia is not None:
        print('ENSAYO YA COMPLETADO: referencia e integridad conservadas; no se repiten operaciones.')
        return
    if solo_lectura:
        print('LISTO PARA ENSAYO: requisitos leídos; transacciones y rollback reales aún no comprobados.')
        return
    inicial = referencia_autorregistro(host, usuario, antes)
    # Exclusivo: un segundo proceso no puede iniciar otra tanda con la misma referencia.
    with ruta.open('x', encoding='utf-8') as archivo:
        json.dump(inicial, archivo, sort_keys=True, separators=(',', ':'))
        archivo.flush()
        os.fsync(archivo.fileno())
    exigir(revisar_conexion(conexion, host, usuario) is base, 'Cambió la conexión antes de escribir ficticios.')
    exigir(capturar_estado(base) == antes, 'Los datos cambiaron antes del ensayo; no escribir.')
    # Los errores de Djongo pueden imprimir SQL con secretos: no reproducir esa salida.
    print('Autorregistro: invitación, errores, rollback, concurrencia, login y reutilización')
    try:
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            final = fase_autorregistro('Recorrido de autorregistro',
                lambda: probar_flujo_autorregistro(conexion, base, antes, host, usuario))
    except Exception:
        try:
            exigir(revisar_conexion(conexion, host, usuario) is base, 'Cambió la conexión al revisar el fallo.')
            print(diagnosticar_fallo_autorregistro(antes, capturar_estado(base)))
        except Exception:
            print('No se pudo verificar el estado posterior al fallo; no se modifica ni reintenta.')
        print('Referencia INICIADO conservada. No repetir con otro archivo; revisar antes de continuar.')
        raise
    exigir(revisar_conexion(conexion, host, usuario) is base, 'Cambió la conexión al terminar.')
    exigir(capturar_estado(base) == final, 'Los datos cambiaron antes de confirmar la referencia.')
    exigir(leer_referencia_autorregistro(ruta, host, usuario) == inicial, 'Cambió la referencia local durante el ensayo.')
    temporal = ruta.with_name(ruta.name + '.' + uuid.uuid4().hex + '.tmp')
    with temporal.open('x', encoding='utf-8') as archivo:
        json.dump(referencia_autorregistro(host, usuario, antes, final), archivo, sort_keys=True, separators=(',', ':'))
        archivo.flush()
        os.fsync(archivo.fileno())
    os.replace(temporal, ruta)
    print('ENSAYO AUTORREGISTRO CORRECTO: una invitación y un temporero; datos anteriores conservados.')


def modo_autorregistro(solo_lectura, referencia):
    conexiones = None
    codigo = 0
    try:
        exigir(solo_lectura or referencia is not None,
               'El ensayo exige --referencia-autorregistro para autorizar su referencia local explícita.')
        ruta = Path(referencia) if referencia else Path(__file__).resolve().with_name('referencia_autorregistro_ensayo_v1.json')
        revisar_entorno()
        host, usuario, clave = leer_variables()
        configuracion = preparar_configuracion_django(host, usuario, clave)
        configuracion.update(COSECHA_REPORTES_ACTIVOS=False, INVITACIONES_ACTIVAS=False, AUTORREGISTRO_ACTIVO=False)
        revisar_destino(configuracion['DATABASES']['default'], host, usuario)
        from django.conf import settings
        exigir(not settings.configured, 'Django ya estaba configurado; inicia otro proceso independiente.')
        settings.configure(**configuracion)
        import django
        django.setup()
        from django.db import connections
        conexiones = connections
        ejecutar_autorregistro(conexiones['default'], host, usuario, ruta, solo_lectura)
    except RevisionAutorregistroNoLista as error:
        print('NO LISTO: ' + informar_error(error))
        codigo = 1
    except Exception as error:
        print(('NO SE PUDO VERIFICAR: ' if solo_lectura else 'ENSAYO DETENIDO: ') + informar_error(error))
        codigo = 2
    finally:
        if conexiones is not None:
            try:
                conexiones.close_all()
            except Exception as error:
                print('NO SE PUDO VERIFICAR: ' + informar_error(error))
                codigo = 2
    print('Sin migraciones, limpieza, PDF ni cambios en producción. La aplicación real permanece desactivada.')
    return codigo


def seleccionar_modo(conexion, host, usuario, solo_verificar, solo_servicio=False, solo_hora=False, solo_qr_cuadrillas=False):
    exigir(sum((solo_verificar, solo_servicio, solo_hora, solo_qr_cuadrillas)) <= 1, 'No combinar modos de ejecución.')
    if solo_qr_cuadrillas:
        ejecutar_solo_qr_cuadrillas(conexion, host, usuario)
        return
    if solo_verificar:
        ejecutar_fase('Solo lectura: conexión, identidad y permisos efectivos',
                      lambda: revisar_conexion(conexion, host, usuario))
        print('Verificación finalizada sin preparar esquema, crear índices ni escribir datos.')
        return
    if solo_servicio:
        ejecutar_solo_servicio(conexion, host, usuario)
        return
    if solo_hora:
        ejecutar_solo_hora(conexion, host, usuario)
        return
    ejecutar(conexion, host, usuario)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modos = parser.add_mutually_exclusive_group()
    modos.add_argument('--ejecutar', action='store_true', help='Autoriza el flujo de escrituras exclusivamente en la base ficticia.')
    modos.add_argument('--verificar-conexion', action='store_true', help='Solo autenticar y consultar permisos; nunca ejecutar el ensayo.')
    modos.add_argument('--revisar-offline', action='store_true', help='Solo lectura: requisitos de la ficha offline en agrokodit_ensayo; no iniciar servidor ni crear datos.')
    modos.add_argument('--preparar-web-offline', action='store_true', help='Preparación conjunta explícita: 0020, estructuras web y ficticios dedicados en agrokodit_ensayo; contraseñas privadas, sin iniciar el ensayo.')
    modos.add_argument('--solo-servicio', action='store_true', help='Solo etapa 10 sobre datos ficticios existentes; sin migrar ni preparar esquema.')
    modos.add_argument('--solo-0013', action='store_true', dest='solo_hora', help='Solo operaciones 0013 en el esquema existente; conservar datos e índices.')
    modos.add_argument('--solo-0014-0015', action='store_true', dest='solo_qr_cuadrillas', help='Desde el esquema 0013: solo 0014/0015 y datos ficticios nuevos; sin reconstruir ni limpiar.')
    modos.add_argument('--solo-0016', action='store_true', dest='solo_traza', help='Solo 0016 y nuevas cosechas ficticias en agrokodit_ensayo; sin borrar ni inventar historial.')
    modos.add_argument('--revisar-0017', action='store_true', help='Solo lectura: identidad, permisos y equivalencia posterior a 0016, sin aplicar operaciones.')
    modos.add_argument('--solo-0017', action='store_true', help='Solo 0017 y datos ficticios nuevos en agrokodit_ensayo; sin repetir migraciones anteriores.')
    modos.add_argument('--revisar-0018', action='store_true', help='Solo lectura: verificar estado equivalente a 0017, conflictos y requisitos de 0018; nunca iniciar el ensayo.')
    modos.add_argument('--solo-0018', action='store_true', help='Solo operaciones 0018 sobre estado verificado 0017 y nuevos ficticios de cierre/PDF; exclusivamente agrokodit_ensayo.')
    modos.add_argument('--revisar-0019', action='store_true', help='Solo lectura: equivalencia posterior al ensayo 0018, dependencias e integridad; no iniciar el ensayo.')
    modos.add_argument('--solo-0019', action='store_true', help='Solo 0019 y dos invitaciones ficticias; concurrencia real, sin cambiar cuentas, cosechas ni reportes anteriores.')
    modos.add_argument('--revisar-autorregistro', action='store_true', help='Solo lectura: identidad, estado posterior a 0019, requisitos de transacciones y referencia; sin crear cuentas.')
    modos.add_argument('--solo-autorregistro', action='store_true', help='Ensayo del alta completa en agrokodit_ensayo; no migra, no limpia y no repite una tanda completada.')
    parser.add_argument('--referencia-autorregistro', metavar='ARCHIVO.json', help='Referencia local sin secretos; obligatoria para escribir ficticios, nunca se crea en revisión.')
    modos.add_argument('--crear-indice-jornada', action='store_true', help='Crear solo el índice no único jornada_cuadrilla_id en agrokodit_ensayo; sin ejecutar 0017 ni modificar documentos.')
    opciones = parser.parse_args()
    if opciones.revisar_offline or opciones.preparar_web_offline:
        exigir(opciones.referencia_autorregistro is None, '--referencia-autorregistro no corresponde a la revisión offline.')
        from herramientas.locales.revisar_ensayo_offline import main as revisar_offline
        return revisar_offline(preparar=True) if opciones.preparar_web_offline else revisar_offline()
    if opciones.revisar_autorregistro or opciones.solo_autorregistro:
        return modo_autorregistro(solo_lectura=opciones.revisar_autorregistro,
                                  referencia=opciones.referencia_autorregistro)
    exigir(opciones.referencia_autorregistro is None, '--referencia-autorregistro solo corresponde al ensayo de autorregistro.')
    if opciones.revisar_0019 or opciones.solo_0019:
        return modo_invitaciones_0019(solo_lectura=opciones.revisar_0019)
    if opciones.revisar_0018:
        return revisar_reporte_0018()
    exigir(opciones.ejecutar or opciones.verificar_conexion or opciones.solo_servicio or opciones.solo_hora or opciones.solo_qr_cuadrillas or opciones.solo_traza or opciones.revisar_0017 or opciones.solo_0017 or opciones.solo_0018 or opciones.crear_indice_jornada,
           'No se ejecutó nada. Selecciona un modo explícito de revisión o ensayo; consulta --help.')
    revisar_entorno()
    host, usuario, clave = leer_variables()
    configuracion = preparar_configuracion_django(host, usuario, clave)
    revisar_destino(configuracion['DATABASES']['default'], host, usuario)
    from django.conf import settings
    exigir(not settings.configured, 'Django ya estaba configurado; inicia un proceso independiente.')
    # Cargar únicamente este módulo independiente, sin heredar settings principal.
    settings.configure(**configuracion)
    import django
    django.setup()
    from django.db import connections
    try:
        if opciones.solo_0018:
            ejecutar_solo_reporte(connections['default'], host, usuario)
        elif opciones.crear_indice_jornada:
            ejecutar_indice_jornada(connections['default'], host, usuario)
        elif opciones.revisar_0017 or opciones.solo_0017:
            ejecutar_solo_jefe(connections['default'], host, usuario, solo_lectura=opciones.revisar_0017)
        elif opciones.solo_traza:
            ejecutar_solo_trazabilidad(connections['default'], host, usuario)
        else:
            seleccionar_modo(connections['default'], host, usuario, opciones.verificar_conexion, opciones.solo_servicio, opciones.solo_hora, opciones.solo_qr_cuadrillas)
    finally:
        connections.close_all()


def informar_error(error):
    if isinstance(error, ErrorEjecucion):
        return str(error)
    from pymongo.errors import OperationFailure
    # Buscar primero el error del servidor, aunque esté envuelto por Django.
    # Un IndexError del pool de PyMongo puede ser solo contexto, no la causa.
    pendientes, cadena, visto = [error], [], set()
    while pendientes:
        actual = pendientes.pop(0)
        if actual is None or id(actual) in visto:
            continue
        visto.add(id(actual))
        cadena.append(actual)
        pendientes.extend([actual.__cause__, actual.__context__])
    for actual in cadena:
        if not isinstance(actual, OperationFailure):
            continue
        detalles = actual.details if isinstance(actual.details, dict) else {}
        codigo = actual.code if actual.code is not None else detalles.get('code')
        etiqueta = f' (código MongoDB {codigo})' if type(codigo) is int else ' (sin código MongoDB)'
        # Clasificar localmente textos conocidos sin reproducir ningún fragmento.
        mensaje = detalles.get('errmsg', '')
        if not isinstance(mensaje, str):
            mensaje = ''
        if not mensaje and actual.args and isinstance(actual.args[0], str):
            mensaje = actual.args[0]
        mensaje = mensaje.casefold()
        nombre = detalles.get('codeName')
        if codigo == 18 or nombre == 'AuthenticationFailed' or (
            codigo == 8000 and any(texto in mensaje for texto in ('bad auth', 'authentication failed', 'auth failed'))
        ):
            return ('Atlas rechazó la autenticación' + etiqueta + '. Revisa en esta terminal las variables '
                    'AGROKODIT_ENSAYO_USER y AGROKODIT_ENSAYO_PASSWORD y que el host corresponda al usuario; '
                    'no se comprobaron identidad ni permisos.')
        if codigo == 13 or nombre == 'Unauthorized' or (
            codigo == 8000 and any(texto in mensaje for texto in ('not authorized', 'unauthorized', 'not authorised'))
        ):
            return ('Atlas rechazó la autorización para el comando' + etiqueta + '. No se pudo confirmar el aislamiento; '
                    'revisa el rol exclusivo sobre agrokodit_ensayo, sin conceder acceso a otras bases.')
        if codigo in (59, 115) or nombre in ('CommandNotFound', 'CommandNotSupported'):
            return ('El servidor no admite el comando solicitado' + etiqueta + '. Revisar la disponibilidad de '
                    'connectionStatus; no se permite continuar sin verificar privilegios.')
        return ('El servidor rechazó la operación' + etiqueta + '. El motivo no corresponde a una categoría reconocida; '
                'no se confirma autenticación ni aislamiento. El texto original permanece oculto por seguridad.')
    # Para otros errores, solo tipos: nunca SQL, documentos, usuarios o URI.
    tipos = [type(actual).__name__ for actual in cadena]
    return 'Falló la fase indicada (' + ' -> '.join(tipos) + '). No se intentaron reparaciones ni limpieza; revisar antes de continuar.'


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        print('EJECUCIÓN DETENIDA: ' + informar_error(error))
        raise SystemExit(1)
