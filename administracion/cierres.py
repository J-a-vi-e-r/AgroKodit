"""Revisión de una fecha. No se crean jornadas al consultar."""
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from . import reportes_jornada as informes, trazabilidad
from .models import (Asistencia, JornadaCuadrilla, MiembroCuadrilla, ReporteJornada,
                     TrazabilidadCosecha)
from .panel_jefe import contar_marcas, elegible
from .permisos import es_administrador
from .presentacion_jornada import descripcion
from .servicios_cuadrillas import (cargar_operaciones_jornadas, cuadrillas_cierre,
                                   elegible_cierre, resumen_jornada, trabajadores_de_aportes)


def asistencia_por_grupo(grupos, fecha, abiertas):
    marcas = defaultdict(dict)
    if getattr(settings, 'ASISTENCIA_ACTIVA', True):
        for g, t, e in Asistencia.objects.filter(cuadrilla_id__in=list(grupos), fecha=fecha).values_list(
                'cuadrilla_id', 'trabajador_id', 'estado'):
            marcas[g][t] = e
        miembros = list(MiembroCuadrilla.objects.filter(cuadrilla_id__in=abiertas))
        personas = trabajadores_de_aportes({m.trabajador_id for m in miembros})
        for m in miembros:
            t = personas.get(m.trabajador_id)
            if t and elegible(t, t.usuario, grupos[m.cuadrilla_id]):
                marcas[m.cuadrilla_id].setdefault(t.pk, '')
    return {g: contar_marcas(list(f.values())) for g, f in marcas.items()}


@login_required
@require_GET
@never_cache
def panel(request):
    hoy = timezone.localdate()
    try:
        fecha = date.fromisoformat(request.GET.get('fecha') or hoy.isoformat())
    except ValueError:
        raise Http404
    grupos = {g.pk: g for g in cuadrillas_cierre(request.user).select_related('cuartel__huerto__predio')}
    elegida = request.GET.get('cuadrilla')
    if fecha > hoy or (elegida and elegida not in {str(k) for k in grupos}):
        raise Http404
    jornadas = {j.cuadrilla_id: j for j in JornadaCuadrilla.objects.filter(
        fecha=fecha, cuadrilla_id__in=list(grupos))}
    ids = [j.pk for j in jornadas.values()]
    registros, bines, personas = cargar_operaciones_jornadas(ids, con_personas=True)
    autores = {}
    if trazabilidad.habilitada():
        claves = [r.entrega_uuid for filas in registros.values() for r in filas]
        autores = dict(TrazabilidadCosecha.objects.filter(estado='CONFIRMADO', entrega_uuid__in=claves)
                       .values_list('entrega_uuid', 'planillera_identificador'))
    informes_por_id = ReporteJornada.objects.in_bulk(ids) if informes.habilitados() else {}
    asistencia = asistencia_por_grupo(grupos, fecha, [
        k for k, j in jornadas.items() if not j.cerrada_en and fecha == hoy])
    filas = []
    for k, g in grupos.items():
        j = jornadas.get(k)
        fila = dict(grupo=g, jornada=j, asistencia=asistencia.get(k), seleccion=str(k) == elegida)
        filas.append(fila)
        if not j:
            continue
        j.cuadrilla = g
        try:
            resumen = resumen_jornada(j, lote=(bines[j.pk], registros[j.pk], personas))
            produccion = Counter()
            for r in registros[j.pk]:
                produccion[r.unidad_aplicada] += Decimal(str(r.cantidad))
            fila.update(resumen=resumen, cantidades=list(produccion.items()))
            if j.cerrada_en:
                if j.pk in informes_por_id:
                    reporte = informes_por_id[j.pk]
                    reporte.jornada = j
                    fila['cierre'] = informes.datos_reporte(reporte)
                    fila['lugar'] = descripcion(set(), fila['cierre']['ubicacion_al_cierre'])
            elif fecha == hoy and not j.bloqueo and elegible_cierre(resumen):
                datos = informes.construir_instantanea(j, resumen, lote=(registros[j.pk], personas, autores))
                fila['revision'] = informes.firmar_revision(request.user, j, datos)
        except ValidationError:
            fila['error'] = 'Revisar la integridad de esta jornada.'
    admin = es_administrador(request.user)
    return render(request, 'administracion/cierres.html', dict(
        filas=filas, fecha=fecha, hoy=hoy, admin=admin,
        jefe=not admin, elegida=elegida, informes=informes.habilitados()))
