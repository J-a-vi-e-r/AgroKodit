"""Resumen administrativo. La jerarquía procede de la captura, nunca del destino actual."""
import json
from collections import Counter, defaultdict
from decimal import Decimal

from django.db.models import Q
from django.core.exceptions import ValidationError

from . import reportes_jornada, trazabilidad
from .documentos import _cantidad, _diario, _complementos, ESTADOS, importe_registrado
from .models import (Asistencia, BinCuadrilla, Cuadrilla, JornadaCuadrilla, RegistroCosecha,
                     ReporteJornada, Trabajador, TrazabilidadCosecha)
from .resumen_temporero import fecha_entrega, filtro_fechas
from .templatetags.presentacion import moneda_cl

NIVELES = ('predio', 'huerto', 'cuartel', 'cuadrilla')


def _hechos(jornadas, inicio, fin, solo_grupo):
    """Una fuente por jornada. Los bines administrativos se cuentan aparte."""
    sellos = ReporteJornada.objects.in_bulk([j.pk for j in jornadas.values() if j.cerrada_en])
    ids = list(jornadas.keys() - sellos.keys())
    criterio = Q(jornada_cuadrilla_id__in=ids)
    if not solo_grupo:
        criterio |= filtro_fechas(inicio, fin, ids) & Q(jornada_cuadrilla_id=None)
    registros = list(RegistroCosecha.objects.filter(criterio))
    personas = dict(Trabajador.objects.filter(pk__in=list({r.trabajador_id for r in registros}))
                    .values_list('pk', 'qr_uuid'))
    filas = defaultdict(list)
    bines = defaultdict(list)
    for r in registros:
        fecha = fecha_entrega(r, jornadas.get(r.jornada_cuadrilla_id))
        if inicio <= fecha <= fin:
            filas[r.jornada_cuadrilla_id].append(dict(
                uuid=str(r.entrega_uuid), fecha=fecha, trabajador_qr=personas.get(r.trabajador_id),
                cantidad=r.cantidad, unidad=r.unidad_aplicada, tarifa=r.tarifa_aplicada, cuartel_id=r.cuartel_id))
    for b in BinCuadrilla.objects.filter(jornada_id__in=ids):
        bines[b.jornada_id].append(dict(ubicacion=b.ubicacion_historica, tarifa=b.tarifa_aplicada))
    for clave, informe in sellos.items():
        informe.jornada = jornadas[clave]
        datos = reportes_jornada.datos_reporte(informe)
        filas[clave] = datos['entregas']
        bines[clave] = datos['bines']
    ubicaciones = {}
    if trazabilidad.habilitada():
        claves = [f['uuid'] for lote in filas.values() for f in lote]
        for uid, texto in TrazabilidadCosecha.objects.filter(
                entrega_uuid__in=claves, estado='CONFIRMADO').values_list('entrega_uuid', 'ubicacion_historica'):
            ubicaciones[str(uid)] = json.loads(texto)
    for clave in filas.keys() | bines.keys():
        grupo = jornadas.get(clave)
        colectivo = grupo and grupo.modalidad_pago == 'COLECTIVO_BIN'
        for f in filas[clave]:
            lugar = ubicaciones.get(f['uuid']) or {}
            if f.get('cuartel_id'):
                if lugar.get('cuartel_id') and str(lugar['cuartel_id']) != str(f['cuartel_id']):
                    raise ValidationError('Ubicación incompatible.')
                lugar['cuartel_id'] = str(f['cuartel_id'])
            if colectivo and (f['unidad'] != 'CAPACHO' or Decimal(str(f['cantidad'])) != 1 or f['tarifa'] != 0):
                raise ValidationError('Aporte incompatible.')
            yield grupo, lugar, f, False, colectivo, bool(bines[clave])
        for b in bines[clave]:
            yield grupo, b.get('ubicacion') or {}, b, True, colectivo, bool(filas[clave])


def resumir(doc, objeto, inicio, fin):
    nivel = objeto._meta.model_name if objeto else None
    solo_grupo = nivel == 'cuadrilla'
    filtro = None if solo_grupo or not nivel else str(objeto.pk)
    inferior = NIVELES[(NIVELES.index(nivel) + 1) % 4] if nivel else 'predio'
    consulta = JornadaCuadrilla.objects.filter(fecha__range=(inicio, fin))
    if solo_grupo:
        consulta = consulta.filter(cuadrilla=objeto)
    jornadas = consulta.in_bulk()
    nombres = Cuadrilla.objects.in_bulk({j.cuadrilla_id for j in jornadas.values()}) if inferior == 'cuadrilla' else {}
    activos, series, grupos = defaultdict(set), defaultdict(Counter), defaultdict(Counter)
    etiquetas, importes, personas = {}, Counter(), set()
    incompleto = False
    sin_lugar = entregas = bines = sin_persona = 0
    for j, lugar, f, bin_grupo, colectivo, contraparte in _hechos(jornadas, inicio, fin, solo_grupo):
        ids = {k: str(lugar[k + '_id']) for k in NIVELES[:3] if lugar.get(k + '_id')}
        if len(ids) < 3 and (not filtro or nivel not in ids):
            sin_lugar += 1
        if filtro and ids.get(nivel) != filtro:
            continue
        if j:
            ids['cuadrilla'] = j.cuadrilla_id
        for k, clave in ids.items():
            activos[k].add(clave)
        clave = ids.get(inferior)
        if clave:
            nombre = nombres[clave].nombre if clave in nombres else lugar.get(inferior)
            etiquetas[clave] = nombre or inferior.capitalize() + ' · ' + str(clave)[-6:]
        else:
            etiquetas[clave] = 'Sin cuadrilla' if inferior == 'cuadrilla' else 'Sin ubicación histórica'
        bloque = grupos[clave]
        if bin_grupo:
            bines += 1
            bloque['bines'] += 1
        else:
            entregas += 1
            if f.get('trabajador_qr'):
                personas.add(str(f['trabajador_qr']))
            else:
                sin_persona += 1
            unidad = f['unidad']
            if unidad not in ('CAPACHO', 'CAJA', 'KG', 'BIN'):
                incompleto = True
                continue
            n = Decimal(str(f['cantidad']))
            series[unidad][j.fecha if j else f['fecha']] += n
            bloque[unidad] += n
        if colectivo and not contraparte:
            incompleto = True
        valor = importe_registrado(f, bool(colectivo), bin_grupo, j and j.cerrada_en, contraparte)
        if valor:
            importes[valor[0]] += valor[1]
        elif bool(colectivo) == bin_grupo:
            incompleto = True
    doc['hay_produccion'] = bool(entregas or bines)
    doc['extras'].extend([('Participantes únicos', str(len(personas))), ('Bines completados', str(bines))])
    doc['indicadores'] = [('Entregas', str(entregas))] + [
        (k, moneda_cl(importes[k]) if k in importes else '—') for k in ('Confirmadas', 'Provisionales')]
    doc['contexto'].append(f'Participantes únicos · {len(personas)}   /   Bines completados · {bines}')
    doc['contexto'].append('Actividad identificada · ' + '   /   '.join(
        f'{k} {len(activos[n])}' for n, k in zip(NIVELES, ('Predios', 'Huertos', 'Cuarteles', 'Cuadrillas'))))
    if solo_grupo:
        _complementos(doc, objeto, inicio, fin, {j.fecha: j for j in jornadas.values()})
        doc['contexto'].append(f'Jornadas cerradas · {sum(bool(j.cerrada_en) for j in jornadas.values())} de {len(jornadas)}')
    elif filtro:
        doc['contexto'].append('Asistencia disponible por cuadrilla. Las marcas no guardan ubicación.')
    else:
        marcas = Counter(Asistencia.objects.filter(fecha__range=(inicio, fin)).values_list('estado', flat=True))
        doc['extras'].extend((v, str(marcas[k])) for k, v in ESTADOS.items())
        doc['contexto'].append('Asistencia registrada · ' + ' / '.join(f'{v} {marcas[k]}' for k, v in ESTADOS.items()))
    if not entregas and not bines:
        doc['notas'].append(('Sin producción', 'No se encontraron operaciones con los criterios seleccionados.'))
    _diario(doc, series)
    if grupos and not solo_grupo:
        orden = sorted(grupos, key=lambda k: (etiquetas[k], str(k)))
        if len(orden) > 6:
            resto = orden[5:]
            grupos['otros'] = Counter()
            for k in resto:
                grupos['otros'].update(grupos[k])
            etiquetas['otros'] = f'Otros ({len(resto)})'
            orden = orden[:5] + ['otros']
        def fila(k):
            texto = ' / '.join(_cantidad(grupos[k][u], u) for u in sorted(series) if u in grupos[k])
            return etiquetas[k], texto or '—', str(grupos[k]['bines'])
        doc['tablas'].append(('Distribución por ' + inferior, (inferior.capitalize(), 'Producción', 'Bines completados'),
                              (34, 43, 23), [fila(k) for k in orden], (2,)))
    if sin_lugar:
        texto = 'excluidas del filtro por falta de ubicación' if filtro else 'incluidas con ubicación incompleta'
        doc['notas'].append(('Sin ubicación histórica', f'{sin_lugar} operaciones {texto}.'))
    if incompleto or sin_persona:
        doc['notas'].append(('Información parcial', 'Solo se totalizan unidades, personas e importes verificables.'))
    doc['notas'].append(('Ganancias calculadas', 'Las individuales se confirman por entrega. El reparto colectivo es provisional hasta el cierre. Las ganancias no acreditan pago efectivo.'))
