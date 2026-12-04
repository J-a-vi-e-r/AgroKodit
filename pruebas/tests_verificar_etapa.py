import ast
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch
import uuid

# Permitir también la ejecución directa del archivo desde cualquier carpeta.
RAIZ_PROYECTO = Path(__file__).resolve().parents[1]
if str(RAIZ_PROYECTO) not in sys.path:
    sys.path.insert(0, str(RAIZ_PROYECTO))

import verificar_etapa_produccion as verificador
from tests_ejecutor_migraciones import BaseSimulada


class EtapasTests(TestCase):
    def setUp(self):
        self.red = patch('socket.socket.connect', side_effect=AssertionError('Sin red'))
        self.red.start()
        self.addCleanup(self.red.stop)
        self.auth = {'authenticatedUserRoles': [{'role': 'readWrite', 'db': 'agrokodit_db'}],
                     'authenticatedUserPrivileges': [{'resource': {'db': 'agrokodit_db', 'collection': ''},
                        'actions': ['find', 'insert', 'update', 'remove', 'listCollections', 'listIndexes', 'createCollection', 'createIndex', 'dropCollection']}]}

    def base(self, etapa):
        base = BaseSimulada()
        base.name = 'agrokodit_db'
        for tabla in ('__schema__', 'django_migrations', *verificador.CONTEOS):
            base.create_collection(tabla)
        for tabla, cantidad in verificador.CONTEOS.items():
            campos = {'id': {'type_code': 'int'}}
            for campo, (numero, tipo) in verificador.CAMPOS.get(tabla, {}).items():
                if etapa >= numero:
                    campos[campo] = {'type_code': tipo}
            base['__schema__'].insert_one({'name': tabla, 'fields': campos, 'auto': {'seq': cantidad}})
            for numero in range(cantidad):
                documento = {'id': numero + 1, 'dato_ficticio': numero}
                for campo, (version, _) in verificador.CAMPOS.get(tabla, {}).items():
                    if etapa >= version:
                        documento[campo] = uuid.uuid4() if campo == 'qr_uuid' else None
                base[tabla].insert_one(documento)
        if etapa >= 11:
            base['administracion_registrocosecha'].create_index('entrega_uuid', unique=True)
        if etapa >= 14:
            base['administracion_trabajador'].create_index('qr_uuid', unique=True)
        if etapa == 15:
            for tabla in sorted(verificador.NUEVAS):
                base.create_collection(tabla)
                campo = 'trabajador_id' if tabla.endswith('miembrocuadrilla') else 'id'
                base[tabla].create_index(campo, unique=True)
                base['__schema__'].insert_one({'name': tabla, 'fields': {campo: {'type_code': 'string'}}})
        for archivo in (Path(verificador.__file__).parent / 'administracion' / 'migrations').glob('*.py'):
            if archivo.stem[:4].isdigit() and int(archivo.stem[:4]) <= etapa:
                base['django_migrations'].insert_one({'app': 'administracion', 'name': archivo.stem})
        return base

    def test_huellas_originales_se_conservan_en_todas_las_etapas(self):
        original = verificador.comprobar(self.base(10), self.auth, 10)
        for etapa in range(11, 16):
            resultado = verificador.comprobar(self.base(etapa), self.auth, etapa)
            self.assertEqual(resultado['huella_datos_e_indices_anteriores'], original['huella_datos_e_indices_anteriores'])

    def test_historial_parcial_duplicado_o_adelantado_se_rechaza(self):
        for esperada in (10, 12, 15):
            with self.assertRaises(RuntimeError): verificador.comprobar(self.base(11), self.auth, esperada)
        base = self.base(11)
        base['django_migrations'].insert_one({'app': 'administracion', 'name': verificador.MIGRACIONES[0]})
        with self.assertRaises(RuntimeError): verificador.comprobar(base, self.auth, 11)

    def test_cambio_en_cuentas_se_detecta_por_referencia(self):
        original = verificador.comprobar(self.base(10), self.auth, 10)
        base = self.base(11)
        base['auth_user'].documentos[0]['dato_ficticio'] = 'Modificado'
        actual = verificador.comprobar(base, self.auth, 11)
        with TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / 'referencia.json'
            ruta.write_text(json.dumps(original), encoding='utf-8')
            with self.assertRaises(RuntimeError): verificador.verificar_referencia(actual, ruta)

    def test_cambio_de_conteos_o_permisos_se_rechaza(self):
        base = self.base(10)
        base['auth_user'].insert_one({'id': 5})
        with self.assertRaises(RuntimeError): verificador.comprobar(base, self.auth, 10)
        with self.assertRaises(RuntimeError): verificador.comprobar(self.base(10), {}, 10)
        base = self.base(10)
        base.name = 'otra_base'
        with self.assertRaises(RuntimeError): verificador.comprobar(base, self.auth, 10)

    def test_cambios_parciales_e_indices_ausentes_detienen_validacion(self):
        base = self.base(11)
        base['administracion_registrocosecha'].indices = base['administracion_registrocosecha'].indices[:1]
        with self.assertRaises(RuntimeError): verificador.comprobar(base, self.auth, 11)
        base = self.base(10)
        base.create_collection('administracion_cuadrilla')
        with self.assertRaises(RuntimeError): verificador.comprobar(base, self.auth, 10)
        base = self.base(15)
        base['__schema__'].documentos = [d for d in base['__schema__'].documentos if d['name'] != 'administracion_cuadrilla']
        with self.assertRaises(RuntimeError): verificador.comprobar(base, self.auth, 15)

    def test_qr_invalidos_y_duplicados_no_pasan(self):
        for valor in (None, uuid.uuid4()):
            base = self.base(14)
            base['administracion_trabajador'].documentos[0]['qr_uuid'] = valor
            base['administracion_trabajador'].documentos[1]['qr_uuid'] = valor
            with self.assertRaises(RuntimeError): verificador.comprobar(base, self.auth, 14)

    def test_no_contiene_operaciones_de_escritura_en_mongodb(self):
        codigo = ast.parse(Path(verificador.__file__).read_text(encoding='utf-8'))
        prohibidas = {'drop_collection', 'drop_database', 'update_one', 'update_many', 'insert_one', 'insert_many',
                      'delete_one', 'delete_many', 'create_index', 'create_collection', 'call_command', 'migrate'}
        llamadas = {n.func.attr for n in ast.walk(codigo) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
        self.assertFalse(llamadas & prohibidas)

    def test_permisos_nuevos_permitidos_pero_filas_anteriores_protegidas(self):
        inicial, posterior = self.base(10), self.base(11)
        for base in (inicial, posterior):
            base.create_collection('auth_permission')
            base['auth_permission'].insert_one({'id': 1, 'name': 'Permiso anterior'})
        referencia = verificador.comprobar(inicial, self.auth, 10)
        posterior['auth_permission'].insert_one({'id': 2, 'name': 'Permiso nuevo'})
        with TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / 'referencia.json'
            ruta.write_text(json.dumps(referencia), encoding='utf-8')
            verificador.verificar_referencia(verificador.comprobar(posterior, self.auth, 11), ruta)
            posterior['auth_permission'].documentos[0]['name'] = 'Modificado'
            with self.assertRaises(RuntimeError):
                verificador.verificar_referencia(verificador.comprobar(posterior, self.auth, 11), ruta)


if __name__ == '__main__':
    main()
