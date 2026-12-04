"""Creación explícita de un solo índice en agrokodit_db; nunca aplica migraciones."""
import argparse
from pathlib import Path
import os
import sys
from urllib.parse import urlsplit, unquote

from preparar_integracion_produccion import permisos_limitados
from probar_migraciones_atlas import capturar_estado, verificar_solo_indice_jornada, ErrorEjecucion
from verificar_integracion_0016 import auditar, exigir, RevisionDetenida

BASE = 'agrokodit_db'
COLECCION = 'administracion_registrocosecha'
CLAVES = [('jornada_cuadrilla_id', 1)]
NOMBRE = 'registrocosecha_jornada_cuadrilla_idx'
CONTEOS = {COLECCION: 11, 'administracion_trazabilidadcosecha': 3,
           'administracion_trabajador': 3, 'auth_user': 4}
PENDIENTE = {'coleccion': COLECCION, 'campo': 'jornada_cuadrilla_id', 'unico': False}


def revisar_entorno():
    esperado = Path(__file__).resolve().parent / '.venv' / 'Scripts' / 'python.exe'
    exigir(Path(sys.executable).resolve() == esperado.resolve(), 'Utiliza exclusivamente el Python de .venv.')
    exigir(os.environ.get('DJANGO_SETTINGS_MODULE', '') in ('', 'agrokodit.settings'),
           'Hay otra configuración Django seleccionada; usar una terminal de producción independiente.')
    exigir(not {'agrokodit.settings_pruebas', 'agrokodit.settings_ensayo'} & set(sys.modules),
           'Ya se importó otro entorno; iniciar un proceso nuevo.')
    import django
    import djongo
    exigir(django.get_version() == '3.1.12' and djongo.__version__ == '1.3.7',
           'Las versiones no coinciden con el entorno verificado.')


def opciones_produccion(destino):
    exigir(destino.get('ENGINE') == 'djongo' and destino.get('NAME') == BASE,
           'Destino distinto de agrokodit_db; no se construye el cliente.')
    opciones = dict(destino.get('CLIENT', {}))
    host = opciones.get('host', '')
    exigir(isinstance(host, str) and bool(host), 'Falta el host de producción configurado.')
    usuario = opciones.get('username') or unquote(urlsplit(host).username or '')
    exigir(isinstance(usuario, str) and bool(usuario), 'No se identificó el usuario configurado.')
    opciones.update(connect=False, serverSelectionTimeoutMS=5000,
                    connectTimeoutMS=5000, socketTimeoutMS=30000)
    return opciones, usuario


def revisar_identidad(cliente, usuario):
    respuesta = cliente.admin.command('connectionStatus', showPrivileges=True)
    auth = respuesta.get('authInfo', {}) if isinstance(respuesta, dict) else {}
    exigir(bool(usuario) and auth.get('authenticatedUsers') == [{'user': usuario, 'db': 'admin'}],
           'La identidad efectiva no coincide con la configuración de producción.')
    exigir(permisos_limitados(auth), 'Se exige únicamente readWrite sobre agrokodit_db, sin privilegios sobre otras bases.')
    return auth


def validar_estado(base, auth, copia):
    exigir(base.name == BASE, 'Base física inesperada; detenerse sin escribir.')
    for tabla, cantidad in CONTEOS.items():
        exigir(tabla in copia and len(copia[tabla]['documentos']) == cantidad,
               'Cambió un conteo esperado: ' + tabla + '. Revisar antes de continuar.')
    # El historial debe seguir exactamente hasta 0016; no admite 0017 parcial.
    resultado = auditar(base, auth, despues=False, etapa=17, copia=copia)
    estado = resultado['indice_jornada']['estado']
    indices = copia[COLECCION]['indices']
    exactos = [i for i in indices if list(i['key'].items()) == CLAVES]
    nombrados = [i for i in indices if i['name'] == NOMBRE]
    if estado == 'correcto':
        exigir(len(exactos) == 1 and len(nombrados) == 1 and exactos[0] == nombrados[0]
               and not exactos[0].get('hidden'),
               'Ya existe un índice equivalente con otra definición o nombre; no se reemplaza ni duplica.')
        exigir(not resultado['indices_relaciones_pendientes'], 'Hay otro índice anterior pendiente; no se continúa.')
        return False
    exigir(estado == 'ausente' and not exactos, 'Existe un índice de jornada incompatible; no se modifica ni reemplaza.')
    exigir(not nombrados, 'El nombre autorizado pertenece a otro índice; no se reemplaza.')
    exigir(resultado['indices_relaciones_pendientes'] == [PENDIENTE],
           'Hay diferencias adicionales en los índices; detenerse sin corregirlas.')
    return True


def ejecutar(cliente, usuario):
    print('1. Verificar identidad y permisos exclusivos de producción.', flush=True)
    auth = revisar_identidad(cliente, usuario)
    base = cliente[BASE]
    print('2. Capturar y comprobar datos, historial e índices anteriores (solo lectura).', flush=True)
    antes = capturar_estado(base)
    crear = validar_estado(base, auth, antes)
    print('3. Revalidar identidad, permisos y ausencia de cambios concurrentes.', flush=True)
    auth = revisar_identidad(cliente, usuario)
    actual = capturar_estado(base)
    verificar_solo_indice_jornada(antes, actual, creado=False)
    exigir(validar_estado(base, auth, actual) == crear, 'El plan cambió durante la comprobación; detenerse.')
    if crear:
        print('4. Crear exclusivamente registrocosecha_jornada_cuadrilla_idx.', flush=True)
        # Única instrucción de escritura: destino, colección, clave y opciones fijos.
        base[COLECCION].create_index(CLAVES, name=NOMBRE, unique=False, sparse=False)
    else:
        print('4. El índice autorizado ya existe correctamente; no se escribe nada.', flush=True)
    print('5. Comparar todos los documentos e índices anteriores (solo lectura).', flush=True)
    despues = capturar_estado(base)
    verificar_solo_indice_jornada(antes, despues, creado=crear)
    exigir(validar_estado(base, auth, despues) is False, 'El servidor no confirmó el índice exacto autorizado.')
    print('OK: conservadas 11 cosechas, 3 trazabilidades, 3 trabajadores y todos los demás documentos e índices anteriores. No se ejecutó 0017.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--crear', action='store_true', help='Crear solo el índice autorizado en agrokodit_db tras todas las verificaciones.')
    argumentos = parser.parse_args()
    exigir(argumentos.crear, 'No se ejecutó nada. La creación requiere seleccionar explícitamente --crear.')
    revisar_entorno()
    # No se modifica la configuración ni se inicializa Django o un ejecutor de migraciones.
    import agrokodit.settings as config
    opciones, usuario = opciones_produccion(config.DATABASES['default'])
    from pymongo import MongoClient
    with MongoClient(**opciones) as cliente:
        ejecutar(cliente, usuario)


if __name__ == '__main__':
    try:
        main()
    except (RevisionDetenida, ErrorEjecucion) as error:
        print('OPERACIÓN DETENIDA: ' + str(error)); raise SystemExit(1)
    except Exception as error:
        # Los mensajes del driver pueden contener URI u opciones privadas: no mostrarlos.
        from pymongo.errors import OperationFailure
        codigo = error.code if isinstance(error, OperationFailure) else None
        detalle = ' (código MongoDB ' + str(codigo) + ')' if isinstance(codigo, int) else ''
        print('OPERACIÓN DETENIDA: ' + type(error).__name__ + detalle + '. No se realizan reparaciones ni reintentos automáticos; revisar la última fase.'); raise SystemExit(1)
