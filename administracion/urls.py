from django.urls import path
from . import views
from . import qr_views
from . import pwa_views
from . import offline_views
from . import panel_jefe, asistencia, observaciones
from . import reportes_views, actividad_views, cierres
from . import invitaciones_views
from . import autorregistro_views
from . import asignaciones_views
from . import sesion_views
from . import perfil_views
from .permisos import lectura_por_peticion

from .estadisticas import estadisticas

urlpatterns = [
    path('actividad/', lectura_por_peticion(actividad_views.listado), name='actividad'),
    path('estadisticas/', lectura_por_peticion(estadisticas), name='estadisticas'),
    path('mi-perfil/', perfil_views.mi_perfil, name='mi_perfil'),
    path('mi-perfil/posponer-contacto/', perfil_views.posponer_contacto, name='posponer_contacto'),
    path('mi-perfil/aviso/', perfil_views.aviso, name='cerrar_aviso_datos'),
    path('sesion/estado/', lectura_por_peticion(sesion_views.estado), name='sesion_estado'),
    path('registrarse/', autorregistro_views.registro, name='registro_invitacion'),
    path('registrarse/comprobar-invitacion/', autorregistro_views.comprobar_invitacion, name='comprobar_invitacion'),
    path('privacidad/', autorregistro_views.privacidad, name='politica_privacidad'),
    path('invitaciones/', lectura_por_peticion(invitaciones_views.gestionar), name='invitaciones'),
    path('planillera/cuadrillas/<uuid:cuadrilla_id>/resumen/', views.resumen_cuadrilla_planillera, name='resumen_cuadrilla_planillera'),
    path('jornadas/', cierres.panel, name='cierres'),
    path('documentos/', lectura_por_peticion(reportes_views.panel), name='panel_reportes'),
    path('documentos/resultados/', lectura_por_peticion(reportes_views.resultados), name='resultados_reportes'),
    path('documentos/reporte.pdf', reportes_views.documento, name='documento_pdf'),
    path('reportes-jornada/', lectura_por_peticion(reportes_views.lista), name='reportes_jornada'),
    path('reportes-jornada/<uuid:jornada_id>/pdf/', lectura_por_peticion(reportes_views.pdf), name='reporte_jornada_pdf'),
    path('planillera/jornadas/<uuid:jornada_id>/revision/', reportes_views.revision, name='revisar_cierre_jornada'),
    path('jornadas/<uuid:jornada_id>/finalizar/', reportes_views.finalizar, name='finalizar_jornada_reporte'),
    path('recursos-humanos/', lectura_por_peticion(views.trabajadores), name='recursos_humanos'),
    path('recursos-humanos/trabajadores/<str:rut>/asignar/', lectura_por_peticion(asignaciones_views.asignar),
         name='asignar_pendiente_rrhh'),
    path('trabajadores/<str:rut>/estado/', views.estado_trabajador, name='estado_trabajador'),
    path('trabajadores/<str:rut>/detalles/', lectura_por_peticion(views.detalle_personal), name='detalle_personal'),
    path('jefe-cuadrilla/<uuid:cuadrilla_id>/asistencia/', lectura_por_peticion(asistencia.asistencia),
         name='asistencia_jefe'),
    path('cuadrillas/<uuid:cuadrilla_id>/observacion/', observaciones.observacion, name='observacion'),
    path('jefe-cuadrilla/', lectura_por_peticion(panel_jefe.panel), name='jefe_cuadrilla'),
    path('mi-qr/', lectura_por_peticion(qr_views.mi_qr), name='mi_qr'),
    path('mi-qr/datos/', lectura_por_peticion(qr_views.mi_qr_datos), name='mi_qr_datos'),
    path('pwa/mi-qr/', qr_views.mi_qr_publico, name='mi_qr_publico'),
    path('pwa/entregas/', offline_views.pantalla_publica, name='offline_pantalla'),
    path('planillera/offline/estado/', offline_views.estado, name='offline_estado'),
    path('planillera/offline/preparar/', offline_views.preparar, name='offline_preparar'),
    path('planillera/offline/sincronizar/', offline_views.sincronizar, name='offline_sincronizar'),
    path('manifest.webmanifest', pwa_views.manifest, name='pwa_manifest'),
    path('service-worker.js', pwa_views.service_worker, name='pwa_service_worker'),
    path('cuadrillas/', lectura_por_peticion(views.gestion_cuadrillas), name='cuadrillas'),
    path('cuadrillas/<uuid:cuadrilla_id>/editar/', lectura_por_peticion(views.gestion_cuadrillas), name='editar_cuadrilla'),
    path('planillera/identificar-qr/', qr_views.identificar, name='identificar_qr'),
    path('planillera/buscar-trabajador/', qr_views.buscar, name='buscar_trabajador_jornada'),
    path('trabajadores/qr/<uuid:identificador>/', lectura_por_peticion(qr_views.imprimir), name='trabajador_qr'),
    path('planillera/registros/', views.registros_planillera, name='registros_planillera'),
    path('planillera/', lectura_por_peticion(views.planillera), name='planillera'),
    path('', lectura_por_peticion(views.inicio), name='inicio'),
    path('historial/', lectura_por_peticion(views.historial_temporero), name='historial_temporero'),
    path('predios/', lectura_por_peticion(views.lista_predios), name='predios'),
    path('huertos/', lectura_por_peticion(views.lista_huertos), name='huertos'),
    path('cuarteles/', lectura_por_peticion(views.cuarteles), name='cuarteles'),
    path('trabajadores/', lectura_por_peticion(views.trabajadores), name='trabajadores'),
    path('api/buscar-trabajador/<str:rut>/', lectura_por_peticion(views.obtener_nombre_usuario), name='buscar_trabajador'),
    path('registros/', lectura_por_peticion(views.registrar_trabajador), name='registros'),
    path('predios/crear/', views.crear_predio, name='crear_predio'),
    path('predios/editar/<str:predio_id>/', views.editar_predio, name='editar_predio'),
    path('predios/eliminar/<str:predio_id>/', views.eliminar_predio, name='eliminar_predio'),
    path('huertos/crear/', views.crear_huerto, name='crear_huerto'),
    path('huertos/editar/<str:huerto_id>/', views.editar_huerto, name='editar_huerto'),
    path('huertos/eliminar/<str:huerto_id>/', views.eliminar_huerto, name='eliminar_huerto'),
    path('trabajadores/editar/<str:rut>/', views.editar_trabajador, name='editar_trabajador'),
    path('trabajadores/eliminar/<str:rut>/', views.eliminar_trabajador, name='eliminar_trabajador'),
    path('cargar_huertos/', lectura_por_peticion(views.cargar_huertos), name='cargar_huertos'),
    path('cargar_cuarteles/', lectura_por_peticion(views.cargar_cuarteles), name='cargar_cuarteles'),
    path('cuarteles/editar/<str:cuartel_id>/', views.editar_cuartel, name='editar_cuartel'),
    path('cuarteles/eliminar/<str:cuartel_id>/', views.eliminar_cuartel, name='eliminar_cuartel'),
]
