"""Solo fixtures de esta candidata: nunca asigna grupos por detectar staff."""
from django.contrib.auth.models import Group
from administracion.permisos import GRUPO_ADMINISTRADOR


def administrador_ficticio(usuario):
    grupo, _ = Group.objects.get_or_create(name=GRUPO_ADMINISTRADOR)
    usuario.groups.add(grupo)
    return usuario
