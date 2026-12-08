"""Revisión lectora y preparación explícita de dos estructuras del ensayo offline."""
from datetime import datetime, timedelta, timezone
import re
import uuid

import probar_migraciones_atlas as ensayo


def rut_ficticio(cuerpo):
    resto = 11 - sum(int(c) * (2 + i % 6) for i, c in enumerate(reversed(cuerpo))) % 11
    return cuerpo + '-' + ('0' if resto == 11 else 'K' if resto == 10 else str(resto))


CUENTAS_OFFLINE = (
    (rut_ficticio('99000991'), 'FICTICIO OFFLINE PLANILLERA V1', 'Planillera/o'),
    (rut_ficticio('99000992'), 'FICTICIO OFFLINE TEMPORERO V1', 'Temporero/a'),
)


def indice_unico(indices, campo):
    return any(list(i.get('key', {}).items()) == [(campo, 1)] and i.get('unique') is True
               and not i.get('sparse') and 'partialFilterExpression' not in i
               and i.get('collation', {}).get('locale', 'simple') == 'simple' for i in indices)


def modelos_necesarios():
    from django.contrib.auth.models import User, Group
    from django.contrib.sessions.models import Session
    from administracion.models import (Trabajador, Predio, Huerto, Cuartel, Tarifa,
        RegistroCosecha, Cuadrilla, MiembroCuadrilla, JornadaCuadrilla, DatosCuenta)
    return (User, Group, User.groups.through, Session, Trabajador, Predio, Huerto, Cuartel,
            Tarifa, RegistroCosecha, Cuadrilla, MiembroCuadrilla, JornadaCuadrilla, DatosCuenta)


def revisar_campos(base, conexion, modelos):
    motivos = []
    existentes = set(base.list_collection_names())
    faltan = {'__schema__'} | {m._meta.db_table for m in modelos}
    faltan -= existentes
    if faltan:
        motivos.append('Faltan colecciones: ' + ', '.join(sorted(faltan)))
    if '__schema__' not in existentes:
        return motivos
    for modelo in modelos:
        tabla = modelo._meta.db_table
        if tabla not in existentes:
            continue
        metas = list(base['__schema__'].find({'name': tabla}, {'fields': 1, 'auto': 1}))
        if len(metas) != 1:
            motivos.append('Metadatos ausentes o repetidos: ' + tabla)
            continue
        meta = metas[0]
        if not isinstance(meta.get('fields'), dict):
            motivos.append('Descripción de campos no verificable: ' + tabla)
            continue
        campos = list(modelo._meta.concrete_fields)
        grupo = {'_id': None}
        for numero, campo in enumerate(campos):
            tipo = campo.db_type(conexion)
            # Perfiles históricos numéricos de Djongo; no se reconstruyen descriptores.
            origen = campo.target_field if campo.is_relation else campo
            tipos_meta = {'int', 'long'} if origen.get_internal_type() in ('AutoField', 'BigAutoField') else {tipo}
            descriptor = meta['fields'].get(campo.column)
            if not isinstance(descriptor, dict) or descriptor.get('type_code') not in tipos_meta:
                motivos.append('Campo/metadatos incompatibles: ' + tabla + '.' + campo.column)
            grupo['c' + str(numero)] = {'$addToSet': {'$type': '$' + campo.column}}
        # Solo tipos agregados, sin obtener documentos ni valores de sus campos.
        tipos = list(base[tabla].aggregate([{'$group': grupo}]))
        for numero, campo in enumerate(campos):
            tipo = campo.db_type(conexion)
            permitidos = {'int', 'long'} if tipo in ('int', 'long') else {tipo}
            if tipo in ('double', 'decimal'):
                permitidos |= {'int', 'long', 'double', 'decimal'}
            origen = campo.target_field if campo.is_relation else campo
            if origen.get_internal_type() == 'UUIDField':
                permitidos.add('binData')
            if campo.null:
                permitidos |= {'null', 'missing'}
            observados = set(tipos[0].get('c' + str(numero), [])) if tipos else set()
            if not observados <= permitidos:
                motivos.append('Tipos BSON/campos ausentes incompatibles: ' + tabla + '.' + campo.column)
        indices = list(base[tabla].list_indexes())
        for campo in campos:
            if (campo.primary_key or campo.unique) and not indice_unico(indices, campo.column):
                motivos.append('Falta índice único completo: ' + tabla + '.' + campo.column)
        automaticos = [c.column for c in campos if c.get_internal_type() in ('AutoField', 'BigAutoField')]
        if automaticos:
            auto = meta.get('auto', {})
            mayor = base[tabla].find_one({}, {automaticos[0]: 1}, sort=[(automaticos[0], -1)])
            seq = auto.get('seq')
            if (auto.get('field_names') != automaticos or not isinstance(seq, int) or isinstance(seq, bool) or seq < 0
                    or (mayor and (not isinstance(mayor.get(automaticos[0]), int)
                                   or isinstance(mayor[automaticos[0]], bool) or mayor[automaticos[0]] > seq))):
                motivos.append('Contador incompatible: ' + tabla)
    return motivos


def revisar_tarifas(base):
    from administracion.tarifas_automaticas import comprobar_estructura, datos_tarifa
    from django.core.exceptions import ValidationError
    try:
        comprobar_estructura()  # Validación lectora del mismo servicio real, incluido índice parcial 0020.
    except ValidationError:
        return ['Faltan metadatos o índice único parcial de tarifas automáticas (0020).']
    for fila in base['administracion_tarifa'].find(
            {'clave_automatica': {'$exists': True, '$ne': None}},
            {'_id': 0, 'clave_automatica': 1, 'nombre': 1, 'tipo_unidad': 1, 'precio': 1, 'activa': 1}):
        clave = fila.get('clave_automatica')
        partes = re.fullmatch(r'v1:h([1-9][0-9]*):u(KG|CAPACHO|CAJA|BIN):p([0-9]+):a0', clave) if isinstance(clave, str) else None
        try:
            esperado = datos_tarifa(int(partes[1]), partes[2], int(partes[3])) if partes else None
        except ValidationError:
            esperado = None
        if (esperado is None or any(fila.get(k) != v for k, v in esperado.items())
                or fila.get('activa') is not False or not isinstance(fila.get('precio'), int)
                or isinstance(fila.get('precio'), bool)):
            return ['Hay claves automáticas incompatibles con sus datos; no se corrige el catálogo.']
    return []


def marca_ficticia(nombre, marca=None):
    # Marcas generadas por crear_datos_antiguos y ensayos 0014–0018 existentes.
    return isinstance(nombre, str) and (any(nombre == rut and marca == etiqueta for rut, etiqueta, _ in CUENTAS_OFFLINE)
        or nombre in ('ficticio_planillera', 'ficticio_cosechador')
        or re.fullmatch(r'ensayo001[678]_[A-Za-z0-9_]+[0-9a-f]{32}', nombre) is not None
        or re.fullmatch(r'ensayo_qr_[0-9a-f]{12}(?:_plan|(?:colectiva|capacho|caja)[0-9]+)', nombre) is not None)


def uuid_leido(valor):
    from bson.binary import Binary, PYTHON_LEGACY, STANDARD
    if isinstance(valor, Binary):
        return valor.as_uuid(PYTHON_LEGACY if valor.subtype == 3 else STANDARD)
    return uuid.UUID(str(valor))


def revisar_cuentas(base, ahora, intervalo):
    from administracion.tarifas_automaticas import datos_tarifa
    from django.core.exceptions import ValidationError
    from django.contrib.auth.hashers import get_hashers
    algoritmos = '|'.join(re.escape(h.algorithm) for h in get_hashers())
    # Filtrar el hash en MongoDB; no recuperarlo ni imprimirlo. No se prueba una contraseña.
    cuentas = list(base['auth_user'].find({'is_active': True, 'is_staff': False, 'is_superuser': False,
        'password': {'$regex': r'^(?:' + algoritmos + r')\$'}}, {'_id': 0, 'id': 1, 'username': 1, 'first_name': 1}))
    grupos = [g['id'] for g in base['auth_group'].find({'name': 'Administrador AgroKODIT'}, {'id': 1})]
    administradores = {g['user_id'] for g in base['auth_user_groups'].find(
        {'group_id': {'$in': grupos}}, {'user_id': 1})}
    ids = [c['id'] for c in cuentas if marca_ficticia(c.get('username'), c.get('first_name')) and c['id'] not in administradores]
    personas = list(base['administracion_trabajador'].find({'usuario_id': {'$in': ids}},
        {'_id': 0, 'rut': 1, 'usuario_id': 1, 'cargo': 1, 'cuartel_asignado_id': 1,
         'qr_uuid': 1, 'ultima_entrega_en': 1}))
    planes = [p for p in personas if isinstance(p.get('cargo'), str) and p['cargo'].strip().casefold() == 'planillera/o']
    temporeros = [p for p in personas if p.get('cargo') in ('Temporero/a', 'Temporero', 'TEMPORERO')]
    if not planes:
        return ['No hay Planillera activa sin privilegios, con marca ficticia reconocida y contraseña de formato utilizable.']
    if not temporeros:
        return ['No hay Temporero activo sin privilegios, con marca ficticia reconocida y contraseña de formato utilizable.']
    limite = ahora - timedelta(seconds=intervalo)
    descartes = set()
    for plan in planes:
        # Misma autorización de forms.cuarteles_autorizados: propio o de cuadrilla asignada.
        autorizados = {g['cuartel_id'] for g in base['administracion_cuadrilla'].find(
            {'planillera_id': plan['usuario_id']}, {'cuartel_id': 1})}
        if plan.get('cuartel_asignado_id') is not None:
            autorizados.add(plan['cuartel_asignado_id'])
        for persona in temporeros:
            try:
                qr_plan = uuid_leido(plan.get('qr_uuid'))
                qr_persona = uuid_leido(persona.get('qr_uuid'))
            except (ValueError, TypeError, AttributeError):
                descartes.add('Falta un QR válido para la pareja de cuentas.')
                continue
            if qr_plan == qr_persona:
                descartes.add('La pareja no tiene QR distintos.')
                continue
            if persona.get('cuartel_asignado_id') not in autorizados:
                descartes.add('Falta cuartel asignado al Temporero y autorizado para Planillera.')
                continue
            if base['administracion_miembrocuadrilla'].find_one({'trabajador_id': persona['rut']}, {'_id': 1}):
                descartes.add('El Temporero pertenece a una cuadrilla; esta ficha exige uno sin cuadrilla.')
                continue  # La ficha pide Temporero sin cuadrilla; no ensayar colectivo aquí.
            cuartel = base['administracion_cuartel'].find_one({'id': persona['cuartel_asignado_id']}, {'huerto_id': 1})
            huerto = base['administracion_huerto'].find_one({'id': cuartel['huerto_id']},
                {'id': 1, 'predio_id': 1, 'tipo_unidad': 1, 'tarifa_pago': 1}) if cuartel else None
            if not huerto or huerto.get('tipo_unidad') != 'CAPACHO':
                descartes.add('Falta la relación cuartel/huerto o la unidad CAPACHO.')
                continue
            if not base['administracion_predio'].find_one({'id': huerto.get('predio_id')}, {'_id': 1}):
                descartes.add('Falta el predio relacionado con el huerto candidato.')
                continue
            try:
                datos_tarifa(huerto.get('id'), 'CAPACHO', huerto.get('tarifa_pago'))
            except ValidationError:
                descartes.add('La tarifa del huerto candidato no es válida para el servicio actual.')
                continue
            ultima = persona.get('ultima_entrega_en')
            if ultima is not None and (not isinstance(ultima, datetime)
                    or (ultima.astimezone(timezone.utc) if ultima.tzinfo else ultima.replace(tzinfo=timezone.utc)) > limite):
                descartes.add('El control de última entrega bloquea al candidato o tiene fecha incompatible.')
                continue
            if base['administracion_registrocosecha'].find_one(
                    {'trabajador_id': persona['rut'], 'registrada_en': {'$gt': limite.replace(tzinfo=None)}}, {'_id': 1}):
                descartes.add('Hay una cosecha reciente del candidato dentro del intervalo mínimo.')
                continue
            return []
    return ['No hay pareja ficticia individual CAPACHO disponible.'] + sorted(descartes)


def revisar(base, conexion):
    ensayo.exigir(base.name == 'agrokodit_ensayo', 'Destino físico distinto de agrokodit_ensayo.')
    modelos = modelos_necesarios()
    motivos = revisar_campos(base, conexion, modelos)
    existentes = set(base.list_collection_names())
    if {'__schema__', 'administracion_tarifa'} <= existentes:
        motivos += revisar_tarifas(base)
    else:
        motivos.append('Catálogo de tarifas no verificado: faltan sus colecciones o metadatos.')
    dependencias_cuentas = {'auth_user', 'auth_group', 'auth_user_groups', 'administracion_trabajador',
        'administracion_cuadrilla', 'administracion_miembrocuadrilla', 'administracion_cuartel',
        'administracion_huerto', 'administracion_predio', 'administracion_registrocosecha'}
    if dependencias_cuentas <= existentes:
        from administracion.control_entregas import intervalo_minimo
        motivos += revisar_cuentas(base, datetime.now(timezone.utc), intervalo_minimo())
    else:
        motivos.append('Cuentas/asignaciones no verificadas: faltan ' +
                       ', '.join(sorted(dependencias_cuentas - existentes)))
    return list(dict.fromkeys(motivos))


def preparar_web(conexion, host, usuario):
    """Dos CreateModel reales sobre esquema equivalente; nunca inventar historial."""
    from django.db import migrations
    from django.db.migrations.loader import MigrationLoader
    base = ensayo.revisar_conexion(conexion, host, usuario)
    ensayo.exigir(base.name == 'agrokodit_ensayo', 'Destino de preparación no autorizado.')
    objetivos = (('sessions', '0001_initial', 'Session', 'django_session'),
                 ('administracion', '0021_datos_cuenta', 'DatosCuenta', 'administracion_datoscuenta'))
    tablas = {o[3] for o in objetivos}
    anteriores = set(base.list_collection_names())
    ensayo.exigir('__schema__' in anteriores and 'django_migrations' not in anteriores
                  and not tablas.intersection(anteriores),
                  'Se exige ensayo sin historial y ambas colecciones ausentes. No repetir ni reparar automáticamente.')
    ensayo.exigir(base['__schema__'].count_documents({'name': {'$in': list(tablas | {'django_migrations'})}}) == 0,
                  'Hay metadatos parciales de objetivos o historial; detenerse sin reparar.')
    modelos = [m for m in modelos_necesarios() if m._meta.db_table not in tablas]
    motivos = revisar_campos(base, conexion, modelos) + revisar_tarifas(base)
    ensayo.exigir(not motivos, 'Esquema previo incompatible: ' + '; '.join(motivos))
    metadatos = list(base['__schema__'].find({}))
    indices_meta = list(base['__schema__'].list_indexes())
    ensayo.exigir(indice_unico(indices_meta, 'name'), 'Falta el índice único de nombres de metadatos; no preparar.')
    cargador = MigrationLoader(None)
    estado = cargador.project_state([('administracion', '0020_tarifa_clave_automatica')])
    # Validar las dos operaciones antes de la primera escritura; no ejecutar dependencias.
    comprobacion = estado.clone()
    actuales = {m._meta.db_table: m for m in modelos_necesarios()}
    def firma(modelo):
        return [(c.column, c.db_type(conexion), c.primary_key, c.null, c.unique, c.db_index,
                 getattr(c, 'max_length', None), getattr(c, 'db_constraint', None))
                for c in modelo._meta.concrete_fields]
    for app, nombre, modelo, tabla in objetivos:
        migracion = cargador.disk_migrations[(app, nombre)]
        operacion = migracion.operations
        ensayo.exigir(len(operacion) == 1 and isinstance(operacion[0], migrations.CreateModel)
                      and operacion[0].name == modelo,
                      'La operación local cambió; no corresponde al CreateModel revisado.')
        comprobacion = migracion.mutate_state(comprobacion)
        nuevo = comprobacion.apps.get_model(app, modelo)
        ensayo.exigir(nuevo._meta.db_table == tabla and firma(nuevo) == firma(actuales[tabla]),
                      'La estructura de la operación no coincide con el modelo actual; no preparar.')
    creadas = set()
    for app, nombre, modelo, tabla in objetivos:
        ensayo.exigir(ensayo.revisar_conexion(conexion, host, usuario) is base,
                      'Cambió la conexión durante la preparación.')
        ensayo.exigir(set(base.list_collection_names()) == anteriores | creadas
                      and base['__schema__'].count_documents({'name': tabla}) == 0,
                      'Cambió el estado antes de crear una estructura; detenerse.')
        migracion = cargador.disk_migrations[(app, nombre)]
        print('PREPARANDO estructura: ' + tabla)
        with conexion.schema_editor(atomic=False) as editor:
            estado = migracion.apply(estado, editor)
        creadas.add(tabla)
        nuevos = list(base['__schema__'].find({'name': tabla}))
        campos = {c.column: {'type_code': c.db_type(conexion)}
                  for c in estado.apps.get_model(app, modelo)._meta.concrete_fields}
        ensayo.exigir(len(nuevos) == 1 and nuevos[0].get('fields') == campos
                      and set(nuevos[0]) == {'_id', 'name', 'fields'}
                      and base[tabla].count_documents({}) == 0,
                      'No se verificaron campos o colección vacía de ' + tabla + '; detenerse sin revertir.')
        indices = list(base[tabla].list_indexes())
        primaria = 'session_key' if tabla == 'django_session' else 'usuario_id'
        ensayo.exigir(indice_unico(indices, primaria) and len(indices) == (3 if tabla == 'django_session' else 2),
                      'Índices inesperados en ' + tabla + '; detenerse sin revertir.')
        if tabla == 'django_session':
            ensayo.exigir(any(list(i['key'].items()) == [('expire_date', 1)]
                             and not i.get('unique') and not i.get('sparse')
                             and not i.get('partialFilterExpression') and 'expireAfterSeconds' not in i
                             for i in indices), 'Falta el índice normal de caducidad de sesiones; no crear TTL.')
        actuales = [m for m in base['__schema__'].find({}) if m.get('name') not in creadas]
        ensayo.exigir({m['_id']: m for m in actuales} == {m['_id']: m for m in metadatos}
                      and list(base['__schema__'].list_indexes()) == indices_meta
                      and set(base.list_collection_names()) == anteriores | creadas,
                      'Cambió una estructura anterior o apareció historial; detenerse sin revertir.')
        print('VERIFICADO: ' + tabla + ', vacía y con sus metadatos e índices.')


def main(preparar=False):
    conexiones = None
    try:
        ensayo.revisar_entorno()
        from django.conf import settings
        ensayo.exigir(not settings.configured, 'Django ya estaba configurado; usar un proceso independiente.')
        host, usuario, clave = ensayo.leer_variables()
        from herramientas.locales.iniciar_ensayo_offline import configuracion
        settings.configure(**configuracion(host, usuario, clave))
        import django
        django.setup()
        from django.db import connections
        conexiones = connections
        conexion = connections['default']
        base = ensayo.revisar_conexion(conexion, host, usuario)
        if preparar:
            from herramientas.locales.preparar_ensayo_offline import preparar_conjunto
            preparar_conjunto(conexion, host, usuario)
            motivos = None
        else:
            motivos = revisar(base, conexion)
        ensayo.revisar_conexion(conexion, host, usuario)
    except Exception as error:
        print('NO SE PUDO VERIFICAR: ' + ensayo.informar_error(error))
        return 2
    finally:
        if conexiones is not None:
            try:
                conexiones.close_all()
            except Exception as error:
                print('NO SE PUDO VERIFICAR el cierre de conexión: ' + ensayo.informar_error(error))
                return 2
    if preparar:
        print('PREPARACIÓN CONJUNTA CORRECTA: 0020, estructuras web y pareja ficticia; legado conservado.')
        print('No se inició el servidor ni se ejecutó la ficha offline.')
        return 0
    if motivos:
        print('NO LISTO: requisitos de la ficha offline pendientes.')
        for motivo in motivos:
            print('- ' + motivo)
        return 1
    print('LISTO PARA ENSAYO: estructura, índices y pareja marcada ficticia individual CAPACHO compatibles.')
    print('Solo lectura. Contraseña/login, preparación y sincronización reales aún no probados.')
    return 0
