"""Presentación administrativa. La cuenta identifica, el evento acredita el rol."""
from bson import ObjectId
from django.contrib.auth.models import User
from django.db.models import Q


def nombres_cuentas(claves):
    # No reinterpretar identificadores históricos enteros como cuentas nuevas.
    ids = {str(k) for k in claves if ObjectId.is_valid(str(k))}
    if not ids:
        return {}
    cuentas = User.objects.filter(pk__in=ids).only('first_name', 'last_name')
    return {str(u.pk): u.get_full_name() for u in cuentas if u.get_full_name()}


def buscar_cuentas(nombre):
    cuentas = User.objects.all()
    for palabra in nombre.split():
        cuentas = cuentas.filter(Q(first_name__icontains=palabra) | Q(last_name__icontains=palabra))
    return [str(pk) for pk in cuentas.values_list('pk', flat=True)]
