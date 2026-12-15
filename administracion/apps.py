from django.apps import AppConfig


class AdministracionConfig(AppConfig):
    default_auto_field = 'django_mongodb_backend.fields.ObjectIdAutoField'
    name = 'administracion'

    def ready(self):
        from . import actividad, sesion_views  # Conecta las señales de sesión.
