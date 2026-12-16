from django.contrib.auth.models import Group, User
from django.core.exceptions import PermissionDenied
from django.db.models.signals import m2m_changed, post_save
from django.dispatch import receiver
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps

GRUPO_ADMINISTRADOR = 'Administrador AgroKODIT'
CARGOS_JEFE_CUADRILLA = ('jefe/a de cuadrilla', 'jefe de cuadrilla/a', 'jefe de cuadrilla')

# El portador es local al contexto, no una caché global de permisos. Su valor se
# instala al entrar en una petición y se vacía/restaura incluso ante excepciones.
_lectura_actual = ContextVar('lectura_admin_peticion', default=None)


class _LecturaPeticion:
    def __init__(self, request):
        self.request = request
        self.activa = True
        self.decisiones, self.miembros = {}, {}

    def limpiar(self):
        self.decisiones.clear()
        self.miembros.clear()

    def invalidar(self):
        self.limpiar()
        # También se almacena en Django la ausencia de una relación uno a uno.
        actor = getattr(self.request, 'user', None)
        if isinstance(actor, User):
            relacion = User._meta.get_field('trabajador')
            if relacion.is_cached(actor):
                relacion.delete_cached_value(actor)

    def cerrar(self):
        self.limpiar()
        self.activa = False
        self.request = None


def _estado_lectura():
    estado = _lectura_actual.get()
    return estado if estado is not None and estado.activa else None


@contextmanager
def contexto_lectura_administrativa(request):
    anterior = _estado_lectura()
    if anterior is not None and anterior.request is request:
        yield
        return
    estado = _LecturaPeticion(request)
    token = _lectura_actual.set(estado)
    try:
        yield
    finally:
        estado.cerrar()
        _lectura_actual.reset(token)


def lectura_por_peticion(vista):
    @wraps(vista)
    def consultar(request, *args, **kwargs):
        if request.method not in ('GET', 'HEAD'):
            return vista(request, *args, **kwargs)
        with contexto_lectura_administrativa(request):
            return vista(request, *args, **kwargs)
    return consultar


def autorizacion_fresca(servicio):
    """Toda la escritura y sus validaciones quedan fuera de la resolución de lectura."""
    @wraps(servicio)
    def ejecutar(*args, **kwargs):
        anterior = _estado_lectura()
        token = _lectura_actual.set(None)
        try:
            return servicio(*args, **kwargs)
        finally:
            _lectura_actual.reset(token)
            if anterior is not None:
                anterior.invalidar()
    return ejecutar


@receiver(m2m_changed, sender=User.groups.through)
@receiver(post_save, sender=Group)
@receiver(post_save, sender=User)
@receiver(post_save, sender='administracion.Trabajador')
def _invalidar_identidad(sender, *, action=None, update_fields=None, **kwargs):
    estado = _estado_lectura()
    if estado is None or (action and action.startswith('pre_')):
        return
    if sender is User and update_fields == {'last_login'}:
        return
    estado.invalidar()


def ids_administradores(alias='default'):
    """Pertenencias explícitas; incluye cuentas inactivas para protegerlas en los listados."""
    estado = _estado_lectura()
    if estado is not None and alias in estado.miembros:
        return list(estado.miembros[alias])
    miembros = list(User.groups.through.objects.using(alias).filter(
        group__name=GRUPO_ADMINISTRADOR,
    ).values_list('user_id', flat=True))
    if estado is not None:
        estado.miembros[alias] = tuple(miembros)
    return miembros


def es_administrador(usuario):
    """Siempre fresco; no deriva de staff, superusuario, cargo ni has_perm."""
    if not isinstance(usuario, User) or not usuario.is_authenticated or not usuario.is_active or usuario.pk is None:
        return False
    alias = usuario._state.db or 'default'
    # Un agregado con dos enlaces. Se revalida la cuenta incluso si Django
    # conserva una instancia anterior a la desactivación.
    return User.groups.through.objects.using(alias).filter(
        user_id=usuario.pk, user__is_active__in=[True], group__name=GRUPO_ADMINISTRADOR,
    ).exists()


def _estado_para_usuario(usuario):
    estado = _estado_lectura()
    if estado is None:
        return None
    if not isinstance(usuario, User) or not usuario.is_authenticated or not usuario.is_active or usuario.pk is None:
        return None
    actor = getattr(estado.request, 'user', None)
    if not isinstance(actor, User) or actor.pk != usuario.pk or (actor._state.db or 'default') != (usuario._state.db or 'default'):
        return None
    return estado


def es_administrador_lectura(usuario):
    """Solo presentación/lecturas del actor HTTP; sin ámbito equivale a la vía fresca."""
    estado = _estado_para_usuario(usuario)
    if estado is None:
        return es_administrador(usuario)
    alias = usuario._state.db or 'default'
    clave = (alias, usuario.pk)
    if clave not in estado.decisiones:
        estado.decisiones[clave] = es_administrador(usuario)
    return estado.decisiones[clave]


def exigir_administrador(usuario):
    if not es_administrador(usuario):
        raise PermissionDenied('Esta operación corresponde a un Administrador AgroKODIT activo.')


def exigir_administrador_lectura(usuario):
    if not es_administrador_lectura(usuario):
        raise PermissionDenied('Esta operación corresponde a un Administrador AgroKODIT activo.')


def es_administrador_mongo(base, usuario_id, sesion=None):
    """Misma regla dentro de una transacción nativa; relectura sin ORM ni JOIN."""
    opciones = {'session': sesion} if sesion is not None else {}
    cuenta = base[User._meta.db_table].find_one({'id': usuario_id, 'is_active': True}, {'_id': 1}, **opciones)
    if not cuenta:
        return False
    grupo = base[Group._meta.db_table].find_one({'name': GRUPO_ADMINISTRADOR}, {'id': 1}, **opciones)
    if not grupo:
        return False
    return base[User.groups.through._meta.db_table].find_one(
        {'user_id': usuario_id, 'group_id': grupo['id']}, {'_id': 1}, **opciones) is not None


def panel_usuario(usuario):
    """Mismo destino por rol para login y comprobaciones de sesión; no concede permisos."""
    if es_administrador_lectura(usuario):
        return 'inicio'
    if es_planillera(usuario):
        return 'planillera'
    if es_jefe_cuadrilla(usuario):
        return 'jefe_cuadrilla'
    if es_recursos_humanos(usuario):
        return 'recursos_humanos'
    return 'inicio'


def es_planillera(usuario):
    # Acepta también la capitalización antigua sin cambiar los cargos guardados.
    if not usuario.is_authenticated or not usuario.is_active:
        return False
    trabajador = getattr(usuario, 'trabajador', None)
    return bool(trabajador and trabajador.cargo.strip().casefold() == 'planillera/o')


def es_jefe_cuadrilla(usuario):
    # Reconocer las etiquetas existentes sin cambiar cargos ni conceder permisos de administrador.
    if not usuario.is_authenticated or not usuario.is_active:
        return False
    trabajador = getattr(usuario, 'trabajador', None)
    return bool(trabajador and trabajador.cargo.strip().casefold() in CARGOS_JEFE_CUADRILLA)


def es_recursos_humanos(usuario):
    if not usuario.is_authenticated or not usuario.is_active:
        return False
    trabajador = getattr(usuario, 'trabajador', None)
    return bool(trabajador and trabajador.cargo.strip().casefold() == 'recursos humanos')


def puede_gestionar_personal(usuario):
    # Las llamadas directas y escrituras releen cuenta y perfil, no solo el grupo.
    if not isinstance(usuario, User) or not usuario.is_authenticated or not usuario.is_active or usuario.pk is None:
        return False
    cuenta = User.objects.using(usuario._state.db or 'default').filter(pk=usuario.pk, is_active__in=[True]).first()
    return bool(cuenta is not None and (es_administrador(cuenta) or es_recursos_humanos(cuenta)))


def puede_gestionar_personal_lectura(usuario):
    if _estado_para_usuario(usuario) is None:
        return puede_gestionar_personal(usuario)
    return bool(usuario.is_authenticated and usuario.is_active and
                (es_administrador_lectura(usuario) or es_recursos_humanos(usuario)))
