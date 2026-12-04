"""Pruebas reales de la candidata; solo desde --tarifas del ejecutor protegido."""
import ast
from concurrent.futures import ThreadPoolExecutor
import inspect
from threading import Barrier
from types import SimpleNamespace
import textwrap
from unittest.mock import patch
import uuid


def comprobar(base, plan, cuartel):
    from bson.int64 import Int64
    from django.contrib.auth.models import User
    from django.core.exceptions import ValidationError
    from django.db import connection, connections
    from pymongo import ReturnDocument
    from pymongo.collection import Collection
    from pymongo.errors import ConnectionFailure, DuplicateKeyError
    from administracion import services
    from administracion.models import (Predio, Huerto, Cuartel, Trabajador, Tarifa,
                                       Cuadrilla, RegistroCosecha, TrazabilidadCosecha)
    from . import candidata_tarifas_mongo as candidata

    candidata.exigir_aislamiento(base)
    tabla = Tarifa._meta.db_table
    coleccion = base[tabla]
    previos = {m._meta.db_table: list(base[m._meta.db_table].find())
               for m in (Predio, Huerto, Cuartel, Cuadrilla, Tarifa, RegistroCosecha, TrazabilidadCosecha)}
    indices = {t: list(base[t].list_indexes()) for t in base.list_collection_names()}
    metadatos = list(base['__schema__'].find())
    resultados = {}

    def ok(nombre):
        resultados[nombre] = True
        print('OK tarifas: ' + nombre, flush=True)

    def resumen():
        return list(coleccion.find()), base['__schema__'].find_one({'name': tabla})

    def rechaza(funcion, tipo=ValidationError):
        try:
            funcion()
        except tipo as error:
            return error
        raise AssertionError('La operación debía rechazarse.')

    def insertar(documento):
        # Solo datos nuevos de ESTA fixture. Nunca cambia un registro existente.
        meta = base['__schema__'].find_one_and_update({'name': tabla},
            {'$inc': {'auto.seq': 1}}, return_document=ReturnDocument.AFTER)
        valor = dict(documento, id=meta['auto']['seq'])
        coleccion.insert_one(valor)
        return valor

    def paralelo(funciones):
        barrera = Barrier(len(funciones))
        def ejecutar(funcion):
            try:
                barrera.wait(timeout=20)
                return funcion()
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=len(funciones)) as pool:
            return list(pool.map(ejecutar, funciones))

    def carrera_upsert(clave, cantidad):
        barrera = Barrier(cantidad)
        original = Collection.update_one
        def sincronizar(self, filtro, *args, **kwargs):
            if self.database.name == base.name and self.name == tabla and filtro == {candidata.CAMPO: clave}:
                barrera.wait(timeout=20)
            return original(self, filtro, *args, **kwargs)
        return patch.object(Collection, 'update_one', sincronizar)

    # No abrir ninguna conexión para comprobar los destinos rechazados.
    rechaza(lambda: candidata.exigir_aislamiento(SimpleNamespace(name='agrokodit_db')), RuntimeError)
    rechaza(lambda: candidata.exigir_aislamiento(SimpleNamespace(
        name=base.name, client=SimpleNamespace(address=('servidor-externo.invalid', 27017)))), RuntimeError)
    ok('destinos_ajenos_rechazados_antes_de_conectar')

    antes = resumen()
    rechaza(lambda: candidata.obtener(base, huerto_id=cuartel.huerto_id, unidad='BIN', precio=12000))
    assert resumen() == antes
    ok('indice_ausente_detiene_sin_escrituras')

    # Reproducir la consulta actual, sin la candidata: Djongo no recupera siempre
    # el 11000 como IntegrityError; aquí aún no hay restricción natural alguna.
    nombre = 'Cosecha huerto 900001 · BIN'
    barrera = Barrier(2)
    guardar = Tarifa.save
    def simultanea(objeto, *args, **kwargs):
        if objeto.nombre == nombre:
            barrera.wait(timeout=20)
        return guardar(objeto, *args, **kwargs)
    def antigua():
        return Tarifa.objects.get_or_create(nombre=nombre, tipo_unidad='bin', precio=12000,
            activa__in=[False], defaults={'activa': False})
    with patch.object(Tarifa, 'save', simultanea):
        respuesta = paralelo((antigua, antigua))
    assert all(creada for _, creada in respuesta)
    rechaza(antigua, Tarifa.MultipleObjectsReturned)
    auditoria = candidata.auditar(base)
    assert auditoria['origen_ambiguo_sin_clave'] == 2
    assert any(g['cantidad'] == 2 for g in auditoria['equivalentes_lookup_actual'])
    ok('duplicado_anterior_y_MultipleObjectsReturned_reproducidos')

    # Missing y NULL se conservan; no equivalen a activa=False en la consulta.
    for marcador in ({}, {candidata.CAMPO: None}):
        for _ in range(2):
            insertar(dict(nombre='Manual ficticia igual', tipo_unidad='bin', precio=123, activa=False, **marcador))
    insertar({'nombre': nombre, 'tipo_unidad': 'bin', 'precio': 12000, 'activa': None})
    insertar({'nombre': nombre, 'tipo_unidad': 'bin', 'precio': 12000})
    insertar({'nombre': nombre, 'tipo_unidad': 'bin', 'precio': Int64(12000), 'activa': False})
    assert Tarifa.objects.filter(nombre=nombre, tipo_unidad='bin', precio=12000, activa__in=[False]).count() == 3
    auditoria = candidata.auditar(base)
    assert any(g['cantidad'] == 3 for g in auditoria['equivalentes_lookup_actual'])
    assert any(g['_id']['activa'] == 'missing' for g in auditoria['tipos'])
    assert any(g['_id']['activa'] == 'null' for g in auditoria['tipos'])
    ok('NULL_ausente_False_y_numeros_BSON_distinguidos')

    # Colección adicional NUEVA de esta fixture, jamás borrar el índice de la
    # tarifa para provocar un fallo. Probar la misma definición sobre dos claves.
    conflicto_indices = base['fixture_tarifas_claves_repetidas']
    conflicto_indices.insert_many([{candidata.CAMPO: 'v1:h1:uBIN:p1:a0'} for _ in range(2)])
    rechaza(lambda: conflicto_indices.create_index([(candidata.CAMPO, 1)], name=candidata.INDICE,
        unique=True, partialFilterExpression=candidata.PARCIAL, collation={'locale': 'simple'}), DuplicateKeyError)
    assert conflicto_indices.count_documents({}) == 2
    assert [i['name'] for i in conflicto_indices.list_indexes()] == ['_id_']
    ok('indice_con_claves_previas_duplicadas_falla_sin_borrar_documentos')

    coleccion.create_index([(candidata.CAMPO, 1)], name=candidata.INDICE,
        unique=True, partialFilterExpression=candidata.PARCIAL, collation={'locale': 'simple'})
    base['__schema__'].update_one({'name': tabla},
        {'$set': {'fields.' + candidata.CAMPO: {'type_code': 'string'}}})
    candidata.comprobar_indice(base)
    assert coleccion.count_documents({'nombre': 'Manual ficticia igual'}) == 4
    ok('indice_parcial_creado_sin_tocar_duplicados_ni_NULL_anteriores')

    argumentos = dict(huerto_id=900002, unidad='BIN', precio=15000)
    clave = candidata.clave(**argumentos)
    with carrera_upsert(clave, 8):
        respuesta = paralelo(tuple(lambda: candidata.obtener(base, **argumentos) for _ in range(8)))
    assert sum(creada for _, creada in respuesta) == 1
    assert len({obj.pk for obj, _ in respuesta}) == 1
    assert coleccion.count_documents({candidata.CAMPO: clave}) == 1
    ok('ocho_solicitudes_simultaneas_una_tarifa')
    antes = resumen()
    objeto, creada = candidata.obtener(base, **argumentos)
    assert not creada and objeto.pk == respuesta[0][0].pk and resumen() == antes
    ok('reintento_no_crea_ni_avanza_contador')

    # Demostrar la barrera persistente con una inserción directa que omite el
    # servicio; no se atribuye este resultado al ORM ni a las cosechas.
    error = rechaza(lambda: insertar(candidata.esperado(**argumentos)), DuplicateKeyError)
    assert error.details.get('keyPattern') == {candidata.CAMPO: 1}
    ok('indice_rechaza_insercion_directa_duplicada')
    variantes = [dict(argumentos, precio=17000), dict(argumentos, precio=0),
                 dict(argumentos, unidad='CAPACHO'), dict(argumentos, huerto_id=900003)]
    respuesta = paralelo(tuple(lambda valores=valores: candidata.obtener(base, **valores) for valores in variantes))
    assert all(creada for _, creada in respuesta) and len({obj.pk for obj, _ in respuesta}) == 4
    ok('distintos_huertos_unidades_precios_y_cero_permitidos')
    antes = resumen()
    for valores in (dict(argumentos, precio=None), dict(argumentos, precio=False),
                    dict(argumentos, precio=1.2), dict(argumentos, precio=-1),
                    dict(argumentos, unidad=None), dict(argumentos, huerto_id=None)):
        rechaza(lambda: candidata.obtener(base, **valores))
    assert resumen() == antes
    ok('datos_incompletos_o_invalidos_no_se_convierten_en_cero')

    conflicto = candidata.esperado(900004, 'BIN', 12000)
    conflicto['precio'] = 13000
    insertar(conflicto)
    antes = resumen()
    error = rechaza(lambda: candidata.obtener(base, huerto_id=900004, unidad='BIN', precio=12000))
    assert 'solicita revisión' in str(error) and resumen() == antes
    falso_cero = candidata.esperado(900006, 'CAPACHO', 0)
    falso_cero['precio'] = False
    insertar(falso_cero)
    antes = resumen()
    rechaza(lambda: candidata.obtener(base, huerto_id=900006, unidad='CAPACHO', precio=0))
    assert resumen() == antes
    ok('clave_con_importe_incoherente_se_rechaza_sin_repararla')

    # Simular un acuse perdido DESPUÉS del upsert real: la tarifa sí persiste.
    parametros = dict(huerto_id=900005, unidad='CAJA', precio=3500)
    original = Collection.update_one
    def sin_acuse(self, filtro, *args, **kwargs):
        respuesta = original(self, filtro, *args, **kwargs)
        if self.database.name == base.name and self.name == tabla and filtro == {candidata.CAMPO: candidata.clave(**parametros)}:
            raise ConnectionFailure('Acuse ficticio perdido')
        return respuesta
    with patch.object(Collection, 'update_one', sin_acuse):
        rechaza(lambda: candidata.obtener(base, **parametros), ConnectionFailure)
    assert coleccion.count_documents({candidata.CAMPO: candidata.clave(**parametros)}) == 1
    assert candidata.obtener(base, **parametros)[1] is False
    ok('acuse_perdido_se_propaga_y_reintenta_sin_otra_tarifa')

    # Adaptar SOLO la función en memoria de ESTE proceso. Se conserva el servicio
    # real (permisos, cantidad, UUID, cooldown, fecha y pagos), sustituyendo su
    # única llamada al catálogo. No se escribe services.py ni se cambia el modelo.
    arbol = ast.parse(textwrap.dedent(inspect.getsource(services._registrar_cosecha)))
    sustituciones = []
    class Catalogo(ast.NodeTransformer):
        def visit_Call(self, nodo):
            if ast.unparse(nodo.func) == 'Tarifa.objects.get_or_create':
                assert {k.arg for k in nodo.keywords} == {'nombre', 'tipo_unidad', 'precio', 'activa__in', 'defaults'}
                sustituciones.append(True)
                return ast.copy_location(ast.Call(func=ast.Name(id='resolver_tarifa_ensayo', ctx=ast.Load()), args=[],
                    keywords=[ast.keyword(arg='huerto_id', value=ast.Attribute(value=ast.Name(id='huerto', ctx=ast.Load()), attr='pk', ctx=ast.Load())),
                              ast.keyword(arg='unidad', value=ast.Name(id='unidad', ctx=ast.Load())),
                              ast.keyword(arg='precio', value=ast.Name(id='precio', ctx=ast.Load()))]), nodo)
            return self.generic_visit(nodo)
    arbol = ast.fix_missing_locations(Catalogo().visit(arbol))
    assert len(sustituciones) == 1
    espacio = dict(vars(services), resolver_tarifa_ensayo=lambda **datos: candidata.obtener(base, **datos))
    exec(compile(arbol, '<candidata-tarifas-solo-ensayo>', 'exec'), espacio)
    huerto = Huerto.objects.create(nombre='Huerto ficticio integración', predio_id=cuartel.huerto.predio_id,
                                  tipo_unidad='BIN', tarifa_pago=15000)
    sector = Cuartel.objects.create(nombre='Cuartel ficticio integración', huerto=huerto, hectareas=1)
    Cuadrilla.objects.create(nombre='Grupo autorizado ficticio', cuartel=sector, planillera=plan, modalidad_pago='INDIVIDUAL')
    personas = []
    for n in range(3):
        cuenta = User.objects.create_user(username='tarifas-ficticio-' + str(n))
        personas.append(Trabajador.objects.create(rut=str(17000001 + n) + '-1', usuario=cuenta, cuartel_asignado=sector))
    uuids = [uuid.uuid4() for _ in personas]
    def registrar(n):
        return services.registrar_cosecha(usuario=plan, trabajador_rut=personas[n].pk, cantidad=1, entrega_uuid=uuids[n])
    with patch.object(services, '_registrar_cosecha', espacio['_registrar_cosecha']):
        with carrera_upsert(candidata.clave(huerto.pk, 'BIN', 15000), 2):
            filas = paralelo((lambda: registrar(0), lambda: registrar(1)))
        assert all(creada for _, creada in filas) and filas[0][0].tarifa_id == filas[1][0].tarifa_id
        assert all(fila.tarifa_aplicada == 15000 and fila.unidad_aplicada == 'BIN' for fila, _ in filas)
        assert registrar(0)[1] is False
        ok('dos_cosechas_reales_distintas_comparten_catalogo_sin_duplicar_UUID')
        Huerto.objects.filter(pk=huerto.pk).update(tarifa_pago=17000)
        tercera, creada = registrar(2)
        assert creada and tercera.tarifa_aplicada == 17000 and tercera.tarifa_id != filas[0][0].tarifa_id
        for fila, _ in filas:
            fila.refresh_from_db()
            assert fila.tarifa_aplicada == 15000 and fila.tarifa.precio == 15000
        ok('cambio_de_precio_crea_version_sin_recalcular_cosechas')

    auditoria = candidata.auditar(base)
    assert auditoria['claves_incoherentes'] == 2 and not auditoria['claves_repetidas']
    assert auditoria['origen_ambiguo_sin_clave'] >= 2
    ok('auditoria_lectora_detecta_ambiguedad_y_conflictos_sin_fusionar')
    for tabla_anterior, documentos in previos.items():
        for documento in documentos:
            assert base[tabla_anterior].find_one({'_id': documento['_id']}) == documento
    for tabla_anterior, anteriores in indices.items():
        actuales = {i['name']: i for i in base[tabla_anterior].list_indexes()}
        assert all(actuales[i['name']] == i for i in anteriores)
        assert len(actuales) == len(anteriores) + (1 if tabla_anterior == tabla else 0)
    for documento in metadatos:
        actual = base['__schema__'].find_one({'_id': documento['_id']})
        if documento['name'] == tabla:
            assert actual['fields'] == {**documento['fields'], candidata.CAMPO: {'type_code': 'string'}}
        else:
            assert actual['fields'] == documento['fields']
    assert 'django_migrations' not in base.list_collection_names()
    mayor = coleccion.find_one({}, {'id': 1}, sort=[('id', -1)])['id']
    assert base['__schema__'].find_one({'name': tabla})['auto']['seq'] >= mayor
    ok('historial_indices_anteriores_y_contador_integros_sin_migraciones')
    return {'casos_correctos': len(resultados), 'casos': resultados,
            'motor': 'MongoDB 8.0.38 localhost / Django 3.1.12 / Djongo 1.3.7',
            'alcance': 'solo candidata en memoria; aplicación habitual intacta',
            'indice': {'nombre': candidata.INDICE, 'clave': {candidata.CAMPO: 1}, 'unique': True,
                       'partialFilterExpression': candidata.PARCIAL, 'collation': {'locale': 'simple'}},
            'auditoria_final': {'claves_incoherentes_ficticias': auditoria['claves_incoherentes'],
                               'claves_repetidas': len(auditoria['claves_repetidas']),
                               'origen_ambiguo_sin_clave': auditoria['origen_ambiguo_sin_clave']}}
