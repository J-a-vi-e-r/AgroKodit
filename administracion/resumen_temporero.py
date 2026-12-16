"""Producción y ganancias del panel, calculadas sin modificar las entregas."""
from collections import defaultdict
from calendar import Calendar, monthrange
from datetime import date, datetime, time, timedelta, timezone as zona_utc
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone

from .models import Huerto, JornadaCuadrilla, RegistroCosecha
from .servicios_cuadrillas import cargar_operaciones_jornadas, resumen_jornada


def consulta_entregas(trabajador_id, desde, hasta, jornadas):
    return RegistroCosecha.objects.filter(trabajador_id=trabajador_id).filter(
        filtro_fechas(desde, hasta, jornadas))


def filtro_fechas(desde, hasta, jornadas):
    # El margen UTC cubre los extremos del día local sin suponer un desfase fijo
    # ni crear medianoches inexistentes durante cambios de horario de verano.
    limite_inferior = datetime.combine(desde - timedelta(days=1), time.min, tzinfo=zona_utc.utc)
    limite_superior = datetime.combine(hasta + timedelta(days=2), time.min, tzinfo=zona_utc.utc)
    return (
        Q(registrada_en__gte=limite_inferior, registrada_en__lt=limite_superior)
        | Q(registrada_en__isnull=True, fecha__gte=desde, fecha__lte=hasta)
        | Q(jornada_cuadrilla_id__in=jornadas)
    )


def fecha_entrega(registro, jornada):
    if jornada is not None:
        # El reparto pertenece a la fecha de su jornada, aun después de reasignaciones.
        return jornada.fecha
    if registro.registrada_en is not None:
        momento = registro.registrada_en
        if timezone.is_naive(momento):
            momento = timezone.make_aware(momento, zona_utc.utc)
        return timezone.localdate(momento)
    # No inventar horas históricas: conservar la fecha conocida como respaldo.
    return registro.fecha


def entregas_periodo(trabajador, desde, hasta, solo_fechas=False):
    """Consultas por intervalo, sin descargar jornadas de toda la historia."""
    # Solo identificadores del intervalo; no datos de integrantes de otras jornadas.
    vigentes = list(JornadaCuadrilla.objects.filter(fecha__gte=desde, fecha__lte=hasta)
                    .values_list('pk', flat=True))
    consulta = consulta_entregas(trabajador.pk, desde, hasta, vigentes)
    if solo_fechas:
        consulta = consulta.only('fecha', 'registrada_en', 'jornada_cuadrilla_id')
    return con_jornadas(consulta)


def con_jornadas(consulta):
    # La relación es opcional. Conservar también las entregas sin jornada
    # y la fecha de la jornada aunque quede fuera del intervalo de captura.
    registros = list(consulta.select_related('jornada_cuadrilla'))
    return registros, {r.jornada_cuadrilla_id: r.jornada_cuadrilla for r in registros
                       if r.jornada_cuadrilla is not None}


def calendario_trabajador(trabajador, mes, seleccionada, hoy, *, entregas=None):
    """Indicadores derivados de cosechas propias; nunca son asistencia formal."""
    ultimo = date(mes.year, mes.month, monthrange(mes.year, mes.month)[1])
    if entregas is None:
        entregas = entregas_periodo(trabajador, mes, ultimo, solo_fechas=True)
    registros, jornadas = entregas
    actividad = set()
    for registro in registros:
        fecha = fecha_entrega(registro, jornadas.get(registro.jornada_cuadrilla_id))
        if fecha is not None and mes <= fecha <= ultimo:
            actividad.add(fecha)
    meses = ('Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio',
             'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre')
    semanas = []
    distribucion = Calendar(firstweekday=0).monthdayscalendar(mes.year, mes.month)
    # Seis filas mantienen el tamaño del calendario al navegar entre meses.
    distribucion += [[0] * 7 for _ in range(6 - len(distribucion))]
    for semana in distribucion:
        celdas = []
        for numero in semana:
            if not numero:
                celdas.append(None)
                continue
            fecha = date(mes.year, mes.month, numero)
            etiquetas = [f'{numero} de {meses[mes.month - 1].lower()} de {mes.year}']
            if fecha == hoy:
                etiquetas.append('Hoy')
            if fecha == seleccionada:
                etiquetas.append('Seleccionado')
            if fecha in actividad:
                etiquetas.append('Con cosecha')
            if fecha > hoy:
                etiquetas.append('Fecha futura, no disponible')
            celdas.append({'fecha': fecha, 'numero': numero, 'hoy': fecha == hoy,
                          'seleccionado': fecha == seleccionada, 'actividad': fecha in actividad,
                          'futuro': fecha > hoy, 'etiqueta': '. '.join(etiquetas)})
        semanas.append(celdas)
    anterior = mes - timedelta(days=1) if mes > date(2, 1, 1) else None
    siguiente = ultimo + timedelta(days=1)
    return {'mes': mes, 'titulo': f'{meses[mes.month - 1]} {mes.year}', 'semanas': semanas,
            'anterior': anterior, 'siguiente': siguiente if siguiente <= hoy else None,
            'dias_actividad': actividad,
            'semanas_vacias': [n for n, semana in enumerate(semanas) if not any(semana)]}


def historial_diario(trabajador, fecha):
    """Consulta propia: entregas y una sola participación por jornada colectiva."""
    return historial_periodo(trabajador, fecha, fecha)[fecha]


def historial_periodo(trabajador, desde, hasta, *, entregas=None):
    """Una obtención por intervalo; el cálculo de cada día conserva sus reglas."""
    registros, jornadas = entregas if entregas is not None else entregas_periodo(trabajador, desde, hasta)
    por_fecha = defaultdict(list)
    colectivas = set()
    for registro in registros:
        jornada = jornadas.get(registro.jornada_cuadrilla_id)
        fecha = fecha_entrega(registro, jornada)
        if fecha is not None and desde <= fecha <= hasta:
            por_fecha[fecha].append(registro)
            if jornada is not None and jornada.modalidad_pago == 'COLECTIVO_BIN':
                colectivas.add(jornada.pk)
    # Los demás aportes solo intervienen en el reparto de las jornadas propias.
    aportes, bines, personas = cargar_operaciones_jornadas(list(colectivas), con_personas=True)
    lotes = {pk: (bines[pk], aportes[pk], personas) for pk in colectivas}
    return {desde + timedelta(days=n): _historial_preparado(
                trabajador, desde + timedelta(days=n), por_fecha[desde + timedelta(days=n)], jornadas, lotes)
            for n in range((hasta - desde).days + 1)}


def _historial_preparado(trabajador, fecha, registros, jornadas, lotes):
    produccion, detalles, colectivos = defaultdict(Decimal), [], {}
    confirmada, provisional = Decimal(0), Decimal(0)
    confirmada_conocida = provisional_conocida = False
    desconocidos = 0
    produccion_incompleta = False
    unidades_validas = dict(Huerto.UNIDADES_COSECHA)

    def numero(valor):
        try:
            resultado = Decimal(str(valor))
            return resultado if resultado.is_finite() and resultado >= 0 else None
        except (InvalidOperation, ValueError, TypeError):
            return None

    for registro in registros:
        jornada = jornadas.get(registro.jornada_cuadrilla_id)
        if fecha_entrega(registro, jornada) != fecha:
            continue
        cantidad = numero(registro.cantidad)
        if cantidad == 0:
            cantidad = None
        unidad = registro.unidad_aplicada
        tarifa = numero(registro.tarifa_aplicada)
        if cantidad is not None and unidad in unidades_validas:
            produccion[unidad] += cantidad
        else:
            # Dos unidades desconocidas podrían ser distintas: no sumarlas entre sí.
            produccion_incompleta = True
        hora = registro.registrada_en
        if hora is not None and timezone.is_naive(hora):
            hora = timezone.make_aware(hora, zona_utc.utc)
        fila = {'referencia': registro.entrega_uuid, 'hora': hora, 'cantidad': cantidad, 'unidad': unidad, 'tarifa': tarifa,
                'monto': None, 'estado': 'Por confirmar', 'colectiva': False}
        detalles.append(fila)
        if jornada is not None and jornada.modalidad_pago == 'COLECTIVO_BIN':
            fila['colectiva'] = True
            colectivos.setdefault(jornada.pk, {'jornada': jornada, 'filas': []})['filas'].append(fila)
        elif ((registro.jornada_cuadrilla_id is None or jornada is not None
               and jornada.modalidad_pago == 'INDIVIDUAL')
              and cantidad is not None and unidad in unidades_validas
              and tarifa is not None):
            fila.update(monto=cantidad * tarifa, estado='Confirmada')
            confirmada += fila['monto']
            confirmada_conocida = True
        else:
            desconocidos += 1

    sin_bines = 0
    repartos = []
    for grupo in colectivos.values():
        jornada = grupo['jornada']
        participacion = {'estado': 'Por confirmar', 'monto': None}
        try:
            # El servicio valida los aportes de la jornada y aplica su redondeo habitual.
            resumen = resumen_jornada(jornada, lote=lotes[jornada.pk])
            propias = [fila for fila in resumen['reparto'] if fila['trabajador_id'] == trabajador.pk]
            if propias and not resumen['cantidad_bines'] and not jornada.cerrada_en:
                sin_bines += 1
                participacion.update(esperando_bin=True, estado='A la espera de bin')
            if not resumen['cantidad_bines'] or not propias:
                raise ValidationError('Faltan datos del reparto.')
            monto = numero(propias[0]['monto'])
            if monto is None:
                raise ValidationError('El importe requiere revisión.')
            participacion.update(monto=monto, estado='Confirmada' if jornada.cerrada_en else 'Provisional')
            if jornada.cerrada_en:
                confirmada += monto
                confirmada_conocida = True
            else:
                provisional += monto
                provisional_conocida = True
        except (ValidationError, InvalidOperation, TypeError, ValueError, KeyError):
            desconocidos += 1
        for fila in grupo['filas']:
            fila['estado'] = participacion['estado']
        repartos.append(participacion)

    return {'fecha': fecha, 'entregas': sorted(detalles, key=lambda fila: (
                fila['hora'] is None, fila['hora'] or datetime.min.replace(tzinfo=zona_utc.utc))),
            'produccion': [{'unidad': u, 'cantidad': c} for u, c in sorted(produccion.items())],
            'produccion_incompleta': produccion_incompleta,
            'confirmada': confirmada if confirmada_conocida or not desconocidos else None,
            'provisional': provisional if provisional_conocida or not desconocidos else None,
            'repartos': repartos, 'desconocidos': desconocidos,
            'sin_bines': sin_bines, 'faltan_datos': desconocidos > sin_bines,
            'mostrar_provisional': any(not g['jornada'].cerrada_en for g in colectivos.values()),
            'parcial': bool(desconocidos and (confirmada_conocida or provisional_conocida)),
            'cantidad_entregas': len(detalles)}


def grafico_historial(periodo, seleccionada):
    """Presentación de importes existentes; ninguna regla de cálculo nueva."""
    from .templatetags.presentacion import moneda_cl
    dias = []
    for n in range(6, -1, -1):
        fecha = seleccionada - timedelta(days=n)
        resumen = periodo.get(fecha)
        dia = {'fecha': fecha, 'disponible': resumen is not None,
               'seleccionado': fecha == seleccionada, 'total': None, 'parcial': False,
               'importe': 'No disponible', 'estado': 'Fuera del intervalo disponible',
               'confirmada': None, 'provisional': None, 'actividad': False}
        if resumen is not None:
            dia.update(actividad=bool(resumen['cantidad_entregas']), parcial=resumen['parcial'])
            if dia['actividad']:
                conocidos = [resumen[k] for k in ('confirmada', 'provisional') if resumen[k] is not None]
                total = sum(conocidos, Decimal(0)) if conocidos else None
                partes = []
                if resumen['confirmada'] is not None:
                    partes.append('Confirmada: ' + moneda_cl(resumen['confirmada']))
                if resumen['mostrar_provisional'] and resumen['provisional'] is not None:
                    partes.append('Provisional: ' + moneda_cl(resumen['provisional']))
                if resumen['sin_bines']:
                    partes.append('A la espera de bin')
                if resumen['faltan_datos']:
                    partes.append('Importe parcial; hay valores por confirmar' if resumen['parcial'] else 'Por confirmar')
                dia.update(total=total, importe=moneda_cl(total), estado=' · '.join(partes),
                           confirmada=resumen['confirmada'], provisional=resumen['provisional'])
            else:
                dia.update(importe='Sin entregas registradas', estado='No indica una ausencia')
        dias.append(dia)
    maximo = max((d['total'] for d in dias if d['total'] is not None), default=None)
    escala = maximo if maximo else Decimal(1)
    for dia in dias:
        total = dia['total']
        dia['alto'] = format((total / escala * 100 if total is not None else Decimal(0)).quantize(Decimal('.01')), 'f')
        for componente in ('confirmada', 'provisional'):
            valor = dia[componente]
            proporcion = valor / total * 100 if total and valor is not None else Decimal(0)
            dia['alto_' + componente] = format(proporcion.quantize(Decimal('.01')), 'f')
    return {'dias': dias, 'desde': dias[0]['fecha'], 'hasta': seleccionada,
            'maximo': moneda_cl(maximo) if maximo is not None else '—',
            'base': '$0' if maximo is not None else '—'}


def resumen_trabajador(trabajador, hoy=None):
    hoy = hoy or timezone.localdate()
    lunes = hoy - timedelta(days=hoy.weekday())
    ids = set(RegistroCosecha.objects.filter(trabajador_id=trabajador.pk,
        jornada_cuadrilla__isnull=False).values_list('jornada_cuadrilla_id', flat=True))
    jornadas = {jornada.pk: jornada for jornada in JornadaCuadrilla.objects.filter(pk__in=list(ids))}
    vigentes = [clave for clave, jornada in jornadas.items() if lunes <= jornada.fecha <= hoy]
    registros = consulta_entregas(trabajador.pk, lunes, hoy, vigentes)
    periodos = {nombre: {'produccion': defaultdict(Decimal), 'aportes': defaultdict(Decimal),
                        'ganancia': Decimal(0), 'provisional': Decimal(0), 'pendientes': 0,
                        'colectiva_pendiente': False, 'sin_bines': False, 'con_bines': False, 'registros': 0} for nombre in ('hoy', 'semana')}
    colectivas = set()
    for registro in registros:
        jornada = jornadas.get(registro.jornada_cuadrilla_id)
        fecha = fecha_entrega(registro, jornada)
        if fecha is None or not lunes <= fecha <= hoy:
            continue
        nombres = ['semana'] + (['hoy'] if fecha == hoy else [])
        cantidad = Decimal(str(registro.cantidad))
        desconocida = registro.jornada_cuadrilla_id is not None and jornada is None
        colectiva = jornada is not None and jornada.modalidad_pago == 'COLECTIVO_BIN'
        for nombre in nombres:
            periodo = periodos[nombre]
            periodo['registros'] += 1
            if not cantidad.is_finite() or cantidad <= 0:
                periodo['pendientes'] += 1
                continue
            unidad = registro.unidad_aplicada or 'DESCONOCIDA'
            periodo['produccion'][unidad] += cantidad
            if colectiva:
                periodo['aportes'][unidad] += cantidad
            elif desconocida or registro.tarifa_aplicada is None or registro.tarifa_aplicada < 0:
                periodo['pendientes'] += 1
            else:
                periodo['ganancia'] += cantidad * Decimal(registro.tarifa_aplicada)
        if colectiva:
            colectivas.add(jornada.pk)
    for clave in colectivas:
        jornada = jornadas[clave]
        nombres = ['semana'] + (['hoy'] if jornada.fecha == hoy else [])
        try:
            reparto = resumen_jornada(jornada)
            monto = sum((Decimal(str(fila['monto'])) for fila in reparto['reparto']
                         if fila['trabajador_id'] == trabajador.pk), Decimal(0))
        except ValidationError:
            for nombre in nombres:
                periodos[nombre]['pendientes'] += 1
            continue
        # Cada jornada se agrega una sola vez; nunca sumar además el valor de sus bines.
        for nombre in nombres:
            if jornada.cerrada_en:
                periodos[nombre]['ganancia'] += monto
            else:
                periodos[nombre]['provisional'] += monto
                periodos[nombre]['colectiva_pendiente'] = True
                periodos[nombre]['con_bines' if reparto['cantidad_bines'] else 'sin_bines'] = True
    etiquetas = {codigo: etiqueta.lower() for codigo, etiqueta in Huerto.UNIDADES_COSECHA}
    resultado = {'fecha_resumen': hoy, 'inicio_semana': lunes, 'ganancia_cuadrilla': bool(ids)}
    for nombre, periodo in periodos.items():
        resultado['produccion_' + nombre] = [
            {'unidad': unidad, 'etiqueta': etiquetas.get(unidad, 'unidad histórica desconocida'),
             'cantidad': cantidad, 'cantidad_texto': format(cantidad.normalize(), 'f'),
             'aportes': periodo['aportes'][unidad], 'aportes_texto': format(periodo['aportes'][unidad].normalize(), 'f')}
            for unidad, cantidad in sorted(periodo['produccion'].items())]
        for campo in ('ganancia', 'provisional', 'pendientes', 'colectiva_pendiente', 'sin_bines', 'con_bines', 'registros'):
            resultado[campo + '_' + nombre] = periodo[campo]
    resultado['ganancia_semana'] = periodos['semana']['ganancia']
    resultado['actividad_hoy'] = 'Con entregas hoy' if periodos['hoy']['registros'] else 'Sin entregas hoy'
    return resultado
