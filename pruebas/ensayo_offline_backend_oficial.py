"""Recorrido CAPACHO sobre una base oficial nueva, exclusivamente localhost."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import secrets
import subprocess
import sys
from threading import Thread
import traceback
import uuid

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from pruebas.ensayo_entrada_wsgi import MongoTemporal, red_local, exigir
from pruebas.ensayo_historial_temporero import SinConfiguracionReal
from pruebas.ensayo_backend_oficial import rut


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mongod', required=True, type=Path)
    parser.add_argument('--ejecutar', action='store_true')
    args = parser.parse_args()
    exigir(args.ejecutar, 'Falta autorización de escrituras desechables --ejecutar')
    sys.meta_path.insert(0, SinConfiguracionReal())
    mongo = MongoTemporal(args.mongod.resolve())
    resultado = {'fase': 'inicio', 'casos': [], 'errores_servidor': [], 'offline_completo': False}
    servidor = None
    codigo = 1

    def comprobar(condicion, caso):
        exigir(condicion, caso)
        resultado['casos'].append(caso)
        print('APROBADO:', caso, flush=True)

    class Errores(logging.Handler):
        def emit(self, registro):
            if registro.exc_info:
                resultado['errores_servidor'].append(''.join(traceback.format_exception(*registro.exc_info)))

    try:
        with red_local({mongo.puerto, 8012}):
            mongo.arrancar(inicial=True)
            os.environ.update(AGROKODIT_OFICIAL_BASE=mongo.nombre,
                AGROKODIT_OFICIAL_PUERTO=str(mongo.puerto), AGROKODIT_OFICIAL_CLAVE=secrets.token_urlsafe(48),
                DJANGO_SETTINGS_MODULE='pruebas.settings_backend_oficial')
            import django
            django.setup()
            from django.conf import settings
            from django.core.management import call_command
            from django.contrib.auth.models import Group, User
            from django.db import connection, connections
            from django.test import Client
            from administracion.models import Predio, Huerto, Cuartel, Cuadrilla, Trabajador, MiembroCuadrilla, Tarifa
            from administracion.personal import registrar_personal
            from administracion.tarifas_automaticas import obtener_tarifa_automatica, datos_tarifa
            from django.core.exceptions import ValidationError
            call_command('migrate', interactive=False, verbosity=0)
            comprobar(connection.database.name == mongo.nombre and connection.connection.address == ('127.0.0.1', mongo.puerto),
                      'Base nueva y cliente oficial en MongoDB desechable verificados')
            clave = secrets.token_urlsafe(24)
            admin = User.objects.create_user(username='admin-ficticio', password=clave)
            admin.groups.add(Group.objects.create(name='Administrador AgroKODIT'))
            perfiles = {}
            for cuerpo, cargo in [(70000011, 'Recursos Humanos'), (70000012, 'Planillera/o'), (70000013, 'Temporero/a')]:
                perfiles[cargo] = registrar_personal(usuario=admin, datos={'rut': rut(cuerpo),
                    'nombre': 'FICTICIO', 'apellido': cargo, 'password': clave, 'cargo': cargo, 'cuartel_id': ''})
            predio = Predio.objects.create(nombre='Predio FICTICIO', ubicacion='Ubicación FICTICIA')
            huerto = Huerto.objects.create(nombre='Huerto FICTICIO', predio=predio, tipo_unidad='CAPACHO', tarifa_pago=500)
            cuartel = Cuartel.objects.create(nombre='Cuartel FICTICIO', huerto=huerto, hectareas=1)
            plan = User.objects.get(pk=perfiles['Planillera/o'].usuario_id)
            resultado['cuenta_fixture'] = {'activo_objeto_devuelto': perfiles['Planillera/o'].usuario.is_active,
                                          'activo_releido': plan.is_active}
            temporero = perfiles['Temporero/a']
            grupo = Cuadrilla(nombre='Cuadrilla FICTICIA', cuartel=cuartel, planillera=plan, modalidad_pago='INDIVIDUAL')
            grupo.full_clean()
            grupo.save()
            resultado['fase'] = 'asignacion'
            cliente = Client(enforce_csrf_checks=True)
            cliente.get('/accounts/login/')
            token = cliente.cookies[settings.CSRF_COOKIE_NAME].value
            respuesta = cliente.post('/accounts/login/', {'username': perfiles['Recursos Humanos'].rut,
                'password': clave, 'csrfmiddlewaretoken': token})
            comprobar(respuesta.status_code == 302, 'Login RRHH con sesión y CSRF reales')
            respuesta = cliente.post('/recursos-humanos/trabajadores/' + temporero.rut + '/asignar/',
                {'cuadrilla': str(grupo.pk), 'confirmar': 'on'},
                HTTP_X_CSRFTOKEN=cliente.cookies[settings.CSRF_COOKIE_NAME].value)
            comprobar(respuesta.status_code == 302, 'Asignación mediante POST real de RRHH')
            temporero.refresh_from_db()
            comprobar(temporero.cuartel_asignado_id == cuartel.pk and
                MiembroCuadrilla.objects.get(trabajador_id=temporero.pk).cuadrilla_id == grupo.pk,
                'MongoDB conserva cuartel y miembro de cuadrilla CAPACHO individual')
            persona_base = connection.database[Trabajador._meta.db_table].find_one({'rut': temporero.rut})
            miembro_base = connection.database[MiembroCuadrilla._meta.db_table].find_one({'trabajador_id': temporero.rut})
            comprobar(persona_base['cuartel_asignado_id'] == cuartel.pk and miembro_base['cuadrilla_id'] ==
                Cuadrilla._meta.pk.get_db_prep_save(grupo.pk, connection), 'Lectura BSON directa confirma ambas referencias')
            resultado['fase'] = 'tarifa'
            tarifa, creada = obtener_tarifa_automatica(huerto_id=huerto.pk, unidad='CAPACHO', precio=500)
            otra, repetida = obtener_tarifa_automatica(huerto_id=huerto.pk, unidad='CAPACHO', precio='500.00')
            comprobar(creada and not repetida and tarifa.pk == otra.pk and Tarifa.objects.count() == 1
                      and tarifa.precio == 500, 'Servicio habitual de tarifa: un registro para precios equivalentes')
            catalogo = connection.database[Tarifa._meta.db_table]
            documento = catalogo.find_one({'_id': tarifa.pk})
            comprobar(catalogo.count_documents({}) == 1 and documento['precio'] == 500 and
                documento['clave_automatica'] == datos_tarifa(huerto.pk, 'CAPACHO', 500)['clave_automatica'],
                'Lectura BSON directa: misma tarifa y precio 500')
            comprobar(datos_tarifa(7, 'CAPACHO', '500.00')['clave_automatica'] == 'v1:h7:uCAPACHO:p500:a0',
                      'Formato numérico anterior conservado')
            tarifa.precio = 501
            try:
                tarifa.save()
            except ValidationError:
                pass
            else:
                raise AssertionError('Tarifa automática modificable')
            comprobar(catalogo.find_one({'_id': tarifa.pk})['precio'] == 500,
                      'Tarifa automática continúa inmutable')
            tarifa.refresh_from_db()
            resultado['tarifas'] = {'registros': Tarifa.objects.count(), 'precio': tarifa.precio}
            resultado['fase'] = 'catalogo_firmado'
            from bson import ObjectId
            from django.core import signing
            from unittest.mock import patch
            cliente_plan = Client(enforce_csrf_checks=True)
            cliente_plan.get('/accounts/login/')
            cliente_plan.post('/accounts/login/', {'username': plan.username, 'password': clave,
                'mantener_sesion': 'on', 'csrfmiddlewaretoken': cliente_plan.cookies[settings.CSRF_COOKIE_NAME].value})
            firmar = signing.dumps

            def observar(paquete, *a, **kw):
                if isinstance(paquete, dict) and 'trabajadores' in paquete:
                    rutas = []
                    def recorrer(valor, ruta=''):
                        if isinstance(valor, ObjectId):
                            rutas.append(ruta)
                        elif isinstance(valor, dict):
                            for k, v in valor.items():
                                recorrer(v, ruta + '.' + k if ruta else k)
                        elif isinstance(valor, list):
                            for i, v in enumerate(valor):
                                recorrer(v, ruta + '[' + str(i) + ']')
                    recorrer(paquete)
                    resultado['rutas_objectid_al_firmar'] = rutas
                return firmar(paquete, *a, **kw)

            with patch('django.core.signing.dumps', side_effect=observar):
                preparacion = cliente_plan.post('/planillera/offline/preparar/', {},
                    HTTP_X_CSRFTOKEN=cliente_plan.cookies[settings.CSRF_COOKIE_NAME].value)
            comprobar(preparacion.status_code == 200, 'Preparación real con catálogo firmado serializable')
            catalogo_json = preparacion.json()
            paquete = signing.loads(catalogo_json['firma'], salt='agrokodit.jornada.v1')
            comprobar(paquete == catalogo_json['jornada'] and resultado['rutas_objectid_al_firmar'] == [],
                      'Firma real válida y catálogo sin ObjectId residuales')
            comprobar(all(isinstance(paquete['trabajadores'][0][k], str) for k in ('cuartel_id', 'huerto_id', 'predio_id'))
                      and paquete['trabajadores'][0]['tarifa'] == 500,
                      'Identificadores explícitos y precio entero conservado')
            from django.utils import timezone
            carga = {'firma': catalogo_json['firma'], 'uuid': str(uuid.uuid4()),
                     'qr': str(temporero.qr_uuid), 'cantidad': 1, 'fecha': timezone.now().isoformat()}
            alterado = deepcopy(paquete)
            alterado['trabajadores'][0]['cuartel_id'] = str(ObjectId())
            _, tiempo, mac = carga['firma'].rsplit(':', 2)
            sin_firma_valida = signing.b64_encode(json.dumps(alterado).encode('ascii')).decode('ascii') + ':' + tiempo + ':' + mac
            for caso, firma, esperado in [
                ('Identificador alterado sin firma válida', sin_firma_valida, 400),
                ('Identificador firmado ajeno a asignación actual', signing.dumps(alterado, salt='agrokodit.jornada.v1'), 409),
            ]:
                rechazo = cliente_plan.post('/planillera/offline/sincronizar/', dict(carga, firma=firma),
                    content_type='application/json', HTTP_X_CSRFTOKEN=cliente_plan.cookies[settings.CSRF_COOKIE_NAME].value)
                comprobar(rechazo.status_code == esperado, caso + ' rechazado')
            ajeno = deepcopy(paquete)
            ajeno['propietario'] = str(uuid.uuid4())
            rechazo = cliente_plan.post('/planillera/offline/sincronizar/',
                dict(carga, firma=signing.dumps(ajeno, salt='agrokodit.jornada.v1')), content_type='application/json',
                HTTP_X_CSRFTOKEN=cliente_plan.cookies[settings.CSRF_COOKIE_NAME].value)
            comprobar(rechazo.status_code == 403, 'Catálogo de otro propietario rechazado')
            from administracion.models import RegistroCosecha
            registros_base = connection.database[RegistroCosecha._meta.db_table]
            comprobar(registros_base.count_documents({}) == 0, 'Paquetes alterados no crean entregas')
            resultado['fase'] = 'navegador_preparacion'
            from django.core.handlers.wsgi import WSGIHandler
            from django.contrib.staticfiles.handlers import StaticFilesHandler
            from django.core.servers.basehttp import ThreadedWSGIServer, WSGIRequestHandler
            logging.getLogger('django.request').addHandler(Errores())
            servidor = ThreadedWSGIServer(('127.0.0.1', 8012), WSGIRequestHandler, allow_reuse_address=False)
            servidor.set_app(StaticFilesHandler(WSGIHandler()))
            Thread(target=servidor.serve_forever, daemon=True).start()
            from administracion import offline_views
            registrar_original = offline_views.registrar_cosecha
            def registrar_observado(**datos):
                try:
                    return registrar_original(**datos)
                except Exception:
                    resultado['errores_servidor'].append(traceback.format_exc())
                    raise
            configuracion = {'usuario': plan.username, 'temporero': temporero.usuario.username,
                             'clave': clave, 'salida': str(mongo.carpeta)}
            errores_node = mongo.carpeta / 'node-error.log'
            conteos = []
            primer_documento = None
            with patch.object(offline_views, 'registrar_cosecha', side_effect=registrar_observado), \
                    errores_node.open('w', encoding='utf-8') as errores:
                proceso = subprocess.Popen(['node', str(RAIZ / 'pruebas/ensayo_offline_backend_oficial.cjs')],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errores, text=True,
                    encoding='utf-8', creationflags=subprocess.CREATE_NO_WINDOW)
                proceso.stdin.write(json.dumps(configuracion) + '\n')
                proceso.stdin.flush()
                try:
                    for linea in proceso.stdout:
                        evento = json.loads(linea)
                        if evento.get('evento') in ('offline', 'sincronizada', 'reintento'):
                            identificador = uuid.UUID(evento['uuid'])
                            consulta = {'entrega_uuid': RegistroCosecha._meta.get_field('entrega_uuid').get_db_prep_save(identificador, connection)}
                            conteos.append(registros_base.count_documents(consulta))
                            esperado = 0 if evento['evento'] == 'offline' else 1
                            comprobar(conteos[-1] == esperado, 'Conteo BSON ' + evento['evento'] + ': ' + str(esperado))
                            if esperado:
                                from bson import BSON
                                documento = registros_base.find_one(consulta)
                                comprobar(documento['cantidad'] == 1 and documento['tarifa_aplicada'] == 500
                                          and documento['unidad_aplicada'] == 'CAPACHO',
                                          'Entrega física: un capacho con tarifa histórica 500')
                                resultado['entrega_comprobada'] = {'cantidad': documento['cantidad'],
                                    'unidad': documento['unidad_aplicada'], 'tarifa': documento['tarifa_aplicada'],
                                    'importe': documento['cantidad'] * documento['tarifa_aplicada']}
                                if primer_documento is None:
                                    primer_documento = BSON.encode(documento)
                                else:
                                    comprobar(BSON.encode(documento) == primer_documento, 'Documento completo idéntico tras reintento')
                                    resultado['huella_registro'] = sha256(primer_documento).hexdigest()
                            proceso.stdin.write('continuar\n')
                            proceso.stdin.flush()
                        elif evento.get('evento') == 'resultado':
                            resultado['navegador'] = evento['datos']
                    proceso.wait(timeout=15)
                finally:
                    if proceso.poll() is None:
                        proceso.terminate()
                        proceso.wait(timeout=10)
                    proceso.stdin.close()
                    proceso.stdout.close()
            resultado['conteos'] = conteos
            resultado['navegador_error'] = errores_node.read_text(encoding='utf-8')
            if (mongo.carpeta / 'navegador.json').exists():
                resultado['navegador'] = json.loads((mongo.carpeta / 'navegador.json').read_text(encoding='utf-8'))
            comprobar(proceso.returncode == 0, 'Recorrido de navegador completo')
            comprobar(conteos == [0, 1, 1], 'Secuencia BSON 0 → 1 → 1')
            comprobar(resultado['navegador'].get('historial_500') is True, 'Temporero ve 500 en Historial')
            resultado['fase'] = 'completo'
            resultado['offline_completo'] = True
            codigo = 0
    except Exception as error:
        resultado['fallo'] = {'tipo': type(error).__name__, 'mensaje': str(error)}
        traceback.print_exc()
    finally:
        if servidor is not None:
            servidor.shutdown()
            servidor.server_close()
        if 'connection' in locals():
            try:
                from administracion.models import RegistroCosecha
                resultado['entregas_base'] = connection.database[RegistroCosecha._meta.db_table].count_documents({})
            finally:
                connections.close_all()
        mongo.cerrar()
        salida = mongo.carpeta / 'resultado_offline.json'
        salida.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding='utf-8')
        print('EVIDENCIA:', salida, flush=True)
    return codigo


if __name__ == '__main__':
    raise SystemExit(main())
