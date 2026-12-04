"""Valida la configuración sin conectar; --conectar requiere autorización previa."""
import argparse
import sys


class ErrorVerificacion(RuntimeError):
    """Solo contiene mensajes constantes seguros escritos en este archivo."""


def validar_aislamiento(estado):
    # connectionStatus informa los permisos de la conexión, incluidos los heredados.
    # No inferir permisos a partir de un resultado vacío ni consultar la base principal.
    if estado.get('authenticatedUsers') != [{'user': 'agrokodit_tester', 'db': 'admin'}]:
        raise ErrorVerificacion('La identidad autenticada no coincide con la identidad exclusiva de pruebas.')
    if estado.get('authenticatedUserRoles') != [{'role': 'readWrite', 'db': 'agrokodit_pruebas'}]:
        raise ErrorVerificacion('Los roles no coinciden con readWrite exclusivo de agrokodit_pruebas. Revisa Database Access en Atlas sin ampliar permisos.')
    privilegios = estado.get('authenticatedUserPrivileges')
    if not isinstance(privilegios, list) or not privilegios:
        raise ErrorVerificacion('Atlas no informó privilegios efectivos suficientes. El aislamiento no está confirmado; revisar Database Access manualmente.')
    lectura_general = False
    for privilegio in privilegios:
        if not isinstance(privilegio, dict):
            raise ErrorVerificacion('Formato de privilegios no reconocido; no se puede confirmar el aislamiento.')
        recurso = privilegio.get('resource', {})
        acciones = privilegio.get('actions', [])
        if (not isinstance(recurso, dict) or set(recurso) != {'db', 'collection'}
                or recurso.get('db') != 'agrokodit_pruebas'
                or not isinstance(recurso.get('collection'), str)):
            raise ErrorVerificacion('Existen privilegios globales, de clúster, de otra base o no reconocidos. Revisar y limitar los permisos en Atlas.')
        if not isinstance(acciones, list) or not acciones or not all(isinstance(accion, str) for accion in acciones):
            raise ErrorVerificacion('No se pudieron interpretar las acciones autorizadas; no se confirma el aislamiento.')
        if recurso['collection'] == '' and 'find' in acciones:
            lectura_general = True
    if not lectura_general:
        raise ErrorVerificacion('Los privilegios efectivos no confirman lectura general en la base de pruebas.')


def diagnosticar_error(error):
    # Nunca mostrar mensajes de terceros: pueden contener credenciales o URI.
    if isinstance(error, ErrorVerificacion):
        return str(error)
    from django.core.exceptions import ImproperlyConfigured
    if isinstance(error, ImproperlyConfigured):
        return ('Configuración de pruebas incompleta o inválida. Revisa las variables '
                'AGROKODIT_TEST_HOST, AGROKODIT_TEST_USER, AGROKODIT_TEST_PASSWORD y, si existe, '
                'AGROKODIT_TEST_DB en esta misma terminal; no compartas sus valores.')
    try:
        from pymongo.errors import ConfigurationError, ConnectionFailure, OperationFailure
    except ImportError:
        return 'No están disponibles las dependencias esperadas. Ejecuta con el Python de .venv.'
    if isinstance(error, OperationFailure):
        if error.code == 18:
            return 'Atlas rechazó la autenticación. Revisa localmente la contraseña del usuario de pruebas y su clúster.'
        if error.code == 13:
            return 'Autenticación aceptada, pero Atlas denegó una comprobación de lectura o metadatos. Revisa el rol exclusivo de pruebas.'
        return 'Atlas rechazó una operación de lectura. No se ha podido completar la verificación de permisos.'
    if isinstance(error, ConfigurationError):
        return 'No se pudo preparar la conexión: revisa el host Atlas, DNS/SRV y las dependencias de .venv.'
    if isinstance(error, ConnectionFailure):
        return 'No se pudo establecer la conexión. Revisa la IP permitida, red, host y disponibilidad del clúster; no se verificaron permisos.'
    if isinstance(error, ImportError):
        return 'Falta un módulo del entorno esperado. Ejecuta con el Python de .venv, sin cambiar versiones.'
    return 'Fallo inesperado durante la verificación. No se muestran detalles técnicos para proteger las credenciales.'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--conectar', action='store_true', help='Ejecutar solo después de autorizar lecturas en Atlas.')
    opciones = parser.parse_args()
    from agrokodit import settings_pruebas as configuracion
    import django
    import djongo
    if django.get_version() != '3.1.12' or djongo.__version__ != '1.3.7':
        raise ErrorVerificacion('Versiones incorrectas: ejecuta con .\\.venv\\Scripts\\python.exe -B verificar_conexion_pruebas.py --conectar; se requieren Django 3.1.12 y Djongo 1.3.7.')
    if 'agrokodit.settings' in sys.modules or 'agrokodit.datos' in sys.modules:
        raise ErrorVerificacion('Se detectó configuración principal cargada; se cancela la comprobación sin conectar.')
    destino = configuracion.DATABASES['default']
    if destino['NAME'] != 'agrokodit_pruebas' or destino['CLIENT']['username'] != 'agrokodit_tester':
        raise ErrorVerificacion('Destino o usuario de pruebas no permitido; se cancela sin conectar.')
    if not opciones.conectar:
        print('Configuración válida para agrokodit_pruebas. No se realizó ninguna conexión.')
        return

    from pymongo import MongoClient
    print('Paso 1/3: comprobar autenticación e identidad de pruebas.')
    cliente = MongoClient(**destino['CLIENT'])
    try:
        estado = cliente.admin.command('connectionStatus', showPrivileges=True)['authInfo']
        print('Paso 2/3: comprobar roles y alcance de todos los privilegios efectivos.')
        validar_aislamiento(estado)
        # Solo metadatos de la base ficticia; no crear colecciones ni registros.
        print('Paso 3/3: comprobar lectura de metadatos exclusivamente de agrokodit_pruebas.')
        cliente[destino['NAME']].list_collection_names()
        print('Aislamiento verificado por identidad, rol y privilegios efectivos limitados a agrokodit_pruebas; base principal no consultada.')
    finally:
        cliente.close()


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        # Los errores de conexión pueden incluir URI: no imprimirlos ni mostrar credenciales.
        print('Verificación detenida: ' + diagnosticar_error(error))
        raise SystemExit(1)
