"""Jornadas firmadas y sincronización; nunca confía en una sesión local."""
import json
import uuid
import logging
import hashlib
from datetime import timedelta

from django.contrib.auth.models import User
from django.core import signing
from django.db.models import Prefetch
from django.utils.crypto import salted_hmac, constant_time_compare
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from .control_entregas import intervalo_minimo
from .forms import RegistroCosechaForm, trabajadores_cosecha, cuarteles_autorizados
from .models import RegistroCosecha, JornadaCuadrilla
from .permisos import es_planillera
from .services import registrar_cosecha, identificador_offline, trabajador_para_entrega
from .servicios_cuadrillas import control_bin, registrar_bin, asignaciones_lote, obtener_jornada, motivo_cierre, cuadrillas_asignadas
from .qr_views import clave_rut_busqueda

SAL = 'agrokodit.jornada.v1'
logger = logging.getLogger(__name__)


def autorizado(request):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Inicia sesión para sincronizar. Los pendientes siguen guardados.'}, status=401)
    if not es_planillera(request.user):
        return JsonResponse({'error': 'La sesión no corresponde a Planillera/o.'}, status=403)


def _control(datos, qr, sal):
    # Vincular el valor a una jornada y trabajador sin publicarlo en el paquete.
    valor = json.dumps([sal, qr, datos['tarifa'], datos['tarifa_bin']])
    return salted_hmac('agrokodit.condiciones.v1', valor, algorithm='sha256').hexdigest()


def _condiciones(trabajador, miembro, jornada):
    cuartel = trabajador.cuartel_asignado
    huerto = cuartel.huerto
    if jornada and jornada.cerrada_en:
        return None
    modalidad = jornada.modalidad_pago if jornada else miembro.cuadrilla.modalidad_pago if miembro else 'INDIVIDUAL'
    colectiva = modalidad == 'COLECTIVO_BIN'
    if huerto.tarifa_pago < 0 or huerto.tipo_unidad != ('BIN' if colectiva else 'CAPACHO'):
        return None
    return {'cuartel_id': identificador_offline(cuartel.pk), 'huerto_id': identificador_offline(huerto.pk), 'unidad': 'CAPACHO',
            'tarifa': 0 if colectiva else huerto.tarifa_pago, 'cuadrilla': str(miembro.cuadrilla_id) if miembro else None,
            'modalidad': modalidad, 'tarifa_bin': huerto.tarifa_pago if colectiva else None}


@require_GET
@never_cache
def estado(request):
    error = autorizado(request)
    if error is not None:
        return error
    from .trazabilidad import habilitada
    return JsonResponse({'propietario': str(request.user.trabajador.qr_uuid), 'csrf': get_token(request),
                         'fecha_operativa': timezone.localdate().isoformat(),
                         'preparar': request.session.get('preparar_jornada', False),
                         'actualizar': request.session.get('jornada_offline_autorizada'),
                         'trazabilidad_activa': habilitada()})


@require_POST
@never_cache
def preparar(request):
    error = autorizado(request)
    if error is not None:
        return error
    ahora = timezone.now()
    limite = parse_datetime(request.session.get('jornada_offline_hasta') or '')
    if limite is not None and limite <= ahora:
        return JsonResponse({'error': 'La preparación venció. Vuelve a iniciar sesión; tus pendientes se conservan.'}, status=401)
    from .sesion_views import limite as fin_sesion
    fin = fin_sesion(request)
    if not fin or fin <= ahora:
        return JsonResponse({'error': 'Vuelve a iniciar sesión para preparar la jornada.'}, status=401)
    hasta = min(limite or fin, fin)
    firma_anterior = request.POST.get('firma', '')
    anterior = None
    if firma_anterior and len(firma_anterior) <= 2000000:
        try:
            anterior = signing.loads(firma_anterior, salt=SAL)
        except (signing.BadSignature, ValueError, TypeError):
            pass
    propietario = str(request.user.trabajador.qr_uuid)
    sal_busqueda = (anterior.get('busqueda_sal') if isinstance(anterior, dict)
                   and anterior.get('propietario') == propietario and anterior.get('hasta') == hasta.isoformat() else None)
    if not isinstance(sal_busqueda, str) or not len(sal_busqueda) == 32:
        sal_busqueda = uuid.uuid4().hex
    trabajadores = []
    diagnostico = {'autorizados': 0, 'descargados': 0, 'sin_cuartel': 0, 'otra_unidad_o_modalidad': 0, 'configuracion_invalida': 0}
    fecha = timezone.localdate(ahora)
    cuadrillas = list(cuadrillas_asignadas(request.user).prefetch_related('cuartel__huerto__predio'))
    cuarteles = cuarteles_autorizados(request.user, cuadrillas)
    candidatos = list(trabajadores_cosecha(request.user).prefetch_related(
        Prefetch('usuario', queryset=User.objects.only('pk', 'first_name', 'last_name', 'is_active')),
        'cuartel_asignado__huerto__predio',
    ))
    asignaciones = asignaciones_lote(candidatos, fecha)
    for trabajador in candidatos:
        miembro, jornada = asignaciones.get(trabajador.pk, (None, None))
        if not trabajador.usuario.is_active:
            continue
        if miembro and (miembro.cuadrilla.planillera_id != request.user.pk or
                        miembro.cuadrilla.cuartel_id != trabajador.cuartel_asignado_id):
            continue
        if trabajador.cuartel_asignado_id not in cuarteles:
            continue
        diagnostico['autorizados'] += 1
        datos = _condiciones(trabajador, miembro, jornada)
        if datos is None:
            if trabajador.cuartel_asignado.huerto.tipo_unidad not in ('CAPACHO', 'BIN'):
                diagnostico['otra_unidad_o_modalidad'] += 1
            else:
                diagnostico['configuracion_invalida'] += 1
            continue
        datos['control'] = _control(datos, str(trabajador.qr_uuid), sal_busqueda)
        del datos['tarifa'], datos['tarifa_bin']
        trabajadores.append(dict(datos, qr=str(trabajador.qr_uuid),
                                 etiqueta='Trabajador ' + str(trabajador.qr_uuid)[:8],
                                 nombre=trabajador.usuario.get_full_name() or 'Trabajador ' + str(trabajador.qr_uuid)[:8],
                                 cuartel=trabajador.cuartel_asignado.nombre,
                                 huerto=trabajador.cuartel_asignado.huerto.nombre,
                                 predio=trabajador.cuartel_asignado.huerto.predio.nombre,
                                 predio_id=identificador_offline(trabajador.cuartel_asignado.huerto.predio_id),
                                 cuadrilla_nombre=miembro.cuadrilla.nombre if miembro else None,
                                 ultima=trabajador.ultima_entrega_en.isoformat() if trabajador.ultima_entrega_en else None))
        # Huella por jornada para buscar el RUT completo sin descargarlo como texto.
        trabajadores[-1]['rut_busqueda'] = hashlib.sha256(
            (sal_busqueda + ':' + clave_rut_busqueda(trabajador.pk)).encode('utf-8')).hexdigest()
    jornadas = {j.cuadrilla_id: j for j in JornadaCuadrilla.objects.filter(
        fecha=fecha, cuadrilla_id__in=[g.pk for g in cuadrillas])}
    grupos = []
    for g in cuadrillas:
        j = jornadas.get(g.pk)
        modalidad = j.modalidad_pago if j else g.modalidad_pago
        huerto = g.cuartel.huerto
        valido = not (j and j.cerrada_en) and huerto.tarifa_pago >= 0 and (
            modalidad == 'INDIVIDUAL' or huerto.tipo_unidad == 'BIN')
        grupos.append(dict(id=str(g.pk), nombre=g.nombre, cuartel_id=identificador_offline(g.cuartel_id),
                           cuartel=g.cuartel.nombre, huerto=huerto.nombre, predio=huerto.predio.nombre,
                           modalidad=modalidad, cerrada=bool(j and j.cerrada_en),
                           control_bin=control_bin(g, modalidad, sal_busqueda) if valido else None))
    paquete = {'version': 2, 'propietario': str(request.user.trabajador.qr_uuid),
               'fecha_operativa': fecha.isoformat(), 'desde': ahora.isoformat(), 'hasta': hasta.isoformat(),
               'intervalo': intervalo_minimo(), 'trabajadores': trabajadores, 'cuadrillas': grupos,
               'busqueda_sal': sal_busqueda, 'regla_autorizacion': 2,
               'cuarteles_autorizados': sorted(identificador_offline(pk) for pk in cuarteles)}
    # No renovar la sesión en cada actualización automática de datos.
    if request.session.get('preparar_jornada'):
        request.session['preparar_jornada'] = False
    if request.session.get('jornada_offline_autorizada') is not True:
        request.session['jornada_offline_autorizada'] = True
    if limite is None:
        request.session['jornada_offline_hasta'] = hasta.isoformat()
    diagnostico['descargados'] = len(trabajadores)
    # Comparar con el catálogo firmado; nunca confiar en asignaciones enviadas por el celular.
    campos_catalogo = ('version', 'propietario', 'hasta', 'intervalo', 'busqueda_sal',
                      'regla_autorizacion', 'cuarteles_autorizados', 'fecha_operativa')
    iguales = isinstance(anterior, dict) and all(anterior.get(campo) == paquete[campo] for campo in campos_catalogo)
    # El orden natural de MongoDB no representa un cambio de autorización.
    if iguales:
        iguales = all(anterior.get(campo) == paquete[campo] or (isinstance(anterior.get(campo), list) and
                      sorted(json.dumps(item, sort_keys=True) for item in anterior[campo]) ==
                      sorted(json.dumps(item, sort_keys=True) for item in paquete[campo]))
                      for campo in ('trabajadores', 'cuadrillas'))
    if iguales:
        return JsonResponse({'sin_cambios': True, 'propietario': paquete['propietario'], 'hasta': paquete['hasta']})
    # Solo los nombres necesarios para identificar la entrega; nunca RUT ni credenciales.
    return JsonResponse({'propietario': paquete['propietario'], 'jornada': paquete, 'firma': signing.dumps(paquete, salt=SAL, compress=True), 'diagnostico': diagnostico})


@require_POST
@never_cache
def sincronizar(request):
    error = autorizado(request)
    if error is not None:
        return error
    try:
        if len(request.body) > 2000000:
            raise ValidationError('La entrega supera el tamaño permitido.')
        datos = json.loads(request.body)
        if not isinstance(datos, dict) or any(not isinstance(datos.get(campo), str) for campo in ('firma', 'uuid', 'fecha')):
            raise ValidationError('Faltan los identificadores, la firma o la fecha de la entrega.')
        paquete = signing.loads(datos['firma'], salt=SAL)
        if paquete['propietario'] != str(request.user.trabajador.qr_uuid):
            raise PermissionDenied
        clave = uuid.UUID(datos['uuid'])
        momento = parse_datetime(datos['fecha'])
        if momento is None or timezone.is_naive(momento) or isinstance(datos.get('cantidad'), bool) or datos.get('cantidad') != 1:
            raise ValidationError('La entrega debe contener fecha con zona horaria y exactamente 1 capacho.')
        if datos.get('tipo') == 'bin':
            grupo = next((g for g in paquete['cuadrillas'] if g['id'] == datos.get('cuadrilla')), None)
            if not grupo or not grupo.get('control_bin'):
                raise PermissionDenied
            dia = timezone.localdate(momento).isoformat()
            if (dia != paquete.get('fecha_operativa') or momento > timezone.now() + timedelta(seconds=60)
                    or not parse_datetime(paquete['desde']) <= momento <= parse_datetime(paquete['hasta'])):
                raise ValidationError('La hora del bin no pertenece a la jornada preparada.')
            bin_, creado = registrar_bin(usuario=request.user, cuadrilla_id=grupo['id'], entrega_uuid=clave,
                captura=momento, fecha_operativa=dia, control=(grupo['control_bin'], paquete['busqueda_sal']))
            return JsonResponse({'confirmado': str(bin_.pk), 'creado': creado})
        if datos.get('tipo', 'entrega') != 'entrega' or not isinstance(datos.get('qr'), str):
            raise ValidationError('Operación sin identificar.')
        qr = uuid.UUID(datos['qr'])
        original = next((item for item in paquete['trabajadores'] if item['qr'] == str(qr)), None)
        if not original:
            raise PermissionDenied
        # La caducidad limita cuándo se captura, no cuánto puede esperar la cola.
        if not parse_datetime(paquete['desde']) <= momento <= parse_datetime(paquete['hasta']) or momento > timezone.now() + timedelta(seconds=60):
            raise ValidationError('La hora de entrega no pertenece a la jornada preparada. Requiere revisión.')
        anterior = RegistroCosecha.objects.filter(entrega_uuid=clave).first()
        if anterior is not None:
            if anterior.trabajador.qr_uuid != qr or anterior.cantidad != 1 or anterior.registrada_en != momento.replace(microsecond=momento.microsecond // 1000 * 1000):
                raise ValidationError('El UUID ya identifica una entrega diferente.')
            # Confirmar un reintento antes de revisar cambios de asignación o precio.
            from .trazabilidad import confirmar
            confirmar(anterior)
            return JsonResponse({'confirmado': str(clave), 'creado': False})
        try:
            trabajador, miembro = trabajador_para_entrega(request.user, qr, con_ubicacion=True)
        except PermissionDenied:
            trabajador, miembro = None, None
        if trabajador and not trabajador.cuartel_asignado_id:
            trabajador = None
        # Usar solo la membresía autorizada de esta lectura. El servicio vuelve
        # a validar la asignación antes de guardar.
        jornada = obtener_jornada(miembro.cuadrilla, timezone.localdate(momento)) if miembro else None
        actual = _condiciones(trabajador, miembro, jornada) if trabajador else None
        comparables = ('cuartel_id', 'huerto_id', 'unidad', 'cuadrilla')
        condiciones = False
        if trabajador and not actual and original.get('cuadrilla'):
            if miembro and str(miembro.cuadrilla_id) == original['cuadrilla'] and motivo_cierre(jornada):
                return JsonResponse({'error': motivo_cierre(jornada) + ' El pendiente se conserva para revisión.',
                                     'conflicto': True, 'codigo': 'jornada_cerrada',
                                     'error_usuario': motivo_cierre(jornada) + ' Revisa el pendiente.'}, status=409)
        if actual:
            if 'control' in original:
                condiciones = constant_time_compare(original['control'], _control(actual, str(qr), paquete['busqueda_sal']))
            else:
                condiciones = (actual['tarifa'] == original.get('tarifa') and
                               actual['tarifa_bin'] == original.get('tarifa_bin'))
        if original.get('predio_id') is not None and trabajador and trabajador.cuartel_asignado and original['predio_id'] != identificador_offline(trabajador.cuartel_asignado.huerto.predio_id):
            raise ValidationError('Cambió el predio de la entrega. Conserva el pendiente para revisión.')
        # Los paquetes v1 y sus pendientes siguen siendo válidos como pago individual.
        if (not condiciones or actual['modalidad'] != original.get('modalidad', 'INDIVIDUAL') or
                any(actual[campo] != original.get(campo) for campo in comparables)):
            return JsonResponse({'error': 'Cambió la asignación o sus condiciones. Revisa este pendiente; no se ha eliminado.',
                                 'conflicto': True, 'anterior': {campo: original.get(campo) for campo in comparables},
                                 'actual': {campo: actual[campo] for campo in comparables} if actual else None}, status=409)
        original = dict(original, tarifa=actual['tarifa'], tarifa_bin=actual['tarifa_bin'])
        registro, creado = registrar_cosecha(usuario=request.user, trabajador_qr=qr, cantidad=1,
                                             entrega_uuid=clave, registrada_offline_en=momento, instantanea_offline=original)
        return JsonResponse({'confirmado': str(registro.entrega_uuid), 'creado': creado})
    except PermissionDenied:
        mensaje = 'La jornada pertenece a otra cuenta o no autoriza este trabajador.'
        return JsonResponse({'error': mensaje, 'error_usuario': mensaje, 'fase': 'sincronizacion'}, status=403)
    except ValidationError as error:
        mensaje = ' '.join(error.messages)
        return JsonResponse({'error': mensaje, 'error_usuario': mensaje, 'fase': 'sincronizacion', 'conflicto': True}, status=409)
    except (ValueError, TypeError, KeyError, signing.BadSignature):
        return JsonResponse({'error': 'La entrega o la firma de jornada no son válidas. El pendiente se conserva.'}, status=400)
    except Exception as error:
        # Identificador de diagnóstico sin parámetros SQL, personas ni credenciales.
        referencia = uuid.uuid4().hex[:12]
        cadena, actual, vistos = [], error, set()
        while actual is not None and id(actual) not in vistos:
            vistos.add(id(actual)); cadena.append(type(actual).__name__)
            actual = actual.__cause__ or actual.__context__
        logger.error('Sincronización %s: %s', referencia, ' -> '.join(cadena))
        return JsonResponse({'error': 'Error del servidor. Conserva el pendiente y comunica la referencia a quien administra AgroKODIT.',
                             'referencia': referencia, 'estado': 'pendiente'}, status=500)


@require_GET
def pantalla_publica(request):
    from .reportes_jornada import habilitados
    # Se reutiliza exactamente el formulario de Entregas, sin consultar usuarios.
    formulario = RegistroCosechaForm(preparar_selector=False)
    # Sin request: tampoco ejecuta context processors, sesión, mensajes ni CSRF.
    contenido = render_to_string('administracion/planillera.html', {
        'formulario': formulario, 'datos_trabajadores': {}, 'offline_publica': True, 'reportes_preparados': habilitados(),
    })
    respuesta = HttpResponse(contenido)
    respuesta['Cache-Control'] = 'public, max-age=0, must-revalidate'
    return respuesta
