"""Lecturas autorizadas y preparación de datos para documentos privados."""
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal

from django import forms
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404
from django.utils import timezone
from .presentacion_jornada import cronologia, descripcion, ubicacion
from django.utils.dateparse import parse_datetime

from . import asistencia, estadisticas, observaciones, reportes_jornada, trazabilidad
from .integridad import obtener_geografico
from .models import (Predio, Huerto, Cuartel, Asistencia, Cuadrilla, JornadaCuadrilla, ObservacionJornada,
                     ReporteJornada, TrazabilidadCosecha)
from .panel_jefe import cuadrillas_del_jefe
from .permisos import es_administrador_lectura, es_jefe_cuadrilla, es_planillera
from .qr_views import temporero
from .responsables import nombres_cuentas
from .services import identificador_offline
from .servicios_cuadrillas import (cargar_operaciones_jornadas, cuadrillas_asignadas,
                                   resumen_jornada, trabajadores_de_aportes)
from .templatetags.presentacion import cantidad_cl, moneda_cl, unidad_cosecha

ADMIN = 'Administración'
JEFE = 'Jefe de cuadrilla'
PLANILLA = 'Planillera/o'
PERSONAL = 'Temporero/a'
ESTADOS = dict(Asistencia.ESTADOS)


def activos():
    return reportes_jornada.habilitados() and getattr(settings, 'REPORTES_PDF_ACTIVOS', False) is True


def panel_activo():
    return getattr(settings, 'PANEL_REPORTES_ACTIVO', False) is True and activos()


def rol_documento(usuario):
    if es_administrador_lectura(usuario):
        rol = ADMIN
    elif es_planillera(usuario):
        rol = PLANILLA
    elif es_jefe_cuadrilla(usuario):
        rol = JEFE
    elif temporero(usuario):
        rol = PERSONAL
    else:
        raise PermissionDenied
    return rol


def autorizar(usuario, params, *, historico=None):
    rol = rol_documento(usuario)
    if historico:
        if params:
            raise ValidationError('El documento de cierre no admite filtros.')
        if not reportes_jornada.puede_consultar(usuario, historico):
            raise PermissionDenied
        reportes_jornada.datos_reporte(historico)
        j = historico.jornada
        return rol, j.cuadrilla, j.fecha, j.fecha
    permitidos = {'desde', 'hasta'}
    if 'modalidad' in params:
        permitidos.add('modalidad')
    modo = params.get('modalidad', 'resumido')
    if modo not in ('resumido', 'detallado'):
        raise ValidationError('Modalidad inválida.')
    geografia = {'predio': Predio, 'huerto': Huerto, 'cuartel': Cuartel}
    nivel = None
    if rol == ADMIN and modo == 'resumido':
        nivel = next((k for k in (*geografia, 'cuadrilla') if k in params), 'general')
        if nivel != 'general':
            permitidos.add(nivel)
    elif rol != PERSONAL:
        permitidos.add('cuadrilla')
    if set(params) != permitidos or any(len(params.getlist(k)) != 1 for k in params):
        raise ValidationError('Filtros inválidos.')
    campo = forms.DateField(input_formats=['%Y-%m-%d'])
    inicio, fin = campo.clean(params['desde']), campo.clean(params['hasta'])
    if inicio.year < 2 or not inicio <= fin <= timezone.localdate() or (fin - inicio).days >= 31:
        raise ValidationError('Selecciona de uno a 31 días hasta hoy.')
    if nivel == 'general':
        return rol, None, inicio, fin
    if nivel in geografia:
        return rol, obtener_geografico(geografia[nivel], params[nivel]), inicio, fin
    grupo = None
    if rol != PERSONAL:
        clave = forms.UUIDField().clean(params['cuadrilla'])
        alcance = Cuadrilla.objects.all()
        if rol == JEFE:
            alcance = cuadrillas_del_jefe(usuario)
        elif rol == PLANILLA:
            alcance = cuadrillas_asignadas(usuario)
        grupo = get_object_or_404(alcance, pk=clave)
    return rol, grupo, inicio, fin


def importe_registrado(fila, colectivo, bin_grupo, cerrado, contraparte=True):
    # Contar la fuente del importe una sola vez, nunca sumar también su reparto.
    if colectivo != bin_grupo or (colectivo and not contraparte) or fila['tarifa'] is None:
        return None
    estado = 'Provisionales' if colectivo and not cerrado else 'Confirmadas'
    return estado, Decimal(str(fila['tarifa'])) * (1 if bin_grupo else Decimal(str(fila['cantidad'])))


def _cantidad(n, unidad):
    return f'{cantidad_cl(n)} {unidad_cosecha(unidad, n)}'


def _hora(valor):
    if isinstance(valor, str):
        valor = parse_datetime(valor)
    return timezone.localtime(valor).strftime('%H:%M') if valor and timezone.is_aware(valor) else 'Sin hora'


def _lugar(datos):
    return ' / '.join(datos.get(k) or 'Sin información' for k in ('predio', 'huerto', 'cuartel')) if datos else 'Sin ubicación histórica'


def _diario(doc, cantidades):
    filas = []
    doc['hay_produccion'] |= bool(cantidades)
    for unidad, valores in sorted(cantidades.items()):
        doc['extras'].append((unidad_cosecha(unidad, 2).capitalize(), cantidad_cl(sum(valores.values()))))
        serie = sorted(valores.items())
        acumulado = Decimal(0)
        if doc['rol'] == PLANILLA or (doc['modalidad'] == 'detallado' and doc['rol'] != PERSONAL):
            for dia, n in serie:
                acumulado += n
                filas.append((dia.strftime('%d/%m'), unidad_cosecha(unidad, 2).capitalize(),
                              cantidad_cl(n), cantidad_cl(acumulado)))
        doc['graficos'].append((unidad_cosecha(unidad, 2).capitalize() + ' por día con registro',
                                 [(d.strftime('%d/%m'), n) for d, n in serie]))
    if doc['rol'] == PERSONAL:
        if cantidades:
            doc['contexto'].append('Producción acumulada · ' + ' / '.join(
                _cantidad(sum(v.values()), u) for u, v in sorted(cantidades.items())))
        return
    if doc['modalidad'] == 'resumido':
        doc['contexto'].append('Producción · ' + ' / '.join(
            _cantidad(sum(v.values()), u) for u, v in sorted(cantidades.items())) if cantidades else 'Sin producción por unidad')
        if doc['rol'] != PLANILLA:
            return
    doc['tablas'].insert(0, ('Producción registrada', ('Día', 'Unidad', 'Cantidad', 'Acumulado'),
                             (16, 30, 25, 29), filas, (2, 3)))


def _personal(doc, persona, inicio, fin):
    grupos = {}
    datos = estadisticas.produccion('personal', persona, inicio, fin, incluir_tarifa=True,
                                     incluir_ubicacion=False, grupos_leidos=grupos)
    detalle = doc['modalidad'] == 'detallado'
    marcas = defaultdict(list)
    for marca in estadisticas.marcas(persona, inicio, fin, timezone.localdate(), grupos_leidos=grupos):
        marcas[marca['fecha']].append(ESTADOS[marca['estado']] + ' · ' + marca['grupo'])
    cantidades, aportes = defaultdict(Counter), defaultdict(list)
    individuales, asistencia_dias = [], []
    tarifas = defaultdict(Decimal)
    for fila in sorted(datos['filas'], key=lambda f: (f['fecha'], f['hora'] or '')):
        dia, unidad = fila['fecha'], fila['unidad']
        n = Decimal(fila['cantidad'])
        cantidades[unidad][dia] += n
        if fila['modo'] == 'Colectivo':
            aportes[fila['jornada']].append(fila)
        else:
            tarifas[unidad, fila['tarifa']] += n
            if detalle:
                individuales.append((dia.strftime('%d/%m') + '  ' + (fila['hora'] or 'Sin hora'),
                                     _cantidad(n, unidad), fila['modo'], moneda_cl(fila['tarifa']), moneda_cl(fila['monto'])))
    totales, asistencia = Counter(), Counter()
    for i in range((fin - inicio).days + 1):
        dia = inicio + timedelta(days=i)
        g = datos['ganancias'].get(dia.isoformat(), {})
        for clave in ('confirmada', 'provisional'):
            if g.get(clave) is not None:
                totales[clave] += Decimal(g[clave])
        estados = {m.split(' · ')[0] for m in marcas[dia]}
        asistencia['Discrepancia' if len(estados) > 1 else next(iter(estados), 'Sin registro')] += 1
        if detalle:
            produccion = ', '.join(_cantidad(v[dia], u) for u, v in cantidades.items() if dia in v)
            if g.get('parcial'):
                produccion += ' · Información incompleta'
            asistencia_dias.append((dia.strftime('%d/%m'), '\n'.join(marcas[dia]) or 'Sin registro',
                                    produccion or 'Sin producción'))
    doc['extras'].extend((k, str(v)) for k, v in asistencia.items())
    doc['indicadores'] = [('Entregas', str(len(datos['filas']))),
                          ('Ganancias confirmadas', moneda_cl(totales['confirmada']) if 'confirmada' in totales else '—'),
                          ('Provisionales', moneda_cl(totales['provisional']) if 'provisional' in totales else '—')]
    if detalle:
        doc['tablas'].extend([
            ('Mi asistencia y producción', ('Día', 'Asistencia', 'Producción'), (13, 47, 40), asistencia_dias, ()),
            ('Mis entregas individuales', ('Día y hora', 'Cantidad', 'Modalidad', 'Tarifa', 'Importe propio'),
             (20, 21, 21, 17, 21), individuales, (3, 4))])
    else:
        doc['contexto'].append('Asistencia por día · ' + ' / '.join(f'{k} {v}' for k, v in asistencia.items()))
        doc['tablas'].append(('Tarifas individuales aplicadas', ('Producción', 'Por unidad'), (60, 40),
                              [(_cantidad(n, u), moneda_cl(t)) for (u, t), n in tarifas.items()], (1,)))
    participaciones, listado = [], []
    for filas in aportes.values():
        f = next(r for r in filas if r['participacion'])
        n = len(filas)
        porcentaje = (cantidad_cl(round(Decimal(n * 100) / f['base'], 2)) + ' %'
                      if f['base'] and n <= f['base'] and f['reparto'] is not None else 'Sin base')
        etiqueta = f['fecha'].strftime('%d/%m') + ' · ' + (f['grupo'] or 'Sin nombre')
        participaciones.append((etiqueta, _cantidad(n, 'CAPACHO'), porcentaje,
                                'Confirmada' if f['cerrado'] else 'Provisional', moneda_cl(f['reparto'])))
        if detalle:
            listado.extend((etiqueta, r['hora'] or 'Sin hora', _cantidad(r['cantidad'], r['unidad'])) for r in filas)
    doc['tablas'].extend([
        ('Mi participación por jornada', ('Día y cuadrilla', 'Mis aportes', 'Mi parte', 'Estado', 'Mi ganancia'),
         (28, 20, 14, 19, 19), participaciones, (2, 4)),
        ('Mis aportes al grupo', ('Día y cuadrilla', 'Hora', 'Cantidad'), (50, 20, 30), listado, (2,))])
    if not datos['filas']:
        doc['notas'].append(('Sin entregas con detalle', 'La falta de producción no indica inasistencia.'))
    if any(g['parcial'] for g in datos['ganancias'].values()):
        doc['notas'].append(('Información parcial', 'Los totales incluyen solo importes conocidos.'))
    doc['contexto'].append('Las ganancias registradas no acreditan el pago efectivo.')
    _diario(doc, cantidades)


def _jornadas(grupo, inicio, fin, detalle):
    jornadas = list(JornadaCuadrilla.objects.filter(cuadrilla=grupo, fecha__range=(inicio, fin)).order_by('fecha'))
    informes = ReporteJornada.objects.in_bulk([j.pk for j in jornadas if j.cerrada_en])
    ids = [j.pk for j in jornadas if j.pk not in informes]
    registros, bines, personas = cargar_operaciones_jornadas(ids, con_personas=detalle)
    autores, lugares = {}, {}
    cerradas = {}
    for j in jornadas:
        if j.pk in informes:
            informes[j.pk].jornada = j
            cerradas[j.pk] = reportes_jornada.datos_reporte(informes[j.pk])
    # Las instantáneas no incluyen el lugar de cada aporte. Consultar en lote
    # las trazas confirmadas, sin escribir sobre el documento sellado.
    claves = [r.entrega_uuid for grupo_filas in registros.values() for r in grupo_filas]
    claves.extend(f['uuid'] for datos in cerradas.values() for f in datos['entregas'])
    if claves and trazabilidad.habilitada():
        for k, v, lugar in TrazabilidadCosecha.objects.filter(
            entrega_uuid__in=claves, estado='CONFIRMADO'
        ).values_list('entrega_uuid', 'planillera_identificador', 'ubicacion_historica'):
            autores[str(k)] = v
            lugares[str(k)] = lugar
    for j in jornadas:
        if j.pk in cerradas:
            datos = cerradas[j.pk]
            entregas = [dict(f, ubicacion=reportes_jornada.lugar_captura(f, autores, lugares))
                        for f in datos['entregas']]
            yield j, dict(datos, entregas=entregas)
            continue
        if not detalle:
            yield j, dict(modalidad=j.modalidad_pago,
                          entregas=(dict(unidad=r.unidad_aplicada, cantidad=r.cantidad,
                                         ubicacion=lugares.get(str(r.entrega_uuid)),
                                         planillera_id=autores.get(str(r.entrega_uuid))) for r in registros[j.pk]),
                          bines=(dict(ubicacion=b.ubicacion_historica, planillera_id=b.planillera_id) for b in bines[j.pk]))
            continue
        resumen = resumen_jornada(j, lote=(bines[j.pk], registros[j.pk], personas))
        yield j, dict(entregas=[dict(uuid=f['uuid'], ubicacion=lugares.get(f['uuid']), nombre=f['nombre'], cantidad=f['cantidad'], unidad=f['unidad'],
                     tarifa=f['tarifa'], capturada_en=f['hora'], planillera_id=autores.get(f['uuid']))
                     for f in resumen['registros']],
                     bines=[dict(uuid=str(b.pk), ubicacion=b.ubicacion_historica, registrada_en=b.registrada_en,
                                 tarifa=b.tarifa_aplicada, planillera_id=b.planillera_id) for b in bines[j.pk]],
                     reparto=[dict(f, trabajador_qr=str(personas[f['trabajador_id']].qr_uuid))
                              for f in resumen['reparto']], modalidad=j.modalidad_pago,
                     total=resumen['total'] if resumen['colectiva'] else resumen['total_individual'],
                     pendientes_tarifa=resumen['pendientes_tarifa'])


def _complementos(doc, grupo, inicio, fin, jornadas):
    hoy = timezone.localdate()
    filas = []
    marcas = list(Asistencia.objects.filter(cuadrilla=grupo, fecha__range=(inicio, fin)).order_by('fecha'))
    detalle = doc['modalidad'] == 'detallado'
    conteo = Counter(ESTADOS[m.estado] for m in marcas if m.fecha != hoy)
    if detalle:
        personas = trabajadores_de_aportes({m.trabajador_id for m in marcas})
        for m in marcas:
            if m.fecha != hoy:
                persona = personas.get(m.trabajador_id)
                nombre = persona.usuario.get_full_name() if persona else ''
                filas.append((m.fecha.strftime('%d/%m'), nombre or 'Sin nombre', ESTADOS[m.estado]))
    if fin == hoy:
        actuales = asistencia.lista(grupo, hoy, hoy, jornadas.get(hoy))
        conteo.update(ESTADOS[f['estado']] for f in actuales['filas'])
        if detalle:
            filas.extend((hoy.strftime('%d/%m'), f['nombre'], ESTADOS[f['estado']]) for f in actuales['filas'])
    if conteo:
        doc['extras'].extend((k, str(conteo[k])) for k in ESTADOS.values())
        if doc['rol'] == JEFE:
            entregas, bines = [n for _, n in doc['indicadores'][:2]]
            doc['indicadores'] = [(estado, str(conteo[estado])) for estado in ('Presente', 'Ausente', 'Pendiente')]
            doc['contexto'].append(f'Producción · Entregas {entregas}   /   Bines {bines}')
        if detalle:
            titulo = 'Asistencia por integrante' if doc['rol'] == JEFE else 'Asistencia · ' + '  /  '.join(f'{k} {conteo[k]}' for k in ESTADOS.values())
            doc['tablas'].append((titulo, ('Día', 'Integrante', 'Estado'), (15, 60, 25), filas, ()))
        elif doc['rol'] == ADMIN:
            doc['contexto'].append('Asistencia · ' + ' / '.join(f'{v} {conteo[v]}' for v in ESTADOS.values()))
    else:
        doc['notas'].append(('Asistencia', 'Sin marcaciones disponibles para el periodo.'))
    if not observaciones.activas():
        return
    # Dos últimas revisiones por día bastan para distinguir sello y retirada.
    ultimas = defaultdict(list)
    for nota in ObservacionJornada.objects.filter(cuadrilla=grupo, fecha__range=(inicio, fin)).order_by('fecha', '-version'):
        if len(ultimas[nota.fecha]) < 2:
            ultimas[nota.fecha].append(nota)
    notas = []
    for dia, versiones in ultimas.items():
        j = jornadas.get(dia)
        nota = versiones[0]
        if j and j.cerrada_en:
            if nota.cierre != j.pk or len(versiones) < 2 or versiones[1].version != nota.version - 1:
                continue
            nota = versiones[1]
        if nota.texto and not nota.cierre:
            notas.append((f'Observación del jefe · {dia:%d/%m}', nota.texto + '\n' +
                                 (nota.nombre or 'Nombre no registrado') + ' · ' + _hora(nota.momento)))


    if doc['modalidad'] == 'resumido' and len(notas) > 1:
        doc['notas'].append(('Observaciones del jefe', f'{len(notas)} jornadas con observaciones. Consulta el informe detallado para leerlas.'))
    else:
        doc['notas'].extend(notas)


def _autor(clave):
    return 'Cuenta ' + str(clave)[-8:] if clave is not None else 'Sin autor histórico'


def _grupo(doc, usuario, grupo, inicio, fin):
    detalle = doc['modalidad'] == 'detallado'
    n_entregas = n_bines = 0
    por_dia = Counter()
    planilla = doc['rol'] == PLANILLA
    admin = doc['rol'] == ADMIN
    propio = str(identificador_offline(usuario.pk))
    entregas, bines, resultados, jornadas, estados = [], [], [], {}, []
    cantidades, importes = defaultdict(Counter), Counter()
    distribucion = defaultdict(Counter)
    nombres = {}
    parcial = False
    hay_individual = False
    for j, datos in _jornadas(grupo, inicio, fin, detalle):
        hay_individual |= datos['modalidad'] == 'INDIVIDUAL'
        dia = j.fecha.strftime('%d/%m')
        jornadas[j.fecha] = j
        colectivo = datos['modalidad'] == 'COLECTIVO_BIN'
        estado = 'Cerrada' if j.cerrada_en else 'Provisional' if colectivo else 'Abierta'
        lugares = set()
        nombre = datos.get('cuadrilla', {}).get('nombre', '')
        if planilla and j.cerrada_en and j.cerrada_por_id != usuario.pk:
            datos = dict(datos, entregas=list(datos['entregas']), bines=list(datos['bines']))
        if planilla and j.cerrada_en and j.cerrada_por_id != usuario.pk and not any(
                str(f.get('planillera_id')) == propio for filas in (datos['entregas'], datos['bines']) for f in filas):
            continue
        cierre = (datos.get('responsable') or _autor(j.cerrada_por_id)) if j.cerrada_en else '—'
        if j.cerrada_en:
            cierre += ' · ' + datos.get('rol_cierre', 'Planillera/o' if datos.get('responsable_id') else 'Rol no acreditado') + ' · ' + timezone.localtime(j.cerrada_en).strftime('%H:%M:%S')
        filas = datos['entregas']
        for f in cronologia(filas, 'capturada_en') if detalle else filas:
            if planilla and str(f.get('planillera_id')) != propio:
                continue
            lugares.add(ubicacion(f.get('ubicacion')))
            unidad = f['unidad']
            if unidad in ('CAPACHO', 'KG', 'CAJA', 'BIN'):
                cantidades[unidad][j.fecha] += Decimal(str(f['cantidad']))
            n_entregas += 1
            if not detalle:
                continue
            fila = [dia + '  ' + _hora(f.get('capturada_en')), f['nombre'], _cantidad(f['cantidad'], unidad)]
            if admin:
                fila += ['Aporte' if colectivo else moneda_cl(f['tarifa']), f.get('planillera_id')]
            elif not planilla:
                fila.append(f.get('planillera_id'))
            entregas.append(fila)
        filas = datos['bines']
        for b in cronologia(filas, 'registrada_en') if detalle else filas:
            if planilla and str(b.get('planillera_id')) != propio:
                continue
            lugares.add(ubicacion(b.get('ubicacion')))
            n_bines += 1
            por_dia[dia] += 1
            if not detalle:
                continue
            fila = [dia + '  ' + _hora(b['registrada_en']), _lugar(b.get('ubicacion'))]
            if admin:
                fila += [moneda_cl(b['tarifa']) if colectivo else 'Operativo', b.get('planillera_id')]
            elif not planilla:
                fila.append(b.get('planillera_id'))
            bines.append(fila)
        lugar = descripcion(lugares, datos.get('ubicacion_al_cierre') if j.cerrada_en else None)
        estados.append((dia, estado, (nombre + ' · ' if nombre else '') + lugar, cierre))
        if admin:
            incompleto = bool(datos['pendientes_tarifa'] or (colectivo and (not datos['bines'] or not datos['entregas'])))
            parcial |= incompleto
            for fuente in datos['bines'] if colectivo else datos['entregas']:
                valor = importe_registrado(fuente, colectivo, colectivo, j.cerrada_en, bool(datos['entregas']))
                if valor:
                    importes[valor[0]] += valor[1]
            for f in datos['reparto']:
                persona = f.get('trabajador_qr') or f.get('trabajador_id')
                nombres[persona] = f['nombre']
                for u in f['unidades']:
                    if u['unidad'] in ('CAPACHO', 'KG', 'CAJA', 'BIN'):
                        distribucion[u['unidad']][persona] += Decimal(str(u['cantidad']))
                resultados.append((dia, f['nombre'], 'Reparto' if colectivo else 'Individual',
                                   estado, 'Por confirmar' if f['pendientes_tarifa'] or
                                   (colectivo and incompleto) else moneda_cl(f['monto'])))
    doc['indicadores'] = [('Entregas', str(n_entregas)), ('Bines completados', str(n_bines)),
                          ('Jornadas', str(len(estados)))]
    doc['hay_produccion'] = bool(n_entregas or n_bines)
    doc['extras'].extend(doc['indicadores'][:2])
    if admin:
        doc['extras'].append(('Participantes únicos', str(len(nombres))))
        if len(estados) == 1:
            for unidad, totales in distribucion.items():
                etiquetas = [nombres[k] for k in totales]
                if 2 <= len(totales) <= 5 and len(set(etiquetas)) == len(etiquetas) and max(map(len, etiquetas)) <= 16:
                    doc['graficos'].append((unidad_cosecha(unidad, 2).capitalize() + ' por participante',
                                             [(nombres[k], v) for k, v in totales.most_common()]))
        doc['contexto'].append(f'Bines completados · {n_bines}')
        if hay_individual:
            doc['contexto'].append('Las ganancias individuales se confirman por entrega, incluso con la jornada abierta.')
        doc['indicadores'][1:] = [(k, moneda_cl(importes[k]) if k in importes else '—')
                                  for k in ('Confirmadas', 'Provisionales')]
        doc['tablas'].append(('Resultados por participante', ('Día', 'Participante', 'Tipo', 'Jornada', 'Importe'),
                              (11, 35, 16, 19, 19), resultados, (4,)))
        doc['notas'].append(('Importes en pesos chilenos', 'Las ganancias calculadas no acreditan el pago efectivo.'
                             + (' Se incluyen solo los importes conocidos.' if parcial else '')))
    if planilla:
        doc['notas'].append(('Alcance del informe', 'Solo se cuentan tus registros recibidos por el servidor con autoría comprobada. Se excluyen los pendientes de sincronización.'))
    else:
        _complementos(doc, grupo, inicio, fin, jornadas)
    if len(estados) == 1:
        dia, estado, lugar, cierre = estados[0]
        doc['contexto'].append(f'{dia} · {estado}' + (f' · Cerró {cierre}' if cierre != '—' else ''))
        doc['contexto'].append(lugar)
    elif not detalle:
        doc['contexto'].append(f'Jornadas cerradas · {sum(e[1] == "Cerrada" for e in estados)} de {len(estados)}')
    else:
        doc['tablas'].append(('Jornadas', ('Día', 'Estado', 'Ubicación histórica', 'Cerró'), (11, 18, 45, 26), estados, ()))
    if detalle and not planilla:
        cuentas = nombres_cuentas(fila[-1] for filas in (entregas, bines) for fila in filas)
        repetidos = Counter(cuentas.values())
        for filas in (entregas, bines):
            for fila in filas:
                clave = fila[-1]
                persona = cuentas.get(str(clave))
                fila[-1] = _autor(clave) if admin else 'Sin nombre acreditado'
                if persona:
                    sufijo = ' · ' + str(clave)[-8:] if admin and repetidos[persona] > 1 else ''
                    fila[-1] = f'{persona} · {PLANILLA}{sufijo}'
    extra = ['Tarifa', 'Registró'] if admin else ([] if planilla else ['Registró'])
    doc['tablas'].extend([
        ('Detalle de entregas', ['Día y hora', 'Trabajador', 'Cantidad'] + extra,
         [19, 26, 19, 15, 21] if admin else ([24, 49, 27] if planilla else [19, 31, 20, 30]), entregas, (2, 3) if admin else (2,)),
        ('Bines completados', ['Día y hora', 'Ubicación de captura'] + extra,
         [19, 43, 16, 22] if admin else ([25, 75] if planilla else [20, 50, 30]), bines, (2,) if admin else ())])
    if not detalle and por_dia:
        doc['tablas'].append(('Bines por jornada', ('Día', 'Completados'), (50, 50), list(por_dia.items()), (1,)))
    if not n_entregas and not n_bines:
        doc['notas'].insert(0, ('Sin producción registrada', 'No hay entregas ni bines verificables dentro de esta consulta.'))
    _diario(doc, cantidades)


def preparar(usuario, rol, grupo, inicio, fin, *, modalidad='resumido'):
    titulos = {ADMIN: 'Producción y resultados', PLANILLA: 'Entregas que registré',
               JEFE: 'Asistencia y producción', PERSONAL: 'Mi cosecha y ganancias'}
    contexto = []
    if grupo:
        contexto.append(grupo._meta.model_name.capitalize() + ' · ' + grupo.nombre)
    elif rol == ADMIN:
        contexto.append('Todos los predios')
    contexto.append('Emitido por ' + (usuario.get_full_name() or rol))
    doc = dict(extras=[], hay_produccion=False, rol=rol, modalidad=modalidad, titulo=titulos[rol], contexto=contexto, graficos=[], tablas=[], notas=[],
               periodo=f'{inicio:%d/%m/%Y} al {fin:%d/%m/%Y}',
               emision=timezone.localtime().strftime('%d/%m/%Y %H:%M'))
    if rol == ADMIN and modalidad == 'resumido':
        from .consolidado import resumir
        resumir(doc, grupo, inicio, fin)
    elif rol == PERSONAL:
        _personal(doc, usuario.trabajador, inicio, fin)
    else:
        _grupo(doc, usuario, grupo, inicio, fin)
    return doc
