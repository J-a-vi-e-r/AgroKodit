"""Reportes preparados para activación explícita después de verificar 0018."""
import hashlib
import json
from decimal import Decimal

from django.conf import settings
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.utils import timezone

from .models import ReporteJornada, JornadaCuadrilla, RegistroCosecha, TrazabilidadCosecha, Trabajador
from .services import identificador_offline
from . import trazabilidad
from .permisos import es_planillera, es_administrador_lectura as es_administrador
from .servicios_cuadrillas import cerrar_jornada, resumen_jornada, responsable_cierre

SAL_REVISION = 'agrokodit.reporte.cierre.v1'


def habilitados():
    # No consultar la colección nueva mientras la función esté apagada.
    return getattr(settings, 'COSECHA_REPORTES_ACTIVOS', False) is True


def comprobar_esquema():
    if not habilitados():
        raise ValidationError('Los reportes aún no están activados. El cierre actual sigue disponible.')
    tabla = ReporteJornada._meta.db_table
    if tabla not in connection.introspection.table_names():
        raise ValidationError('Falta la colección de reportes. Verifica las migraciones del entorno.')
    if connection.vendor == 'mongodb':
        return trazabilidad.comprobar_indice_uuid(connection, tabla, 'jornada_id')
    if connection.vendor == 'djongo':
        esquema = connection.connection['__schema__'].find_one({'name': tabla})
        if not esquema or any(esquema.get('fields', {}).get(f.column, {}).get('type_code') != f.db_type(connection)
                              for f in ReporteJornada._meta.concrete_fields):
            raise ValidationError('Los metadatos de reportes están incompletos. No actives el cierre nuevo.')
        indices = connection.connection[tabla].index_information().values()
        if not any(i.get('unique') and i.get('key') == [('jornada_id', 1)] and not i.get('sparse')
                   and not i.get('partialFilterExpression') for i in indices):
            raise ValidationError('Falta verificar el índice único completo por jornada.')


def _canonical(datos):
    return json.dumps(datos, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _huella(texto):
    return hashlib.sha256(texto.encode('utf-8')).hexdigest()


def jornada_asignada(usuario, jornada_id):
    if not es_planillera(usuario):
        raise PermissionDenied('Esta operación corresponde a Planillera/o.')
    jornada = JornadaCuadrilla.objects.filter(pk=jornada_id).first()
    if jornada is None or jornada.cuadrilla.planillera_id != usuario.pk:
        raise PermissionDenied('La jornada no corresponde a tus cuadrillas.')
    return jornada


def construir_instantanea(jornada, resumen=None, *, lote=None):
    """Solo leer: los importes proceden del servicio existente, sin guardar pagos."""
    resumen = resumen or resumen_jornada(jornada)
    nombres = {f['trabajador_id']: f['nombre'] for f in resumen['reparto']}
    if lote is not None:
        registros, perfiles, autores = lote
        personas = {pk: perfiles[pk].qr_uuid for pk in nombres}
    else:
        registros = list(RegistroCosecha.objects.filter(jornada_cuadrilla_id=jornada.pk))
        personas = dict(Trabajador.objects.filter(pk__in=list(nombres)).values_list('pk', 'qr_uuid'))
        autores = {}
        if registros and trazabilidad.habilitada():
            autores = dict(TrazabilidadCosecha.objects.filter(
                entrega_uuid__in=[r.entrega_uuid for r in registros], estado='CONFIRMADO'
            ).values_list('entrega_uuid', 'planillera_identificador'))
    cuadrilla = jornada.cuadrilla
    cuartel = cuadrilla.cuartel
    entregas = []
    for registro in sorted(registros, key=lambda r: str(r.entrega_uuid)):
        if not Decimal(str(registro.cantidad)).is_finite() or registro.cantidad <= 0:
            raise ValidationError('Hay cantidades históricas por revisar; no se puede confirmar el reporte.')
        entregas.append({'uuid': str(registro.entrega_uuid), 'trabajador_qr': str(personas[registro.trabajador_id]),
            'planillera_id': autores.get(registro.entrega_uuid),
            'nombre': nombres[registro.trabajador_id], 'fecha': registro.fecha.isoformat(),
            'capturada_en': registro.registrada_en.isoformat() if registro.registrada_en else None,
            'cuartel_id': identificador_offline(registro.cuartel_id), 'cantidad': str(registro.cantidad),
            'unidad': registro.unidad_aplicada, 'tarifa': registro.tarifa_aplicada})
    reparto = [{'trabajador_qr': str(personas[f['trabajador_id']]),
                'nombre': f['nombre'],
                'monto': str(f['monto']), 'pendientes_tarifa': f['pendientes_tarifa'],
                'unidades': [{'unidad': u['unidad'], 'cantidad': str(u['cantidad'])}
                             for u in sorted(f['unidades'], key=lambda u: u['unidad'] or '')]}
               for f in resumen['reparto']]
    bines = [{'uuid': str(b.pk), 'registrada_en': b.registrada_en.isoformat(),
              'planillera_id': identificador_offline(b.planillera_id), 'ubicacion': b.ubicacion_historica,
              'tarifa': b.tarifa_aplicada}
             for b in sorted(resumen['bines'], key=lambda b: str(b.pk))]
    return {'version': 1, 'jornada': str(jornada.pk), 'fecha': jornada.fecha.isoformat(), 'zona_horaria': 'America/Santiago',
        'cuadrilla': {'uuid': str(cuadrilla.pk), 'nombre': cuadrilla.nombre}, 'modalidad': jornada.modalidad_pago,
        # Esta ubicación se conoce al cierre; no inventar ubicaciones de captura desconocidas.
        'ubicacion_al_cierre': trazabilidad.ubicacion_capturada(cuartel),
        'entregas': entregas, 'bines': bines, 'reparto': reparto,
        'total': str(resumen['total'] if resumen['colectiva'] else resumen['total_individual']),
        'entregas_registradas': len(entregas), 'trabajadores_con_entregas': len(personas),
        'pendientes_tarifa': resumen['pendientes_tarifa']}


def preparar_revision(usuario, jornada_id, *, preliminar=False):
    comprobar_esquema()
    if preliminar:
        jornada = jornada_asignada(usuario, jornada_id)
    else:
        jornada = JornadaCuadrilla.objects.filter(pk=jornada_id).first()
        if jornada is None:
            raise PermissionDenied
        usuario, jornada.cuadrilla = responsable_cierre(usuario, jornada.cuadrilla_id)
    if jornada.cerrada_en:
        raise ValidationError('Esta jornada ya está cerrada. Consulta Mis reportes; los cierres antiguos sin instantánea no se reconstruyen automáticamente.')
    if jornada.fecha != timezone.localdate():
        raise ValidationError('El cierre actual solo permite finalizar la jornada de hoy. Las anteriores requieren revisión.')
    datos = construir_instantanea(jornada)
    if preliminar:
        return jornada, datos, None
    return jornada, datos, firmar_revision(usuario, jornada, datos)


def firmar_revision(usuario, jornada, datos):
    token = signing.dumps({'jornada': str(jornada.pk), 'usuario': identificador_offline(usuario.pk),
                           'huella': _huella(_canonical(datos))}, salt=SAL_REVISION, compress=True)
    return token


def datos_reporte(reporte):
    texto = reporte.instantanea
    if _huella(texto) != reporte.huella:
        raise ValidationError('El reporte requiere revisión de integridad. No se modificó el historial.')
    try:
        datos = json.loads(texto)
    except (TypeError, ValueError):
        raise ValidationError('La instantánea no es legible; requiere revisión de integridad.')
    if (not isinstance(datos, dict) or datos.get('version') != reporte.version
            or any(not isinstance(datos.get(c), list) for c in ('entregas', 'bines', 'reparto'))
            or any(c not in datos for c in ('fecha', 'cuadrilla', 'ubicacion_al_cierre', 'modalidad', 'total',
                                           'entregas_registradas', 'trabajadores_con_entregas', 'pendientes_tarifa', 'responsable'))):
        raise ValidationError('La instantánea está incompleta; requiere revisión antes de publicarse.')
    jornada = reporte.jornada
    if (not jornada.cerrada_en or datos.get('jornada') != str(jornada.pk)
            or datos.get('cerrada_en') != jornada.cerrada_en.isoformat()
            or ('responsable_id' in datos and datos['responsable_id'] != identificador_offline(reporte.responsable_id))
            or reporte.responsable_id != jornada.cerrada_por_id):
        raise ValidationError('El reporte no corresponde a un cierre confirmado; requiere revisión.')
    return datos


def finalizar_con_reporte(*, usuario, jornada_id, token, confirmado, pendientes_dispositivo, otros_dispositivos_revisados, motivo=''):
    if habilitados():
        comprobar_esquema()
    if confirmado is not True or otros_dispositivos_revisados is not True:
        raise ValidationError('Confirma el cierre y la revisión de los otros dispositivos utilizados.')
    if type(pendientes_dispositivo) is not int or pendientes_dispositivo != 0:
        raise ValidationError('Sincroniza o revisa los pendientes de este dispositivo antes de finalizar.')
    jornada = JornadaCuadrilla.objects.filter(pk=jornada_id).first()
    if jornada is None:
        raise PermissionDenied
    usuario, jornada.cuadrilla = responsable_cierre(usuario, jornada.cuadrilla_id)
    admin = es_administrador(usuario)
    if admin and not 1 <= len(motivo.strip()) <= 180:
        raise ValidationError('Indica el motivo del cierre excepcional (hasta 180 caracteres).')
    if jornada.cerrada_en:
        if not habilitados():
            if jornada.cerrada_por_id != usuario.pk:
                raise PermissionDenied
            return jornada
        reporte = ReporteJornada.objects.filter(pk=jornada.pk).first()
        if reporte is None:
            raise ValidationError('La jornada ya cerró sin instantánea; no se reconstruirá su reporte histórico automáticamente.')
        if reporte.responsable_id != usuario.pk:
            raise PermissionDenied
        datos_reporte(reporte)
        ReporteJornada.objects.filter(pk=reporte.pk, estado='PREPARADO').update(estado='CONFIRMADO')
        reporte.refresh_from_db()
        return reporte
    if jornada.fecha != timezone.localdate():
        raise ValidationError('El cierre actual solo permite finalizar la jornada de hoy. Las anteriores requieren revisión.')
    try:
        revision = signing.loads(token, salt=SAL_REVISION, max_age=300)
    except (signing.BadSignature, TypeError, ValueError):
        raise ValidationError('La confirmación venció. Revisa de nuevo el resumen antes de cerrar.')
    if not isinstance(revision, dict) or revision.get('usuario') != identificador_offline(usuario.pk) or revision.get('jornada') != str(jornada.pk):
        raise PermissionDenied

    def guardar_instantanea(actual, resumen, momento):
        datos = construir_instantanea(actual, resumen)
        if actual.pk != jornada.pk or es_administrador(usuario) != admin:
            raise PermissionDenied
        if revision.get('huella') != _huella(_canonical(datos)):
            raise ValidationError('Cambió la producción desde la revisión. Abre otra vez la confirmación.')
        if not habilitados():
            return
        datos.update(cerrada_en=momento.isoformat(), responsable_id=identificador_offline(usuario.pk),
                     rol_cierre='Administrador' if admin else 'Jefe/a de cuadrilla',
                     responsable=usuario.get_full_name() or 'Responsable sin nombre')
        texto = _canonical(datos)
        if len(texto.encode('utf-8')) > 12000000:
            raise ValidationError('El reporte supera el tamaño seguro. Requiere revisión antes del cierre.')
        existente = ReporteJornada.objects.filter(pk=actual.pk).first()
        if existente is not None and existente.estado != 'PREPARADO':
            raise ValidationError('Ya existe un reporte confirmado; no se sobrescribe.')
        # Solo un borrador sin cierre puede renovarse, siempre bajo el bloqueo de la jornada.
        ReporteJornada.objects.update_or_create(pk=actual.pk, defaults={'responsable': usuario,
            'creada_en': momento, 'version': 1, 'estado': 'CONFIRMADO', 'instantanea': texto, 'huella': _huella(texto)})

    cerrada = cerrar_jornada(usuario=usuario, cuadrilla_id=jornada.cuadrilla_id, confirmado=True, preparar_reporte=guardar_instantanea,
                    fecha_operativa=jornada.fecha.isoformat(), motivo=motivo.strip() if admin else '')
    if not habilitados():
        return cerrada
    reporte = ReporteJornada.objects.get(pk=jornada.pk)
    datos_reporte(reporte)
    ReporteJornada.objects.filter(pk=reporte.pk, estado='PREPARADO').update(estado='CONFIRMADO')
    reporte.refresh_from_db()
    return reporte


def observacion_reporte(usuario, reporte):
    """Complemento privado para jefe asignado o administrador, fuera del PDF compartido."""
    from .observaciones import complemento
    datos_reporte(reporte)
    return complemento(usuario, reporte.jornada)


def reportes_autorizados(usuario, jornada_id=None):
    from django.db.models import Q
    from .models import BinCuadrilla
    from .panel_jefe import cuadrillas_del_jefe
    consulta = ReporteJornada.objects.all()
    if es_administrador(usuario):
        return consulta
    if es_planillera(usuario):
        # Autoría histórica, nunca la asignación actual como prueba de captura.
        bines = BinCuadrilla.objects.filter(planillera_id=usuario.pk)
        registros = RegistroCosecha.objects.filter(jornada_cuadrilla_id__isnull=False)
        if jornada_id:
            consulta = consulta.filter(pk=jornada_id)
            bines = bines.filter(jornada_id=jornada_id)
            registros = registros.filter(jornada_cuadrilla_id=jornada_id)
        ids = set(bines.values_list('jornada_id', flat=True))
        if trazabilidad.habilitada() and jornada_id not in ids:
            trazas = TrazabilidadCosecha.objects.filter(estado='CONFIRMADO',
                planillera_identificador=identificador_offline(usuario.pk))
            if jornada_id:
                trazas = trazas.filter(entrega_uuid__in=list(registros.values_list('entrega_uuid', flat=True)))
            claves = list(trazas.values_list('entrega_uuid', flat=True))
            ids.update(registros.filter(entrega_uuid__in=claves).values_list('jornada_cuadrilla_id', flat=True))
        return consulta.filter(Q(responsable_id=usuario.pk) | Q(pk__in=list(ids)))
    grupos = list(cuadrillas_del_jefe(usuario).values_list('pk', flat=True))
    if not grupos:
        raise PermissionDenied
    return consulta.filter(jornada__cuadrilla_id__in=grupos)


def puede_consultar(usuario, reporte):
    if not usuario.is_authenticated or not usuario.is_active:
        return False
    try:
        return reportes_autorizados(usuario, reporte.pk).filter(pk=reporte.pk).exists()
    except PermissionDenied:
        return False


def lugar_captura(fila, autores, lugares):
    clave = str(fila['uuid'])
    lugar = lugares.get(clave)
    if isinstance(lugar, str):
        try:
            lugar = json.loads(lugar)
        except ValueError:
            return None
    if not isinstance(lugar, dict) or not fila.get('planillera_id'):
        return None
    if str(autores.get(clave)) != str(fila['planillera_id']):
        return None
    if fila.get('cuartel_id') and str(lugar.get('cuartel_id')) != str(fila['cuartel_id']):
        return None
    return {k: lugar.get(k) for k in ("predio", "huerto", "cuartel")}


def generar_pdf(datos, preliminar=False, *, planillera=None, jefe=False):
    """PDF de texto paginado en español, sin programas externos ni dependencias nuevas."""
    import uuid
    from textwrap import wrap
    from .presentacion_jornada import cronologia, descripcion, ubicacion
    from zoneinfo import ZoneInfo as zona_horaria
    from django.utils.dateparse import parse_datetime
    from .templatetags.presentacion import moneda_cl, cantidad_cl, unidad_cosecha
    zona_chile = zona_horaria('America/Santiago')
    def horario_chile(valor):
        if not valor:
            return 'Sin hora'
        return timezone.localtime(parse_datetime(valor), zona_chile).strftime('%d/%m/%Y %H:%M:%S')
    lugares = set()
    def permitida(fila):
        return planillera is None or str(fila.get('planillera_id')) == str(planillera.pk)
    lugares.update(ubicacion(b.get('ubicacion')) for b in datos['bines'] if permitida(b))
    filas = [f for f in datos['entregas'] if permitida(f)]
    autores, trazas = {}, {}
    if filas and trazabilidad.habilitada():
        from .models import TrazabilidadCosecha
        for clave, autor, lugar in TrazabilidadCosecha.objects.filter(
            entrega_uuid__in=[f['uuid'] for f in filas], estado='CONFIRMADO'
        ).values_list('entrega_uuid', 'planillera_identificador', 'ubicacion_historica'):
            autores[str(clave)] = autor
            trazas[str(clave)] = lugar
    lugares.update(ubicacion(lugar_captura(f, autores, trazas)) for f in filas)
    titulo = 'AgroKODIT - Producción ' + ('PRELIMINAR' if preliminar else 'CONFIRMADA')
    lineas = [titulo, 'Fecha: ' + datos['fecha'], 'Cuadrilla: ' + datos['cuadrilla']['nombre'],
        descripcion(lugares, None if preliminar else datos.get('ubicacion_al_cierre')),
        'Modalidad: ' + ('Colectivo por bin' if datos['modalidad'] == 'COLECTIVO_BIN' else 'Individual por entregas'), 'Horario de Chile (America/Santiago)',
        f"Entregas: {datos['entregas_registradas']} | Trabajadores: {datos['trabajadores_con_entregas']} | Bines: {len(datos['bines'])}"]
    economico = planillera is None and not jefe
    if not preliminar:
        lineas.append('Cerró: ' + datos['responsable'] + ' · ' + datos.get('rol_cierre', 'Planillera/o'))
    if economico:
        lineas += [('Reparto provisional: ' if preliminar and datos['modalidad'] == 'COLECTIVO_BIN' else 'Ganancia confirmada: ') + moneda_cl(datos['total']),
                   'Las ganancias no acreditan un pago realizado.' + (' Los bines individuales no añaden otro pago.' if datos['modalidad'] == 'INDIVIDUAL' else ''), '', 'TRABAJADORES']
        for fila in datos['reparto']:
            unidades = ' / '.join(cantidad_cl(u['cantidad']) + ' ' + unidad_cosecha(u['unidad'], u['cantidad']) for u in fila['unidades'])
            lineas.append(f"{fila['nombre']} | {unidades} | {moneda_cl(fila['monto'])}" +
                          (' + tarifa por confirmar' if fila['pendientes_tarifa'] else ''))
        lineas += ['', 'ENTREGAS Y TARIFAS HISTÓRICAS']
    elif jefe:
        lineas += ['', 'ENTREGAS']
    else:
        lineas += ['', 'Totales de jornada. Solo se detallan registros propios con autoría comprobada.', 'ENTREGAS']
    from .responsables import nombres_cuentas
    nombres = nombres_cuentas(f.get('planillera_id') for grupo in (filas, datos['bines']) for f in grupo) if planillera is None else {}

    def autor(fila):
        if planillera is not None:
            return ''
        nombre = nombres.get(str(fila.get('planillera_id')))
        return ' | Registró: ' + (nombre + ' · Planillera/o' if nombre else 'Sin nombre acreditado')

    for fila in cronologia(datos['entregas'], 'capturada_en'):
        if not permitida(fila):
            continue
        hora = 'Hora desconocida'
        if fila['capturada_en']:
            hora = timezone.localtime(parse_datetime(fila['capturada_en']), zona_chile).strftime('%H:%M:%S')
        lineas.append(f"{fila['fecha']} {hora} | {fila['nombre']} | {cantidad_cl(fila['cantidad'])} " +
            unidad_cosecha(fila['unidad'], fila['cantidad']) + (' | Tarifa: ' + moneda_cl(fila['tarifa']) if economico else '') + autor(fila))
    lineas += ['', 'BINES COMPLETADOS']
    for bin in cronologia(datos['bines'], 'registrada_en'):
        if not permitida(bin):
            continue
        detalle = moneda_cl(bin['tarifa']) if economico and datos['modalidad'] == 'COLECTIVO_BIN' else 'Solo producción'
        lineas.append(horario_chile(bin['registrada_en']) + ' | 1 bin | ' + detalle + autor(bin))
    if economico and datos['pendientes_tarifa']:
        lineas += ['', 'Hay tarifas históricas desconocidas: no se inventaron sus importes.']
    if preliminar:
        lineas += ['', 'PRELIMINAR: consultar este documento no cierra la jornada.']
    else:
        lineas += ['', 'Cierre: ' + horario_chile(datos['cerrada_en'])]
    filas = [parte for linea in lineas for parte in (wrap(linea.replace('\n', ' ').replace('\r', ' '), 90) or [''])]
    try:
        for fila in filas:
            fila.encode('cp1252')
    except UnicodeEncodeError:
        raise ValidationError('La instantánea está conservada, pero el PDF requiere una fuente para algunos caracteres del nombre.')
    paginas = [filas[i:i + 52] for i in range(0, len(filas), 52)]
    objetos = [b'<< /Type /Catalog /Pages 2 0 R >>', b'', b'<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>']
    referencias = []
    for numero, pagina in enumerate(paginas, 1):
        texto = b'BT /F1 9 Tf 45 800 Td 14 TL\n'
        for fila in pagina + [f'Página {numero} de {len(paginas)}']:
            seguro = fila.encode('cp1252').replace(b'\\', b'\\\\').replace(b'(', b'\\(').replace(b')', b'\\)')
            texto += b'(' + seguro + b') Tj T*\n'
        texto += b'ET'
        pagina_id = len(objetos) + 1
        referencias.append(f'{pagina_id} 0 R')
        objetos += [f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {pagina_id + 1} 0 R >>'.encode(),
                    f'<< /Length {len(texto)} >>\nstream\n'.encode() + texto + b'\nendstream']
    objetos[1] = ('<< /Type /Pages /Count ' + str(len(paginas)) + ' /Kids [' + ' '.join(referencias) + '] >>').encode()
    salida = b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n'
    posiciones = [0]
    for indice, objeto in enumerate(objetos, 1):
        posiciones.append(len(salida))
        salida += f'{indice} 0 obj\n'.encode() + objeto + b'\nendobj\n'
    xref = len(salida)
    salida += f'xref\n0 {len(posiciones)}\n0000000000 65535 f \n'.encode()
    salida += b''.join(f'{p:010d} 00000 n \n'.encode() for p in posiciones[1:])
    return salida + f'trailer\n<< /Size {len(posiciones)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode()
