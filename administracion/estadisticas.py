"""Series privadas del Administrador. Las ubicaciones proceden de la entrega."""
from collections import defaultdict
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .integridad import obtener_geografico
from .models import (Asistencia, BinCuadrilla, Cuadrilla, Cuartel, Huerto,
                     JornadaCuadrilla, MiembroCuadrilla, RegistroCosecha)
from .panel_jefe import elegible
from .permisos import exigir_administrador_lectura
from .personal import personal_visible
from .resumen_temporero import con_jornadas, fecha_entrega, filtro_fechas
from .servicios_cuadrillas import repartir_pesos


def intervalo(params, hoy):
    periodo = params.get('periodo', '7')
    fin = date.fromisoformat(params.get('fin', hoy.isoformat()))
    if fin > hoy:
        raise ValueError
    if periodo in ('7', '30'):
        inicio = fin - timedelta(days=int(periodo) - 1)
    elif periodo in ('mes', 'asistencia'):
        inicio = fin.replace(day=1)
        fin = min(hoy, fin.replace(day=monthrange(fin.year, fin.month)[1]))
    elif periodo == 'rango':
        inicio = date.fromisoformat(params.get('inicio', ''))
    else:
        raise ValueError
    if inicio > fin or (fin - inicio).days >= 366 or inicio.year < 2:
        raise ValueError
    return inicio, fin


def marcas(persona, inicio, fin, hoy, *, grupos_leidos=None):
    filas = list(Asistencia.objects.filter(trabajador=persona, fecha__range=(inicio, fin))
                 .values('fecha', 'estado', 'cuadrilla_id'))
    actual = None
    if fin == hoy:
        actual = MiembroCuadrilla.objects.filter(trabajador=persona).values_list('cuadrilla_id', flat=True).first()
    ids = {m['cuadrilla_id'] for m in filas}
    if actual:
        ids.add(actual)
    grupos = dict(grupos_leidos or {})
    faltantes = ids - grupos.keys()
    if faltantes:
        grupos.update(Cuadrilla.objects.in_bulk(faltantes))
    if (actual in grupos and elegible(persona, persona.usuario, grupos[actual])
            and not any(m['fecha'] == hoy and m['cuadrilla_id'] == actual for m in filas)
            and not JornadaCuadrilla.objects.filter(cuadrilla_id=actual, fecha=hoy, cerrada_en__isnull=False).exists()):
        filas.append(dict(fecha=hoy, estado='', cuadrilla_id=actual))
    for fila in filas:
        grupo = grupos.get(fila.pop('cuadrilla_id'))
        fila['grupo'] = grupo.nombre if grupo else 'Cuadrilla sin identificar'
    return filas


def participaciones(ids, trabajador, bases=None):
    if not ids:
        return {}
    importes = defaultdict(int)
    for j, precio in BinCuadrilla.objects.filter(jornada_id__in=list(ids)).values_list('jornada_id', 'tarifa_aplicada'):
        importes[j] += precio
    cantidades = defaultdict(lambda: defaultdict(int))
    invalidas = set()
    aportes = RegistroCosecha.objects.filter(jornada_cuadrilla_id__in=list(ids))
    for j, rut, n, unidad, tarifa in aportes.values_list(
            'jornada_cuadrilla_id', 'trabajador_id', 'cantidad', 'unidad_aplicada', 'tarifa_aplicada'):
        if n != 1 or unidad != 'CAPACHO' or tarifa != 0:
            invalidas.add(j)
        cantidades[j][rut] += 1
    if bases is not None:
        bases.update({j: sum(cantidades[j].values()) for j in importes.keys() - invalidas})
    return {j: repartir_pesos(importes[j], cantidades[j]).get(trabajador)
            for j in importes.keys() - invalidas if cantidades[j]}


def ganancias_diarias(filas, incompletas):
    """Suma importes históricos, con una sola participación por jornada colectiva."""
    dias = defaultdict(lambda: dict(confirmada=None, provisional=None, parcial=False))
    for f in filas:
        dia = dias[f['fecha'].isoformat()]
        colectiva = f['modo'] == 'Colectivo'
        if colectiva and not f['participacion']:
            continue
        valor = f['reparto'] if colectiva else f['monto']
        if valor is None:
            dia['parcial'] = True
        else:
            tipo = 'provisional' if colectiva and not f['cerrado'] else 'confirmada'
            dia[tipo] = (dia[tipo] or Decimal(0)) + valor
    for fecha in incompletas:
        dias[fecha]['parcial'] = True
    for dia in dias.values():
        for tipo in ('confirmada', 'provisional'):
            if dia[tipo] is not None:
                dia[tipo] = format(dia[tipo].normalize(), 'f')
    return dict(dias)


def produccion(nivel, objeto, inicio, fin, *, incluir_tarifa=False, incluir_ubicacion=True, grupos_leidos=None):
    personal = nivel == 'personal'
    vigentes = JornadaCuadrilla.objects.filter(fecha__gte=inicio, fecha__lte=fin)
    ids = list(vigentes.values_list('pk', flat=True))
    consulta = RegistroCosecha.objects.filter(filtro_fechas(inicio, fin, ids))
    if personal:
        consulta = consulta.filter(trabajador=objeto)
    elif nivel == 'huerto':
        ubicaciones = list(Cuartel.objects.filter(huerto=objeto).values_list('pk', flat=True))
        consulta = consulta.filter(cuartel_id__in=ubicaciones)
    elif nivel == 'cuartel':
        consulta = consulta.filter(cuartel=objeto)
    consulta = consulta.only('fecha', 'registrada_en', 'cantidad', 'unidad_aplicada',
                             'tarifa_aplicada', 'cuartel', 'jornada_cuadrilla')
    if personal:
        registros, jornadas = con_jornadas(consulta)
    else:
        registros = list(consulta)
        jornadas = JornadaCuadrilla.objects.in_bulk({r.jornada_cuadrilla_id for r in registros if r.jornada_cuadrilla_id})
    cuarteles = {}
    if not personal or incluir_ubicacion:
        cuarteles = Cuartel.objects.in_bulk({r.cuartel_id for r in registros if r.cuartel_id})
    huertos = Huerto.objects.in_bulk({c.huerto_id for c in cuarteles.values()}) if nivel == 'general' else {}
    grupos = Cuadrilla.objects.in_bulk({j.cuadrilla_id for j in jornadas.values()}) if nivel in ('personal','cuartel') else {}
    if grupos_leidos is not None:
        grupos_leidos.update(grupos)
    colectivas = {k for k, j in jornadas.items() if j.modalidad_pago == 'COLECTIVO_BIN'}
    bases = {} if incluir_tarifa else None
    reparto = participaciones(colectivas, objeto.pk, bases) if personal else {}
    pendientes = colectivas.copy()
    series = defaultdict(Decimal)
    filas = []
    incompletas = 0
    pendientes_dia = defaultdict(set)
    unidades = dict(Huerto.UNIDADES_COSECHA)
    for r in registros:
        j = jornadas.get(r.jornada_cuadrilla_id)
        dia = fecha_entrega(r, j)
        if not dia or not inicio <= dia <= fin:
            continue
        try:
            cantidad = Decimal(str(r.cantidad))
        except InvalidOperation:
            cantidad = None
        u = r.unidad_aplicada
        if not cantidad or not cantidad.is_finite() or cantidad <= 0 or u not in unidades:
            pendientes_dia[dia.isoformat()].add(u if u in unidades else "*")
            incompletas += 1
            continue
        c = cuarteles.get(r.cuartel_id)
        grupo = grupos.get(j.cuadrilla_id) if j else None
        if personal:
            colectiva = r.jornada_cuadrilla_id in colectivas
            individual = not r.jornada_cuadrilla_id or (j and j.modalidad_pago == 'INDIVIDUAL')
            monto = cantidad * r.tarifa_aplicada if individual and r.tarifa_aplicada is not None and r.tarifa_aplicada >= 0 else None
            hora = timezone.localtime(r.registrada_en).strftime('%H:%M') if r.registrada_en else None
            filas.append(dict(fecha=dia, unidad=u, cantidad=cantidad, hora=hora, monto=monto,
                              nombre=c.nombre if c else 'Sin ubicación', grupo=grupo.nombre if grupo else '',
                              modo='Colectivo' if colectiva else 'Individual' if individual else 'Sin modalidad',
                              participacion=colectiva and j.pk in pendientes,
                              reparto=reparto.pop(j.pk, None) if colectiva else None,
                              cerrado=bool(j and j.cerrada_en)))
            if incluir_tarifa:
                if colectiva:
                    filas[-1].update(jornada=j.pk, base=bases.get(j.pk))
                filas[-1]['tarifa'] = r.tarifa_aplicada if individual else None
            pendientes.discard(r.jornada_cuadrilla_id)
        else:
            destino = huertos.get(c.huerto_id) if nivel == 'general' and c else c
            if nivel == 'cuartel':
                destino = grupo
            nombre = destino.nombre if destino else ('Sin cuadrilla identificada' if nivel == 'cuartel' else 'Sin ubicación')
            series[dia, u, str(destino.pk) if destino else '', nombre] += cantidad
    if nivel == 'general':
        # No reconstruir bines anteriores a la captura de ubicación.
        fechas = dict(vigentes.values_list('pk', 'fecha'))
        for clave, lugar in BinCuadrilla.objects.filter(jornada_id__in=ids).values_list(
                'jornada_id', 'ubicacion_historica'):
            if lugar and lugar.get('huerto_id') and lugar.get('huerto'):
                series[fechas[clave], 'BIN_GRUPO', str(lugar['huerto_id']), lugar['huerto']] += 1
            else:
                series[fechas[clave], 'BIN_GRUPO', '', 'Sin ubicación histórica'] += 1
    filas.extend(dict(fecha=f, unidad=u, clave=k, nombre=n, cantidad=c)
                 for (f, u, k, n), c in series.items())
    datos = dict(filas=filas, incompletas=incompletas,
                 incompletas_por_dia={d: sorted(us) for d, us in pendientes_dia.items()})
    if personal:
        datos['ganancias'] = ganancias_diarias(filas, pendientes_dia)
    for fila in filas:
        if fila.get('monto') is not None:
            fila['monto'] = format(fila['monto'], 'f')
        fila['cantidad'] = format(fila['cantidad'], 'f')
    return datos


@never_cache
@login_required
@require_GET
def estadisticas(request):
    if not getattr(settings, "ESTADISTICAS_ACTIVAS", True):
        raise Http404
    exigir_administrador_lectura(request.user)
    params = request.GET
    nivel = params.get('nivel', 'general')
    clave = params.get('id', '')
    asistencia = params.get('periodo') == 'asistencia'
    hoy = timezone.localdate()
    try:
        inicio, fin = intervalo(params, hoy)
        if asistencia and nivel != 'personal':
            raise ValueError
    except (ValueError, OverflowError):
        return JsonResponse({'error': 'Elige hasta 366 días, sin fechas futuras.'}, status=400)
    if nivel == 'personal' and clave:
        objeto = get_object_or_404(personal_visible(request.user, rut=clave), pk=clave)
    elif nivel in ('huerto', 'cuartel'):
        objeto = obtener_geografico(Huerto if nivel == 'huerto' else Cuartel, clave)
    elif nivel == 'general' and not clave:
        objeto = None
    else:
        return JsonResponse({'error': 'Selección inválida.'}, status=400)
    datos = (dict(marcas=marcas(objeto, inicio, fin, hoy)) if asistencia
             else produccion(nivel, objeto, inicio, fin))
    return JsonResponse(dict(inicio=inicio, fin=fin, hoy=hoy, **datos))
