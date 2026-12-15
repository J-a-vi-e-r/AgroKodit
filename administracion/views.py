from bson import ObjectId
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required, user_passes_test
from .models import Predio, Huerto, Trabajador, Cuartel, Cuadrilla, AsignacionJefeCuadrilla
from django.http import Http404, JsonResponse
from django.contrib.auth.models import User
from django.contrib import messages
from django.views.decorators.http import require_POST
from django.views.decorators.http import require_http_methods
from django.core.exceptions import PermissionDenied, ValidationError
from .forms import RegistroCosechaForm, BinCuadrillaForm, CuadrillaForm
from .servicios_cuadrillas import cuadrillas_asignadas, obtener_jornada, resumen_jornada, registrar_bin, cerrar_jornada, datos_modalidad_lote
from django.urls import reverse
from .permisos import (es_planillera, es_jefe_cuadrilla, es_recursos_humanos, exigir_administrador, exigir_administrador_lectura,
                       ids_administradores, es_administrador_lectura as es_administrador)
from .personal import (AltaPersonalForm, CARGOS_ADMIN, CARGOS_OPERATIVOS, cargo_canonico,
                       exigir_gestor, exigir_gestor_lectura, personal_visible, registrar_personal, editar_personal, establecer_estado,
                       pendiente_de_asignacion)
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.db import DatabaseError, IntegrityError
from django.views.decorators.debug import sensitive_post_parameters
from .services import registrar_cosecha
from . import actividad
from .control_entregas import intervalo_minimo
from .integridad import (PredioValidadoForm, CrearHuertoForm, EditarHuertoForm,
                        CuartelValidadoForm, TarifaHuertoForm, convertir_clave_geografica,
                        eliminar_geografico, obtener_geografico)
from .reportes_jornada import habilitados as reportes_habilitados
import uuid
from decimal import Decimal, InvalidOperation
from pymongo.errors import PyMongoError
from .diagnostico_tiempos import marcar_fase, vista_medida

def es_admin(user):
    return es_administrador(user)

@login_required
@never_cache
@vista_medida
def inicio(request):
    marcar_fase('permisos')
    if es_planillera(request.user) and not es_administrador(request.user):
        return redirect('planillera')
    if es_jefe_cuadrilla(request.user) and not es_administrador(request.user):
        return redirect('jefe_cuadrilla')
    if es_recursos_humanos(request.user) and not es_administrador(request.user):
        return redirect('recursos_humanos')
    contexto = {}

    if es_administrador(request.user):
        if  request.method == 'POST' and 'actualizar_tarifa' in request.POST:
            try:
                huerto_editar = obtener_geografico(Huerto, request.POST.get('huerto_id'))
            except Http404:
                messages.error(request, 'Selecciona un huerto válido.')
                return redirect('inicio')
            formulario = TarifaHuertoForm(request.POST, instance=huerto_editar)
            if formulario.is_valid():
                formulario.save()
                if actividad.activa() and formulario.has_changed():
                    actividad.registrar(request.user, 'tarifas', 'tarifa', formulario.instance.pk)
                messages.success(request, 'Configuración actualizada. Las tarifas de entregas anteriores se conservan.')
            else:
                _avisar_validacion(request, formulario)

            return redirect('inicio')

        marcar_fase('datos')
        lista_huertos = Huerto.objects.prefetch_related('predio')
        contexto = {
            'lista_huertos': lista_huertos, 'reportes_preparados': reportes_habilitados(),
        }

    else:
        marcar_fase('datos')
        try:
            trabajador_actual = Trabajador.objects.get(usuario=request.user)
            if trabajador_actual.cargo.strip().casefold() not in ('temporero/a', 'temporero'):
                return render(request, 'administracion/cuenta_sin_perfil.html')
            tarifa = 0
            unidad = "unidades"

            if trabajador_actual.cuartel_asignado:
                huerto_actual = trabajador_actual.cuartel_asignado.huerto
                tarifa = huerto_actual.tarifa_pago
                unidad = huerto_actual.get_tipo_unidad_display()
            
            from .resumen_temporero import resumen_trabajador
            contexto = {
                'trabajador': trabajador_actual,
                'tarifa_kilo': tarifa,
                'unidad': unidad.lower(),
                **resumen_trabajador(trabajador_actual),
            }

        except Trabajador.DoesNotExist:
            return render(request, 'administracion/cuenta_sin_perfil.html')

    marcar_fase('respuesta')
    return render(request, 'administracion/inicio.html', contexto)


@login_required
@require_http_methods(['GET'])
@never_cache
def historial_temporero(request):
    from datetime import date, timedelta
    from django import forms
    from django.utils import timezone
    from .qr_views import temporero
    from .resumen_temporero import historial_periodo, calendario_trabajador, grafico_historial
    if not temporero(request.user):
        raise PermissionDenied('Este historial corresponde únicamente al Temporero/a.')
    # La identidad procede siempre de la sesión, nunca de parámetros de la URL.
    trabajador = request.user.trabajador
    hoy = timezone.localdate()
    fecha, error = hoy, None
    if 'fecha' in request.GET:
        try:
            fecha = forms.DateField(input_formats=['%Y-%m-%d']).clean(request.GET['fecha'])
            if fecha.year < 2 or fecha > hoy:
                raise ValidationError('Fecha fuera del intervalo permitido.')
        except ValidationError:
            fecha = hoy
            error = 'Selecciona una fecha válida, hasta el día de hoy. Se muestra hoy.'
    mes = fecha.replace(day=1)
    if 'mes' in request.GET:
        try:
            valor = request.GET['mes']
            if len(valor) != 7:
                raise ValueError
            mes = date.fromisoformat(valor + '-01')
            if mes.year < 2 or mes > hoy.replace(day=1):
                raise ValueError
            if (fecha.year, fecha.month) != (mes.year, mes.month):
                fecha = mes
        except ValueError:
            mes, fecha = hoy.replace(day=1), hoy
            error = 'Selecciona un mes válido, hasta el mes actual. Se muestra el mes actual.'
    periodo = historial_periodo(trabajador, max(date(2, 1, 1), fecha - timedelta(days=6)), fecha)
    contexto = {
        'historial': periodo[fecha], 'grafico': grafico_historial(periodo, fecha), 'fecha_historial': fecha,
        'hoy_historial': hoy, 'error_fecha': error,
    }
    parte = request.headers.get('X-Historial-Parte')
    # El mes visible solo evita reconstruir sus indicadores; el importe diario
    # se consulta de nuevo y la identidad sigue procediendo de la sesión.
    solo_detalle = (parte == 'dia' and request.headers.get('X-Historial-Mes') == mes.strftime('%Y-%m')
                    and request.headers.get('X-Historial-Hoy', hoy.isoformat()) == hoy.isoformat())
    if not solo_detalle:
        contexto['calendario'] = calendario_trabajador(trabajador, mes, fecha, hoy)
    if parte in ('dia', 'mes'):
        from django.template.loader import render_to_string
        from django.utils.cache import patch_vary_headers
        respuesta = {
            'fecha': fecha.isoformat(), 'mes': mes.strftime('%Y-%m'), 'hoy': hoy.isoformat(),
            'url': reverse('historial_temporero') + f'?mes={mes:%Y-%m}&fecha={fecha.isoformat()}',
            'con_cosecha': bool(contexto['historial']['cantidad_entregas']),
            'detalle': render_to_string('administracion/historial_detalle.html', contexto, request=request),
            'grafico': render_to_string('administracion/historial_grafico.html', contexto, request=request),
        }
        if not solo_detalle:
            respuesta['calendario'] = render_to_string('administracion/historial_calendario.html', contexto, request=request)
        resultado = JsonResponse(respuesta)
        patch_vary_headers(resultado, ['X-Historial-Parte', 'X-Historial-Mes', 'X-Historial-Hoy'])
        return resultado
    return render(request, 'administracion/historial_temporero.html', contexto)


@login_required
@require_http_methods(['GET', 'POST'])
@never_cache
def planillera(request):
    if not es_planillera(request.user):
        raise PermissionDenied('Solo Planillera/o puede acceder a este panel.')
    accion = request.POST.get('accion', '')
    from django.utils import timezone
    fecha_formulario = request.POST.get('fecha_operativa')
    es_cuadrilla = accion in ('bin', 'cerrar')
    respuesta_json = request.headers.get('X-Requested-With') == 'XMLHttpRequest' and not es_cuadrilla
    error_registro = None
    formulario_bin = BinCuadrillaForm(request.POST if request.method == 'POST' and es_cuadrilla else None,
                                    usuario=request.user, initial={'entrega_uuid': uuid.uuid4()})
    if request.method == 'POST' and es_cuadrilla and formulario_bin.is_valid():
        cuadrilla = formulario_bin.cleaned_data['cuadrilla']
        try:
            if accion == 'bin':
                _, creado = registrar_bin(usuario=request.user, cuadrilla_id=cuadrilla.pk, entrega_uuid=formulario_bin.cleaned_data['entrega_uuid'],
                                         fecha_operativa=fecha_formulario)
                mensaje = 'Bin registrado.' if creado else 'El bin ya estaba registrado; no se duplicó.'
            else:
                if reportes_habilitados():
                    raise ValidationError('Utiliza Finalizar jornada para revisar y conservar el reporte del cierre.')
                jornada = cerrar_jornada(usuario=request.user, cuadrilla_id=cuadrilla.pk, confirmado=formulario_bin.cleaned_data['confirmar'],
                                           fecha_operativa=fecha_formulario)
                mensaje = 'Jornada cerrada. No se admitirán nuevas entregas ni bines.'
        except ValidationError as error:
            formulario_bin.add_error(None, error)
        else:
            messages.success(request, mensaje)
            return redirect(reverse('planillera') + '?pestana=cuadrillas&cuadrilla=' + str(cuadrilla.pk))
    datos_entrega = request.POST.copy() if request.method == 'POST' and not es_cuadrilla else None
    if respuesta_json and datos_entrega is not None:
        qr = datos_entrega.get('trabajador_qr')
        if qr and datos_entrega.get('trabajador', '') in ('', qr):
            # El catálogo local utiliza el QR, nunca necesita conservar el RUT.
            try:
                from .forms import trabajadores_cosecha
                persona = trabajadores_cosecha(request.user).filter(qr_uuid=uuid.UUID(qr)).first()
                datos_entrega['trabajador'] = persona.pk if persona else ''
            except (ValueError, TypeError):
                datos_entrega['trabajador'] = ''
    formulario = RegistroCosechaForm(
        datos_entrega,
        initial={'entrega_uuid': uuid.uuid4()},
        usuario=request.user,
    )
    if request.method == 'POST' and not es_cuadrilla and formulario.is_valid():
        try:
            registro, creado = registrar_cosecha(
                usuario=request.user, trabajador_rut=formulario.cleaned_data['trabajador'].pk,
                cantidad=formulario.cleaned_data['cantidad'],
                entrega_uuid=formulario.cleaned_data['entrega_uuid'],
                trabajador_qr=formulario.cleaned_data.get('trabajador_qr'), fecha_operativa=fecha_formulario,
            )
        except ValidationError as error:
            formulario.add_error(None, error)
            error_registro = error
        else:
            detalle = '1 capacho' if registro.unidad_aplicada == 'CAPACHO' else f'{registro.cantidad:g} {registro.get_unidad_aplicada_display()}'
            mensaje = f'Entrega registrada: {detalle}'
            if registro.jornada_cuadrilla_id and registro.jornada_cuadrilla.modalidad_pago == 'COLECTIVO_BIN':
                mensaje += ' como aporte a cuadrilla.'
            if respuesta_json:
                return JsonResponse({'confirmado': str(registro.entrega_uuid), 'creado': creado,
                                     'mensaje': mensaje if creado else 'Esta entrega ya estaba registrada. No se duplicó.',
                                     'fecha': registro.registrada_en.isoformat() if registro.registrada_en else None})
            messages.success(request, mensaje if creado else 'La entrega ya estaba registrada; no se duplicó.')
            return redirect('planillera')
    if request.method == 'POST' and respuesta_json:
        errores = formulario.errors.get_json_data()
        codigo = next((e.get('code') for valores in errores.values() for e in valores if e.get('code')), 'validacion')
        explicacion = ' '.join(str(error) for valores in formulario.errors.values() for error in valores)
        if 'trabajador' in errores and any(e.get('code') == 'invalid_choice' for e in errores['trabajador']):
            codigo = 'trabajador_no_autorizado'
            explicacion = 'El trabajador ya no está disponible para tu jornada. Renueva las asignaciones con internet.'
        elif 'cantidad' in errores:
            explicacion = 'Cantidad: ' + ' '.join(str(e) for e in formulario.errors['cantidad'])
        elif 'trabajador_qr' in errores:
            explicacion = 'El QR no es válido. Cancela y vuelve a escanear al trabajador.'
        elif 'entrega_uuid' in errores:
            explicacion = 'No se pudo identificar esta entrega. Conserva el formulario y vuelve a abrir tu sesión.'
        espera = None
        if error_registro is not None:
            for detalle in error_registro.error_list:
                if detalle.code == 'cooldown':
                    codigo = 'cooldown'
                    espera = (detalle.params or {}).get('segundos')
        return JsonResponse({'error': explicacion, 'error_usuario': explicacion,
                             'codigo': codigo, 'fase': 'registro' if error_registro is not None else 'formulario',
                             'campos': [campo for campo in errores if campo != '__all__'],
                             'guardado': False, 'espera_segundos': espera}, status=409 if codigo == 'cooldown' else 400)
    # Reutilizar relaciones durante esta petición, sin cachear autorizaciones entre sesiones.
    formulario.fields['trabajador'].queryset = formulario.fields['trabajador'].queryset.prefetch_related(
        'usuario', 'cuartel_asignado__huerto__predio')
    modalidades = datos_modalidad_lote(formulario.fields['trabajador'].queryset, request.user)
    excluidos = [pk for pk, datos in modalidades.items() if datos is None]
    if excluidos:
        campo = formulario.fields['trabajador']
        campo.queryset = campo.queryset.exclude(pk__in=excluidos)
    datos_trabajadores = {}
    for trabajador in formulario.fields['trabajador'].queryset:
        cuartel = trabajador.cuartel_asignado
        datos_trabajadores[trabajador.pk] = {
            'qr_uuid': str(trabajador.qr_uuid) if trabajador.qr_uuid else '',
            'cuartel': cuartel.nombre if cuartel else 'Sin cuartel asignado',
            'huerto': cuartel.huerto.nombre if cuartel else '',
            'predio': cuartel.huerto.predio.nombre if cuartel else '',
            'ultima': trabajador.ultima_entrega_en.isoformat() if trabajador.ultima_entrega_en else None,
            'unidad': cuartel.huerto.get_tipo_unidad_display() if cuartel else '',
            'tipo_unidad': cuartel.huerto.tipo_unidad if cuartel else '',
        }
        datos_trabajadores[trabajador.pk].update(modalidades.get(trabajador.pk, {}))
    formulario_bin.fields['cuadrilla'].queryset = formulario_bin.fields['cuadrilla'].queryset.prefetch_related(
        'cuartel__huerto__predio')
    asignadas = list(formulario_bin.fields['cuadrilla'].queryset)
    seleccion = request.POST.get('cuadrilla') if es_cuadrilla else request.GET.get('cuadrilla')
    seleccionada = next((cuadrilla for cuadrilla in asignadas if str(cuadrilla.pk) == seleccion), asignadas[0] if asignadas else None)
    if not formulario_bin.is_bound and seleccionada:
        formulario_bin.initial['cuadrilla'] = seleccionada.pk
    resumen = _resumen_operativo(seleccionada)
    return render(request, 'administracion/planillera.html', {
        'formulario': formulario, 'datos_trabajadores': datos_trabajadores, 'intervalo_segundos': intervalo_minimo(),
        'fecha_operativa': timezone.localdate(),
        'formulario_bin': formulario_bin, 'resumen_cuadrilla': resumen, 'cuadrilla_actual': seleccionada, 'grupos_registro': asignadas,
        'reportes_preparados': reportes_habilitados(),
        'pestana_cuadrillas': es_cuadrilla or request.GET.get('pestana') == 'cuadrillas',
    })


@login_required
@require_http_methods(['GET'])
@never_cache
def resumen_cuadrilla_planillera(request, cuadrilla_id):
    if not es_planillera(request.user):
        raise PermissionDenied
    from django.template.loader import render_to_string
    cuadrilla = cuadrillas_asignadas(request.user).filter(pk=cuadrilla_id).first()
    if cuadrilla is None:
        raise PermissionDenied
    contexto = {'resumen_cuadrilla': _resumen_operativo(cuadrilla)}
    return JsonResponse({'indicadores': render_to_string('administracion/indicadores_cuadrilla.html', contexto),
                         'detalle': render_to_string('administracion/detalle_cuadrilla.html', contexto)})


@never_cache
@login_required
@require_http_methods(['GET'])
def registros_planillera(request):
    """Actividad confirmada por autor. Una asignación actual nunca prueba autoría."""
    from datetime import date
    from django.utils import timezone
    from . import trazabilidad
    from .models import BinCuadrilla, JornadaCuadrilla, RegistroCosecha, TrazabilidadCosecha
    from .services import identificador_offline
    from .servicios_cuadrillas import trabajadores_de_aportes
    from .templatetags.presentacion import cantidad_cl, unidad_cosecha

    if not es_planillera(request.user):
        raise PermissionDenied
    hoy = timezone.localdate()
    try:
        fecha = date.fromisoformat(request.GET.get('fecha', hoy.isoformat()))
        if fecha > hoy:
            raise ValueError
    except ValueError:
        return JsonResponse({'error': 'Elige una fecha válida hasta hoy.'}, status=400)

    grupos = {g.pk: g.nombre for g in cuadrillas_asignadas(request.user)}
    jornadas = {j.pk: j.cuadrilla_id for j in JornadaCuadrilla.objects.filter(
        fecha=fecha, cuadrilla_id__in=list(grupos))}
    filas = []

    def agregar(hora, jornada, persona, cantidad):
        grupo = jornadas.get(jornada)
        filas.append({'hora': timezone.localtime(hora).strftime('%H:%M:%S') if hora else '',
                      'grupo': str(grupo) if grupo else '', 'nombre': grupos.get(grupo, 'Sin cuadrilla'),
                      'persona': persona, 'cantidad': cantidad})

    for b in BinCuadrilla.objects.filter(jornada_id__in=list(jornadas), planillera=request.user):
        agregar(b.registrada_en, b.jornada_id, '', '1 bin')

    if trazabilidad.habilitada():
        entregas = list(RegistroCosecha.objects.filter(fecha=fecha).only(
            'entrega_uuid', 'trabajador_id', 'cantidad', 'unidad_aplicada', 'registrada_en', 'jornada_cuadrilla_id'))
        autor = identificador_offline(request.user.pk)
        ids = {clave for clave, usuario in TrazabilidadCosecha.objects.filter(
            entrega_uuid__in=[r.entrega_uuid for r in entregas], estado='CONFIRMADO'
        ).values_list('entrega_uuid', 'planillera_identificador') if usuario == autor}
        propias = [r for r in entregas if r.entrega_uuid in ids and
                   (not r.jornada_cuadrilla_id or r.jornada_cuadrilla_id in jornadas)]
        personas = trabajadores_de_aportes({r.trabajador_id for r in propias})
        for r in propias:
            nombre = personas[r.trabajador_id].usuario.get_full_name() or 'Nombre no disponible'
            unidad = unidad_cosecha(r.unidad_aplicada, r.cantidad) if r.unidad_aplicada else 'sin unidad histórica'
            agregar(r.registrada_en, r.jornada_cuadrilla_id, nombre, f'{cantidad_cl(r.cantidad)} {unidad}')
    filas.sort(key=lambda f: f['hora'], reverse=True)
    return JsonResponse({'filas': filas, 'trazabilidad': trazabilidad.habilitada()})


def _resumen_operativo(cuadrilla):
    jornada = obtener_jornada(cuadrilla) if cuadrilla else None
    datos = resumen_jornada(jornada, cuadrilla.modalidad_pago) if cuadrilla else resumen_jornada(None)
    salida = {k: datos[k] for k in ('cantidad_entregas', 'trabajadores_con_entregas',
                                    'cantidad_bines', 'cerrada', 'colectiva')}
    salida['jornada'] = {'pk': jornada.pk} if jornada else None
    filas = [{k: r[k] for k in ('uuid', 'nombre', 'cantidad', 'unidad', 'hora')} for r in datos['registros']]
    filas.extend({'hora': b.registrada_en, 'uuid': str(b.pk), 'bin': True} for b in datos['bines'])
    salida['operaciones'] = sorted(filas, key=lambda r: (bool(r['hora']), r['hora'], r['uuid']), reverse=True)
    return salida


def _contexto_formulario_cuadrilla(formulario, instancia=None):
    candidatos = formulario.candidatos_lectura
    if candidatos is None:
        candidatos = formulario.fields['trabajadores'].queryset
    return {
        'formulario': formulario, 'cuadrilla_editada': instancia,
        'candidatos': [{'trabajador': trabajador, 'valor': str(trabajador.pk),
                        'cuartel_id': str(trabajador.cuartel_asignado_id or '')}
                       for trabajador in candidatos],
        'seleccionados': set(str(valor) for valor in (formulario['trabajadores'].value() or [])),
        'unidades_cuarteles': {str(c.pk): c.huerto.tipo_unidad
                              for c in formulario.fields['cuartel'].queryset},
        'mapa_unidades_id': 'unidadesEditarCuadrilla' if instancia else 'unidadesCrearCuadrilla',
        'prefijo_integrantes': 'editar' if instancia else 'crear',
    }


def _fila_cuadrilla(cuadrilla, jefe=None):
    from .models import MiembroCuadrilla
    return {'cuadrilla': cuadrilla, 'jefe': jefe,
            'miembros': list(MiembroCuadrilla.objects.filter(cuadrilla_id=cuadrilla.pk).prefetch_related('trabajador__usuario'))}


@login_required
@require_http_methods(['GET', 'POST'])
@never_cache
def gestion_cuadrillas(request, cuadrilla_id=None):
    from django.shortcuts import get_object_or_404
    from django.db import IntegrityError
    from .models import Cuadrilla, MiembroCuadrilla
    from .servicios_cuadrillas import guardar_cuadrilla
    from .models import AsignacionJefeCuadrilla
    if request.method == 'GET':
        exigir_administrador_lectura(request.user)
    else:
        exigir_administrador(request.user)
    instancia = get_object_or_404(Cuadrilla, pk=cuadrilla_id) if cuadrilla_id else None
    ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest' and instancia is not None
    formulario = CuadrillaForm(request.POST if request.method == 'POST' else None, instancia=instancia,
                              auto_id='editar_%s' if instancia else 'id_%s')
    if request.method == 'POST' and formulario.is_valid():
        try:
            guardada = guardar_cuadrilla(usuario=request.user, datos=request.POST, instancia=instancia)
        except ValidationError as error:
            formulario.add_error(None, error)
        except IntegrityError:
            formulario.add_error(None, 'Una asignación cambió mientras guardabas. Recarga y revisa los integrantes antes de reintentar.')
        except (DatabaseError, RuntimeError, PyMongoError):
            formulario.add_error(None, 'No se pudo confirmar el guardado. Revisa el listado antes de reintentar; podría haberse guardado.')
        else:
            if ajax:
                from django.template.loader import render_to_string
                asignacion = AsignacionJefeCuadrilla.objects.filter(cuadrilla_id=guardada.pk).first() if formulario.asignaciones_habilitadas else None
                fila = _fila_cuadrilla(guardada, asignacion.jefe if asignacion else None)
                return JsonResponse({'ok': True, 'mensaje': 'Cuadrilla actualizada.', 'id': str(guardada.pk),
                                     'tarjeta': render_to_string('administracion/tarjeta_cuadrilla.html', {'fila': fila}, request=request)})
            messages.success(request, 'Cuadrilla actualizada.' if instancia else '✓ Creado: Cuadrilla creada.')
            return redirect('cuadrillas')
    if ajax:
        return render(request, 'administracion/formulario_cuadrilla.html',
                      _contexto_formulario_cuadrilla(formulario, instancia),
                      status=400 if request.method == 'POST' else 200)
    filas = []
    jefes = {a.cuadrilla_id: a.jefe for a in AsignacionJefeCuadrilla.objects.prefetch_related('jefe')} if formulario.asignaciones_habilitadas else {}
    # El formulario ya carga todos los cuarteles y su ubicación por lotes.
    # Reutilizarlos solo en este GET evita volver a consultar la misma geografía.
    cuarteles_formulario = {c.pk: c for c in formulario.fields['cuartel'].queryset}
    cuadrillas = list(Cuadrilla.objects.order_by('nombre').prefetch_related('planillera'))
    for cuadrilla in cuadrillas:
        if cuadrilla.cuartel_id in cuarteles_formulario:
            cuadrilla.cuartel = cuarteles_formulario[cuadrilla.cuartel_id]
    # Un solo lote de integrantes para las tarjetas, manteniendo sus relaciones originales.
    miembros = {}
    for miembro in MiembroCuadrilla.objects.filter(cuadrilla_id__in=[c.pk for c in cuadrillas]).prefetch_related('trabajador__usuario'):
        miembros.setdefault(miembro.cuadrilla_id, []).append(miembro)
    for cuadrilla in cuadrillas:
        filas.append({'cuadrilla': cuadrilla, 'jefe': jefes.get(cuadrilla.pk),
                      'miembros': miembros.get(cuadrilla.pk, [])})
    # La creación siempre tiene su propio formulario; editar nunca sustituye su contenido.
    creacion = _contexto_formulario_cuadrilla(CuadrillaForm(datos_lectura=formulario.datos_lectura) if instancia else formulario)
    from .observaciones import activas
    return render(request, 'administracion/cuadrillas.html', {
        'observaciones_activas': activas(),
        'formulario': formulario, 'cuadrilla_editada': instancia, 'filas_cuadrillas': filas,
        'creacion': creacion,
        'edicion': _contexto_formulario_cuadrilla(formulario, instancia) if instancia else None,
    })

@login_required
@user_passes_test(es_admin, login_url='inicio')
def obtener_nombre_usuario(request, rut):
    try:
        usuario = User.objects.get(username=rut)

        nombre_completo = f"{usuario.first_name} {usuario.last_name}".strip()

        if not nombre_completo:
            nombre_completo = "Usuario sin nombre registrado"

        # El grupo explícito determina el rol administrativo de negocio.
        if es_administrador(usuario):
            cargo = "Administrador"
        elif hasattr(usuario, 'trabajador') and usuario.trabajador.cargo:
            cargo = usuario.trabajador.cargo
        else:
            cargo = "Trabajador"

        return JsonResponse({
            'encontrado': True, 
            'nombre': nombre_completo,
            'cargo': cargo
        })
    except User.DoesNotExist:
        return JsonResponse({'encontrado': False})

def _consulta_personal(request, pagina=None):
    from django.http import QueryDict
    consulta = QueryDict(mutable=True)
    for clave in ('estado', 'asignacion', 'q', 'pagina'):
        if clave in request.GET and (clave != 'q' or es_administrador(request.user)):
            consulta[clave] = request.GET[clave]
    if pagina is not None and ('pagina' in consulta or pagina > 1):
        consulta['pagina'] = str(pagina)
    return consulta


def _destino_personal(usuario, request=None):
    destino = 'trabajadores' if es_administrador(usuario) else 'recursos_humanos'
    if request is not None:
        consulta = _consulta_personal(request).urlencode()
        return reverse(destino) + ('?' + consulta if consulta else '')
    return destino


@vista_medida
def _render_personal(request, formulario=None, status=200):
    marcar_fase('permisos')
    exigir_gestor_lectura(request.user)
    marcar_fase('datos')
    from django.http import HttpResponseBadRequest
    estado = request.GET.get('estado', 'todos')
    if estado not in ('todos', 'activos', 'inactivos'):
        return HttpResponseBadRequest('Selecciona activos, inactivos o todos.')
    asignacion = request.GET.get('asignacion', 'todos')
    if asignacion not in ('todos', 'pendientes'):
        return HttpResponseBadRequest('Selecciona todas las asignaciones o pendientes.')
    administrador = es_administrador(request.user)
    # Solo los datos necesarios para filtros y contadores globales. La ubicacion
    # y la supervision se cargan por lotes despues de seleccionar la pagina.
    perfiles = list(personal_visible(request.user).order_by('rut'))
    cuentas = {u.pk: u for u in User.objects.filter(pk__in=[p.usuario_id for p in perfiles])}
    administradores = set(ids_administradores())
    for perfil in perfiles:
        perfil.usuario = cuentas[perfil.usuario_id]
        perfil.pendiente_asignacion = pendiente_de_asignacion(perfil, administradores=administradores)
    activos = sum(p.usuario.is_active for p in perfiles)
    visibles_estado = [p for p in perfiles if estado == 'todos' or p.usuario.is_active == (estado == 'activos')]
    pendientes_estado = [p for p in visibles_estado if p.pendiente_asignacion]
    pendientes = len(pendientes_estado)
    filtrados = pendientes_estado if asignacion == 'pendientes' else visibles_estado
    busqueda = request.GET.get('q', '').strip() if administrador else ''
    if busqueda:
        texto = busqueda.casefold()
        rut = ''.join(c for c in texto if c not in '.- \t\r\n')
        filtrados = [p for p in filtrados if texto in p.usuario.get_full_name().casefold()
                     or (rut and rut in p.pk.replace('-', '').replace('.', '').casefold())]
    cantidad_resultados = len(filtrados)
    from django.core.paginator import Paginator
    pagina = Paginator(filtrados, 25).get_page(request.GET.get('pagina'))
    visibles = pagina.object_list
    marcar_fase('relaciones')
    from django.db.models import prefetch_related_objects
    asignaciones_resumen = {p.usuario_id: {'cuadrillas': set(), 'cuarteles': set()} for p in visibles}
    for perfil in visibles:
        perfil.cargo_formulario = cargo_canonico(perfil.cargo)
        perfil.es_jefe_personal = perfil.cargo_formulario == 'Jefe/a de Cuadrilla'
        perfil.cuadrillas_supervisadas = []
        perfil.es_planillera_personal = perfil.cargo_formulario == 'Planillera/o'
        perfil.cuadrillas_asignadas_personal = []
    jefes = {p.usuario_id: p for p in visibles if p.es_jefe_personal}
    from .panel_jefe import asignaciones_disponibles
    supervision_disponible = asignaciones_disponibles() if jefes else False
    grupos_jefes = {}
    if supervision_disponible:
        # Consultas separadas: Djongo no admite los JOIN de estas relaciones.
        asignaciones = list(AsignacionJefeCuadrilla.objects.filter(jefe_id__in=list(jefes)))
        grupos_jefes = {g.pk: g for g in Cuadrilla.objects.filter(
            pk__in=[a.cuadrilla_id for a in asignaciones]).order_by('nombre')}
    planilleras = {p.usuario_id: p for p in visibles if p.es_planillera_personal}
    grupos_planilleras = list(Cuadrilla.objects.filter(
        planillera_id__in=list(planilleras)).order_by('nombre')) if planilleras else []
    # Solo las ubicaciones/asignaciones de los perfiles visibles. Los criterios
    # de supervision y planillera siguen separados; se comparte la geografia.
    ubicaciones = {p.cuartel_asignado_id for p in visibles if p.cuartel_asignado_id is not None}
    ids_cuarteles = ubicaciones | {g.cuartel_id for g in grupos_jefes.values()} | {
        g.cuartel_id for g in grupos_planilleras}
    cuarteles = {c.pk: c for c in Cuartel.objects.filter(pk__in=list(ids_cuarteles))}
    prefetch_related_objects([cuarteles[pk] for pk in ubicaciones if pk in cuarteles], 'huerto__predio')
    campo_cuartel = Trabajador._meta.get_field('cuartel_asignado')
    for perfil in visibles:
        # La API de cache no cambia el FK, incluso si falta un documento antiguo.
        campo_cuartel.set_cached_value(perfil, cuarteles.get(perfil.cuartel_asignado_id))
    if supervision_disponible:
        for asignacion_jefe in asignaciones:
            grupo = grupos_jefes.get(asignacion_jefe.cuadrilla_id)
            if grupo is not None:
                cuartel = cuarteles.get(grupo.cuartel_id)
                jefes[asignacion_jefe.jefe_id].cuadrillas_supervisadas.append({
                    'nombre': grupo.nombre, 'cuartel': cuartel.nombre if cuartel else 'Cuartel no disponible'})
                resumen = asignaciones_resumen[asignacion_jefe.jefe_id]
                resumen['cuadrillas'].add(grupo.pk)
                if cuartel is not None:
                    resumen['cuarteles'].add(cuartel.pk)
        for perfil in jefes.values():
            perfil.cuadrillas_supervisadas.sort(key=lambda grupo: grupo['nombre'].casefold())
    if planilleras:
        # Mostrar todas las asignaciones reales, sin usar el cuartel personal como límite.
        for grupo in grupos_planilleras:
            cuartel = cuarteles.get(grupo.cuartel_id)
            planilleras[grupo.planillera_id].cuadrillas_asignadas_personal.append({
                'nombre': grupo.nombre, 'cuartel': cuartel.nombre if cuartel else 'Cuartel no disponible'})
            resumen = asignaciones_resumen[grupo.planillera_id]
            resumen['cuadrillas'].add(grupo.pk)
            if cuartel is not None:
                resumen['cuarteles'].add(cuartel.pk)
    candidatos = [p for p in visibles if p.pendiente_asignacion and p.usuario.is_active]
    ocupados = set()
    if candidatos and es_recursos_humanos(request.user):
        from .models import MiembroCuadrilla
        ocupados = set(MiembroCuadrilla.objects.filter(trabajador_id__in=[p.pk for p in candidatos])
                       .values_list('trabajador_id', flat=True))
    for perfil in visibles:
        perfil.cantidad_cuadrillas_personal = len(asignaciones_resumen[perfil.usuario_id]['cuadrillas'])
        perfil.cantidad_cuarteles_personal = len(asignaciones_resumen[perfil.usuario_id]['cuarteles'])
        perfil.asignable_rrhh = (es_recursos_humanos(request.user) and perfil.pendiente_asignacion
                                and perfil.usuario.is_active and perfil.pk not in ocupados)
    marcar_fase('formularios')
    alta = formulario if formulario is not None else AltaPersonalForm(usuario=request.user)
    # ModelChoiceIterator respeta la precarga de este queryset. Materializarlo una
    # vez sirve tanto al alta como a las opciones, sin cambiar la validación POST.
    cuarteles_personal = list(alta.fields['cuartel_id'].queryset)
    consulta = _consulta_personal(request, pagina.number)
    filtros = consulta.copy()
    filtros.pop('pagina', None)
    marcar_fase('respuesta')
    return render(request, 'administracion/trabajadores.html', {
        'pagina_personal': pagina, 'busqueda_personal': busqueda,
        'cantidad_resultados_personal': cantidad_resultados,
        'consulta_personal': consulta.urlencode(),
        'consulta_filtros_personal': filtros.urlencode(),
        'lista_trabajadores': visibles, 'lista_cuarteles': cuarteles_personal, 'lista_predios': Predio.objects.all(),
        'formulario_alta': alta,
        'abrir_alta': formulario is not None, 'filtro_estado': estado, 'cantidad_activos': activos,
        'cantidad_inactivos': len(perfiles) - activos, 'gestion_personal': True,
        'filtro_asignacion': asignacion, 'cantidad_pendientes_asignacion': pendientes,
        'es_panel_rrhh': not administrador,
        'supervision_disponible': supervision_disponible,
        'cargos_personal': CARGOS_ADMIN if administrador else CARGOS_OPERATIVOS,
    }, status=status)


@login_required
@require_http_methods(['GET'])
@never_cache
def trabajadores(request):
    return _render_personal(request)


@login_required
@require_http_methods(['GET'])
@never_cache
@vista_medida
def detalle_personal(request, rut):
    marcar_fase('permisos')
    consulta = personal_visible(request.user, rut=rut)
    marcar_fase('datos')
    trabajador = get_object_or_404(consulta.prefetch_related(
        'usuario', 'cuartel_asignado__huerto__predio'), pk=rut)
    cargo = cargo_canonico(trabajador.cargo)
    tipo = 'jefe' if cargo == 'Jefe/a de Cuadrilla' else 'planillera' if cargo == 'Planillera/o' else 'trabajador'
    disponible = True
    grupos = []
    marcar_fase('relaciones')
    if tipo == 'jefe':
        from .panel_jefe import asignaciones_disponibles
        disponible = asignaciones_disponibles()
        if disponible:
            claves = list(AsignacionJefeCuadrilla.objects.filter(jefe_id=trabajador.usuario_id)
                          .values_list('cuadrilla_id', flat=True))
            grupos = list(Cuadrilla.objects.filter(pk__in=claves).order_by('nombre'))
    elif tipo == 'planillera':
        grupos = list(Cuadrilla.objects.filter(planillera_id=trabajador.usuario_id).order_by('nombre'))
    cuarteles = {c.pk: c for c in Cuartel.objects.filter(pk__in=list({g.cuartel_id for g in grupos}))}
    asignaciones = [{'nombre': g.nombre, 'cuartel': cuarteles[g.cuartel_id].nombre
                     if g.cuartel_id in cuarteles else 'Cuartel no disponible'} for g in grupos]
    if tipo == 'jefe':
        asignaciones.sort(key=lambda grupo: grupo['nombre'].casefold())
    cuartel = trabajador.cuartel_asignado
    huerto = getattr(cuartel, 'huerto', None)
    predio = getattr(huerto, 'predio', None)
    marcar_fase('respuesta')
    return JsonResponse({
        'nombre': trabajador.usuario.get_full_name() or 'Nombre no registrado',
        'rut': trabajador.rut_formateado, 'cargo': trabajador.cargo,
        'estado': 'Activo' if trabajador.usuario.is_active else 'Inactivo',
        'tipo': tipo, 'supervision_disponible': disponible, 'cuadrillas': asignaciones,
        'ubicacion': {'predio': getattr(predio, 'nombre', '') or 'Sin asignar',
                      'huerto': getattr(huerto, 'nombre', '') or 'Sin asignar',
                      'cuartel': getattr(cuartel, 'nombre', '') or 'Sin asignar'},
    })


@login_required
@require_http_methods(['GET', 'POST'])
@never_cache
@sensitive_post_parameters('password')
def registrar_trabajador(request):
    exigir_gestor(request.user)
    if request.method == 'GET':
        return _render_personal(request)
    formulario = AltaPersonalForm(request.POST, usuario=request.user)
    if formulario.is_valid():
        try:
            registrar_personal(usuario=request.user, datos=request.POST)
        except ValidationError as error:
            formulario.add_error(None, error)
        except IntegrityError:
            formulario.add_error(None, 'La cuenta ya fue registrada o cambió durante el alta. Revisa la lista antes de reintentar.')
        except (DatabaseError, RuntimeError, PyMongoError):
            formulario.add_error(None, 'No se pudo confirmar el alta. Revisa la lista antes de volver a registrarla; podría haberse guardado.')
        else:
            messages.success(request, '✓ Creado: Trabajador y cuenta registrados correctamente.')
            return redirect(_destino_personal(request.user, request))
    return _render_personal(request, formulario, status=400)

@login_required
@require_POST
def editar_trabajador(request, rut):
    trabajador = get_object_or_404(personal_visible(request.user), pk=rut)
    try:
        editar_personal(usuario=request.user, trabajador=trabajador, datos=request.POST)
    except ValidationError as error:
        messages.error(request, ' '.join(error.messages))
    else:
        messages.success(request, 'Asignación y cargo actualizados. El historial anterior se conserva.')
    return redirect(_destino_personal(request.user, request))


@login_required
@require_POST
def estado_trabajador(request, rut):
    trabajador = get_object_or_404(personal_visible(request.user), pk=rut)
    valor = request.POST.get('activo')
    try:
        if valor not in ('0', '1'):
            raise ValidationError('Selecciona un estado válido.')
        establecer_estado(usuario=request.user, trabajador=trabajador, activo=valor == '1')
    except ValidationError as error:
        messages.error(request, ' '.join(error.messages))
    else:
        messages.success(request, 'Cuenta activada.' if valor == '1' else 'Cuenta desactivada. Sus cosechas, QR e historial se conservan.')
    return redirect(_destino_personal(request.user, request))

@login_required
@require_POST
def eliminar_trabajador(request, rut):
    # Compatibilidad con formularios antiguos: esta ruta ya nunca elimina registros.
    trabajador = get_object_or_404(personal_visible(request.user), pk=rut)
    try:
        establecer_estado(usuario=request.user, trabajador=trabajador, activo=False)
    except ValidationError as error:
        messages.error(request, ' '.join(error.messages))
    else:
        messages.success(request, 'Se desactivó la cuenta; no se eliminó el trabajador ni su historial.')
    return redirect(_destino_personal(request.user, request))

def _resumen_superficie(cuarteles):
    """Suma solo superficies válidas; no representa el área total del terreno."""
    total = Decimal('0')
    conocidos = 0
    for cuartel in cuarteles:
        try:
            superficie = Decimal(str(cuartel['hectareas']))
        except (InvalidOperation, TypeError, ValueError):
            superficie = None
        if superficie is not None and superficie.is_finite() and superficie > 0:
            conocidos += 1
            total += superficie
        else:
            superficie = None
        cuartel['superficie_disponible'] = superficie
    return {'superficie': total if conocidos else None,
            'superficies_faltantes': len(cuarteles) - conocidos,
            'cantidad_cuarteles': len(cuarteles)}


def _preparar_detalles_geograficos(predios, huertos):
    """Prepara datos de lectura con tres consultas simples, sin JOIN ni escrituras."""
    por_predio = {predio.pk: predio for predio in predios}
    cuarteles_por_huerto = {}
    for cuartel in Cuartel.objects.values('id', 'nombre', 'huerto_id', 'hectareas').order_by('nombre', 'id'):
        cuarteles_por_huerto.setdefault(cuartel['huerto_id'], []).append(cuartel)
    huertos_por_predio = {}
    for huerto in huertos:
        predio = por_predio.get(huerto.predio_id)
        if predio is not None:
            # Cachea la relación en memoria para las tarjetas; nunca llama a save().
            huerto.predio = predio
        cuarteles = cuarteles_por_huerto.get(huerto.pk, [])
        huerto.detalle = {'cuarteles': cuarteles, 'predio': predio,
                         'unidad': dict(Huerto.UNIDADES_COSECHA).get(huerto.tipo_unidad, 'Unidad no configurada'),
                         **_resumen_superficie(cuarteles)}
        huertos_por_predio.setdefault(huerto.predio_id, []).append(huerto)
    for predio in predios:
        asociados = huertos_por_predio.get(predio.pk, [])
        cuarteles = [cuartel for huerto in asociados for cuartel in huerto.detalle['cuarteles']]
        predio.detalle = {'huertos': asociados, **_resumen_superficie(cuarteles)}


@login_required
@user_passes_test(es_admin, login_url='inicio')
def lista_predios(request, formulario_creacion=None, status=200):

    los_predios = list(Predio.objects.all())
    los_huertos = list(Huerto.objects.order_by('nombre', 'id'))
    _preparar_detalles_geograficos(los_predios, los_huertos)
    
    contexto = {
        'lista_predios': los_predios, 'formulario_creacion': formulario_creacion,
    }

    return render(request, 'administracion/predios.html', contexto, status=status)

@login_required
@user_passes_test(es_admin, login_url='inicio')
def crear_predio(request):
    if request.method != 'POST':
        from django.http import HttpResponseNotAllowed
        return HttpResponseNotAllowed(['POST'])
    formulario = PredioValidadoForm(request.POST)
    if formulario.is_valid():
        formulario.save()
        actividad.registrar(request.user, 'predios', 'crear', formulario.instance.pk)
        messages.success(request, '✓ Creado: Predio registrado.')
    else:
        return lista_predios(request, formulario, status=400)
    return redirect('predios')

@login_required
@user_passes_test(es_admin, login_url='inicio')
def editar_predio(request, predio_id):
    if request.method == 'POST':
        predio = obtener_geografico(Predio, predio_id)
        formulario = PredioValidadoForm(request.POST, instance=predio)
        if formulario.is_valid():
            formulario.save()
            if actividad.activa() and formulario.has_changed():
                actividad.registrar(request.user, 'predios', 'editar', formulario.instance.pk)
        else:
            _avisar_validacion(request, formulario)

    return redirect('predios')

@login_required
@user_passes_test(es_admin, login_url='inicio')
@require_POST
def eliminar_predio(request, predio_id):
    _eliminar_sin_cascada(request, obtener_geografico(Predio, predio_id))
    return redirect('predios')

@login_required
@user_passes_test(es_admin, login_url='inicio')
@vista_medida
def lista_huertos(request, formulario_creacion=None, status=200):

    marcar_fase('datos')
    los_huertos = list(Huerto.objects.all())

    los_predios = list(Predio.objects.all())
    _preparar_detalles_geograficos(los_predios, los_huertos)

    contexto = {
        'lista_huertos': los_huertos,
        'lista_predios': los_predios, 'formulario_creacion': formulario_creacion,
    }

    marcar_fase('respuesta')
    return render(request, 'administracion/huertos.html', contexto, status=status)

@login_required
@user_passes_test(es_admin, login_url='inicio')
def crear_huerto(request):
    if request.method != 'POST':
        from django.http import HttpResponseNotAllowed
        return HttpResponseNotAllowed(['POST'])
    datos = request.POST.copy()
    datos['predio'] = datos.get('predio_id', '')
    formulario = CrearHuertoForm(datos)
    if formulario.is_valid():
        formulario.save()
        actividad.registrar(request.user, 'huertos', 'crear', formulario.instance.pk)
        messages.success(request, '✓ Creado: Huerto registrado.')
    else:
        return lista_huertos(request, formulario, status=400)
    return redirect('huertos')

@login_required
@user_passes_test(es_admin, login_url='inicio')
def editar_huerto(request, huerto_id):
    if request.method == 'POST':
        huerto = obtener_geografico(Huerto, huerto_id)
        formulario = EditarHuertoForm(request.POST, instance=huerto)
        if formulario.is_valid():
            formulario.save()
            if actividad.activa() and formulario.has_changed():
                actividad.registrar(request.user, 'huertos', 'editar', formulario.instance.pk)
        else:
            _avisar_validacion(request, formulario)

    return redirect('huertos')

@login_required
@user_passes_test(es_admin, login_url='inicio')
@require_POST
def eliminar_huerto(request, huerto_id):
    huerto = obtener_geografico(Huerto, huerto_id)
    ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    error = _eliminar_sin_cascada(request, huerto, notificar=not ajax)
    if ajax:
        if error is not None:
            return JsonResponse({'ok': False, 'mensaje': error['mensaje']}, status=error['estado'])
        try:
            # Confirmar el resultado antes de retirar la tarjeta de la interfaz.
            if Huerto.objects.filter(pk=huerto.pk).exists():
                raise DatabaseError
        except DatabaseError:
            return JsonResponse({'ok': False, 'mensaje': 'No se pudo confirmar la eliminación. Actualiza la lista antes de reintentar.'}, status=503)
        return JsonResponse({'ok': True, 'eliminado_id': str(huerto.pk), 'mensaje': 'Huerto eliminado.'})
    return redirect('huertos')

@login_required
@user_passes_test(es_admin, login_url='inicio')
def cuarteles(request):
    formulario = None
    if request.method == 'POST':
        datos = request.POST.copy()
        datos['huerto'] = datos.get('huerto_id', '')
        formulario = CuartelValidadoForm(datos)
        if formulario.is_valid():
            formulario.save()
            actividad.registrar(request.user, 'cuarteles', 'crear', formulario.instance.pk)
            messages.success(request, '✓ Creado: Cuartel registrado.')
            return redirect('cuarteles')
    
    lista_huertos = list(Huerto.objects.prefetch_related('predio'))
    huertos_por_id = {h.pk: h for h in lista_huertos}
    lista_cuarteles = list(Cuartel.objects.all())
    for cuartel in lista_cuarteles:
        if cuartel.huerto_id in huertos_por_id:
            cuartel.huerto = huertos_por_id[cuartel.huerto_id]

    return render(request, 'administracion/cuarteles.html', {
        'lista_cuarteles': lista_cuarteles,
        'lista_huertos': lista_huertos, 'formulario_creacion': formulario,
    }, status=400 if formulario is not None else 200)

@login_required
@user_passes_test(es_admin, login_url='inicio')
def editar_cuartel(request, cuartel_id):
    if request.method == 'POST':
        cuartel = obtener_geografico(Cuartel, cuartel_id)
        datos = request.POST.copy()
        datos['huerto'] = datos.get('huerto_id', '')
        formulario = CuartelValidadoForm(datos, instance=cuartel)
        if formulario.is_valid():
            formulario.save()
            if actividad.activa() and formulario.has_changed():
                actividad.registrar(request.user, 'cuarteles', 'editar', formulario.instance.pk)
        else:
            _avisar_validacion(request, formulario)
    return redirect('cuarteles')

@login_required
@user_passes_test(es_admin, login_url='inicio')
@require_POST
def eliminar_cuartel(request, cuartel_id):
    _eliminar_sin_cascada(request, obtener_geografico(Cuartel, cuartel_id))
    return redirect('cuarteles')


def _avisar_validacion(request, formulario):
    for campo, errores in formulario.errors.items():
        etiqueta = formulario.fields[campo].label or campo.replace('_', ' ') if campo in formulario.fields else ''
        for error in errores:
            messages.error(request, (str(etiqueta) + ': ' if etiqueta else '') + str(error))


def _eliminar_sin_cascada(request, objeto, notificar=True):
    try:
        eliminar_geografico(usuario=request.user, objeto=objeto)
        actividad.registrar(request.user, actividad.GEOGRAFIA[type(objeto)], 'eliminar', objeto.pk)
    except ValidationError as error:
        if notificar:
            for mensaje in error.messages:
                messages.error(request, mensaje)
        return {'estado': 409, 'mensaje': ' '.join(error.messages)}
    except DatabaseError:
        mensaje = 'No se pudo comprobar o eliminar el elemento. No se realiza ninguna eliminación en cascada; revisa sus dependencias antes de reintentar.'
        if notificar:
            messages.error(request, mensaje)
        return {'estado': 503, 'mensaje': mensaje}

def _opciones_geograficas(filas):
    opciones = list(filas)
    for opcion in opciones:
        if isinstance(opcion['id'], ObjectId):
            opcion['id'] = str(opcion['id'])
    return JsonResponse(opciones, safe=False)


@login_required
@require_http_methods(['GET'])
def cargar_huertos(request):
    exigir_gestor_lectura(request.user)
    try:
        predio_id = convertir_clave_geografica(Predio, request.GET.get('predio_id', ''))
    except ValidationError:
        return JsonResponse({'error': 'Selecciona un predio válido.'}, status=400)
    huertos = Huerto.objects.filter(predio_id=predio_id).values('id', 'nombre')
    return _opciones_geograficas(huertos)

@login_required
@require_http_methods(['GET'])
def cargar_cuarteles(request):
    exigir_gestor_lectura(request.user)
    try:
        huerto_id = convertir_clave_geografica(Huerto, request.GET.get('huerto_id', ''))
    except ValidationError:
        return JsonResponse({'error': 'Selecciona un huerto válido.'}, status=400)
    cuarteles = Cuartel.objects.filter(huerto_id=huerto_id).values('id', 'nombre')
    return _opciones_geograficas(cuarteles)
