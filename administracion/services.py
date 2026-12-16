import math
import uuid
from bson import ObjectId

from django import forms
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction, connection
from django.utils import timezone

from .models import Cuadrilla, Huerto, RegistroCosecha, Trabajador
from .permisos import es_planillera
from .control_entregas import intervalo_minimo, reservar_entrega, reservar_entrega_historica, liberar_reserva


def identificador_offline(valor):
    # Contrato JSON explícito: los enteros históricos conservan su tipo.
    return str(valor) if isinstance(valor, ObjectId) else valor


def trabajador_para_entrega(usuario, qr, rut=None, *, con_ubicacion=False):
    # Equivalente al catálogo para una sola identidad. Leer de nuevo al escribir.
    from .servicios_cuadrillas import miembro_actual
    consulta = Trabajador.objects.filter(
        usuario__is_active=True, cargo__in=('Temporero/a', 'Temporero', 'TEMPORERO'),
        **({'qr_uuid': qr} if qr else {'pk': rut}),
    )
    if con_ubicacion:
        consulta = consulta.select_related('cuartel_asignado__huerto')
    trabajador = consulta.first()
    if not trabajador or not trabajador.cuartel_asignado_id:
        return trabajador, None
    miembro = miembro_actual(trabajador)
    cuartel = trabajador.cuartel_asignado_id
    if miembro:
        permitido = miembro.cuadrilla.planillera_id == usuario.pk and miembro.cuadrilla.cuartel_id == cuartel
    else:
        permitido = (Trabajador.objects.filter(usuario_id=usuario.pk, cuartel_asignado_id=cuartel).exists()
                     or Cuadrilla.objects.filter(planillera_id=usuario.pk, cuartel_id=cuartel).exists())
    if not permitido:
        raise PermissionDenied('El trabajador no pertenece a una cuadrilla o cuartel autorizado para esta planillera.')
    return trabajador, miembro


def registrar_cosecha(*, usuario, trabajador_rut=None, cantidad, entrega_uuid=None, trabajador_qr=None, registrada_offline_en=None, instantanea_offline=None, fecha_operativa=None):
    from .trazabilidad import comprobar_esquema
    from .servicios_cuadrillas import validar_cuadrilla, obtener_jornada, reservar_jornada
    if not es_planillera(usuario):
        raise PermissionDenied('Solo Planillera/o puede registrar cosechas.')
    comprobar_esquema()
    recibida_en = timezone.now()
    clave = forms.UUIDField().clean(entrega_uuid if entrega_uuid is not None else uuid.uuid4())
    datos = dict(usuario=usuario, trabajador_rut=trabajador_rut, cantidad=cantidad, entrega_uuid=clave, trabajador_qr=trabajador_qr,
                 historica=registrada_offline_en is not None, momento=registrada_offline_en, instantanea_offline=instantanea_offline, recibida_en=recibida_en)
    # Un reintento nunca cambia de modalidad ni depende del cierre actual.
    if RegistroCosecha.objects.filter(entrega_uuid=clave).exists():
        return _registrar_cosecha(**datos)
    from .servicios_cuadrillas import validar_fecha_operativa
    validar_fecha_operativa(fecha_operativa, recibida_en)
    from .tarifas_automaticas import comprobar_estructura
    comprobar_estructura()
    qr = forms.UUIDField(required=False).clean(trabajador_qr)
    trabajador, miembro = trabajador_para_entrega(usuario, qr, trabajador_rut)
    if miembro:
        cuadrilla = miembro.cuadrilla
        validar_cuadrilla(usuario, cuadrilla)
        if trabajador.cuartel_asignado_id != cuadrilla.cuartel_id:
            raise ValidationError('El trabajador y la cuadrilla deben tener el mismo cuartel.')
        momento = registrada_offline_en or recibida_en
        jornada = obtener_jornada(cuadrilla, fecha=timezone.localdate(momento), crear=True)
        validar_cuadrilla(usuario, cuadrilla, jornada)
        with reservar_jornada(jornada):
            datos['momento'] = momento
            return _registrar_cosecha(**datos, jornada=jornada)
    return _registrar_cosecha(**datos)


def _registrar_cosecha(*, usuario, trabajador_rut=None, cantidad, entrega_uuid=None, trabajador_qr=None, jornada=None, momento=None, historica=False, instantanea_offline=None, recibida_en=None):
    # La autorización se comprueba también aquí para futuros consumidores QR/offline.
    if not es_planillera(usuario):
        raise PermissionDenied('Solo Planillera/o puede registrar cosechas.')
    identificador = forms.UUIDField().clean(entrega_uuid if entrega_uuid is not None else uuid.uuid4())
    # Resolver primero el UUID, incluso si cambió la asignación o la tarifa del huerto.
    anterior = RegistroCosecha.objects.filter(entrega_uuid=identificador).first()
    qr = forms.UUIDField(required=False).clean(trabajador_qr)
    cantidad = forms.FloatField().clean(cantidad)
    if not math.isfinite(cantidad) or cantidad <= 0:
        raise ValidationError('Ingresa una cantidad mayor que cero y finita.')

    def comprobar_reintento(registro):
        # Un UUID identifica una entrega: no puede reutilizarse para otra carga.
        coincide = (registro.trabajador.qr_uuid == qr) if qr else (registro.trabajador_id == trabajador_rut)
        if trabajador_rut is not None and registro.trabajador_id != trabajador_rut:
            coincide = False
        if not coincide or registro.cantidad != cantidad:
            raise ValidationError('El identificador ya pertenece a otra entrega.')
        from .trazabilidad import confirmar
        confirmar(registro)
        return registro, False

    if anterior is not None:
        return comprobar_reintento(anterior)
    # Volver a leer la asignación y el precio tras reservar la jornada.
    trabajador, miembro = trabajador_para_entrega(usuario, qr, trabajador_rut, con_ubicacion=historica)
    if trabajador is None:
        raise ValidationError('Selecciona un trabajador activo de cosecha.')
    if trabajador_rut is not None and trabajador.pk != trabajador_rut:
        raise ValidationError('El QR no corresponde al trabajador seleccionado.')
    if trabajador.cuartel_asignado_id is None:
        raise ValidationError('El trabajador no tiene un cuartel asignado.')
    if (miembro.cuadrilla_id if miembro else None) != (jornada.cuadrilla_id if jornada else None):
        raise ValidationError('Cambió la cuadrilla del trabajador. Revisa la entrega.')
    cuartel = trabajador.cuartel_asignado
    huerto = cuartel.huerto
    if huerto.tipo_unidad not in dict(Huerto.UNIDADES_COSECHA) or huerto.tarifa_pago < 0:
        raise ValidationError('El huerto no tiene una unidad y tarifa válidas.')
    colectiva = jornada is not None and jornada.modalidad_pago == 'COLECTIVO_BIN'
    unidad = 'CAPACHO' if colectiva else huerto.tipo_unidad
    precio = 0 if colectiva else huerto.tarifa_pago
    if historica:
        if instantanea_offline and instantanea_offline.get('predio_id') is not None and instantanea_offline['predio_id'] != identificador_offline(huerto.predio_id):
            raise ValidationError('Cambió el predio. Conserva la entrega para revisión.')
        # Revalidar aquí también: el endpoint pudo leer antes de un cambio administrativo.
        actual = {'cuartel_id': identificador_offline(cuartel.pk), 'huerto_id': identificador_offline(huerto.pk), 'unidad': unidad, 'tarifa': precio,
                  'cuadrilla': str(jornada.cuadrilla_id) if jornada else None}
        modalidad_original = (instantanea_offline or {}).get('modalidad', 'INDIVIDUAL')
        cambio_modalidad = modalidad_original != ('COLECTIVO_BIN' if colectiva else 'INDIVIDUAL')
        cambio_bin = colectiva and (instantanea_offline or {}).get('tarifa_bin') != huerto.tarifa_pago
        if cambio_modalidad or cambio_bin or unidad != 'CAPACHO' or instantanea_offline is None or any(
                instantanea_offline.get(campo) != valor for campo, valor in actual.items()):
            raise ValidationError('Cambió la asignación, modalidad o tarifa. Revisa el pendiente antes de sincronizar.')
    if unidad == 'CAPACHO' and cantidad != 1:
        raise ValidationError('Cada entrega por CAPACHO debe registrar exactamente 1 capacho.')
    recibida_en = recibida_en or timezone.now()
    ahora = momento or recibida_en
    momento_reserva = ahora
    try:
        if historica:
            reserva, momento_reserva = reservar_entrega_historica(trabajador, identificador, ahora, intervalo_minimo())
        else:
            reserva = reservar_entrega(trabajador, identificador, ahora, intervalo_minimo())
    except ValidationError:
        # Otro proceso pudo completar el mismo UUID mientras se obtenía la reserva.
        anterior = RegistroCosecha.objects.filter(entrega_uuid=identificador).first()
        if anterior is not None:
            return comprobar_reintento(anterior)
        raise
    # Se conserva la relación obligatoria con Tarifa, sin modificar tarifas existentes.
    try:
        from .tarifas_automaticas import obtener_tarifa_automatica
        tarifa, _ = obtener_tarifa_automatica(huerto_id=huerto.pk, unidad=unidad, precio=precio)
        from .trazabilidad import habilitada, guardar, confirmar
        atomic = transaction.atomic
        if connection.vendor == 'mongodb' and habilitada():
            from django_mongodb_backend.transaction import atomic
        with atomic():
            datos_registro = dict(
                entrega_uuid=identificador, trabajador=trabajador, cuartel=cuartel,
                cantidad=cantidad, tarifa=tarifa, unidad_aplicada=unidad,
                tarifa_aplicada=precio, registrada_en=ahora, jornada_cuadrilla=jornada,
            )
            # Campos ya validados: conservar el día chileno de captura y evitar
            # que auto_now_add use la fecha del equipo o de sincronización.
            registro = RegistroCosecha(fecha=timezone.localdate(ahora), **datos_registro)
            guardar(registro, usuario, instantanea_offline if historica else None, recibida_en)
            registro.save_base(raw=True, force_insert=True)
            confirmar(registro)
    except Exception as error:
        try:
            liberar_reserva(trabajador, identificador, momento_reserva, reserva)
        except Exception:
            raise RuntimeError('Falló el guardado y no se pudo liberar su reserva; revisar antes de continuar.') from error
        from .errores_mongo import es_duplicado
        if isinstance(error, IntegrityError) or es_duplicado(error):
            anterior = RegistroCosecha.objects.filter(entrega_uuid=identificador).first()
            if anterior is not None:
                return comprobar_reintento(anterior)
        raise
    return registro, True
