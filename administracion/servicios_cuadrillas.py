"""Bines y aportes separados del pago individual; sin JOIN ni agregaciones SQL."""
import uuid
from collections import defaultdict
from contextlib import contextmanager

from django import forms
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, DatabaseError, transaction, connection
from django.utils import timezone

from .models import Cuadrilla, MiembroCuadrilla, JornadaCuadrilla, BinCuadrilla, RegistroCosecha
from .permisos import es_planillera, exigir_administrador, autorizacion_fresca


def cuadrillas_asignadas(usuario):
    if not es_planillera(usuario):
        raise PermissionDenied('Solo Planillera/o puede gestionar cuadrillas.')
    return Cuadrilla.objects.filter(planillera_id=usuario.pk).order_by('nombre')


def miembro_actual(trabajador):
    return MiembroCuadrilla.objects.filter(trabajador_id=trabajador.pk).first()


def _datos_modalidad(cuadrilla, jornada):
    modalidad = jornada.modalidad_pago if jornada else cuadrilla.modalidad_pago
    if modalidad == 'COLECTIVO_BIN':
        return {'tipo_unidad': 'CAPACHO', 'unidad': 'Capachos (aporte a cuadrilla)', 'tarifa': 0, 'aporte': True,
                'cuadrilla_nombre': cuadrilla.nombre}
    return {'cuadrilla_nombre': cuadrilla.nombre}


def datos_modalidad(trabajador):
    miembro = miembro_actual(trabajador)
    if miembro:
        cuadrilla = miembro.cuadrilla
        return _datos_modalidad(cuadrilla, obtener_jornada(cuadrilla))
    return {}


def datos_modalidad_lote(trabajadores):
    ids = [trabajador.pk for trabajador in trabajadores]
    if not ids:
        return {}
    miembros = list(MiembroCuadrilla.objects.filter(trabajador_id__in=ids).prefetch_related('cuadrilla'))
    fecha = timezone.localdate().isoformat()
    claves = {miembro.cuadrilla_id: uuid.uuid5(miembro.cuadrilla_id, fecha) for miembro in miembros}
    jornadas = {jornada.pk: jornada for jornada in JornadaCuadrilla.objects.filter(pk__in=list(claves.values()))}
    return {miembro.trabajador_id: _datos_modalidad(miembro.cuadrilla, jornadas.get(claves[miembro.cuadrilla_id]))
            for miembro in miembros}


def obtener_jornada(cuadrilla, fecha=None, crear=False):
    fecha = fecha or timezone.localdate()
    # La misma cuadrilla y fecha siempre producen la misma clave, sin contadores.
    clave = uuid.uuid5(cuadrilla.pk, fecha.isoformat())
    if crear:
        try:
            return JornadaCuadrilla.objects.get_or_create(pk=clave, defaults={'cuadrilla': cuadrilla, 'fecha': fecha, 'modalidad_pago': cuadrilla.modalidad_pago})[0]
        except DatabaseError as error:
            from .errores_mongo import es_duplicado
            if not es_duplicado(error):
                raise
            existente = JornadaCuadrilla.objects.filter(pk=clave, cuadrilla_id=cuadrilla.pk, fecha=fecha).first()
            if existente is None:
                raise
            return existente
    return JornadaCuadrilla.objects.filter(pk=clave).first()


@contextmanager
def reservar_jornada(jornada):
    token = uuid.uuid4()
    reservada = JornadaCuadrilla.objects.filter(pk=jornada.pk, bloqueo__isnull=True, cerrada_en__isnull=True).update(bloqueo=token)
    if reservada != 1:
        raise ValidationError('La jornada está cerrada o procesando otra entrega. Revisa y vuelve a intentar.')
    try:
        yield
    finally:
        if JornadaCuadrilla.objects.filter(pk=jornada.pk, bloqueo=token).update(bloqueo=None) != 1:
            raise RuntimeError('No se pudo liberar la jornada; requiere revisión antes de continuar.')


def validar_cuadrilla(usuario, cuadrilla, jornada=None):
    if not es_planillera(usuario) or cuadrilla.planillera_id != usuario.pk:
        raise PermissionDenied('La cuadrilla no está asignada a esta planillera.')
    huerto = cuadrilla.cuartel.huerto
    modalidad = jornada.modalidad_pago if jornada else cuadrilla.modalidad_pago
    if huerto.tarifa_pago < 0 or (modalidad == 'COLECTIVO_BIN' and huerto.tipo_unidad != 'BIN'):
        raise ValidationError('El pago colectivo necesita tarifa por BIN; el individual utiliza la unidad de su huerto.')
    return huerto


def registrar_bin(*, usuario, cuadrilla_id, entrega_uuid):
    if not es_planillera(usuario):
        raise PermissionDenied
    clave = forms.UUIDField().clean(entrega_uuid)
    cuadrilla_id = forms.UUIDField().clean(cuadrilla_id)
    anterior = BinCuadrilla.objects.filter(pk=clave).first()
    if anterior:
        if anterior.planillera_id != usuario.pk or anterior.jornada.cuadrilla_id != cuadrilla_id:
            raise ValidationError('El UUID ya pertenece a otro bin.')
        return anterior, False
    cuadrilla = cuadrillas_asignadas(usuario).filter(pk=cuadrilla_id).first()
    if cuadrilla is None:
        raise PermissionDenied('Cuadrilla no asignada.')
    huerto = validar_cuadrilla(usuario, cuadrilla)
    ahora = timezone.now()
    jornada = obtener_jornada(cuadrilla, fecha=timezone.localdate(ahora), crear=True)
    validar_cuadrilla(usuario, cuadrilla, jornada)
    tarifa = huerto.tarifa_pago if jornada.modalidad_pago == 'COLECTIVO_BIN' else 0
    with reservar_jornada(jornada):
        try:
            with transaction.atomic():
                registro = BinCuadrilla.objects.create(id=clave, jornada=jornada, planillera=usuario, tarifa_aplicada=tarifa, registrada_en=ahora)
        except DatabaseError as error:
            from .errores_mongo import es_duplicado
            if not isinstance(error, IntegrityError) and not es_duplicado(error):
                raise
            anterior = BinCuadrilla.objects.filter(pk=clave).first()
            if anterior is None or anterior.planillera_id != usuario.pk or anterior.jornada_id != jornada.pk:
                raise
            return anterior, False
    return registro, True


def resumen_jornada(jornada, modalidad=None):
    colectiva = (jornada.modalidad_pago if jornada else modalidad or 'COLECTIVO_BIN') == 'COLECTIVO_BIN'
    bines = list(BinCuadrilla.objects.filter(jornada_id=jornada.pk).order_by('registrada_en')) if jornada else []
    aportes = list(RegistroCosecha.objects.filter(jornada_cuadrilla_id=jornada.pk)) if jornada else []
    cantidades = defaultdict(int)
    unidades = defaultdict(lambda: defaultdict(float))
    individuales = defaultdict(float)
    for aporte in aportes:
        if colectiva and (aporte.cantidad != 1 or aporte.unidad_aplicada != 'CAPACHO' or aporte.tarifa_aplicada != 0):
            raise ValidationError('Existen aportes incompatibles; revisar antes de calcular el reparto.')
        cantidades[aporte.trabajador_id] += 1 if colectiva else aporte.cantidad
        unidades[aporte.trabajador_id][aporte.unidad_aplicada] += aporte.cantidad
        if not colectiva and aporte.tarifa_aplicada is not None:
            individuales[aporte.trabajador_id] += aporte.cantidad * aporte.tarifa_aplicada
    total = sum(bin.tarifa_aplicada for bin in bines) if colectiva else 0
    capachos = sum(cantidades.values())
    # Reparto de pesos enteros por restos mayores: la suma coincide exactamente con el total.
    pagos = {rut: total * cantidad // capachos for rut, cantidad in cantidades.items()} if colectiva and capachos else dict(individuales)
    if pagos and colectiva:
        orden = sorted(cantidades, key=lambda rut: (-(total * cantidades[rut] % capachos), rut))
        for rut in orden[:total - sum(pagos.values())]:
            pagos[rut] += 1
    filas = []
    detalle_entregas = []
    if cantidades:
        from .models import Trabajador
        trabajadores = {trabajador.pk: trabajador for trabajador in Trabajador.objects.filter(pk__in=list(cantidades))}
        usuarios = User.objects.in_bulk({trabajador.usuario_id for trabajador in trabajadores.values()})
        relacion_usuario = Trabajador._meta.get_field('usuario')
        for trabajador in trabajadores.values():
            if trabajador.usuario_id in usuarios:
                relacion_usuario.set_cached_value(trabajador, usuarios[trabajador.usuario_id])
        for rut in sorted(cantidades):
            trabajador = trabajadores[rut]
            filas.append({'nombre': trabajador.usuario.get_full_name() or 'Nombre no disponible',
                          'trabajador_id': rut, 'capachos': cantidades[rut], 'monto': pagos.get(rut, 0),
                          'pendientes_tarifa': sum(1 for a in aportes if a.trabajador_id == rut and a.tarifa_aplicada is None),
                          'unidades': [{'unidad': u, 'cantidad': c} for u, c in unidades[rut].items()],
                          'detalle': ' · '.join(f'{cantidad:g} {unidad}' for unidad, cantidad in unidades[rut].items())})
        for aporte in sorted(aportes, key=lambda a: (a.registrada_en.isoformat() if a.registrada_en else a.fecha.isoformat(), str(a.entrega_uuid))):
            trabajador = trabajadores[aporte.trabajador_id]
            detalle_entregas.append({'uuid': str(aporte.entrega_uuid), 'nombre': trabajador.usuario.get_full_name() or 'Nombre no disponible',
                'fecha': aporte.fecha, 'hora': aporte.registrada_en, 'cantidad': aporte.cantidad, 'unidad': aporte.unidad_aplicada,
                'tarifa': aporte.tarifa_aplicada, 'monto': aporte.cantidad * aporte.tarifa_aplicada
                    if not colectiva and aporte.tarifa_aplicada is not None else None})
    cerrado = bool(jornada and jornada.cerrada_en)
    return {'jornada': jornada, 'bines': bines, 'cantidad_bines': len(bines), 'cantidad_entregas': len(aportes), 'total': total, 'capachos': capachos,
            'trabajadores_con_entregas': len(cantidades), 'registros': detalle_entregas,
            'pendientes_tarifa': sum(f['pendientes_tarifa'] for f in filas),
            'reparto': filas, 'cerrada': cerrado, 'colectiva': colectiva, 'total_individual': sum(individuales.values()),
            'estado': ('Confirmado' if cerrado else ('Provisional' if capachos and bines else 'Pendiente: faltan bines o aportes')) if colectiva else 'Pago individual por entregas; bines solo de producción'}


def cerrar_jornada(*, usuario, cuadrilla_id, confirmado, preparar_reporte=None):
    cuadrilla_id = forms.UUIDField().clean(cuadrilla_id)
    cuadrilla = cuadrillas_asignadas(usuario).filter(pk=cuadrilla_id).first()
    if cuadrilla is None:
        raise PermissionDenied
    if confirmado is not True:
        raise ValidationError('Debes confirmar que todos los bines y aportes de la jornada están registrados.')
    jornada = obtener_jornada(cuadrilla)
    if jornada is None:
        raise ValidationError('No hay una jornada registrada para cerrar.')
    if jornada.cerrada_en:
        return jornada
    with reservar_jornada(jornada):
        resumen = resumen_jornada(jornada)
        if not resumen['cantidad_bines'] or (resumen['colectiva'] and not resumen['capachos']):
            raise ValidationError('Faltan bines o aportes. El reparto permanece pendiente.')
        momento_cierre = timezone.now()
        # Sin callback, el cierre actual no consulta ni necesita el modelo de reportes.
        if preparar_reporte is not None:
            # BSON conserva milisegundos: la copia y el cierre deben compartir esa precisión.
            momento_cierre = momento_cierre.replace(microsecond=(momento_cierre.microsecond // 1000) * 1000)
            preparar_reporte(jornada, resumen, momento_cierre)
        JornadaCuadrilla.objects.filter(pk=jornada.pk).update(cerrada_en=momento_cierre, cerrada_por_id=usuario.pk)
    jornada.refresh_from_db()
    return jornada


def ganancias_cuadrilla(trabajador, desde, hasta):
    jornadas = set(RegistroCosecha.objects.filter(trabajador_id=trabajador.pk, jornada_cuadrilla__isnull=False).values_list('jornada_cuadrilla_id', flat=True))
    total = 0
    for jornada in JornadaCuadrilla.objects.filter(pk__in=list(jornadas), fecha__gte=desde, fecha__lte=hasta):
        if jornada.modalidad_pago == 'INDIVIDUAL' or jornada.cerrada_en:
            total += sum(fila['monto'] for fila in resumen_jornada(jornada)['reparto'] if fila['trabajador_id'] == trabajador.pk)
    return total


@autorizacion_fresca
def guardar_cuadrilla(*, usuario, datos, instancia=None):
    # Revalidar también aquí: el formulario no sustituye los permisos del servicio.
    exigir_administrador(usuario)
    from .forms import CuadrillaForm
    formulario = CuadrillaForm(datos, instancia=instancia)
    if not formulario.is_valid():
        raise ValidationError([str(error) for errores in formulario.errors.values() for error in errores])
    valores = formulario.cleaned_data
    # Reintentar el mismo formulario conserva su clave. Clientes antiguos sin
    # clave mantienen su comportamiento previo; no deduplicar por nombre.
    clave = valores.get('operacion_uuid')
    cuadrilla = instancia or (Cuadrilla(pk=clave) if clave else Cuadrilla())
    if instancia:
        jornada = obtener_jornada(instancia)
        if jornada and (valores['modalidad_pago'] != instancia.modalidad_pago or valores['cuartel'].pk != instancia.cuartel_id):
            if BinCuadrilla.objects.filter(jornada_id=jornada.pk).exists() or RegistroCosecha.objects.filter(jornada_cuadrilla_id=jornada.pk).exists():
                raise ValidationError('La jornada de hoy ya tiene registros. Cambia el cuartel o la modalidad en una jornada nueva para conservar sus pagos.')
    elegidos = list(valores['trabajadores'])
    ids = [trabajador.pk for trabajador in elegidos]
    if instancia is None and connection.vendor == 'djongo':
        from .persistencia_cuadrilla import crear
        cuadrilla.nombre = valores['nombre']
        cuadrilla.cuartel = valores['cuartel']
        cuadrilla.planillera = valores['planillera']
        cuadrilla.modalidad_pago = valores['modalidad_pago']
        cuadrilla.full_clean()
        return crear(cuadrilla, valores, elegidos, usuario)
    with transaction.atomic():
        cuadrilla.nombre = valores['nombre']
        cuadrilla.cuartel = valores['cuartel']
        cuadrilla.planillera = valores['planillera']
        cuadrilla.modalidad_pago = valores['modalidad_pago']
        cuadrilla.full_clean()
        # La clave única del trabajador impide incorporarlo simultáneamente a dos cuadrillas.
        try:
            cuadrilla.save(force_insert=instancia is None)
        except DatabaseError as error:
            from .errores_mongo import es_duplicado
            if instancia is None and clave and (isinstance(error, IntegrityError) or es_duplicado(error)):
                raise ValidationError('Este envío ya creó una cuadrilla. Revisa el listado; no se creó otra.') from None
            raise
        # Una petición antigua sin este campo conserva la responsabilidad existente.
        if formulario.asignaciones_habilitadas and ('jefe' in datos or instancia is None):
            from .models import AsignacionJefeCuadrilla
            asignacion = AsignacionJefeCuadrilla.objects.filter(cuadrilla_id=cuadrilla.pk).first()
            jefe = valores['jefe']
            if jefe:
                asignacion = asignacion or AsignacionJefeCuadrilla(cuadrilla=cuadrilla)
                asignacion.jefe = jefe
                asignacion.full_clean()
                asignacion.save()
            elif asignacion:
                asignacion.delete()
        actuales = {miembro.trabajador_id: miembro for miembro in MiembroCuadrilla.objects.filter(cuadrilla_id=cuadrilla.pk)}
        for trabajador in elegidos:
            if trabajador.pk not in actuales:
                MiembroCuadrilla.objects.create(trabajador=trabajador, cuadrilla=cuadrilla)
        # Solo quitar vínculos actuales: nunca tocar entregas, jornadas, UUID ni tarifas.
        for rut, miembro in actuales.items():
            if rut not in ids:
                miembro.delete()
    return cuadrilla
