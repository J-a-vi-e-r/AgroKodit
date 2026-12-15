"""Sondeo temporal local: intervalos de pared, sin SQL, documentos ni identidad.

Las fases son excluyentes. ORM execute y comandos Mongo son mediciones incluidas
en ellas, NO sumandos del total. Entrada agrupa middleware, sesion/autenticacion
diferidas y decoradores; no se modifica su resolucion para intentar separarlos.
"""
from collections import defaultdict
from contextvars import ContextVar
from functools import wraps
from ipaddress import ip_address
import re
import secrets
from time import perf_counter

from django.conf import settings


_actual = ContextVar('diagnostico_tiempos', default=None)
_observador_instalado = False
_FASES = ('entrada', 'permisos', 'datos', 'relaciones', 'formularios', 'respuesta', 'salida')
_DETALLE = re.compile(r'/trabajadores/[^/]+/detalles/')


def seleccionada(request):
    if (not getattr(settings, 'AGROKODIT_DIAGNOSTICO_TIEMPOS', False)
            or not settings.DEBUG or request.method != 'GET'):
        return False
    try:
        local = ip_address(request.META.get('REMOTE_ADDR', '')).is_loopback
    except ValueError:
        return False
    return local and (request.path in ('/', '/trabajadores/', '/huertos/')
                      or _DETALLE.fullmatch(request.path) is not None)


def marcar_fase(nombre):
    medida = _actual.get()
    if medida is not None:
        medida.cambiar(nombre)


def vista_medida(vista):
    @wraps(vista)
    def ejecutar(*args, **kwargs):
        try:
            return vista(*args, **kwargs)
        finally:
            marcar_fase('salida')
    return ejecutar


class _Medicion:
    def __init__(self):
        self.inicio = self.ultimo = perf_counter()
        self.fase = 'entrada'
        self.fases = defaultdict(float)
        self.orm_n = 0
        self.orm_ms = 0.
        self.mongo = defaultdict(lambda: [0, 0., 0, 0])

    def cambiar(self, nombre):
        ahora = perf_counter()
        self.fases[self.fase] += (ahora - self.ultimo) * 1000
        self.fase, self.ultimo = nombre, ahora

    def ejecutar(self, execute, sql, params, many, context):
        inicio = perf_counter()
        try:
            return execute(sql, params, many, context)
        finally:
            self.orm_n += 1
            self.orm_ms += (perf_counter() - inicio) * 1000

    def cabecera(self):
        self.cambiar('salida')
        total = (perf_counter() - self.inicio) * 1000
        fases = sum(self.fases.values())
        campos = [f'diag_total;dur={total:.2f}',
                  f'diag_no_atribuido;dur={max(0., total - fases):.2f}',
                  f'diag_execute;dur={self.orm_ms:.2f};desc="{self.orm_n} ejecuciones"']
        for fase in _FASES:
            campos.append(f'diag_{fase};dur={self.fases[fase]:.2f}')
            n, ms, fallos, getmore = self.mongo[fase]
            campos.append(f'diag_mongo_{fase};dur={ms:.2f};desc="{n} comandos {fallos} fallos {getmore} getMore"')
        return ','.join(campos)


def instalar_observador():
    """Llamar SOLO en el arranque habilitado, antes de crear MongoClient.

    duration_micros es tiempo observado por PyMongo, no tiempo interno de MongoDB.
    No incluye necesariamente seleccion de servidor ni espera previa de socket.
    No inspeccionar command, reply, failure ni representaciones de los eventos.
    """
    global _observador_instalado
    if _observador_instalado:
        return
    from pymongo import monitoring

    class Observador(monitoring.CommandListener):
        def started(self, event):
            pass

        def contabilizar(self, event, fallo):
            medida = _actual.get()
            if medida is not None:
                datos = medida.mongo[medida.fase]
                datos[0] += 1
                datos[1] += event.duration_micros / 1000
                datos[2] += int(fallo)
                datos[3] += int(event.command_name == 'getMore')

        def succeeded(self, event):
            self.contabilizar(event, False)

        def failed(self, event):
            self.contabilizar(event, True)

    monitoring.register(Observador())
    _observador_instalado = True


class DiagnosticoTiemposMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not seleccionada(request):
            return self.get_response(request)
        from django.db import connection
        medida = _Medicion()
        token = _actual.set(medida)
        try:
            with connection.execute_wrapper(medida.ejecutar):
                respuesta = self.get_response(request)
            cabecera = medida.cabecera()
            anterior = respuesta.get('Server-Timing', '')
            respuesta['Server-Timing'] = anterior + (',' if anterior else '') + cabecera
            respuesta['X-Agro-Diagnostico'] = secrets.token_hex(8)
            return respuesta
        finally:
            _actual.reset(token)
