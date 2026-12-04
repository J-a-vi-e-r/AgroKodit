"""Verificador de SOLO LECTURA para 0020. Nunca aplica ni repara una migración."""
import argparse
import ast
from collections import Counter
from copy import deepcopy
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import re
import sys
from urllib.parse import unquote, unquote_plus, urlsplit, parse_qsl

from bson import json_util
from bson.int64 import Int64

BASE = 'agrokodit_db'
TABLA = 'administracion_tarifa'
CAMPO = 'clave_automatica'
INDICE = 'tarifa_auto_clave_unica'
MIGRACION = '0020_tarifa_clave_automatica'
FORMATO = 'agrokodit_integridad_0020_v1'
META = {'id': {'type_code': 'int'}, 'nombre': {'type_code': 'string'},
        'tipo_unidad': {'type_code': 'string'}, 'precio': {'type_code': 'int'},
        'activa': {'type_code': 'bool'}}
UNIDADES = {'KG': 'kilo', 'CAPACHO': 'capacho', 'CAJA': 'caja', 'BIN': 'bin'}


class NoListo(RuntimeError):
    pass


class NoVerificado(RuntimeError):
    pass


def exigir(condicion, mensaje):
    if not condicion:
        raise NoListo(mensaje)


def codificar(valor):
    return json_util.dumps(valor, sort_keys=True, json_options=json_util.CANONICAL_JSON_OPTIONS)


def huella(valor):
    return hashlib.sha256(codificar(valor).encode()).hexdigest()


def validar_identidad(auth, usuario):
    valido = (bool(usuario) and auth.get('authenticatedUsers') == [{'user': usuario, 'db': 'admin'}]
              and auth.get('authenticatedUserRoles') == [{'role': 'readWrite', 'db': BASE}])
    privilegios = auth.get('authenticatedUserPrivileges', [])
    valido = valido and bool(privilegios) and all(
        isinstance(p.get('resource'), dict) and set(p['resource']) == {'db', 'collection'}
        and p['resource']['db'] == BASE for p in privilegios)
    acciones = {a for p in privilegios if p.get('resource') == {'db': BASE, 'collection': ''}
                for a in p.get('actions', [])}
    if not valido or not {'find', 'listCollections', 'listIndexes'} <= acciones:
        raise NoVerificado('Identidad o privilegios no exclusivos de agrokodit_db. No se leen documentos.')


class ColeccionLectura:
    def __init__(self, coleccion):
        self._coleccion = coleccion

    def find(self, *args, **kwargs):
        return self._coleccion.find(*args, **kwargs)

    def list_indexes(self):
        return self._coleccion.list_indexes()

    def __getattr__(self, nombre):
        raise NoVerificado('Operación de colección no lectora bloqueada.')


class BaseLectura:
    def __init__(self, base):
        self._base = base
        self.name = base.name

    def __getitem__(self, nombre):
        return ColeccionLectura(self._base[nombre])

    def list_collection_names(self):
        return self._base.list_collection_names()

    def list_collections(self):
        return self._base.list_collections()

    def __getattr__(self, nombre):
        raise NoVerificado('Comando o escritura de base bloqueados.')


def indice_correcto(indice):
    return (indice['name'] == INDICE and list(indice['key'].items()) == [(CAMPO, 1)]
            and indice.get('unique') is True and not indice.get('sparse', False)
            and indice.get('partialFilterExpression') == {CAMPO: {'$type': 'string'}}
            and indice.get('collation', {}).get('locale', 'simple') == 'simple')


def capturar(base):
    """Solo lecturas; documentos de negocio se convierten en huellas, no se exportan."""
    nombres = sorted(n for n in base.list_collection_names() if not n.startswith('system.'))
    exigir({TABLA, '__schema__', 'django_migrations'} <= set(nombres), 'Faltan colecciones anteriores necesarias.')
    opciones = {o['name']: huella(o.get('options', {})) for o in base.list_collections() if o['name'] in nombres}
    tablas, metadatos, historial, tarifas = {}, {}, Counter(), []
    indices_tarifa = []
    for nombre in nombres:
        filas = {}
        for documento in base[nombre].find({}):
            exigir('_id' in documento, 'Documento sin identidad física; no se pudo verificar.')
            identidad = huella(documento['_id'])
            exigir(identidad not in filas, 'Identidad física repetida; detener.')
            filas[identidad] = huella(documento)
            if nombre == '__schema__':
                exigir(documento.get('name') not in metadatos, 'Entradas de metadatos repetidas.')
                metadatos[documento.get('name')] = documento
            elif nombre == 'django_migrations':
                exigir(isinstance(documento.get('app'), str) and isinstance(documento.get('name'), str), 'Historial de migraciones incompleto.')
                historial[documento['app'] + '/' + documento['name']] += 1
            elif nombre == TABLA:
                tarifas.append(documento)
        indices = list(base[nombre].list_indexes())
        if nombre == TABLA:
            indices_tarifa = indices
        tablas[nombre] = {'filas': filas, 'indices': sorted(huella(i) for i in indices), 'opciones': opciones.get(nombre)}
    exigir(TABLA in metadatos and 'django_migrations' in metadatos, 'Faltan metadatos de tarifas o del historial.')
    # Solo estos dos metadatos estructurales se conservan para comparar el cambio.
    for nombre in (TABLA, 'django_migrations'):
        exigir(set(metadatos[nombre]) == {'_id', 'name', 'fields', 'auto'}, 'Metadatos con atributos no reconocidos; no guardar referencia.')
    claves = Counter(d[CAMPO] for d in tarifas if isinstance(d.get(CAMPO), str))
    incoherentes, ids_invalidos = 0, 0
    for d in tarifas:
        if not isinstance(d.get('id'), int) or isinstance(d.get('id'), bool) or d['id'] <= 0:
            ids_invalidos += 1
        valor = d.get(CAMPO)
        if valor is None:
            continue
        m = re.fullmatch(r'v1:h([1-9][0-9]*):u(KG|CAPACHO|CAJA|BIN):p([0-9]+):a0', valor) if isinstance(valor, str) else None
        valido = bool(m)
        if m:
            h, unidad, precio = int(m[1]), m[2], int(m[3])
            valido = (h <= 9223372036854775807 and precio <= 2147483647
                and valor == 'v1:h{}:u{}:p{}:a0'.format(h, unidad, precio)
                and d.get('nombre') == 'Cosecha huerto {} · {}'.format(h, unidad)
                and d.get('tipo_unidad') == UNIDADES[unidad]
                and isinstance(d.get('precio'), int) and not isinstance(d.get('precio'), bool)
                and d['precio'] == precio and d.get('activa') is False)
        incoherentes += not valido
    relacionados = [i for i in indices_tarifa if i['name'] == INDICE or list(i['key'].items()) == [(CAMPO, 1)]]
    pk = any(list(i['key'].items()) == [('id', 1)] and i.get('unique')
             and not i.get('sparse') and 'partialFilterExpression' not in i for i in indices_tarifa)
    return {'base': base.name, 'tablas': tablas, 'historial': dict(historial),
        'metadata_tarifa': codificar(metadatos[TABLA]), 'metadata_historial': codificar(metadatos['django_migrations']),
        'metadata_huellas': {k: huella(v) for k, v in metadatos.items()},
        'identidades_metadata': {k: huella(v['_id']) for k, v in metadatos.items()},
        'pk_id_correcta': bool(pk),
        'indice_nuevo': 'ausente' if not relacionados else 'correcto' if len(relacionados) == 1 and indice_correcto(relacionados[0]) else 'incompatible',
        'huella_indice_nuevo': huella(relacionados[0]) if len(relacionados) == 1 else None,
        'claves_presentes': sum(CAMPO in d for d in tarifas), 'claves_repetidas': sum(n > 1 for n in claves.values()),
        'claves_incoherentes': incoherentes, 'ids_invalidos': ids_invalidos,
        'maximo_id': max((d['id'] for d in tarifas if isinstance(d.get('id'), int) and not isinstance(d.get('id'), bool)), default=0)}


def revisar_estructura(captura, modo):
    meta = json_util.loads(captura['metadata_tarifa'])
    campos = meta.get('fields', {})
    anteriores = {k: v for k, v in campos.items() if k != CAMPO}
    perfiles = [dict(META, id={'type_code': tipo}) for tipo in ('int', 'long')]
    exigir(anteriores in perfiles, 'Perfil de metadatos no reconocido; solo id:int o id:long con los demás descriptores exactos.')
    exigir(CAMPO not in campos or campos[CAMPO] == {'type_code': 'string'}, 'Descriptor de clave no reconocido.')
    auto = meta.get('auto', {})
    exigir(auto.get('field_names') == ['id'] and isinstance(auto.get('seq'), int)
           and not isinstance(auto.get('seq'), bool) and auto['seq'] >= captura['maximo_id'] >= 0, 'Contador de Tarifa incompatible.')
    exigir(captura['pk_id_correcta'] and not captura['ids_invalidos'], 'Índice o identificadores anteriores incompatibles.')
    exigir(not captura['claves_repetidas'] and not captura['claves_incoherentes'], 'Claves repetidas o incoherentes; no se corrigen.')
    exigir(captura['indice_nuevo'] != 'incompatible', 'Índice de clave inesperado; no se sustituye.')
    if modo == 'antes':
        exigir(CAMPO not in campos and captura['indice_nuevo'] == 'ausente' and not captura['claves_presentes'],
               'Se detectó una etapa parcial o campos nuevos; usar revisión parcial con la referencia original.')
    elif modo == 'despues':
        exigir(CAMPO in campos and captura['indice_nuevo'] == 'correcto', 'La estructura final de 0020 está incompleta.')
    else:
        exigir(modo == 'parcial' and (CAMPO not in campos or captura['indice_nuevo'] == 'correcto'),
               'Etapa parcial no compatible.')
    return 'id:' + anteriores['id']['type_code']


def revisar_historial(captura, esperadas, despues):
    historial = captura['historial']
    exigir(all(n == 1 for n in historial.values()), 'Hay migraciones repetidas en el historial.')
    actuales = {n.split('/', 1)[1] for n in historial if n.startswith('administracion/')}
    objetivo = set(esperadas) | ({MIGRACION} if despues else set())
    exigir(actuales == objetivo, 'El historial no corresponde a la etapa esperada; no inventar entradas ni usar --fake.')


def comparar(antes, despues, parcial=False):
    """Con escritores detenidos: solo campo/índice y, al completar, registro de 0020."""
    exigir(antes['base'] == despues['base'], 'La referencia es de otra base.')
    exigir(set(antes['tablas']) == set(despues['tablas']), 'Cambió el conjunto de colecciones.')
    aplicar = not parcial
    for tabla, viejo in antes['tablas'].items():
        nuevo = despues['tablas'][tabla]
        exigir(viejo['opciones'] == nuevo['opciones'], 'Cambió una opción/validador de colección: ' + tabla)
        if tabla not in ('__schema__', 'django_migrations'):
            exigir(viejo['filas'] == nuevo['filas'], 'Cambió un documento anterior o apareció uno nuevo: ' + tabla)
        anteriores = list(viejo['indices'])
        actuales = list(nuevo['indices'])
        if tabla == TABLA and despues['indice_nuevo'] == 'correcto':
            exigir(despues['huella_indice_nuevo'] in actuales, 'No se encontró el índice nuevo.')
            actuales.remove(despues['huella_indice_nuevo'])
        exigir(sorted(anteriores) == sorted(actuales), 'Cambió un índice anterior: ' + tabla)
    exigir(antes['identidades_metadata'] == despues['identidades_metadata'], 'Cambió la identidad de metadatos anteriores.')
    meta = json_util.loads(antes['metadata_tarifa'])
    actual = json_util.loads(despues['metadata_tarifa'])
    if CAMPO in actual['fields']:
        meta['fields'][CAMPO] = {'type_code': 'string'}
    exigir(huella(meta) == huella(actual), 'Cambió un descriptor o contador anterior de Tarifa.')
    registro = json_util.loads(antes['metadata_historial'])
    if aplicar:
        exigir(isinstance(registro.get('auto', {}).get('seq'), int), 'Contador del historial no verificable.')
        anterior_seq = registro['auto']['seq']
        registro['auto']['seq'] = Int64(anterior_seq + 1) if isinstance(anterior_seq, Int64) else anterior_seq + 1
    exigir(huella(registro) == huella(json_util.loads(despues['metadata_historial'])), 'Cambio inesperado en el contador del historial.')
    especiales = {TABLA, 'django_migrations'}
    for nombre, h in antes['metadata_huellas'].items():
        if nombre not in especiales:
            exigir(despues['metadata_huellas'].get(nombre) == h, 'Cambió un metadato anterior: ' + nombre)
    # Verificar que __schema__ solo tiene las dos sustituciones permitidas.
    viejas = dict(antes['tablas']['__schema__']['filas'])
    nuevas = dict(despues['tablas']['__schema__']['filas'])
    for nombre in especiales:
        identidad = antes['identidades_metadata'][nombre]
        viejas.pop(identidad)
        nuevas.pop(identidad)
    exigir(viejas == nuevas, 'Cambió otro documento de __schema__.')
    previas = antes['tablas']['django_migrations']['filas']
    actuales = despues['tablas']['django_migrations']['filas']
    exigir(all(actuales.get(k) == v for k, v in previas.items()), 'Se modificó o eliminó una migración anterior.')
    exigir(len(actuales) == len(previas) + (1 if aplicar else 0), 'Cantidad inesperada de registros de migración.')
    esperado = dict(antes['historial'])
    if aplicar:
        esperado['administracion/' + MIGRACION] = 1
    exigir(despues['historial'] == esperado, 'El registro añadido no corresponde exclusivamente a 0020.')


def guardar_referencia(ruta, captura, origen):
    revisar_estructura(captura, 'antes')
    referencia = {'formato': FORMATO, 'origen': origen, 'captura': captura}
    # Acción local explícita, nunca reemplazar una referencia o seguir un symlink.
    with Path(ruta).open('x', encoding='utf-8') as archivo:
        json.dump(referencia, archivo, indent=2)


def cargar_referencia(ruta, origen):
    referencia = json.loads(Path(ruta).read_text(encoding='utf-8'))
    if referencia.get('formato') != FORMATO or referencia.get('origen') != origen:
        raise NoVerificado('Referencia de formato/origen distinto.')
    captura = referencia.get('captura', {})
    if captura.get('base') != BASE:
        raise NoVerificado('La referencia no corresponde a agrokodit_db.')
    revisar_estructura(captura, 'antes')
    return captura


def leer_destino(proyecto):
    """Lee SOLO expresiones estáticas de conexión. No importa settings ni cambia banderas."""
    contexto = {}
    datos_arbol = ast.parse((proyecto / 'agrokodit/datos.py').read_text(encoding='utf-8-sig'))
    if any(not isinstance(n, ast.Assign) and not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))
           for n in datos_arbol.body):
        raise NoVerificado('El archivo de conexión contiene lógica no estática; requiere revisión.')
    for n in datos_arbol.body:
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name) and t.id in ('MONGO_USER', 'MONGO_PASS', 'MONGO_CLUSTER'):
                    contexto[t.id] = ast.literal_eval(n.value)
    expresiones = {}
    arbol = ast.parse((proyecto / 'agrokodit/settings.py').read_text(encoding='utf-8-sig'))
    if sum(isinstance(n, ast.Name) and n.id == 'DATABASES' for n in ast.walk(arbol)) != 1:
        raise NoVerificado('Se detectaron usos dinámicos de DATABASES; no se evalúa una configuración parcial.')
    for n in ast.walk(arbol):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name) and t.id == 'DATABASE_ROUTERS' and ast.literal_eval(n.value):
                    raise NoVerificado('No se admiten routers de base de datos.')
                if isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and t.value.id == 'DATABASES':
                    raise NoVerificado('La conexión se modifica dinámicamente; requiere revisión.')
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == 'DATABASES':
            raise NoVerificado('La conexión se modifica dinámicamente; requiere revisión.')
    for n in arbol.body:
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name) and t.id in ('link_seguro', 'DATABASES'):
                    if t.id in expresiones:
                        raise NoVerificado('Conexión estática ambigua.')
                    expresiones[t.id] = n.value
    for nombre in ('link_seguro', 'DATABASES'):
        expresion = expresiones[nombre]
        permitidos = (ast.Dict, ast.Constant, ast.Name, ast.Load, ast.JoinedStr, ast.FormattedValue)
        if any(not isinstance(n, permitidos) for n in ast.walk(expresion)):
            raise NoVerificado('La configuración de conexión dejó de ser estática; revisar sin ejecutar settings.')
        contexto[nombre] = eval(compile(ast.Expression(expresion), '<conexion-estatica>', 'eval'), {'__builtins__': {}}, contexto)
    bases = contexto['DATABASES']
    if set(bases) != {'default'} or bases['default'].get('NAME') != BASE or bases['default'].get('ENGINE') != 'djongo':
        raise NoVerificado('Destino no autorizado; solo agrokodit_db con Djongo.')
    opciones = dict(bases['default']['CLIENT'])
    direccion = urlsplit(opciones.get('host', ''))
    usuario = opciones.get('username') or unquote(direccion.username or '')
    if (direccion.scheme not in ('mongodb', 'mongodb+srv') or not direccion.hostname
            or not isinstance(usuario, str) or not usuario.strip() or direccion.fragment):
        raise NoVerificado('URI o identidad incompletas; no se abrió conexión.')
    # La ruta establece la base PREDETERMINADA del cliente, no el destino de
    # Djongo. Validar su sintaxis sin resolver DNS ni conectarse al servidor.
    if re.search(r'%(?![0-9a-fA-F]{2})', direccion.path):
        raise NoVerificado('La base predeterminada de la URI no tiene codificación válida.')
    predeterminada = unquote_plus(direccion.path[1:]) if direccion.path.startswith('/') else direccion.path
    if predeterminada and ('.' in predeterminada or any(c in predeterminada for c in '/ "$\x00')):
        raise NoVerificado('La URI contiene una base predeterminada o colección no verificables.')
    if direccion.scheme == 'mongodb+srv' and direccion.port is not None:
        raise NoVerificado('Una URI SRV no puede indicar un puerto.')
    fuentes = [valor for nombre, valor in parse_qsl(direccion.query, keep_blank_values=True)
               if nombre.casefold() == 'authsource']
    if len(fuentes) > 1 or (fuentes and fuentes[0] != 'admin'):
        raise NoVerificado('La base de autenticación explícita no corresponde a la identidad esperada.')
    if 'authSource' in opciones and opciones['authSource'] != 'admin':
        raise NoVerificado('CLIENT.authSource no corresponde a la identidad esperada.')
    # No inferir autenticación desde predeterminada: SRV puede obtenerla de TXT.
    # Se sigue exigiendo identidad autenticada en admin y permisos SOLO en BASE.
    nombre_efectivo = bases['default']['NAME']
    origen = huella({'host': direccion.hostname.lower(), 'port': direccion.port, 'base': nombre_efectivo})
    return opciones, usuario, origen, nombre_efectivo


def historial_esperado(proyecto):
    nombres = {p.stem for p in (proyecto / 'administracion/migrations').glob('*.py')
               if re.match(r'^00(?:0[1-9]|1[0-9])_', p.stem)}
    if len(nombres) != 19 or {int(n[:4]) for n in nombres} != set(range(1, 20)):
        raise NoVerificado('No se pudo identificar la cadena 0001–0019 del proyecto.')
    return nombres


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modos = parser.add_mutually_exclusive_group(required=True)
    for modo in ('antes', 'despues', 'parcial'):
        modos.add_argument('--' + modo, action='store_true')
    parser.add_argument('--conectar', action='store_true', help='Autorizar exclusivamente lecturas.')
    parser.add_argument('--proyecto', type=Path)
    parser.add_argument('--referencia', type=Path)
    parser.add_argument('--guardar-referencia', type=Path, help='Solo con --antes; crea un archivo local nuevo.')
    args = parser.parse_args(argv)
    try:
        if not args.conectar:
            raise NoVerificado('Falta --conectar; no se abrió ninguna conexión.')
        if (args.despues or args.parcial) and not args.referencia:
            raise NoVerificado('Falta la referencia original para comparar.')
        if args.guardar_referencia and not args.antes:
            raise NoVerificado('Guardar referencia solo es válido con --antes.')
        if args.antes and args.referencia:
            raise NoVerificado('Use --guardar-referencia para una referencia previa nueva.')
        if args.guardar_referencia and (args.guardar_referencia.exists() or args.guardar_referencia.is_symlink()):
            raise FileExistsError
        if version('Django') != '3.1.12' or version('djongo') != '1.3.7':
            raise NoVerificado('Versiones distintas de las ensayadas.')
        raiz = Path(__file__).resolve().parent
        manifiesto = raiz / 'MANIFIESTO_AISLAMIENTO.json'
        proyecto = args.proyecto or (Path(json.loads(manifiesto.read_text(encoding='utf-8'))['origen']) if manifiesto.exists() else raiz)
        python = proyecto / '.venv/Scripts/python.exe'
        if Path(sys.executable).resolve() != python.resolve():
            raise NoVerificado('Usar exclusivamente el Python de .venv del proyecto indicado.')
        opciones, usuario, origen, nombre_efectivo = leer_destino(proyecto)
        esperadas = historial_esperado(proyecto)
        referencia = cargar_referencia(args.referencia, origen) if args.referencia else None
        if referencia:
            revisar_historial(referencia, esperadas, False)
        from pymongo import MongoClient
        opciones.update(connect=False, retryWrites=False, serverSelectionTimeoutMS=8000,
                        connectTimeoutMS=8000, socketTimeoutMS=10000, appname='AgroKODIT-verificar-0020-solo-lectura')
        with MongoClient(**opciones) as cliente:
            def autenticar():
                validar_identidad(cliente.admin.command('connectionStatus', showPrivileges=True).get('authInfo', {}), usuario)
            autenticar()
            motor = cliente.admin.command('buildInfo')['version']
            if not motor.startswith('8.0.'):
                raise NoVerificado('Versión de MongoDB fuera de la familia ensayada.')
            base_fisica = cliente[nombre_efectivo]
            if base_fisica.name != nombre_efectivo or nombre_efectivo != BASE:
                raise NoVerificado('La base física no coincide con el destino efectivo autorizado.')
            base = BaseLectura(base_fisica)
            primera = capturar(base)
            modo = 'antes' if args.antes else 'despues' if args.despues else 'parcial'
            perfil = revisar_estructura(primera, modo)
            revisar_historial(primera, esperadas, args.despues)
            if referencia:
                comparar(referencia, primera, parcial=args.parcial)
            autenticar()
            if huella(capturar(base)) != huella(primera):
                raise NoVerificado('Los datos cambiaron durante las lecturas. Detener escritores y repetir.')
        if args.guardar_referencia:
            guardar_referencia(args.guardar_referencia, primera, origen)
        texto = '0019 y requisitos de 0020 comprobados' if args.antes else '0020 registrada y datos anteriores conservados' if args.despues else 'etapa parcial compatible con la referencia; no aplicada'
        print('CORRECTO: ' + texto + '; perfil ' + perfil + '. Solo lecturas MongoDB.')
        if args.guardar_referencia:
            print('Referencia local nueva guardada sin sobrescribir archivos anteriores.')
        return 0
    except NoListo as error:
        print('NO LISTO: ' + str(error))
        return 1
    except (NoVerificado, FileExistsError) as error:
        print('NO SE PUDO VERIFICAR: ' + ('La referencia ya existe; elija otro archivo.' if isinstance(error, FileExistsError) else str(error)))
        return 2
    except Exception as error:
        print('NO SE PUDO VERIFICAR: ' + type(error).__name__ + '. No se ejecutaron escrituras en MongoDB.')
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
