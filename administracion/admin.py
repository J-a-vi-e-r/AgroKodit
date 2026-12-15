from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError
from django.http import HttpResponseRedirect
from django.urls import reverse

from .models import (Trabajador, Tarifa, RegistroCosecha,
                     Cuadrilla, MiembroCuadrilla, JornadaCuadrilla, BinCuadrilla,
                     TrazabilidadCosecha, AsignacionJefeCuadrilla)
from .integridad import (FORMULARIOS_GEOGRAFICOS, comprobar_eliminacion,
                        eliminar_geografico, guardar_desde_admin, clave_geografica)


class GeografiaAdmin(admin.ModelAdmin):
    # Las eliminaciones son individuales y revisadas; nunca usar delete_selected.
    actions = None
    list_editable = ()

    def get_object(self, request, object_id, from_field=None):
        if from_field is None or from_field == self.model._meta.pk.name:
            try:
                object_id = clave_geografica(object_id)
            except ValidationError:
                return None
        return super().get_object(request, object_id, from_field)

    def save_model(self, request, obj, form, change):
        guardar_desde_admin(usuario=request.user, objeto=obj)

    def has_delete_permission(self, request, obj=None):
        if not super().has_delete_permission(request, obj):
            return False
        if obj is not None:
            try:
                comprobar_eliminacion(obj)
            except (ValidationError, DatabaseError):
                return False
        return True

    def delete_model(self, request, obj):
        eliminar_geografico(usuario=request.user, objeto=obj)

    def delete_queryset(self, request, queryset):
        raise PermissionDenied('La eliminación masiva está deshabilitada. Revisa cada elemento individualmente para conservar su historial.')

    def delete_view(self, request, object_id, extra_context=None):
        # Explicar también el bloqueo si se envía directamente la URL de eliminación.
        if not super().has_delete_permission(request):
            raise PermissionDenied
        obj = self.get_object(request, object_id)
        try:
            if obj is not None:
                comprobar_eliminacion(obj)
            return super().delete_view(request, object_id, extra_context)
        except ValidationError as error:
            self.message_user(request, ' '.join(error.messages), level=messages.ERROR)
        except DatabaseError:
            self.message_user(request, 'No se pudo comprobar la operación. No se realizan eliminaciones en cascada.', level=messages.ERROR)
        return HttpResponseRedirect(reverse('admin:{}_{}_changelist'.format(self.opts.app_label, self.opts.model_name)))


for modelo, formulario in FORMULARIOS_GEOGRAFICOS.items():
    clase = type(modelo.__name__ + 'ValidadoAdmin', (GeografiaAdmin,), {'form': formulario})
    admin.site.register(modelo, clase)


class SoloConsultaAdmin(admin.ModelAdmin):
    # Los servicios de AgroKODIT son las únicas entradas para modificar estos datos.
    actions = None

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        raise PermissionDenied('Utiliza el panel de AgroKODIT y sus servicios autorizados. El historial es de solo consulta.')

    def delete_model(self, request, obj):
        raise PermissionDenied('Este registro se conserva como historial y no puede eliminarse desde Django Admin.')

    def delete_queryset(self, request, queryset):
        raise PermissionDenied('No se permite eliminar ni modificar el historial en bloque.')


for modelo in (Trabajador, Tarifa, RegistroCosecha, Cuadrilla, MiembroCuadrilla,
               JornadaCuadrilla, BinCuadrilla, TrazabilidadCosecha, AsignacionJefeCuadrilla):
    admin.site.register(modelo, SoloConsultaAdmin)


class CuentaAgroAdmin(UserAdmin):
    # Las cuentas se desactivan: también conservamos la autoría de recepciones antiguas.
    def has_delete_permission(self, request, obj=None):
        return False

    def delete_model(self, request, obj):
        raise PermissionDenied('Desactiva la cuenta; no se elimina la identidad vinculada al historial.')

    def delete_queryset(self, request, queryset):
        raise PermissionDenied('Desactiva las cuentas; no se elimina su historial.')


if admin.site.is_registered(User):
    admin.site.unregister(User)
admin.site.register(User, CuentaAgroAdmin)
