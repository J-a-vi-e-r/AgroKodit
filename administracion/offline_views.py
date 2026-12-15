"""Jornadas firmadas y sincronización; nunca confía en una sesión local."""
import json
import uuid
import logging
import hashlib
from datetime import timedelta

from django.core import signing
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
from .models import RegistroCosecha
from .permisos import es_planillera
from .services import registrar_cosecha, identificador_offline
from .servicios_cuadrillas import miembro_actual, disponibilidad, motivo_cierre, cuadrillas_asignadas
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


def asignacion(trabajador, usuario, fecha=None):
    cuartel = trabajador.cuartel_asignado
    try:
        miembro, jornada = disponibilidad(usuario, trabajador, fecha)
    except PermissionDenied:
        return None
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
    for trabajador in trabajadores_cosecha(request.user):
        diagnostico['autorizados'] += 1
        datos = asignacion(trabajador, request.user)
        if datos is None:
            if not trabajador.cuartel_asignado_id:
                diagnostico['sin_cuartel'] += 1
            else:
                miembro = miembro_actual(trabajador)
                if trabajador.cuartel_asignado.huerto.tipo_unidad not in ('CAPACHO', 'BIN'):
                    diagnostico['otra_unidad_o_modalidad'] += 1
                else:
                    diagnostico['configuracion_invalida'] += 1
            continue
        miembro = miembro_actual(trabajador)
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
    grupos = [{'id': str(g.pk), 'nombre': g.nombre, 'cuartel_id': identificador_offline(g.cuartel_id),
               'cuartel': g.cuartel.nombre, 'huerto': g.cuartel.huerto.nombre,
               'modalidad': g.modalidad_pago} for g in cuadrillas_asignadas(request.user)]
    paquete = {'version': 2, 'propietario': str(request.user.trabajador.qr_uuid),
               'fecha_operativa': timezone.localdate(ahora).isoformat(), 'desde': ahora.isoformat(), 'hasta': hasta.isoformat(),
               'intervalo': intervalo_minimo(), 'trabajadores': trabajadores, 'cuadrillas': grupos,
               'busqueda_sal': sal_busqueda, 'regla_autorizacion': 2,
               'cuarteles_autorizados': sorted(identificador_offline(pk) for pk in cuarteles_autorizados(request.user))}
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
        iguales = all(isinstance(anterior.get(campo), list) and
                      sorted(json.dumps(item, sort_keys=True) for item in anterior[campo]) ==
                      sorted(json.dumps(item, sort_keys=True) for item in paquete[campo])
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
        if not isinstance(datos, dict) or any(not isinstance(datos.get(campo), str) for campo in ('firma', 'uuid', 'qr', 'fecha')):
            raise ValidationError('Faltan los identificadores, la firma o la fecha de la entrega.')
        paquete = signing.loads(datos['firma'], salt=SAL)
        if paquete['propietario'] != str(request.user.trabajador.qr_uuid):
            raise PermissionDenied
        clave = uuid.UUID(datos['uuid'])
        qr = uuid.UUID(datos['qr'])
        momento = parse_datetime(datos['fecha'])
        if momento is None or timezone.is_naive(momento) or isinstance(datos.get('cantidad'), bool) or datos.get('cantidad') != 1:
            raise ValidationError('La entrega debe contener fecha con zona horaria y exactamente 1 capacho.')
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
        trabajador = trabajadores_cosecha(request.user).filter(qr_uuid=qr).first()
        actual = asignacion(trabajador, request.user, fecha=timezone.localdate(momento)) if trabajador else None
        comparables = ('cuartel_id', 'huerto_id', 'unidad', 'cuadrilla')
        condiciones = False
        if trabajador and not actual and original.get('cuadrilla'):
            miembro, jornada = disponibilidad(request.user, trabajador, timezone.localdate(momento))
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
