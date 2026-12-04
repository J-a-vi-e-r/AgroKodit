"""Inspección de producción exclusivamente de lectura; referencias solo locales."""
import argparse
import ast
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import uuid
from urllib.parse import urlsplit, unquote

from preparar_integracion_produccion import BASE, permisos_limitados, revisar_archivos
from probar_migraciones_atlas import capturar_estado
from verificar_etapa_produccion import CAMPOS, NUEVAS, indice_unico

TABLA = 'administracion_trazabilidadcosecha'
MIGRACION = '0016_trazabilidad_cosecha'
TABLA_JEFE = 'administracion_asignacionjefecuadrilla'
MIGRACION_JEFE = '0017_asignacion_jefe_cuadrilla'
TABLA_REPORTE = 'administracion_reportejornada'
MIGRACION_REPORTE = '0018_reporte_jornada'
ADICIONES = {'django_migrations', 'auth_permission', 'django_content_type', '__schema__'}
FORMATO_0018 = 'integridad_produccion_0018_v1'
CAMPOS_REPORTE = {'jornada_id': 'string', 'responsable_id': 'int', 'creada_en': 'date',
                  'version': 'int', 'estado': 'string', 'instantanea': 'string', 'huella': 'string'}
ALTAS_0018 = {'__schema__': 1, 'django_migrations': 1, 'django_content_type': 1, 'auth_permission': 4}
TABLA_INVITACION = 'administracion_invitaciontrabajador'
MIGRACION_INVITACION = '0019_invitacion_trabajador'
FORMATO_0019 = 'integridad_produccion_0019_v1'
CAMPOS_INVITACION = {'id': 'string', 'codigo_hash': 'string', 'rut': 'string', 'emisor_id': 'int',
    'cargo': 'string', 'creada_en': 'date', 'vence_en': 'date', 'estado': 'string',
    'reserva_uuid': 'string', 'reservada_en': 'date', 'utilizada_en': 'date'}
ALTAS_0019 = {'__schema__': 1, 'django_migrations': 1, 'django_content_type': 1, 'auth_permission': 4}


class RevisionDetenida(RuntimeError):
    pass


class VerificacionIncompleta(RevisionDetenida):
    """No se pudo completar una lectura segura o validar la referencia local."""


def exigir(condicion, mensaje):
    if not condicion:
        raise RevisionDetenida(mensaje)


def huella(valor):
    from bson.json_util import dumps
    return hashlib.sha256(dumps(valor, sort_keys=True).encode('utf-8')).hexdigest()


def normalizar(tabla, documento):
    copia = deepcopy(documento)
    # Solo estos contadores pueden avanzar por el historial y permisos de Django.
    if tabla == '__schema__' and copia.get('name') in ADICIONES - {'__schema__'}:
        copia.get('auto', {}).pop('seq', None)
    return copia


def huella_indices(indices):
    valores = deepcopy(indices)
    for indice in valores:
        # El orden de las claves sí importa en un índice compuesto.
        indice['key'] = list(indice['key'].items())
    return huella(valores)


def uuids_validos(documentos, campo):
    valores = []
    for documento in documentos:
        try:
            valores.append(uuid.UUID(str(documento[campo])).hex)
        except (ValueError, TypeError, KeyError, AttributeError):
            raise RevisionDetenida('Hay identificadores ausentes o inválidos; detenerse sin repararlos.') from None
    exigir(len(valores) == len(set(valores)), 'Existen UUID lógicos duplicados; no modificar índices ni datos.')


def estado_indice_jornada(indices):
    claves = [('jornada_cuadrilla_id', 1)]
    coincidentes = [i for i in indices if list(i['key'].items()) == claves]
    completo = any(not i.get('unique') and not i.get('sparse') and 'partialFilterExpression' not in i
                   for i in coincidentes)
    return {'coleccion': 'administracion_registrocosecha', 'clave': claves,
            'estado': 'correcto' if completo else 'incompatible' if coincidentes else 'ausente',
            'requiere_autorizacion_para_corregir': not completo}


def revisar_indices_relaciones(copia):
    # Índices declarados por las relaciones existentes; no exige cambiar id ni cargo.
    relaciones = {
        'administracion_trabajador': [('usuario_id', True)],
        'administracion_huerto': [('predio_id', False)],
        'administracion_cuartel': [('huerto_id', False)],
        'administracion_registrocosecha': [('trabajador_id', False), ('cuartel_id', False),
                                         ('tarifa_id', False), ('jornada_cuadrilla_id', False)],
        'administracion_cuadrilla': [('cuartel_id', False), ('planillera_id', False)],
        'administracion_miembrocuadrilla': [('cuadrilla_id', False)],
        'administracion_jornadacuadrilla': [('cuadrilla_id', False), ('cerrada_por_id', False)],
        'administracion_bincuadrilla': [('jornada_id', False), ('planillera_id', False)],
    }
    pendientes = []
    for tabla, campos in relaciones.items():
        for campo, unico in campos:
            if not any(list(i['key'].items()) == [(campo, 1)] and bool(i.get('unique')) == unico
                       and not i.get('sparse') and 'partialFilterExpression' not in i for i in copia[tabla]['indices']):
                pendientes.append({'coleccion': tabla, 'campo': campo, 'unico': unico})
    return pendientes


def exigir_referencia_apta(resultado):
    # Una inspección puede informar un índice faltante, pero no autorizar el siguiente paso.
    exigir(resultado.get('indices_previos_verificados') is True,
           'Falta un índice previo correcto. No se guarda referencia para migrar ni se prepara el plan; revisar primero su corrección.')


def verificar_relaciones_actuales(copia):
    trabajadores = {d.get('rut') for d in copia['administracion_trabajador']['documentos']}
    usuarios = {d.get('id') for d in copia['auth_user']['documentos']}
    cuarteles = {d.get('id') for d in copia['administracion_cuartel']['documentos']}
    tarifas = {d.get('id') for d in copia['administracion_tarifa']['documentos']}
    for documento in copia['administracion_trabajador']['documentos']:
        exigir(documento.get('usuario_id') in usuarios, 'Existe un trabajador sin cuenta correspondiente.')
        exigir(documento.get('cuartel_asignado_id') is None or documento['cuartel_asignado_id'] in cuarteles,
               'Existe una asignación de trabajador sin cuartel correspondiente.')
    entregas = set()
    for documento in copia['administracion_registrocosecha']['documentos']:
        exigir(documento.get('trabajador_id') in trabajadores and documento.get('cuartel_id') in cuarteles
               and documento.get('tarifa_id') in tarifas, 'Existe una cosecha con relaciones incompletas.')
        entregas.add(uuid.UUID(str(documento['entrega_uuid'])).hex)
    pendientes = 0
    for documento in copia[TABLA]['documentos']:
        exigir(documento.get('planillera_identificador') in usuarios, 'Una trazabilidad no tiene cuenta responsable correspondiente.')
        estado = documento.get('estado')
        exigir(estado in ('RECIBIDO', 'CONFIRMADO'), 'Existe un estado de trazabilidad desconocido.')
        if estado == 'CONFIRMADO':
            exigir(uuid.UUID(str(documento['entrega_uuid'])).hex in entregas,
                   'Existe una trazabilidad confirmada sin su cosecha correspondiente.')
        else:
            pendientes += 1
    return {'trabajadores_y_cosechas': 'correctas', 'trazas_confirmadas_con_cosecha': True,
            'trazas_recibidas_pendientes': pendientes}


def huella_0018(valor):
    # El JSON canónico conserva también diferencias de tipos BSON (por ejemplo int/long).
    from bson.json_util import dumps, CANONICAL_JSON_OPTIONS
    return hashlib.sha256(dumps(valor, sort_keys=True, json_options=CANONICAL_JSON_OPTIONS).encode('utf-8')).hexdigest()


def es_huella(valor):
    return isinstance(valor, str) and re.fullmatch(r'[0-9a-f]{64}', valor) is not None


def archivos_0018():
    """Inspeccionar la migración sin importarla ni ejecutar código de Django."""
    rutas = Path(__file__).parent / 'administracion/migrations'
    arbol = ast.parse((rutas / (MIGRACION_REPORTE + '.py')).read_text(encoding='utf-8-sig'))
    clase = next(n for n in arbol.body if isinstance(n, ast.ClassDef) and n.name == 'Migration')
    valores = {t.id: n.value for n in clase.body if isinstance(n, ast.Assign)
               for t in n.targets if isinstance(t, ast.Name)}
    operaciones = valores.get('operations')
    exigir(isinstance(operaciones, ast.List) and len(operaciones.elts) == 1,
           '0018 debe contener exclusivamente la creación de ReporteJornada.')
    operacion = operaciones.elts[0]
    exigir(isinstance(operacion, ast.Call) and isinstance(operacion.func, ast.Attribute)
           and operacion.func.attr == 'CreateModel', 'La operación de 0018 dejó de ser CreateModel.')
    opciones = {k.arg: k.value for k in operacion.keywords}
    exigir(isinstance(opciones.get('name'), ast.Constant) and opciones['name'].value == 'ReporteJornada'
           and isinstance(opciones.get('fields'), ast.List), '0018 no crea el modelo esperado.')
    campos = [n.elts[0].value for n in opciones['fields'].elts
              if isinstance(n, ast.Tuple) and isinstance(n.elts[0], ast.Constant)]
    exigir(campos == ['jornada', 'responsable', 'creada_en', 'version', 'estado', 'instantanea', 'huella'],
           'Los campos de 0018 cambiaron; volver a revisar el ensayo.')
    dependencias = valores.get('dependencies')
    exigir(dependencias is not None and any(isinstance(n, ast.Tuple) and len(n.elts) == 2
           and all(isinstance(v, ast.Constant) for v in n.elts)
           and ast.literal_eval(n) == ('administracion', MIGRACION_JEFE) for n in ast.walk(dependencias)),
           '0018 no depende de 0017 como se esperaba.')
    return {p.stem: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(rutas.glob('*.py'))
            if p.stem[:4].isdigit() and int(p.stem[:4]) <= 18}


def verificar_relaciones_0018(copia):
    """Comprobar referencias existentes sin exigir que asignaciones históricas estén activas."""
    relaciones = {
        'administracion_huerto': [('predio_id', 'administracion_predio', 'id', False)],
        'administracion_cuartel': [('huerto_id', 'administracion_huerto', 'id', False)],
        'administracion_trabajador': [('usuario_id', 'auth_user', 'id', False),
            ('cuartel_asignado_id', 'administracion_cuartel', 'id', True)],
        'administracion_registrocosecha': [('trabajador_id', 'administracion_trabajador', 'rut', False),
            ('cuartel_id', 'administracion_cuartel', 'id', False), ('tarifa_id', 'administracion_tarifa', 'id', False),
            ('jornada_cuadrilla_id', 'administracion_jornadacuadrilla', 'id', True)],
        'administracion_cuadrilla': [('cuartel_id', 'administracion_cuartel', 'id', False), ('planillera_id', 'auth_user', 'id', False)],
        'administracion_miembrocuadrilla': [('trabajador_id', 'administracion_trabajador', 'rut', False),
            ('cuadrilla_id', 'administracion_cuadrilla', 'id', False)],
        'administracion_jornadacuadrilla': [('cuadrilla_id', 'administracion_cuadrilla', 'id', False),
            ('cerrada_por_id', 'auth_user', 'id', True)],
        'administracion_bincuadrilla': [('jornada_id', 'administracion_jornadacuadrilla', 'id', False),
            ('planillera_id', 'auth_user', 'id', False)],
        TABLA_JEFE: [('cuadrilla_id', 'administracion_cuadrilla', 'id', False), ('jefe_id', 'auth_user', 'id', False)],
    }
    from probar_migraciones_atlas import clave_equivalente
    for tabla, reglas in relaciones.items():
        for campo, destino, clave, admite_null in reglas:
            existentes = {clave_equivalente(d.get(clave)) for d in copia[destino]['documentos']}
            existentes.discard(None)
            exigir(all((admite_null and d.get(campo) is None) or
                       (d.get(campo) is not None and clave_equivalente(d[campo]) in existentes)
                       for d in copia[tabla]['documentos']), 'Relación incompleta: ' + tabla + '.' + campo)
    verificar_relaciones_actuales(copia)


def auditar_0018(base, auth, despues=False, copia=None, origen=None):
    exigir(base.name == BASE and permisos_limitados(auth), 'Destino o privilegios no exclusivos de agrokodit_db.')
    exigir(es_huella(origen), 'Falta la identidad verificable del origen de la referencia.')
    archivos = archivos_0018()
    copia = capturar_estado(base) if copia is None else copia
    necesarias = set(CAMPOS) | NUEVAS | {'__schema__', 'django_migrations', 'auth_user', 'auth_permission',
        'django_content_type', 'administracion_predio', 'administracion_huerto', 'administracion_cuartel',
        'administracion_tarifa', TABLA, TABLA_JEFE}
    exigir(necesarias <= set(copia), 'Faltan colecciones necesarias del estado posterior a 0017.')
    historial = sorted((d.get('app'), d.get('name')) for d in copia['django_migrations']['documentos'])
    exigir(len(historial) == len(set(historial)), 'Hay entradas de historial duplicadas.')
    esperadas = sorted(n for n in archivos if int(n[:4]) <= (18 if despues else 17))
    exigir([n for app, n in historial if app == 'administracion'] == esperadas,
           'El historial no coincide con la etapa solicitada; revisar posibles intentos parciales.')
    exigir(('auth', '0001_initial') in historial, 'Falta la dependencia inicial de usuarios de Django.')
    documentos_meta = copia['__schema__']['documentos']
    metadata = {d['name']: d for d in documentos_meta}
    exigir(len(metadata) == len(documentos_meta), 'Hay metadatos Djongo duplicados.')
    exigir(necesarias - {'__schema__'} <= set(metadata), 'Faltan metadatos de colecciones anteriores.')
    exigir(indice_unico(copia['__schema__']['indices'], 'name') and any(
           list(i['key'].items()) == [('auto', 1)] and not i.get('unique') and not i.get('sparse')
           and 'partialFilterExpression' not in i for i in copia['__schema__']['indices']),
           'Faltan índices completos de metadatos y contadores Djongo.')
    for tabla, campos in CAMPOS.items():
        exigir(all(metadata[tabla].get('fields', {}).get(c, {}).get('type_code') == t for c, (_, t) in campos.items()),
               'Campos históricos incompatibles o incompletos: ' + tabla)
    for tabla, tipos in ((TABLA, {'entrega_uuid': 'string', 'recibida_en': 'date',
                    'planillera_identificador': 'long', 'ubicacion_historica': 'string', 'estado': 'string'}),
                        (TABLA_JEFE, {'cuadrilla_id': 'string', 'jefe_id': 'int'})):
        exigir(metadata[tabla].get('fields') == {c: {'type_code': t} for c, t in tipos.items()}
               and 'auto' not in metadata[tabla], 'Metadatos incompatibles: ' + tabla)
    tipos_cuadrillas = {
        'administracion_cuadrilla': {'id': 'string', 'nombre': 'string', 'modalidad_pago': 'string', 'cuartel_id': 'int', 'planillera_id': 'int'},
        'administracion_miembrocuadrilla': {'trabajador_id': 'string', 'cuadrilla_id': 'string'},
        'administracion_jornadacuadrilla': {'id': 'string', 'fecha': 'date', 'modalidad_pago': 'string',
            'cerrada_en': 'date', 'bloqueo': 'string', 'cuadrilla_id': 'string', 'cerrada_por_id': 'int'},
        # PositiveIntegerField se traduce a long en Djongo 1.3.7 desde la creación en 0015.
        'administracion_bincuadrilla': {'id': 'string', 'registrada_en': 'date', 'tarifa_aplicada': 'long',
            'jornada_id': 'string', 'planillera_id': 'int'},
    }
    for tabla, tipos in tipos_cuadrillas.items():
        exigir(metadata[tabla].get('fields') == {c: {'type_code': t} for c, t in tipos.items()}
               and 'auto' not in metadata[tabla], 'Metadatos de cuadrillas incompatibles: ' + tabla)
    for tabla, campo in [('administracion_trabajador', 'qr_uuid'), ('administracion_registrocosecha', 'entrega_uuid'),
                         (TABLA, 'entrega_uuid'), (TABLA_JEFE, 'cuadrilla_id')] + [(t, 'id') for t in NUEVAS - {'administracion_miembrocuadrilla'}]:
        uuids_validos(copia[tabla]['documentos'], campo)
        exigir(indice_unico(copia[tabla]['indices'], campo), 'Falta un índice único completo: ' + tabla + '.' + campo)
    exigir(indice_unico(copia['administracion_miembrocuadrilla']['indices'], 'trabajador_id'), 'Falta la unicidad de integrantes.')
    exigir(not revisar_indices_relaciones(copia), 'Falta un índice completo de relaciones anteriores.')
    exigir(any(list(i['key'].items()) == [('jefe_id', 1)] and not i.get('unique') and not i.get('sparse')
               and 'partialFilterExpression' not in i for i in copia[TABLA_JEFE]['indices']), 'Falta el índice no único de jefes.')
    verificar_relaciones_0018(copia)
    exigir((TABLA_REPORTE in copia) == despues and (TABLA_REPORTE in metadata) == despues,
           'La colección o los metadatos de ReporteJornada no coinciden con la etapa; posible creación parcial.')
    contenidos = [d for d in copia['django_content_type']['documentos']
                  if d.get('app_label') == 'administracion' and d.get('model') == 'reportejornada']
    exigir(len(contenidos) == (1 if despues else 0), 'El tipo de contenido de ReporteJornada no coincide con la etapa.')
    altas = {t: [] for t in ALTAS_0018}
    if despues:
        exigir(not copia[TABLA_REPORTE]['documentos'], 'ReporteJornada ya contiene datos; verificar antes de activar el cierre.')
        exigir(metadata[TABLA_REPORTE].get('fields') == {c: {'type_code': t} for c, t in CAMPOS_REPORTE.items()}
               and set(metadata[TABLA_REPORTE]) == {'_id', 'name', 'fields'}, 'Metadatos de ReporteJornada incompletos o incompatibles.')
        indices = copia[TABLA_REPORTE]['indices']
        exigir(len(indices) == 2 and indice_unico(indices, 'jornada_id')
               and any(list(i['key'].items()) == [('_id', 1)] and not i.get('sparse')
                       and 'partialFilterExpression' not in i for i in indices),
               'ReporteJornada requiere únicamente _id e índice único completo jornada_id.')
        permisos = [d for d in copia['auth_permission']['documentos'] if d.get('content_type_id') == contenidos[0]['id']]
        exigir(len(permisos) == 4 and {d.get('codename') for d in permisos} ==
               {a + '_reportejornada' for a in ('add', 'change', 'delete', 'view')},
               'No están completos los cuatro permisos de ReporteJornada.')
        exigir(all(d.get('name') == 'Can ' + d['codename'].split('_', 1)[0] + ' reporte jornada' for d in permisos),
               'Los permisos nuevos no corresponden al modelo esperado.')
        exigir(set(contenidos[0]) == {'_id', 'id', 'app_label', 'model'} and all(
               set(d) == {'_id', 'id', 'content_type_id', 'codename', 'name'} for d in permisos),
               'Las altas nuevas de contenido o permisos contienen campos inesperados.')
        nuevas_migraciones = [d for d in copia['django_migrations']['documentos']
                              if d.get('app') == 'administracion' and d.get('name') == MIGRACION_REPORTE]
        from datetime import datetime
        exigir(len(nuevas_migraciones) == 1 and set(nuevas_migraciones[0]) == {'_id', 'id', 'app', 'name', 'applied'}
               and isinstance(nuevas_migraciones[0]['applied'], datetime), 'El registro nuevo de 0018 está incompleto.')
        altas = {'__schema__': [metadata[TABLA_REPORTE]], 'django_migrations': nuevas_migraciones,
                 'django_content_type': contenidos, 'auth_permission': permisos}
    else:
        exigir(not any(d.get('codename') in {a + '_reportejornada' for a in ('add', 'change', 'delete', 'view')}
                       for d in copia['auth_permission']['documentos']), 'Ya existen permisos de reportes antes de 0018; revisar su origen.')
    contadores = {}
    for tabla in ALTAS_0018.keys() - {'__schema__'}:
        auto = metadata[tabla].get('auto', {})
        seq = auto.get('seq')
        exigir(auto.get('field_names') == ['id'] and isinstance(seq, int) and not isinstance(seq, bool)
               and all(isinstance(d.get('id'), int) and not isinstance(d['id'], bool) and d['id'] <= seq
                       for d in copia[tabla]['documentos']), 'Contador Django incompatible: ' + tabla)
        exigir(len({d['id'] for d in copia[tabla]['documentos']}) == len(copia[tabla]['documentos'])
               and indice_unico(copia[tabla]['indices'], 'id'), 'Falta unicidad de identificadores Django: ' + tabla)
        contadores[tabla] = int(seq)
    filas = {t: {huella_0018({'id': d['_id']}): huella_0018(normalizar(t, d)) for d in datos['documentos']}
             for t, datos in copia.items()}
    return {'formato': FORMATO_0018, 'base': BASE, 'etapa': 18 if despues else 17, 'origen': origen,
            'archivos': archivos, 'conteos': {t: len(v['documentos']) for t, v in copia.items()}, 'filas': filas,
            'indices': {t: huella_0018([dict(i, key=list(i['key'].items())) for i in v['indices']]) for t, v in copia.items()},
            'contadores_django': contadores,
            'altas_permitidas': {t: sorted(huella_0018({'id': d['_id']}) for d in docs) for t, docs in altas.items()}}


def validar_referencia_0018(referencia, etapa=17):
    claves = {'formato', 'base', 'etapa', 'origen', 'archivos', 'conteos', 'filas', 'indices', 'contadores_django', 'altas_permitidas'}
    exigir(isinstance(referencia, dict) and set(referencia) == claves and referencia.get('formato') == FORMATO_0018
           and referencia.get('base') == BASE and referencia.get('etapa') == etapa and es_huella(referencia.get('origen')),
           'La referencia no corresponde al formato de producción 0018.')
    tablas = set(referencia['filas'])
    exigir(tablas == set(referencia['conteos']) == set(referencia['indices']), 'La referencia tiene colecciones incompletas.')
    exigir(all(es_huella(v) for v in referencia['archivos'].values()) and bool(referencia['archivos']), 'La referencia carece de huellas de migraciones.')
    for tabla, filas in referencia['filas'].items():
        exigir(isinstance(filas, dict) and all(es_huella(k) and es_huella(v) for k, v in filas.items())
               and referencia['conteos'][tabla] == len(filas) and es_huella(referencia['indices'][tabla]),
               'Hay conteos o huellas incompatibles en la referencia.')
    exigir(set(referencia['altas_permitidas']) == set(ALTAS_0018)
           and set(referencia['contadores_django']) == set(ALTAS_0018) - {'__schema__'}, 'La referencia tiene controles incompletos.')
    if etapa == 17:
        exigir(TABLA_REPORTE not in tablas and all(not v for v in referencia['altas_permitidas'].values()),
               'La referencia anterior ya contiene altas de 0018.')


def comparar_0018(antes, despues):
    validar_referencia_0018(antes)
    validar_referencia_0018(despues, etapa=18)
    exigir(antes['origen'] == despues['origen'], 'La referencia corresponde a otro origen de MongoDB.')
    exigir(antes['archivos'] == despues['archivos'], 'Cambió el código de migraciones desde la referencia.')
    exigir(set(despues['filas']) == set(antes['filas']) | {TABLA_REPORTE}, 'Se crearon o eliminaron colecciones inesperadas.')
    exigir(not despues['filas'][TABLA_REPORTE], 'El reporte nuevo ya contiene documentos; no activar todavía.')
    for tabla, filas in antes['filas'].items():
        actuales = despues['filas'][tabla]
        exigir(all(actuales.get(k) == v for k, v in filas.items()), 'Se modificó o eliminó un documento anterior: ' + tabla)
        exigir(antes['indices'][tabla] == despues['indices'][tabla], 'Cambió un índice anterior: ' + tabla)
        nuevas = set(actuales) - set(filas)
        exigir(nuevas == set(despues['altas_permitidas'].get(tabla, []))
               and len(nuevas) == ALTAS_0018.get(tabla, 0), 'Hay documentos nuevos fuera de lo esperado: ' + tabla)
    for tabla, seq in antes['contadores_django'].items():
        exigir(despues['contadores_django'][tabla] == seq + ALTAS_0018[tabla], 'Un contador Django avanzó fuera de lo esperado: ' + tabla)


def archivos_0019():
    """Validar el alcance sin importar Django, modelos ni ejecutar la migración."""
    archivos = archivos_0018()
    ruta = Path(__file__).parent / 'administracion/migrations' / (MIGRACION_INVITACION + '.py')
    arbol = ast.parse(ruta.read_text(encoding='utf-8-sig'))
    clase = next(n for n in arbol.body if isinstance(n, ast.ClassDef) and n.name == 'Migration')
    valores = {t.id: n.value for n in clase.body if isinstance(n, ast.Assign)
               for t in n.targets if isinstance(t, ast.Name)}
    exigir(isinstance(valores.get('atomic'), ast.Constant) and valores['atomic'].value is False,
           '0019 debe mantener atomic=False para Djongo.')
    operaciones = valores.get('operations')
    exigir(isinstance(operaciones, ast.List) and len(operaciones.elts) == 1,
           '0019 debe crear exclusivamente InvitacionTrabajador.')
    operacion = operaciones.elts[0]
    exigir(isinstance(operacion, ast.Call) and isinstance(operacion.func, ast.Attribute)
           and operacion.func.attr == 'CreateModel', '0019 contiene una operación no prevista.')
    opciones = {k.arg: k.value for k in operacion.keywords}
    exigir(set(opciones) == {'name', 'fields'}, '0019 contiene opciones de creación no previstas.')
    exigir(isinstance(opciones.get('name'), ast.Constant) and opciones['name'].value == 'InvitacionTrabajador'
           and isinstance(opciones.get('fields'), ast.List), '0019 no crea el modelo esperado.')
    lista = opciones['fields'].elts
    exigir(all(isinstance(n, ast.Tuple) and len(n.elts) == 2 and isinstance(n.elts[0], ast.Constant)
               and isinstance(n.elts[1], ast.Call) for n in lista), 'Definición de campos 0019 no reconocida.')
    campos = {n.elts[0].value: n.elts[1] for n in lista}
    exigir(len(campos) == len(lista) and set(campos) ==
           {'emisor' if c == 'emisor_id' else c for c in CAMPOS_INVITACION}, 'Los campos de 0019 cambiaron.')
    tipos = {'id': 'UUIDField', 'codigo_hash': 'CharField', 'rut': 'CharField', 'emisor': 'ForeignKey',
             'cargo': 'CharField', 'creada_en': 'DateTimeField', 'vence_en': 'DateTimeField',
             'estado': 'CharField', 'reserva_uuid': 'UUIDField', 'reservada_en': 'DateTimeField', 'utilizada_en': 'DateTimeField'}
    exigir(all(isinstance(campos[c].func, ast.Attribute) and campos[c].func.attr == t for c, t in tipos.items()),
           'Los tipos de campos declarados en 0019 cambiaron.')
    def literal(campo, opcion, esperado):
        nodo = next((k.value for k in campos[campo].keywords if k.arg == opcion), None)
        exigir(nodo is not None and ast.literal_eval(nodo) == esperado,
               'Cambió una protección del modelo de invitaciones: ' + campo + '.' + opcion)
    literal('id', 'primary_key', True)
    literal('codigo_hash', 'unique', True)
    literal('codigo_hash', 'max_length', 64)
    literal('emisor', 'db_constraint', False)
    literal('emisor', 'db_index', False)
    emisor = campos['emisor']
    eliminar = next((k.value for k in emisor.keywords if k.arg == 'on_delete'), None)
    exigir(len(emisor.args) == 1 and isinstance(emisor.args[0], ast.Attribute)
           and emisor.args[0].attr == 'AUTH_USER_MODEL' and isinstance(eliminar, ast.Attribute)
           and eliminar.attr == 'PROTECT', 'Cambió la relación protegida con el emisor de la invitación.')
    literal('cargo', 'default', 'Temporero/a')
    literal('cargo', 'choices', [('Temporero/a', 'Temporero/a')])
    literal('estado', 'default', 'PENDIENTE')
    dependencias = valores.get('dependencies')
    exigir(isinstance(dependencias, ast.List) and len(dependencias.elts) == 2
           and any(isinstance(n, ast.Tuple) and ast.literal_eval(n) == ('administracion', MIGRACION_REPORTE)
                   for n in dependencias.elts), '0019 no depende directamente de 0018.')
    exigir(any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr == 'swappable_dependency' and len(n.args) == 1
               and isinstance(n.args[0], ast.Attribute) and n.args[0].attr == 'AUTH_USER_MODEL'
               for n in dependencias.elts), 'Falta la dependencia de usuarios de Django en 0019.')
    archivos[MIGRACION_INVITACION] = hashlib.sha256(ruta.read_bytes()).hexdigest()
    return archivos


def auditar_0019(base, auth, despues=False, copia=None, origen=None):
    exigir(base.name == BASE and permisos_limitados(auth), 'Destino o privilegios no exclusivos de agrokodit_db.')
    archivos = archivos_0019()
    copia = capturar_estado(base) if copia is None else copia
    exigir('__schema__' in copia and 'django_content_type' in copia and 'auth_permission' in copia
           and 'django_migrations' in copia, 'Faltan colecciones necesarias para verificar 0019.')
    metadatos = [d for d in copia['__schema__']['documentos'] if d.get('name') == TABLA_INVITACION]
    contenidos = [d for d in copia['django_content_type']['documentos'] if
                  d.get('app_label') == 'administracion' and d.get('model') == 'invitaciontrabajador']
    migraciones = [d for d in copia['django_migrations']['documentos'] if
                   d.get('app') == 'administracion' and d.get('name') == MIGRACION_INVITACION]
    codigos = {a + '_invitaciontrabajador' for a in ('add', 'change', 'delete', 'view')}
    permisos = [d for d in copia['auth_permission']['documentos'] if
                d.get('codename') in codigos or any(d.get('content_type_id') == c.get('id') for c in contenidos)]
    exigir((TABLA_INVITACION in copia) == despues and len(metadatos) == (1 if despues else 0)
           and len(contenidos) == (1 if despues else 0) and len(migraciones) == (1 if despues else 0),
           '0019 está incompleta o no corresponde a esta etapa: colección, metadatos, contenido o historial.')
    altas = {t: [] for t in ALTAS_0019}
    if despues:
        from datetime import datetime
        exigir(not copia[TABLA_INVITACION]['documentos'], 'Invitaciones ya contiene datos; no activar ni limpiar.')
        exigir(set(metadatos[0]) == {'_id', 'name', 'fields'} and metadatos[0]['fields'] ==
               {c: {'type_code': t} for c, t in CAMPOS_INVITACION.items()},
               'Metadatos de InvitacionTrabajador incompletos o incompatibles con Djongo 1.3.7.')
        indices = copia[TABLA_INVITACION]['indices']
        exigir(len(indices) == 3 and indice_unico(indices, 'id') and indice_unico(indices, 'codigo_hash')
               and any(list(i['key'].items()) == [('_id', 1)] and not i.get('sparse')
                       and 'partialFilterExpression' not in i for i in indices)
               and all('expireAfterSeconds' not in i and 'collation' not in i for i in indices),
               'Invitaciones requiere únicamente _id e índices únicos completos id/codigo_hash, sin TTL ni filtros.')
        exigir(len(permisos) == 4 and {d.get('codename') for d in permisos} == codigos
               and all(d.get('content_type_id') == contenidos[0]['id']
                       and d.get('name') == 'Can ' + d['codename'].split('_', 1)[0] + ' invitacion trabajador' for d in permisos),
               'Los cuatro permisos de InvitacionTrabajador no están completos o tienen otro contenido.')
        exigir(set(contenidos[0]) == {'_id', 'id', 'app_label', 'model'} and all(
               set(d) == {'_id', 'id', 'content_type_id', 'codename', 'name'} for d in permisos)
               and set(migraciones[0]) == {'_id', 'id', 'app', 'name', 'applied'}
               and isinstance(migraciones[0]['applied'], datetime), 'Altas internas de 0019 con estructura inesperada.')
        altas = {'__schema__': metadatos, 'django_migrations': migraciones,
                 'django_content_type': contenidos, 'auth_permission': permisos}
    else:
        exigir(not permisos, 'Ya existen permisos de invitaciones antes de 0019; revisar sin repararlos.')
    # Verificar todo 0018 sin cambiar sus reglas. Se retiran solo las altas de 0019 ya validadas.
    anterior = deepcopy(copia)
    if despues:
        del anterior[TABLA_INVITACION]
        for tabla, filas in altas.items():
            ids = {d['_id'] for d in filas}
            anterior[tabla]['documentos'] = [d for d in anterior[tabla]['documentos'] if d['_id'] not in ids]
    previo = auditar_0018(base, auth, despues=True, copia=anterior, origen=origen)
    metadata = {d['name']: d for d in copia['__schema__']['documentos']}
    contadores = {}
    for tabla in ALTAS_0019.keys() - {'__schema__'}:
        filas = copia[tabla]['documentos']
        auto = metadata[tabla].get('auto', {})
        seq = auto.get('seq')
        exigir(auto.get('field_names') == ['id'] and isinstance(seq, int) and not isinstance(seq, bool)
               and all(isinstance(d.get('id'), int) and not isinstance(d['id'], bool) and 0 < d['id'] <= seq for d in filas)
               and len({d['id'] for d in filas}) == len(filas), 'Contador o identificadores internos incompatibles: ' + tabla)
        contadores[tabla] = int(seq)
    # Capturar todas las filas originales: cuentas, cosechas, QR, pagos, reportes y demás colecciones.
    filas = {t: {huella_0018({'id': d['_id']}): huella_0018(normalizar(t, d)) for d in datos['documentos']}
             for t, datos in copia.items()}
    exigir(all(len(filas[t]) == len(datos['documentos']) for t, datos in copia.items()), 'Hay identidades físicas duplicadas.')
    return dict(previo, formato=FORMATO_0019, etapa=19 if despues else 18, archivos=archivos,
        conteos={t: len(v['documentos']) for t, v in copia.items()}, filas=filas,
        indices={t: huella_0018([dict(i, key=list(i['key'].items())) for i in v['indices']]) for t, v in copia.items()},
        contadores_django=contadores,
        altas_permitidas={t: sorted(huella_0018({'id': d['_id']}) for d in docs) for t, docs in altas.items()})


def validar_referencia_0019(referencia, etapa=18):
    claves = {'formato', 'base', 'etapa', 'origen', 'archivos', 'conteos', 'filas', 'indices', 'contadores_django', 'altas_permitidas'}
    exigir(isinstance(referencia, dict) and set(referencia) == claves and referencia.get('formato') == FORMATO_0019
           and referencia.get('base') == BASE and referencia.get('etapa') == etapa
           and es_huella(referencia.get('origen')), 'La referencia no corresponde al formato de producción 0019.')
    exigir(all(isinstance(referencia[c], dict) for c in claves - {'formato', 'base', 'etapa', 'origen'}),
           'La referencia contiene controles con formato incompatible.')
    tablas = set(referencia['filas'])
    exigir(tablas == set(referencia['conteos']) == set(referencia['indices']), 'La referencia tiene colecciones incompletas.')
    exigir(set(referencia['archivos']) == set(archivos_0019()) and all(es_huella(v) for v in referencia['archivos'].values()),
           'La referencia carece de las huellas completas hasta 0019.')
    exigir(set(referencia['altas_permitidas']) == set(ALTAS_0019) and
           set(referencia['contadores_django']) == set(ALTAS_0019) - {'__schema__'}, 'Faltan controles de las altas internas de Django.')
    for tabla, filas in referencia['filas'].items():
        exigir(isinstance(filas, dict) and all(es_huella(k) and es_huella(v) for k, v in filas.items())
               and type(referencia['conteos'][tabla]) is int and referencia['conteos'][tabla] == len(filas)
               and es_huella(referencia['indices'][tabla]), 'Hay conteos o huellas incompatibles en la referencia.')
    for tabla, seq in referencia['contadores_django'].items():
        exigir(type(seq) is int and seq >= 0 and tabla in tablas, 'Contador local de referencia no válido.')
    for tabla, ids in referencia['altas_permitidas'].items():
        exigir(isinstance(ids, list) and all(es_huella(v) for v in ids)
               and len(ids) == len(set(ids)) and set(ids) <= set(referencia['filas'].get(tabla, {})),
               'La referencia contiene altas internas inválidas.')
        exigir(len(ids) == (ALTAS_0019[tabla] if etapa == 19 else 0), 'La referencia tiene altas de otra etapa.')
    exigir((TABLA_INVITACION in tablas) == (etapa == 19) and TABLA_REPORTE in tablas,
           'La referencia no corresponde al estado de colecciones requerido.')
    if etapa == 19:
        exigir(not referencia['filas'][TABLA_INVITACION], 'La referencia posterior ya contiene invitaciones.')


def comparar_0019(antes, despues):
    validar_referencia_0019(antes)
    validar_referencia_0019(despues, etapa=19)
    exigir(antes['origen'] == despues['origen'], 'La referencia corresponde a otro origen de MongoDB.')
    exigir(antes['archivos'] == despues['archivos'], 'Cambió el código de migraciones desde la referencia.')
    exigir(set(despues['filas']) == set(antes['filas']) | {TABLA_INVITACION},
           'Se crearon o eliminaron colecciones fuera de 0019.')
    for tabla, filas in antes['filas'].items():
        actuales = despues['filas'][tabla]
        exigir(all(actuales.get(k) == v for k, v in filas.items()), 'Se modificó o eliminó un documento anterior: ' + tabla)
        exigir(antes['indices'][tabla] == despues['indices'][tabla], 'Cambió un índice anterior: ' + tabla)
        nuevas = set(actuales) - set(filas)
        exigir(nuevas == set(despues['altas_permitidas'].get(tabla, []))
               and len(nuevas) == ALTAS_0019.get(tabla, 0), 'Hay documentos nuevos fuera de lo esperado: ' + tabla)
    for tabla, seq in antes['contadores_django'].items():
        exigir(despues['contadores_django'][tabla] == seq + ALTAS_0019[tabla],
               'Un contador Django avanzó fuera de lo esperado: ' + tabla)


def auditar(base, auth, despues=False, etapa=16, copia=None, origen=None):
    if etapa == 19:
        return auditar_0019(base, auth, despues, copia=copia, origen=origen)
    if etapa == 18:
        return auditar_0018(base, auth, despues, copia=copia, origen=origen)
    exigir(etapa in (16, 17), 'Solo se permite verificar las etapas 0016 o 0017.')
    exigir(base.name == BASE and permisos_limitados(auth), 'Destino o privilegios no limitados exclusivamente a agrokodit_db.')
    revisar_archivos()
    # Permite validar una captura ya leída, sin abrir otra conexión ni alterar su contenido.
    copia = capturar_estado(base) if copia is None else copia
    necesarias = set(CAMPOS) | NUEVAS | {'__schema__', 'django_migrations', 'auth_user',
        'administracion_predio', 'administracion_huerto', 'administracion_cuartel', 'administracion_tarifa'}
    exigir(necesarias <= set(copia), 'Faltan colecciones necesarias del estado posterior a 0015.')
    esperadas = sorted(p.stem for p in (Path(__file__).parent / 'administracion/migrations').glob('*.py')
                       if p.stem[:4].isdigit() and int(p.stem[:4]) <= (etapa if despues else etapa - 1))
    historial = sorted(d['name'] for d in copia['django_migrations']['documentos'] if d.get('app') == 'administracion')
    exigir(historial == esperadas, 'El historial no coincide con el estado anterior o posterior solicitado; no migrar ni reparar.')
    metadata = {d['name']: d for d in copia['__schema__']['documentos']}
    exigir(len(metadata) == len(copia['__schema__']['documentos']), 'Hay metadatos duplicados; revisar antes de aplicar 0016.')
    for tabla, campos in CAMPOS.items():
        exigir(tabla in metadata, 'Faltan metadatos anteriores.')
        for nombre, (_, tipo) in campos.items():
            exigir(metadata[tabla].get('fields', {}).get(nombre, {}).get('type_code') == tipo, 'Hay campos previos incompatibles o migración parcial.')
    for tabla, campo in [('administracion_registrocosecha', 'entrega_uuid'), ('administracion_trabajador', 'qr_uuid')]:
        uuids_validos(copia[tabla]['documentos'], campo)
        exigir(indice_unico(copia[tabla]['indices'], campo), 'Falta un índice único completo de entregas o QR.')
    for tabla in NUEVAS:
        exigir(tabla in metadata, 'Faltan metadatos de cuadrillas.')
        campo = 'trabajador_id' if tabla.endswith('miembrocuadrilla') else 'id'
        exigir(indice_unico(copia[tabla]['indices'], campo), 'Falta una clave única de cuadrillas.')
    traza_esperada = etapa == 17 or despues
    exigir((TABLA in copia) == traza_esperada and (TABLA in metadata) == traza_esperada,
           'La colección de trazabilidad no coincide con la etapa; no recrear ni borrar.')
    if traza_esperada:
        if etapa == 16:
            exigir(not copia[TABLA]['documentos'], 'La trazabilidad ya recibió datos; este control exige verificar antes de activarla.')
        campos = {'entrega_uuid': 'string', 'recibida_en': 'date', 'planillera_identificador': 'long',
                  'ubicacion_historica': 'string', 'estado': 'string'}
        exigir(all(metadata[TABLA].get('fields', {}).get(c, {}).get('type_code') == t for c, t in campos.items()), 'Los metadatos nuevos no coinciden con 0016.')
        exigir(indice_unico(copia[TABLA]['indices'], 'entrega_uuid'), 'Falta la clave única nueva de trazabilidad.')
        uuids_validos(copia[TABLA]['documentos'], 'entrega_uuid')
    if etapa == 17:
        exigir((TABLA_JEFE in copia) == despues and (TABLA_JEFE in metadata) == despues,
               'La asignación de jefes ya existe o está parcial; detenerse sin repetir ni limpiar.')
        if despues:
            exigir(not copia[TABLA_JEFE]['documentos'], 'Este control debe terminar antes de crear asignaciones reales.')
            exigir(metadata[TABLA_JEFE].get('fields') == {'cuadrilla_id': {'type_code': 'string'}, 'jefe_id': {'type_code': 'int'}}
                   and 'auto' not in metadata[TABLA_JEFE], 'Los metadatos de 0017 no son los esperados.')
            exigir(indice_unico(copia[TABLA_JEFE]['indices'], 'cuadrilla_id'), 'Falta la clave única de la cuadrilla responsable.')
            exigir(any(list(i['key'].items()) == [('jefe_id', 1)] and not i.get('unique')
                       and not i.get('sparse') and 'partialFilterExpression' not in i for i in copia[TABLA_JEFE]['indices']),
                   'Falta el índice no único que permite a un jefe supervisar varias cuadrillas.')
    indice_jornada = estado_indice_jornada(copia['administracion_registrocosecha']['indices']) if etapa == 17 else None
    indices_pendientes = revisar_indices_relaciones(copia) if etapa == 17 else []
    if etapa == 17 and despues:
        exigir(indice_jornada['estado'] == 'correcto', 'El índice no único completo jornada_cuadrilla_id no está preparado.')
        exigir(not indices_pendientes, 'Faltan índices de relaciones anteriores; no completar la integración.')
    filas = {tabla: {huella({'id': d['_id']}): huella(normalizar(tabla, d)) for d in datos['documentos']}
             for tabla, datos in copia.items()}
    contadores = {d['name']: d['auto']['seq'] for d in copia['__schema__']['documentos']
                  if d.get('name') in ADICIONES and 'seq' in d.get('auto', {})}
    resultado = {'base': BASE, 'etapa': etapa if despues else etapa - 1, 'historial': historial,
            'conteos': {t: len(d['documentos']) for t, d in copia.items()}, 'filas': filas,
            'indices': {t: huella_indices(d['indices']) for t, d in copia.items()}, 'contadores_django': contadores,
            'uuid_cosechas_validos_unicos': True,
            'indices_previos_verificados': etapa != 17 or not indices_pendientes}
    if etapa == 17:
        resultado['indice_jornada'] = indice_jornada
        resultado['indices_relaciones_pendientes'] = indices_pendientes
        resultado['huella_migracion_0017'] = hashlib.sha256(
            (Path(__file__).parent / 'administracion/migrations' / (MIGRACION_JEFE + '.py')).read_bytes()).hexdigest()
        resultado['relaciones_actuales'] = verificar_relaciones_actuales(copia)
        if indice_jornada['estado'] == 'ausente':
            resultado['correccion_propuesta_no_ejecutada'] = {
                'base': BASE, 'coleccion': 'administracion_registrocosecha', 'operacion': 'create_index',
                'clave': [('jornada_cuadrilla_id', 1)],
                'opciones': {'name': 'registrocosecha_jornada_cuadrilla_idx', 'unique': False, 'sparse': False},
                'requiere_autorizacion': True, 'documentos_a_modificar': 0,
            }
    return resultado


def comparar(antes, despues):
    if antes.get('formato') == FORMATO_0019 or despues.get('formato') == FORMATO_0019:
        return comparar_0019(antes, despues)
    if antes.get('formato') == FORMATO_0018 or despues.get('formato') == FORMATO_0018:
        return comparar_0018(antes, despues)
    etapas = (antes.get('etapa'), despues.get('etapa'))
    exigir(antes.get('base') == despues.get('base') == BASE and etapas in ((15, 16), (16, 17)), 'La referencia no corresponde a esta integración.')
    nueva = TABLA if etapas == (15, 16) else TABLA_JEFE
    if etapas == (16, 17):
        exigir_referencia_apta(antes)
        exigir_referencia_apta(despues)
        exigir(antes.get('huella_migracion_0017') == despues.get('huella_migracion_0017'),
               'El archivo 0017 cambió después de crear la referencia.')
    exigir(set(despues['filas']) == set(antes['filas']) | {nueva}, 'Cambió inesperadamente la lista de colecciones.')
    for tabla, filas in antes['filas'].items():
        exigir(all(despues['filas'][tabla].get(k) == v for k, v in filas.items()), 'Se modificó o eliminó un documento anterior: ' + tabla)
        exigir(despues['indices'][tabla] == antes['indices'][tabla], 'Cambió un índice anterior: ' + tabla)
        incremento = 1 if tabla in ('__schema__', 'django_migrations') else None
        if tabla not in ADICIONES or incremento is not None:
            exigir(despues['conteos'][tabla] == antes['conteos'][tabla] + (incremento or 0), 'Cambió un conteo protegido: ' + tabla)
    for tabla, numero in antes['contadores_django'].items():
        exigir(despues['contadores_django'].get(tabla, -1) >= numero, 'Retrocedió un contador de Django.')


def diagnostico_0018(error):
    """Clasificar fallos de lectura sin publicar mensajes crudos del cliente o servidor."""
    from pymongo.errors import ConnectionFailure, ConfigurationError, OperationFailure
    if isinstance(error, OperationFailure):
        if error.code == 18:
            return 'No se pudo autenticar la cuenta principal. Revisar su configuración local.'
        if error.code == 13:
            return 'MongoDB rechazó una lectura por permisos. No se confirmó la integridad.'
        return 'MongoDB rechazó la consulta; revisar sus permisos y disponibilidad, sin compartir el mensaje original.'
    if isinstance(error, ConnectionFailure):
        return 'No se pudo completar la conexión de lectura. Revisar red y acceso autorizado al clúster.'
    if isinstance(error, ConfigurationError):
        return 'La configuración de conexión no pudo validarse. Revisarla localmente sin compartir credenciales.'
    if isinstance(error, FileExistsError):
        return 'La referencia apareció durante la revisión y no se sobrescribió. Usar otro nombre tras revisarla.'
    if isinstance(error, FileNotFoundError):
        return 'No se encontró la referencia o su carpeta local. Revisar la ruta antes de continuar.'
    if isinstance(error, json.JSONDecodeError):
        return 'La referencia no contiene un JSON completo y válido. No puede utilizarse para verificar la migración.'
    return type(error).__name__ + '. No se completó la comprobación; detalles sensibles ocultos.'


def ejecutar_verificacion_0018(args):
    """MongoDB solo se lee; la única escritura posible es una referencia local explícita."""
    try:
        exigir(not args.despues or bool(args.referencia), 'Después de 0018 es obligatoria la referencia previa.')
        exigir(not args.referencia or args.despues, 'La comparación con referencia corresponde al control posterior.')
        exigir(not args.plan or args.antes, 'El plan solo corresponde a la revisión previa.')
        if args.guardar_referencia:
            ruta = Path(args.guardar_referencia)
            exigir(args.antes and ruta.suffix.lower() == '.json' and not ruta.exists(),
                   'Solo se guarda una referencia JSON nueva antes de 0018; no se sobrescribe ningún archivo.')
        anterior = None
        if args.referencia:
            ruta = Path(args.referencia)
            if ruta.stat().st_size > 8 * 1024 * 1024:
                raise VerificacionIncompleta('La referencia excede el tamaño previsto; revisar sin conectar.')
            anterior = json.loads(ruta.read_text(encoding='utf-8'))
            validar_referencia_0018(anterior)
        if os.environ.get('DJANGO_SETTINGS_MODULE', '') not in ('', 'agrokodit.settings'):
            raise VerificacionIncompleta('DJANGO_SETTINGS_MODULE apunta a otra configuración; no se abre ninguna conexión.')
        esperado = Path(__file__).parent / '.venv/Scripts/python.exe'
        if Path(sys.executable).resolve() != esperado.resolve():
            raise VerificacionIncompleta('Utiliza el Python de .venv para esta verificación.')
        from importlib.metadata import version
        if version('Django') != '3.1.12' or version('djongo') != '1.3.7':
            raise VerificacionIncompleta('Se requieren las versiones existentes Django 3.1.12 y Djongo 1.3.7.')
        from importlib import import_module
        config = import_module('agrokodit.settings')
        if getattr(config, 'COSECHA_REPORTES_ACTIVOS', False) is not False:
            raise VerificacionIncompleta('Mantén los reportes desactivados antes de comprobar la integración.')
        bases = config.DATABASES
        if set(bases) != {'default'} or getattr(config, 'DATABASE_ROUTERS', []):
            raise VerificacionIncompleta('Se requiere una sola conexión principal, sin rutas alternativas.')
        destino = bases['default']
        if destino.get('NAME') != BASE or destino.get('ENGINE') != 'djongo':
            raise VerificacionIncompleta('La configuración no apunta exclusivamente a agrokodit_db con Djongo.')
        opciones = dict(destino['CLIENT'])
        direccion = urlsplit(opciones.get('host', ''))
        usuario = opciones.get('username') or unquote(direccion.username or '')
        if direccion.scheme not in ('mongodb', 'mongodb+srv') or not direccion.hostname or not usuario:
            raise VerificacionIncompleta('No se pudo identificar de forma segura el origen y la cuenta configurados.')
        origen = huella_0018({'host': direccion.hostname.lower(), 'port': direccion.port, 'base': BASE})
        if anterior is not None and anterior['origen'] != origen:
            raise VerificacionIncompleta('La referencia corresponde a otro origen; no se abre la conexión.')
        from pymongo import MongoClient
        opciones.update(connect=False, retryWrites=False, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000, socketTimeoutMS=5000)
        with MongoClient(**opciones) as cliente:
            def autenticar():
                respuesta = cliente.admin.command('connectionStatus', showPrivileges=True)
                auth = respuesta.get('authInfo', {})
                if auth.get('authenticatedUsers') != [{'user': usuario, 'db': 'admin'}] or not permisos_limitados(auth):
                    raise VerificacionIncompleta('Identidad o privilegios no exclusivos de agrokodit_db; no se leen documentos.')
                return auth
            auth = autenticar()
            base = cliente[BASE]
            if base.name != BASE:
                raise VerificacionIncompleta('La base física no coincide con agrokodit_db.')
            antes = capturar_estado(base)
            resultado = auditar_0018(base, auth, args.despues, copia=antes, origen=origen)
            if anterior is not None:
                comparar_0018(anterior, resultado)
            autenticar()
            if capturar_estado(base) != antes:
                raise VerificacionIncompleta('Los datos cambiaron durante las lecturas; pausar escrituras y repetir la revisión.')
        if args.guardar_referencia:
            # Modo exclusivo también ante una carrera: nunca reemplazar una referencia.
            validar_referencia_0018(resultado)
            with Path(args.guardar_referencia).open('x', encoding='utf-8') as archivo:
                json.dump(resultado, archivo, indent=2)
        print('CORRECTO: ' + ('0018 registrada; estructura nueva vacía y datos anteriores conservados.' if args.despues
                            else 'Historial hasta 0017 y requisitos de 0018 comprobados.'))
        if args.guardar_referencia:
            print('Referencia local nueva guardada; no es un respaldo restaurable.')
        if args.plan:
            print('Plan esperado: administracion.' + MIGRACION_REPORTE + ' — CreateModel ReporteJornada. No se ejecuta.')
        print('MongoDB solo lectura. Reportes desactivados en la configuración inspeccionada; comprobar el servidor por separado.')
        return 0
    except VerificacionIncompleta as error:
        print('NO SE PUDO VERIFICAR: ' + str(error))
        return 2
    except RevisionDetenida as error:
        print('NO LISTO: ' + str(error))
        return 1
    except Exception as error:
        # Nunca imprimir excepciones del servidor, rutas, documentos ni URI.
        print('NO SE PUDO VERIFICAR: ' + diagnostico_0018(error))
        return 2


def ejecutar_verificacion_0019(args):
    """Sin escrituras MongoDB; referencia local únicamente mediante opción explícita."""
    try:
        exigir(not args.despues or bool(args.referencia), 'Después de 0019 es obligatoria la referencia previa.')
        exigir(not args.referencia or args.despues, 'La referencia solo se compara después de aplicar 0019.')
        exigir(not args.plan or args.antes, 'El plan estático solo corresponde a la revisión previa.')
        if args.guardar_referencia:
            ruta = Path(args.guardar_referencia)
            exigir(args.antes and ruta.suffix.lower() == '.json' and not ruta.exists() and not ruta.is_symlink(),
                   'Solo se crea una referencia JSON nueva antes de 0019; no se sobrescribe ningún archivo.')
        anterior = None
        if args.referencia:
            ruta = Path(args.referencia)
            if ruta.is_symlink() or ruta.stat().st_size > 8 * 1024 * 1024:
                raise VerificacionIncompleta('La referencia local no es un archivo apto; no se abre la conexión.')
            anterior = json.loads(ruta.read_text(encoding='utf-8'))
            validar_referencia_0019(anterior)
        if os.environ.get('DJANGO_SETTINGS_MODULE', '') not in ('', 'agrokodit.settings'):
            raise VerificacionIncompleta('DJANGO_SETTINGS_MODULE apunta a otra configuración; no se abre la conexión.')
        if Path(sys.executable).resolve() != (Path(__file__).parent / '.venv/Scripts/python.exe').resolve():
            raise VerificacionIncompleta('Utiliza exclusivamente el Python de .venv.')
        from importlib.metadata import version
        if version('Django') != '3.1.12' or version('djongo') != '1.3.7':
            raise VerificacionIncompleta('Se requieren Django 3.1.12 y Djongo 1.3.7; no cambiar versiones.')
        from importlib import import_module
        config = import_module('agrokodit.settings')
        for bandera in ('INVITACIONES_ACTIVAS', 'AUTORREGISTRO_ACTIVO', 'COSECHA_REPORTES_ACTIVOS'):
            if getattr(config, bandera, False) is not False:
                raise VerificacionIncompleta('Mantén desactivado ' + bandera + '; no se abre la conexión.')
        if getattr(config, 'AUTH_USER_MODEL', 'auth.User') != 'auth.User':
            raise VerificacionIncompleta('El modelo de usuarios no corresponde a la estructura revisada.')
        bases = config.DATABASES
        if set(bases) != {'default'} or getattr(config, 'DATABASE_ROUTERS', []):
            raise VerificacionIncompleta('Se requiere una sola conexión principal, sin rutas alternativas.')
        destino = bases['default']
        if destino.get('NAME') != BASE or destino.get('ENGINE') != 'djongo':
            raise VerificacionIncompleta('La configuración no apunta exclusivamente a agrokodit_db con Djongo.')
        opciones = dict(destino['CLIENT'])
        direccion = urlsplit(opciones.get('host', ''))
        usuario = opciones.get('username') or unquote(direccion.username or '')
        if direccion.scheme not in ('mongodb', 'mongodb+srv') or not direccion.hostname or not usuario:
            raise VerificacionIncompleta('No se identifica de forma segura el origen y la cuenta configurados.')
        origen = huella_0018({'host': direccion.hostname.lower(), 'port': direccion.port, 'base': BASE})
        if anterior is not None and anterior['origen'] != origen:
            raise VerificacionIncompleta('La referencia corresponde a otro origen; no se abre la conexión.')
        from pymongo import MongoClient
        opciones.update(connect=False, retryWrites=False, serverSelectionTimeoutMS=5000,
                        connectTimeoutMS=5000, socketTimeoutMS=5000)
        with MongoClient(**opciones) as cliente:
            def autenticar():
                respuesta = cliente.admin.command('connectionStatus', showPrivileges=True)
                auth = respuesta.get('authInfo', {})
                if auth.get('authenticatedUsers') != [{'user': usuario, 'db': 'admin'}] or not permisos_limitados(auth):
                    raise VerificacionIncompleta('Identidad o permisos no exclusivos de agrokodit_db; no se leen documentos.')
                return auth
            auth = autenticar()
            base = cliente[BASE]
            if base.name != BASE:
                raise VerificacionIncompleta('La base física no coincide con agrokodit_db.')
            antes = capturar_estado(base)
            resultado = auditar_0019(base, auth, args.despues, copia=antes, origen=origen)
            if anterior is not None:
                comparar_0019(anterior, resultado)
            autenticar()
            if capturar_estado(base) != antes:
                raise VerificacionIncompleta('Los datos cambiaron durante las lecturas; detener escrituras y repetir la revisión.')
        if args.guardar_referencia:
            validar_referencia_0019(resultado)
            with Path(args.guardar_referencia).open('x', encoding='utf-8') as archivo:
                json.dump(resultado, archivo, indent=2)
        print('CORRECTO: ' + ('0019 registrada; invitaciones vacía, índices únicos y datos anteriores conservados.'
                             if args.despues else 'Historial hasta 0018 y requisitos de 0019 comprobados.'))
        if args.guardar_referencia:
            print('Referencia local nueva guardada; contiene huellas, no es un respaldo restaurable.')
        if args.plan:
            print('Plan esperado: administracion.' + MIGRACION_INVITACION + ' — CreateModel InvitacionTrabajador. No se ejecuta.')
        print('MongoDB solo lectura. Invitaciones, autorregistro y PDF apagados en la configuración inspeccionada; '
              'comprobar el servidor por separado.')
        return 0
    except VerificacionIncompleta as error:
        print('NO SE PUDO VERIFICAR: ' + str(error))
        return 2
    except RevisionDetenida as error:
        print('NO LISTO: ' + str(error))
        return 1
    except Exception as error:
        print('NO SE PUDO VERIFICAR: ' + diagnostico_0018(error))
        return 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    grupo = parser.add_mutually_exclusive_group(required=True)
    grupo.add_argument('--antes', action='store_true')
    grupo.add_argument('--despues', action='store_true')
    parser.add_argument('--guardar-referencia')
    parser.add_argument('--referencia')
    parser.add_argument('--plan', action='store_true', help='Mostrar el plan Django, sin ejecutar operaciones.')
    parser.add_argument('--etapa', type=int, choices=(16, 17, 18, 19), default=16, help='Etapa que se prepara o verifica; por defecto conserva el control de 0016.')
    args = parser.parse_args()
    if args.etapa == 19:
        return ejecutar_verificacion_0019(args)
    if args.etapa == 18:
        return ejecutar_verificacion_0018(args)
    exigir(not args.despues or bool(args.referencia), 'Después es obligatorio comparar con una referencia nueva previa a esta etapa.')
    exigir(not args.guardar_referencia or (args.antes and not Path(args.guardar_referencia).exists()), 'Solo se crea una referencia local nueva antes de aplicar la etapa.')
    import agrokodit.settings as config
    configurada = getattr(config, 'COSECHA_TRAZABILIDAD_ACTIVA', None)
    activa = configurada is True if configurada is not None else os.environ.get('AGROKODIT_TRAZABILIDAD_ACTIVA', '0') == '1'
    exigir(args.etapa == 17 or not activa, 'La trazabilidad está habilitada en esta configuración; no se continúa esta preparación.')
    destino = config.DATABASES['default']
    exigir(destino.get('ENGINE') == 'djongo' and destino.get('NAME') == BASE, 'Configuración de destino inesperada.')
    opciones = dict(destino['CLIENT'])
    usuario = opciones.get('username') or unquote(urlsplit(opciones.get('host', '')).username or '')
    from pymongo import MongoClient
    opciones.update(connect=False, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000, socketTimeoutMS=5000)
    with MongoClient(**opciones) as cliente:
        auth = cliente.admin.command('connectionStatus', showPrivileges=True).get('authInfo', {})
        exigir(bool(usuario) and auth.get('authenticatedUsers') == [{'user': usuario, 'db': 'admin'}], 'Identidad inesperada.')
        resultado = auditar(cliente[BASE], auth, args.despues, etapa=args.etapa)
    if args.referencia:
        comparar(json.loads(Path(args.referencia).read_text(encoding='utf-8')), resultado)
    if args.guardar_referencia:
        exigir_referencia_apta(resultado)
        with Path(args.guardar_referencia).open('x', encoding='utf-8') as archivo:
            json.dump(resultado, archivo, indent=2)
    if args.plan:
        exigir_referencia_apta(resultado)
        import io
        from contextlib import redirect_stdout, redirect_stderr
        os.environ['DJANGO_SETTINGS_MODULE'] = 'agrokodit.settings'
        salida = io.StringIO()
        with redirect_stdout(salida), redirect_stderr(salida):
            import django
            django.setup()
            from django.conf import settings
            exigir(settings.DATABASES['default'] == destino, 'El plan usaría una configuración diferente.')
            from django.core.management import call_command
            call_command('migrate', 'administracion', MIGRACION_JEFE if args.etapa == 17 else MIGRACION, plan=True, stdout=salida)
        print(salida.getvalue())
    print(json.dumps({k: v for k, v in resultado.items() if k not in ('filas', 'indices', 'contadores_django')}, ensure_ascii=True, indent=2))
    print('Solo lectura en MongoDB. ' + ('No se activa ni cambia la trazabilidad.' if args.etapa == 17 else 'Trazabilidad apagada en este proceso; comprobar también el entorno del servidor.'))


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except RevisionDetenida as error:
        print('REVISION DETENIDA: ' + str(error)); raise SystemExit(1)
    except Exception as error:
        print('REVISION DETENIDA: ' + type(error).__name__ + '. No se muestran credenciales ni detalles internos.'); raise SystemExit(1)
