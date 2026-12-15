"""Alta de cuadrilla e integrantes en una sola transacción real de MongoDB."""
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from pymongo import ReadPreference
from pymongo.errors import DuplicateKeyError
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from .models import Cuadrilla, Cuartel, Huerto, Trabajador, MiembroCuadrilla, AsignacionJefeCuadrilla
from .permisos import CARGOS_JEFE_CUADRILLA


def crear(cuadrilla, valores, trabajadores, usuario):
    from .autorregistro import _documento
    connection.ensure_connection()
    base = connection.connection
    jefe = valores.get('jefe')
    modelos = [Cuadrilla, Cuartel, Huerto, User, Trabajador, MiembroCuadrilla]
    if jefe: modelos.append(AsignacionJefeCuadrilla)
    tablas = {m: m._meta.db_table for m in modelos}
    if not set(tablas.values()).issubset(base.list_collection_names()):
        raise ValidationError('Primero verifica la estructura de cuadrillas. No se creó la cuadrilla.')
    unicos = [(Cuadrilla,'id'),(MiembroCuadrilla,'trabajador_id')]
    if jefe: unicos.append((AsignacionJefeCuadrilla,'cuadrilla_id'))
    for modelo,campo in unicos:
        if not any(list(i['key'].items())==[(campo,1)] and i.get('unique') and not i.get('sparse')
                   and 'partialFilterExpression' not in i for i in base[tablas[modelo]].list_indexes()):
            raise ValidationError('Falta verificar un índice de cuadrillas. No se creó la cuadrilla.')
    documento = _documento(cuadrilla)

    def completar(sesion):
        from .permisos import es_administrador_mongo
        if not es_administrador_mongo(base, usuario.pk, sesion):
            raise PermissionDenied('Solo un administrador puede gestionar cuadrillas.')
        cuartel = base[tablas[Cuartel]].find_one({'id':cuadrilla.cuartel_id},session=sesion)
        huerto = base[tablas[Huerto]].find_one({'id':cuartel['huerto_id']},session=sesion) if cuartel else None
        def rol(cuenta_id,cargos):
            cuenta = base[tablas[User]].find_one({'id':cuenta_id},session=sesion)
            perfil = base[tablas[Trabajador]].find_one({'usuario_id':cuenta_id},session=sesion)
            return cuenta and cuenta.get('is_active') and perfil and perfil.get('cargo','').strip().casefold() in cargos
        if not huerto or (cuadrilla.modalidad_pago=='COLECTIVO_BIN' and huerto['tipo_unidad']!='BIN') or not rol(cuadrilla.planillera_id,('planillera/o',)):
            raise ValidationError('Cambió el cuartel, modalidad o planillera. Actualiza antes de guardar.')
        if jefe and not rol(jefe.pk,CARGOS_JEFE_CUADRILLA):
            raise ValidationError('El jefe ya no está disponible. Actualiza antes de guardar.')
        for trabajador in trabajadores:
            persona = base[tablas[Trabajador]].find_one({'rut':trabajador.pk},session=sesion)
            if not persona or persona.get('cuartel_asignado_id')!=cuadrilla.cuartel_id or not rol(persona['usuario_id'],('temporero/a','temporero')):
                raise ValidationError('Un integrante cambió de asignación o estado. Actualiza antes de guardar.')
            if base[tablas[MiembroCuadrilla]].find_one({'trabajador_id':trabajador.pk},session=sesion):
                raise ValidationError('Un integrante ya pertenece a otra cuadrilla. Actualiza la lista.')
        base[tablas[Cuadrilla]].insert_one(documento.copy(),session=sesion)
        for trabajador in trabajadores:
            miembro=MiembroCuadrilla(trabajador=trabajador,cuadrilla=cuadrilla)
            _insertar_miembro(base,_documento(miembro),sesion)
        if jefe:
            base[tablas[AsignacionJefeCuadrilla]].insert_one(
                _documento(AsignacionJefeCuadrilla(cuadrilla=cuadrilla,jefe=jefe)),session=sesion)
    try:
        with base.client.start_session() as sesion:
            sesion.with_transaction(completar,read_concern=ReadConcern('snapshot'),
                write_concern=WriteConcern('majority'),read_preference=ReadPreference.PRIMARY,max_commit_time_ms=5000)
    except DuplicateKeyError:
        raise ValidationError('Este envío o un integrante ya está registrado. Actualiza la lista; no se creó otra cuadrilla.') from None
    cuadrilla._state.adding = False
    cuadrilla._state.db = connection.alias
    return cuadrilla


def _insertar_miembro(base,documento,sesion):
    base[MiembroCuadrilla._meta.db_table].insert_one(documento,session=sesion)
