"""Regresion de Predios con MongoDB oficial desechable y Edge real."""
import argparse
import json
import logging
import os
from pathlib import Path
import secrets
import subprocess
import sys
from threading import Thread
import traceback

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from pruebas.ensayo_entrada_wsgi import MongoTemporal, red_local, exigir
from pruebas.ensayo_historial_temporero import SinConfiguracionReal

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mongod", required=True, type=Path)
    parser.add_argument("--salida", required=True, type=Path)
    parser.add_argument("--ejecutar", action="store_true")
    args = parser.parse_args()
    exigir(args.ejecutar, "Requiere --ejecutar: solo escrituras locales ficticias")
    salida = args.salida.resolve()
    salida.mkdir(parents=True, exist_ok=False)
    sys.meta_path.insert(0, SinConfiguracionReal())
    mongo = MongoTemporal(args.mongod.resolve())
    resultado = {"casos":[], "excepciones":[], "estado":"FALLIDO"}
    servidor = None
    codigo = 1
    class Errores(logging.Handler):
        def emit(self, registro):
            if registro.exc_info:
                resultado["excepciones"].append({
                    "tipo":registro.exc_info[0].__name__,
                    "mensaje":str(registro.exc_info[1]),
                    "traza":"".join(traceback.format_exception(*registro.exc_info))})
    def aprobar(condicion, caso):
        exigir(condicion, caso)
        resultado["casos"].append(caso)
        print("APROBADO:",caso,flush=True)
    try:
        with red_local({mongo.puerto,8012}):
            mongo.arrancar(inicial=True)
            os.environ.update(AGROKODIT_OFICIAL_BASE=mongo.nombre,
                AGROKODIT_OFICIAL_PUERTO=str(mongo.puerto),
                AGROKODIT_OFICIAL_CLAVE=secrets.token_urlsafe(48),
                DJANGO_SETTINGS_MODULE="pruebas.settings_backend_oficial")
            import django
            django.setup()
            from django.core.management import call_command
            from django.contrib.auth.models import Group, User
            from django.conf import settings
            from django.db import connection, connections
            from django.core.handlers.wsgi import WSGIHandler
            from django.contrib.staticfiles.handlers import StaticFilesHandler
            from django.core.servers.basehttp import ThreadedWSGIServer, WSGIRequestHandler
            from administracion.models import Predio, Huerto, Cuartel
            from administracion.permisos import GRUPO_ADMINISTRADOR
            aprobar(connection.settings_dict["NAME"]==mongo.nombre
                and connection.settings_dict["HOST"]=="mongodb://127.0.0.1:"+str(mongo.puerto),
                "Configuracion exclusiva de base aleatoria localhost")
            call_command("migrate", interactive=False, verbosity=0)
            aprobar(connection.database.name==mongo.nombre and
                connection.connection.address==("127.0.0.1",mongo.puerto) and not settings.DEBUG,
                "MongoDB real desechable y DEBUG=False comprobados")
            clave=secrets.token_urlsafe(24)
            cuenta=User.objects.create_user(username="70000021-4",password=clave)
            cuenta.groups.add(Group.objects.create(name=GRUPO_ADMINISTRADOR))
            aprobar(Predio.objects.count()==0, "Predios inicialmente vacio")
            logging.getLogger("django.request").addHandler(Errores())
            servidor=ThreadedWSGIServer(("127.0.0.1",8012),WSGIRequestHandler,allow_reuse_address=False)
            servidor.set_app(StaticFilesHandler(WSGIHandler()))
            Thread(target=servidor.serve_forever,daemon=True).start()
            navegador_script=Path(__file__).with_suffix(".cjs")
            cfg={"raiz":str(RAIZ),"salida":str(salida),"usuario":cuenta.username,"clave":clave}
            with (salida/"node-error.log").open("w",encoding="utf-8") as errores:
                proceso=subprocess.Popen(["node",str(navegador_script)],stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,stderr=errores,text=True,encoding="utf-8",
                    creationflags=subprocess.CREATE_NO_WINDOW)
                try:
                    proceso.stdin.write(json.dumps(cfg)+"\n")
                    proceso.stdin.flush()
                    proceso.wait(timeout=90)
                    salida_node=proceso.stdout.read()
                finally:
                    if proceso.poll() is None:
                        proceso.terminate()
                        proceso.wait(timeout=10)
                    proceso.stdin.close()
                    proceso.stdout.close()
            if (salida/"navegador.json").exists():
                resultado["navegador"]=json.loads((salida/"navegador.json").read_text(encoding="utf-8"))
            base_predios=connection.database[Predio._meta.db_table]
            resultado["predios_guardados"]=base_predios.count_documents({})
            resultado["contenido_ficticio_correcto"]=base_predios.count_documents({
                "nombre":"Predio FICTICIO Navegador","ubicacion":"Ubicacion FICTICIA Ensayo"})==1
            print("PREDIOS GUARDADOS:",resultado["predios_guardados"],flush=True)
            for error in resultado["excepciones"]:
                print("EXCEPCION:",error["tipo"],error["mensaje"],flush=True)
            aprobar(proceso.returncode==0 and bool(salida_node.strip()), "Formulario real de Edge y listado reabierto sin errores")
            aprobar(resultado["predios_guardados"]==1 and resultado["contenido_ficticio_correcto"],
                "Un unico predio con los valores enviados desde el navegador")
            # Comprobaciones de servidor directamente sobre el mismo objeto y base.
            from django.test import Client
            from django.urls import reverse
            cliente=Client(enforce_csrf_checks=True)
            aprobar(cliente.get(reverse("predios")).status_code==302, "Anonimo no consulta Predios")
            cliente.force_login(cuenta)
            predio=Predio.objects.get()
            antes=base_predios.find_one({"_id":predio.pk})
            for _ in range(2):
                aprobar(cliente.get(reverse("predios")).status_code==200, "GET posterior de Predios responde 200")
            aprobar(base_predios.count_documents({})==1 and base_predios.find_one({"_id":predio.pk})==antes,
                "Consultar repetidamente no cambia ni duplica el predio")
            from bson import ObjectId
            from django.http import Http404
            from administracion.integridad import obtener_geografico
            aprobar(obtener_geografico(Predio,str(predio.pk)).pk==predio.pk,
                "Resolucion del ObjectId existente sin convertirlo a entero")
            for clave in ("no-es-un-id", "-1", str(ObjectId())):
                for accion in ("editar_predio", "eliminar_predio"):
                    respuesta=cliente.post(reverse(accion,args=[clave]),{},
                        HTTP_X_CSRFTOKEN=cliente.cookies[settings.CSRF_COOKIE_NAME].value)
                    aprobar(respuesta.status_code==404,"Identificador invalido o inexistente rechazado: "+accion)
            respuesta=cliente.post(reverse("crear_predio"),{"nombre":"", "ubicacion":""},
                HTTP_X_CSRFTOKEN=cliente.cookies[settings.CSRF_COOKIE_NAME].value)
            aprobar(respuesta.status_code==400 and Predio.objects.count()==1,
                "Formulario invalido conserva validaciones y no crea otro predio")
            respuesta=cliente.post(reverse("crear_predio"),{"nombre":"Sin CSRF", "ubicacion":"FICTICIA"})
            aprobar(respuesta.status_code==403 and Predio.objects.count()==1,
                "POST sin CSRF rechazado sin crear datos")
            respuesta=cliente.post(reverse("editar_predio",args=[predio.pk]),
                {"nombre":"Predio FICTICIO Editado", "ubicacion":predio.ubicacion},
                HTTP_X_CSRFTOKEN=cliente.cookies[settings.CSRF_COOKIE_NAME].value)
            predio.refresh_from_db()
            aprobar(respuesta.status_code==302 and predio.nombre=="Predio FICTICIO Editado"
                and Predio.objects.count()==1,"Edicion conserva el ObjectId y no crea otro predio")
            otro=User.objects.create_user(username="sin-rol-ficticio",password=clave)
            cliente.force_login(otro)
            aprobar(cliente.get(reverse("predios")).status_code==302,
                "Cuenta activa sin grupo no obtiene el listado")
            respuesta=cliente.post(reverse("crear_predio"),{"nombre":"No autorizado", "ubicacion":"FICTICIA"},
                HTTP_X_CSRFTOKEN=cliente.cookies[settings.CSRF_COOKIE_NAME].value)
            aprobar(respuesta.status_code==302 and Predio.objects.count()==1,
                "Cuenta sin grupo no crea predios")
            aprobar(not resultado["excepciones"],"Ninguna excepcion HTTP 500 en el recorrido corregido")
            resultado["estado"]="APROBADO"
            codigo=0
    except Exception:
        resultado["fallo"]=traceback.format_exc()
        print(resultado["fallo"],flush=True)
    finally:
        if servidor is not None:
            servidor.shutdown()
            servidor.server_close()
        if "connections" in locals():
            connections.close_all()
        mongo.cerrar()
        resultado["mongo_temporal"]=str(mongo.carpeta)
        (salida/"resultado.json").write_text(json.dumps(resultado,ensure_ascii=False,indent=2),encoding="utf-8")
        print("EVIDENCIA:",salida,flush=True)
    return codigo

if __name__=="__main__":
    raise SystemExit(main())
