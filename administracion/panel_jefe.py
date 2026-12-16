"""Consultas del jefe: solo cuadrillas asignadas, sin modificar producción ni pagos."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import connection
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .models import (AsignacionJefeCuadrilla, Asistencia, BinCuadrilla, Cuadrilla, Huerto,
                     JornadaCuadrilla, MiembroCuadrilla, RegistroCosecha, Trabajador)
from .permisos import es_jefe_cuadrilla


def asignaciones_disponibles():
    # Mientras 0017 esté pendiente, el resto de la aplicación continúa funcionando.
    tabla = AsignacionJefeCuadrilla._meta.db_table
    if connection.vendor != 'djongo':
        return tabla in connection.introspection.table_names()
    connection.ensure_connection()
    base = connection.connection
    if tabla not in base.list_collection_names():
        return False
    esquema = base['__schema__'].find_one({'name': tabla})
    if not esquema or not {'cuadrilla_id', 'jefe_id'}.issubset(esquema.get('fields', {})):
        return False
    return any(indice.get('unique') and indice.get('key') == [('cuadrilla_id', 1)]
               for indice in base[tabla].index_information().values())


def _cuadrillas_y_disponibilidad(usuario):
    if not es_jefe_cuadrilla(usuario):
        raise PermissionDenied('Solo Jefe/a de Cuadrilla puede consultar este panel.')
    if not asignaciones_disponibles():
        return Cuadrilla.objects.none(), False
    # Materializar las claves evita JOIN y subconsultas incompatibles con Djongo.
    claves = list(AsignacionJefeCuadrilla.objects.filter(jefe_id=usuario.pk)
                  .values_list('cuadrilla_id', flat=True))
    return Cuadrilla.objects.filter(pk__in=claves).order_by('nombre'), True


def cuadrillas_del_jefe(usuario):
    return _cuadrillas_y_disponibilidad(usuario)[0]


def elegible(persona, usuario, cuadrilla):
    return bool(persona and usuario and usuario.is_active
                and persona.cargo in ('Temporero/a', 'Temporero', 'TEMPORERO')
                and persona.cuartel_asignado_id == cuadrilla.cuartel_id)


def contar_marcas(estados):
    return dict(total=len(estados), presentes=estados.count('P'),
                ausentes=estados.count('A'), pendientes=estados.count(''))


def resumen_produccion(cuadrilla, fecha):
    lunes = fecha - timedelta(days=fecha.weekday())
    jornadas = {j.pk: j for j in JornadaCuadrilla.objects.filter(
        cuadrilla_id=cuadrilla.pk, fecha__gte=lunes, fecha__lte=fecha)}
    claves = list(jornadas)
    entregas = list(RegistroCosecha.objects.filter(jornada_cuadrilla_id__in=claves))
    bines = list(BinCuadrilla.objects.filter(jornada_id__in=claves))
    from . import trazabilidad
    from .models import TrazabilidadCosecha
    from .responsables import nombres_cuentas
    autores = {}
    if entregas and trazabilidad.habilitada():
        autores = dict(TrazabilidadCosecha.objects.filter(
            estado='CONFIRMADO', entrega_uuid__in=[e.entrega_uuid for e in entregas]
        ).values_list('entrega_uuid', 'planillera_identificador'))
    nombres = nombres_cuentas([*autores.values(), *(b.planillera_id for b in bines)])

    def registro_de(clave):
        persona = nombres.get(str(clave))
        return persona + ' · Planillera/o' if persona else 'Sin nombre acreditado'

    miembros = list(MiembroCuadrilla.objects.filter(cuadrilla_id=cuadrilla.pk))
    ids = {m.trabajador_id for m in miembros} | {r.trabajador_id for r in entregas}
    trabajadores = {t.pk: t for t in Trabajador.objects.filter(pk__in=list(ids))}
    usuarios = {u.pk: u for u in User.objects.filter(
        pk__in=[t.usuario_id for t in trabajadores.values()])}

    # Aprovechar el mismo lote de integrantes, cuentas y jornadas del panel.
    cerrada = any(j.fecha == fecha and j.cerrada_en for j in jornadas.values())
    mostrar = getattr(settings, 'ASISTENCIA_ACTIVA', True)
    marcas = dict(Asistencia.objects.filter(cuadrilla=cuadrilla, fecha=fecha)
                  .values_list('trabajador_id', 'estado')) if mostrar else {}
    editables = set()
    if mostrar and fecha == timezone.localdate() and not cerrada:
        for miembro in miembros:
            persona = trabajadores.get(miembro.trabajador_id)
            if persona and elegible(persona, usuarios.get(persona.usuario_id), cuadrilla):
                editables.add(persona.pk)
                marcas.setdefault(persona.pk, '')
    asistencia = dict(conteo=contar_marcas(list(marcas.values())), cerrada=cerrada,
                      editable=bool(editables))

    def nombre(clave):
        trabajador = trabajadores.get(clave)
        usuario = usuarios.get(trabajador.usuario_id) if trabajador else None
        return (usuario.get_full_name() if usuario else '') or 'Nombre no registrado'

    periodos = {p: {'bines': 0, 'entregas': 0, 'unidades': defaultdict(Decimal),
                    'aportes': defaultdict(Decimal), 'sin_unidad': 0, 'invalidas': 0}
                for p in ('dia', 'semana')}
    etiquetas = dict(Huerto.UNIDADES_COSECHA)
    historial = []
    for registro in entregas:
        jornada = jornadas[registro.jornada_cuadrilla_id]
        colectiva = jornada.modalidad_pago == 'COLECTIVO_BIN'
        for periodo in ['semana'] + (['dia'] if jornada.fecha == fecha else []):
            resumen = periodos[periodo]
            resumen['entregas'] += 1
            try:
                cantidad = Decimal(str(registro.cantidad))
            except InvalidOperation:
                cantidad = Decimal('NaN')
            if not cantidad.is_finite() or cantidad <= 0:
                resumen['invalidas'] += 1
            elif registro.unidad_aplicada not in etiquetas:
                resumen['sin_unidad'] += 1
            else:
                resumen['unidades'][registro.unidad_aplicada] += cantidad
                if colectiva:
                    resumen['aportes'][registro.unidad_aplicada] += cantidad
        historial.append({'fecha': jornada.fecha, 'hora': registro.registrada_en,
                          'nombre': nombre(registro.trabajador_id), 'cantidad': registro.cantidad,
                          'cantidad_texto': format(cantidad.normalize(), 'f') if cantidad.is_finite() and cantidad > 0 else 'Por revisar',
                          'unidad': dict(Huerto.UNIDADES_COSECHA).get(registro.unidad_aplicada, 'Unidad desconocida'),
                          'aporte': colectiva, 'registro_de': registro_de(autores.get(registro.entrega_uuid))})
    for registro in bines:
        registro.jornada = jornadas[registro.jornada_id]
        registro.registro_de = registro_de(registro.planillera_id)
        for periodo in ['semana'] + (['dia'] if registro.jornada.fecha == fecha else []):
            periodos[periodo]['bines'] += 1
    for resumen in periodos.values():
        resumen['produccion'] = [
            {'codigo': unidad, 'unidad': etiquetas.get(unidad, 'Unidad desconocida'), 'cantidad': cantidad,
             'cantidad_texto': format(cantidad.normalize(), 'f'),
             'aportes': resumen['aportes'][unidad], 'aportes_texto': format(resumen['aportes'][unidad].normalize(), 'f')}
            for unidad, cantidad in sorted(resumen['unidades'].items())]
    # No atribuir cosechas antiguas sin jornada usando la asignación actual del trabajador.
    historial.sort(key=lambda fila: (fila['fecha'], fila['hora'].isoformat() if fila['hora'] else ''), reverse=True)
    bines.sort(key=lambda registro: registro.registrada_en, reverse=True)
    return {'asistencia': asistencia, 'dia': periodos['dia'], 'semana': periodos['semana'], 'desde': lunes,
            'integrantes': sorted([{'nombre': nombre(m.trabajador_id)} for m in miembros], key=lambda m: m['nombre']),
            'historial': historial, 'bines': bines}


@login_required
@require_GET
@never_cache
def panel(request):
    grupos, disponibles = _cuadrillas_y_disponibilidad(request.user)
    asignadas = list(grupos.select_related('cuartel__huerto__predio'))
    elegida = request.GET.get('cuadrilla')
    cuadrilla = next((c for c in asignadas if str(c.pk) == elegida), None) if elegida else (asignadas[0] if asignadas else None)
    if elegida and cuadrilla is None:
        raise Http404('Cuadrilla no disponible.')
    hoy = timezone.localdate()
    try:
        fecha = forms.DateField(input_formats=['%Y-%m-%d']).clean(request.GET.get('fecha') or hoy)
        if fecha > hoy:
            raise forms.ValidationError('Elige una fecha de hoy o anterior.')
    except forms.ValidationError:
        return render(request, 'administracion/jefe_cuadrilla.html', {
            'asignadas': asignadas, 'cuadrilla_actual': cuadrilla, 'fecha': hoy, 'hoy': hoy,
            'error_fecha': 'Elige una fecha válida de hoy o anterior.',
        }, status=400)
    from . import observaciones
    resumen = resumen_produccion(cuadrilla, fecha) if cuadrilla else None
    obs = None
    if cuadrilla and observaciones.activas():
        obs = observaciones.contexto(cuadrilla, fecha, resumen['asistencia']['cerrada'])
    return render(request, 'administracion/jefe_cuadrilla.html', {
        'asignadas': asignadas, 'cuadrilla_actual': cuadrilla, 'fecha': fecha, 'hoy': hoy,
        'reportes_preparados': getattr(settings, 'COSECHA_REPORTES_ACTIVOS', False),
        'obs': obs, 'resumen': resumen, 'asistencia': resumen['asistencia'] if resumen else None,
        'pagina': Paginator(resumen['historial'], 25).get_page(request.GET.get('pagina')) if resumen else None,
        'pagina_bines': Paginator(resumen['bines'], 25).get_page(request.GET.get('pagina_bines')) if resumen else None,
        'asignaciones_pendientes': not disponibles,
    })
