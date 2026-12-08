from urllib.parse import urlsplit
from datetime import timedelta

from django.contrib.auth.views import LoginView
from django.urls import resolve, reverse, Resolver404
from django.utils import timezone
from django.utils.decorators import method_decorator

from .permisos import (es_planillera, es_jefe_cuadrilla, es_recursos_humanos, panel_usuario,
                       es_administrador_lectura as es_administrador,
                       contexto_lectura_administrativa, lectura_por_peticion)


class LoginAgroKODIT(LoginView):
    template_name = 'registration/login.html'
    redirect_authenticated_user = True

    @method_decorator(lectura_por_peticion)
    def dispatch(self, request, *args, **kwargs):
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        from .autorregistro import disponible
        contexto = super().get_context_data(**kwargs)
        contexto['autorregistro_disponible'] = disponible()
        return contexto

    def form_valid(self, form):
        # Comparte solo las decisiones de destino/preparación después de autenticar.
        # El consumo de invitaciones y los servicios de negocio no usan este ámbito.
        with contexto_lectura_administrativa(self.request):
            return self._respuesta_login(form)

    def _respuesta_login(self, form):
        respuesta = super().form_valid(form)
        recordar = self.request.POST.get('mantener_sesion') == 'on'
        # La misma opción prepara la jornada solo después de autenticar a la planillera.
        preparar = recordar and es_planillera(form.get_user()) and not es_administrador(form.get_user())
        self.request.session['preparar_jornada'] = preparar
        self.request.session['jornada_offline_autorizada'] = preparar
        self.request.session['jornada_offline_hasta'] = (timezone.now() + timedelta(hours=24)).isoformat() if preparar else None
        # Django 3.1 guarda el plazo como segundos, compatible con sesiones JSON.
        self.request.session.set_expiry(86400 if recordar else 0)
        # La marca pendiente es de presentación, no una decisión de autorización.
        from django.db import DatabaseError
        from django.core.exceptions import ValidationError
        from pymongo.errors import PyMongoError
        from .perfil import preparar_aviso
        try:
            preparar_aviso(self.request, form.get_user())
        except (DatabaseError, PyMongoError, ValidationError):
            self.request.session.pop('aviso_uso_pendiente', None)
        return respuesta

    def get_success_url(self):
        with contexto_lectura_administrativa(self.request):
            return self._destino_autenticado()

    def _destino_autenticado(self):
        usuario = self.request.user
        panel = panel_usuario(usuario)
        destino = self.get_redirect_url()  # Django comprueba origen, esquema y HTTPS.
        if destino:
            try:
                ruta = resolve(urlsplit(destino).path)
            except (Resolver404, ValueError):
                ruta = None
            if ruta and not ruta.namespace:
                permitidas = {'inicio', 'mi_perfil'}
                if es_administrador(usuario):
                    permitidas.update({'predios', 'huertos', 'cuarteles', 'trabajadores', 'cuadrillas', 'editar_cuadrilla', 'invitaciones'})
                elif es_planillera(usuario):
                    permitidas.add('planillera')
                elif es_jefe_cuadrilla(usuario):
                    permitidas.add('jefe_cuadrilla')
                elif es_recursos_humanos(usuario):
                    permitidas.update({'recursos_humanos', 'trabajadores', 'invitaciones'})
                else:
                    from .qr_views import temporero
                    if temporero(usuario):
                        permitidas.update({'historial_temporero', 'mi_qr'})
                # Solo páginas GET conocidas: nunca login, logout, acciones POST ni rutas ajenas.
                if ruta.url_name in permitidas:
                    return destino
        return reverse(panel)
