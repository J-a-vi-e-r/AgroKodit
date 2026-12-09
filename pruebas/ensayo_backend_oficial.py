"""Base nueva desechable: esquema, alta y login reales. Nunca Atlas ni offline."""
import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import secrets
import sys
import traceback

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from pruebas.ensayo_entrada_wsgi import MongoTemporal, red_local, exigir
from pruebas.ensayo_historial_temporero import SinConfiguracionReal


def rut(cuerpo):
    suma = sum(int(cifra) * (2 + i % 6) for i, cifra in enumerate(reversed(str(cuerpo))))
    resto = 11 - suma % 11
    return str(cuerpo) + '-' + ('0' if resto == 11 else 'K' if resto == 10 else str(resto))


def comprobar(condicion, caso, resultados):
    exigir(condicion, caso)
    resultados.append({'caso': caso, 'resultado': 'APROBADO'})
    print('APROBADO:', caso)


def recorrido(resultados):
    from io import BytesIO
    from django.conf import settings
    from django.core.handlers.wsgi import WSGIHandler
    from django.contrib.auth.models import Group, User
    from django.test import Client
    from unittest.mock import patch
    from administracion.models import Trabajador
    from administracion.permisos import es_administrador, es_recursos_humanos, panel_usuario
    from administracion.personal import registrar_personal

    estados = []
    respuesta_wsgi = WSGIHandler()({
        'REQUEST_METHOD': 'GET', 'PATH_INFO': '/accounts/login/', 'SCRIPT_NAME': '',
        'QUERY_STRING': '', 'SERVER_NAME': '127.0.0.1', 'SERVER_PORT': '8000',
        'SERVER_PROTOCOL': 'HTTP/1.1', 'HTTP_HOST': '127.0.0.1',
        'wsgi.version': (1, 0), 'wsgi.url_scheme': 'http', 'wsgi.input': BytesIO(),
        'wsgi.errors': sys.stderr, 'wsgi.multithread': False, 'wsgi.multiprocess': False,
        'wsgi.run_once': False,
    }, lambda estado, cabeceras: estados.append(estado))
    try:
        contenido_wsgi = b''.join(respuesta_wsgi)
        comprobar(estados == ['200 OK'] and b'registrarmeLogin' in contenido_wsgi,
                  'WSGIHandler sirve login completo', resultados)
    finally:
        respuesta_wsgi.close()

    # Única cuenta de arranque: no se presenta como un alta mediante la interfaz.
    clave = secrets.token_urlsafe(24)
    admin = User.objects.create_user(username='admin-ficticio', password=clave)
    grupo = Group.objects.create(name='Administrador AgroKODIT')
    admin.groups.add(grupo)
    comprobar(es_administrador(admin), 'Administrador de arranque por grupo explícito', resultados)
    cliente = Client(enforce_csrf_checks=True)

    def login(cuenta, destino):
        pagina = cliente.get('/accounts/login/')
        exigir(pagina.status_code == 200, 'GET login')
        csrf = cliente.cookies[settings.CSRF_COOKIE_NAME].value
        respuesta = cliente.post('/accounts/login/', {'username': cuenta, 'password': clave,
            'csrfmiddlewaretoken': csrf})
        comprobar(respuesta.status_code == 302 and respuesta['Location'] == destino,
                  'Login y redirección ' + destino, resultados)

    def alta(actor, cargo, cuerpo):
        nombre = rut(cuerpo)
        datos = {'rut': nombre, 'nombre': 'FICTICIO', 'apellido': 'ENSAYO',
                 'password': clave, 'cargo': cargo, 'cuartel_id': ''}
        respuesta = cliente.post('/registros/', datos,
            HTTP_X_CSRFTOKEN=cliente.cookies[settings.CSRF_COOKIE_NAME].value)
        comprobar(respuesta.status_code == 302, 'POST real alta ' + cargo, resultados)
        cuenta = User.objects.get(username=nombre)
        perfil = Trabajador.objects.get(usuario_id=cuenta.pk)
        comprobar(cuenta.is_active and not cuenta.is_staff and not cuenta.is_superuser
                  and cuenta.check_password(clave) and perfil.cargo == cargo
                  and perfil.rut == nombre and perfil.cuartel_asignado_id is None,
                  'Cuenta y Trabajador coherentes ' + cargo, resultados)
        return cuenta

    def logout():
        respuesta = cliente.post('/accounts/logout/', {},
            HTTP_X_CSRFTOKEN=cliente.cookies[settings.CSRF_COOKIE_NAME].value)
        comprobar(respuesta.status_code == 302, 'Logout POST', resultados)

    login(admin.username, '/')
    rrhh = alta(admin, 'Recursos Humanos', 70000001)
    comprobar(es_recursos_humanos(rrhh) and not es_administrador(rrhh), 'Rol RRHH sin Administrador', resultados)
    logout()
    login(rrhh.username, '/recursos-humanos/')
    comprobar(cliente.get('/recursos-humanos/').status_code == 200, 'Panel RRHH renderizado', resultados)
    temporero = alta(rrhh, 'Temporero/a', 70000002)
    comprobar(panel_usuario(temporero) == 'inicio' and not es_administrador(temporero)
              and not es_recursos_humanos(temporero), 'Rol Temporero sin privilegios', resultados)
    respuesta = cliente.post('/registros/', {'rut': rut(70000003), 'nombre': 'FICTICIO',
        'apellido': 'NO AUTORIZADO', 'password': clave, 'cargo': 'Recursos Humanos'},
        HTTP_X_CSRFTOKEN=cliente.cookies[settings.CSRF_COOKIE_NAME].value)
    comprobar(respuesta.status_code == 400 and not User.objects.filter(username=rut(70000003)).exists(),
              'RRHH no puede crear otro RRHH', resultados)
    respuesta = cliente.post('/registros/', {'rut': rut(70000002), 'nombre': 'FICTICIO',
        'apellido': 'DUPLICADO', 'password': clave, 'cargo': 'Temporero/a'},
        HTTP_X_CSRFTOKEN=cliente.cookies[settings.CSRF_COOKIE_NAME].value)
    comprobar(respuesta.status_code == 400 and User.objects.filter(username=rut(70000002)).count() == 1
              and Trabajador.objects.filter(pk=rut(70000002)).count() == 1,
              'Alta repetida rechazada sin duplicar cuenta o trabajador', resultados)
    respuesta = cliente.post('/registros/', {})
    comprobar(respuesta.status_code == 403, 'POST sin CSRF rechazado', resultados)
    # El resultado debe ser realmente atómico en el backend oficial.
    datos_fallo = {'rut': rut(70000004), 'nombre': 'FICTICIO', 'apellido': 'FALLO',
                  'password': clave, 'cargo': 'Temporero/a', 'cuartel_id': ''}
    with patch.object(Trabajador.objects, 'create', side_effect=RuntimeError('fallo controlado después de cuenta')):
        try:
            registrar_personal(usuario=rrhh, datos=datos_fallo)
        except RuntimeError:
            pass
        else:
            raise AssertionError('Fallo controlado no ejecutado')
    comprobar(not User.objects.filter(username=datos_fallo['rut']).exists(), 'Rollback sin cuenta huérfana', resultados)
    logout()
    login(temporero.username, '/')
    comprobar(cliente.get('/').status_code == 200, 'Inicio Temporero renderizado', resultados)
    comprobar(cliente.get('/recursos-humanos/').status_code == 403, 'Temporero rechazado en RRHH', resultados)
    comprobar(cliente.get('/trabajadores/').status_code == 403, 'Temporero rechazado en Personal Admin', resultados)
    logout()
    comprobar(cliente.get('/recursos-humanos/').status_code == 302, 'Anónimo vuelve al login', resultados)


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mongod', required=True, type=Path)
    parser.add_argument('--generar-migraciones', action='store_true')
    parser.add_argument('--ejecutar', action='store_true')
    args = parser.parse_args()
    exigir(args.ejecutar, 'Falta --ejecutar para las escrituras exclusivamente desechables')
    sys.meta_path.insert(0, SinConfiguracionReal())
    mongo = MongoTemporal(args.mongod.resolve())
    resultados = []
    estado = {'versiones': {p: version(p) for p in ['Django', 'django-mongodb-backend', 'pymongo']},
              'base': 'localhost-desechable-nueva', 'casos': resultados, 'offline': 'NO ENSAYADO'}
    codigo = 1
    try:
        with red_local({mongo.puerto}):
            mongo.arrancar(inicial=True)
            os.environ['AGROKODIT_OFICIAL_BASE'] = mongo.nombre
            os.environ['AGROKODIT_OFICIAL_PUERTO'] = str(mongo.puerto)
            os.environ['AGROKODIT_OFICIAL_CLAVE'] = secrets.token_urlsafe(48)
            os.environ['DJANGO_SETTINGS_MODULE'] = 'pruebas.settings_backend_oficial'
            import django
            django.setup()
            from django.core.management import call_command
            from django.db import connection, connections
            connection.ensure_connection()
            comprobar(connection.database.name == mongo.nombre and connection.connection.address == ('127.0.0.1', mongo.puerto),
                      'Backend en instancia y base desechables verificadas', resultados)
            call_command('check', databases=['default'])
            comprobar(True, 'Django check con backend oficial', resultados)
            if args.generar_migraciones:
                call_command('makemigrations', 'admin', 'auth', 'contenttypes', 'administracion')
            call_command('migrate', interactive=False, verbosity=1)
            comprobar(True, 'Migraciones reales sobre base vacía', resultados)
            indice = connection.database['administracion_tarifa'].index_information()['tarifa_auto_clave_unica']
            comprobar(indice['key'] == [('clave_automatica', 1)] and indice.get('unique') is True
                      and indice.get('partialFilterExpression') == {'clave_automatica': {'$type': 'string'}},
                      'Índice automático único parcial por tipo string conservado', resultados)
            call_command('makemigrations', check=True, dry_run=True)
            recorrido(resultados)
            codigo = 0
    except Exception as error:
        estado['fallo'] = {'tipo': type(error).__name__, 'mensaje': str(error)}
        traceback.print_exc()
    finally:
        if 'connections' in locals():
            connections.close_all()
        mongo.cerrar()
        estado['completo'] = codigo == 0
        salida = mongo.carpeta / 'resultado.json'
        salida.write_text(json.dumps(estado, ensure_ascii=False, indent=2), encoding='utf-8')
        print('EVIDENCIA:', salida)
    return codigo


if __name__ == '__main__':
    raise SystemExit(main())
