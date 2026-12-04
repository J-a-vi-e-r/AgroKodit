import ast
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
from unittest import TestCase, main
from unittest.mock import patch

# Permitir también la ejecución directa del archivo desde cualquier carpeta.
RAIZ_PROYECTO = Path(__file__).resolve().parents[1]
if str(RAIZ_PROYECTO) not in sys.path:
    sys.path.insert(0, str(RAIZ_PROYECTO))

import preparar_integracion_produccion as preparador
from tests_ejecutor_migraciones import BaseSimulada


class PreparacionTests(TestCase):
    def setUp(self):
        self.red = patch('socket.socket.connect', side_effect=AssertionError('Red bloqueada'))
        self.red.start()
        self.addCleanup(self.red.stop)
        self.base = BaseSimulada()
        self.base.name = 'agrokodit_db'
        for tabla in preparador.COLECCIONES + ('__schema__', 'django_migrations', 'auth_user'):
            self.base.create_collection(tabla)
        self.base[preparador.COLECCIONES[0]].insert_one({'trabajador_id': 'ficticio', 'cuadrilla_id': 'ficticia'})
        self.base[preparador.COLECCIONES[1]].insert_one({'nombre': 'Nombre que no debe imprimirse'})
        for archivo in (Path(preparador.__file__).parent / 'administracion' / 'migrations').glob('*.py'):
            if archivo.stem[:4].isdigit() and int(archivo.stem[:4]) <= 10:
                self.base['django_migrations'].insert_one({'app': 'administracion', 'name': archivo.stem})
        self.auth = {'authenticatedUserRoles': [{'role': 'readWrite', 'db': 'agrokodit_db'}],
                     'authenticatedUserPrivileges': [{'resource': {'db': 'agrokodit_db', 'collection': ''},
                        'actions': ['find', 'insert', 'update', 'remove', 'listCollections', 'listIndexes', 'createCollection', 'createIndex', 'dropCollection']}]}

    def test_plan_exacto_sin_efectos_ni_datos_personales(self):
        from copy import deepcopy
        antes = deepcopy({t: c.documentos for t, c in self.base.colecciones.items()})
        plan = preparador.inspeccionar(self.base, self.auth)
        self.assertTrue(plan['coincide_con_caso_revisado'])
        self.assertTrue(plan['puede_autorizarse_escritura_con_esta_cuenta'])
        self.assertEqual(len(plan['operaciones_propuestas_tras_autorizacion']), 2)
        self.assertNotIn('Nombre que no debe imprimirse', str(plan))
        self.assertEqual(antes, {t: c.documentos for t, c in self.base.colecciones.items()})

    def test_privilegios_amplios_y_destino_erroneo_no_se_aceptan(self):
        amplia = {'authenticatedUserRoles': [{'role': 'atlasAdmin', 'db': 'admin'}]}
        self.assertFalse(preparador.inspeccionar(self.base, amplia)['puede_autorizarse_escritura_con_esta_cuenta'])
        self.base.name = 'agrokodit_ensayo'
        with self.assertRaises(RuntimeError): preparador.inspeccionar(self.base, self.auth)

    def test_un_cambio_modifica_la_huella_y_detiene_el_caso_revisado(self):
        plan = preparador.inspeccionar(self.base, self.auth)
        self.base[preparador.COLECCIONES[0]].insert_one({'trabajador_id': 'otro-ficticio'})
        nuevo = preparador.inspeccionar(self.base, self.auth)
        self.assertFalse(nuevo['coincide_con_caso_revisado'])
        self.assertNotEqual(plan['huella_para_comparar_antes_de_autorizar'], nuevo['huella_para_comparar_antes_de_autorizar'])

    def test_readwrite_sin_acciones_suficientes_o_con_otras_bases_no_basta(self):
        from copy import deepcopy
        incompleta = deepcopy(self.auth)
        incompleta['authenticatedUserPrivileges'][0]['actions'].remove('dropCollection')
        self.assertFalse(preparador.permisos_limitados(incompleta))
        amplia = deepcopy(self.auth)
        amplia['authenticatedUserPrivileges'].append({'resource': {'db': 'otra_base', 'collection': ''}, 'actions': ['find']})
        self.assertFalse(preparador.permisos_limitados(amplia))

    def test_con_metadatos_jornadas_o_historial_nuevo_no_prepara_limpieza(self):
        self.base['__schema__'].insert_one({'name': preparador.COLECCIONES[0], 'fields': {}})
        self.assertFalse(preparador.inspeccionar(self.base, self.auth)['coincide_con_caso_revisado'])
        self.base['django_migrations'].insert_one({'app': 'administracion', 'name': preparador.MIGRACIONES[0]})
        self.assertFalse(preparador.inspeccionar(self.base, self.auth)['coincide_con_caso_revisado'])

    def test_sin_bandera_no_importa_configuracion_ni_conecta(self):
        with patch('sys.argv', ['preparar_integracion_produccion.py']), redirect_stdout(StringIO()):
            preparador.main()
        import sys
        self.assertNotIn('agrokodit.settings', sys.modules)

    def test_unicas_escrituras_son_dos_nombres_literales_en_funcion_protegida(self):
        arbol = ast.parse(Path(preparador.__file__).read_text(encoding='utf-8'))
        prohibidas = {'drop_collection', 'drop_database', 'delete_one', 'delete_many', 'insert_one', 'insert_many',
                      'update_one', 'update_many', 'create_index', 'create_collection', 'call_command', 'migrate'}
        invocadas = {n.func.attr for n in ast.walk(arbol) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
        self.assertEqual(prohibidas & invocadas, {'drop_collection'})
        llamadas = [(funcion.name, n) for funcion in arbol.body if isinstance(funcion, ast.FunctionDef)
                    for n in ast.walk(funcion) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == 'drop_collection']
        self.assertEqual([funcion for funcion, n in llamadas], ['eliminar_incompletas', 'eliminar_incompletas'])
        self.assertEqual([ast.literal_eval(n.args[0]) for funcion, n in llamadas], list(preparador.COLECCIONES))
        self.assertEqual(len(preparador.revisar_archivos()), 5)

    def preparar_borrado_simulado(self):
        from unittest.mock import Mock
        def quitar(nombre):
            self.base.colecciones.pop(nombre)
        self.base.drop_collection = Mock(side_effect=quitar)
        huella = preparador.inspeccionar(self.base, self.auth)['huella_para_comparar_antes_de_autorizar']
        return huella

    def test_borrado_exclusivo_en_memoria_conserva_todo_lo_demas(self):
        huella = self.preparar_borrado_simulado()
        antes = preparador.capturar_ajenas(self.base)
        with patch.object(preparador, 'HUELLA_REVISADA', huella), redirect_stdout(StringIO()):
            preparador.eliminar_incompletas(self.base, lambda: self.auth, huella=huella, aplicacion_detenida=True)
        self.assertEqual([c.args[0] for c in self.base.drop_collection.call_args_list], list(preparador.COLECCIONES))
        self.assertEqual(preparador.capturar_ajenas(self.base), antes)
        self.assertFalse(set(preparador.COLECCIONES) & set(self.base.list_collection_names()))

    def test_falta_confirmacion_huella_o_permisos_impide_cualquier_borrado(self):
        huella = self.preparar_borrado_simulado()
        amplia = {'authenticatedUserRoles': [{'role': 'atlasAdmin', 'db': 'admin'}]}
        with patch.object(preparador, 'HUELLA_REVISADA', huella):
            for auth, recibida, parada in ((self.auth, huella, False), (self.auth, 'otra', True), (amplia, huella, True)):
                with self.assertRaises(RuntimeError):
                    preparador.eliminar_incompletas(self.base, lambda: auth, huella=recibida, aplicacion_detenida=parada)
        self.base.drop_collection.assert_not_called()

    def test_detecta_referencia_externa_anidada_y_no_borra(self):
        import uuid
        clave = uuid.uuid4()
        self.base['administracion_cuadrilla'].documentos[0]['id'] = clave
        huella = self.preparar_borrado_simulado()
        self.base['auth_user'].insert_one({'extra': {'equipos': [{'cuadrilla_id': str(clave)}]}})
        plan = preparador.inspeccionar(self.base, self.auth)
        self.assertFalse(plan['coincide_con_caso_revisado'])
        self.assertEqual(plan['referencias_externas'][0]['coleccion'], 'auth_user')
        with patch.object(preparador, 'HUELLA_REVISADA', huella), self.assertRaises(RuntimeError):
            preparador.eliminar_incompletas(self.base, lambda: self.auth, huella=huella, aplicacion_detenida=True)
        self.base.drop_collection.assert_not_called()

    def test_cambio_de_documento_tras_el_plan_no_borra(self):
        huella = self.preparar_borrado_simulado()
        self.base['administracion_cuadrilla'].documentos[0]['nombre'] = 'Cambio posterior'
        with patch.object(preparador, 'HUELLA_REVISADA', huella), self.assertRaises(RuntimeError):
            preparador.eliminar_incompletas(self.base, lambda: self.auth, huella=huella, aplicacion_detenida=True)
        self.base.drop_collection.assert_not_called()

    def test_fallo_en_primer_borrado_no_intenta_segundo(self):
        huella = self.preparar_borrado_simulado()
        self.base.drop_collection.side_effect = RuntimeError('Fallo simulado')
        with patch.object(preparador, 'HUELLA_REVISADA', huella), redirect_stdout(StringIO()), self.assertRaises(RuntimeError):
            preparador.eliminar_incompletas(self.base, lambda: self.auth, huella=huella, aplicacion_detenida=True)
        self.assertEqual(self.base.drop_collection.call_count, 1)

    def test_permiso_cambiado_antes_del_primer_borrado_lo_impide(self):
        from unittest.mock import Mock
        huella = self.preparar_borrado_simulado()
        auth = Mock(side_effect=[self.auth, {'authenticatedUserRoles': [{'role': 'atlasAdmin', 'db': 'admin'}]}])
        with patch.object(preparador, 'HUELLA_REVISADA', huella), self.assertRaises(RuntimeError):
            preparador.eliminar_incompletas(self.base, auth, huella=huella, aplicacion_detenida=True)
        self.base.drop_collection.assert_not_called()

    def test_cambio_en_otra_coleccion_despues_del_primero_detiene_segundo(self):
        huella = self.preparar_borrado_simulado()
        def cambio(nombre):
            self.base.colecciones.pop(nombre)
            self.base['auth_user'].insert_one({'nuevo': 'Cambio externo simulado'})
        self.base.drop_collection.side_effect = cambio
        with patch.object(preparador, 'HUELLA_REVISADA', huella), redirect_stdout(StringIO()), self.assertRaises(RuntimeError):
            preparador.eliminar_incompletas(self.base, lambda: self.auth, huella=huella, aplicacion_detenida=True)
        self.assertEqual(self.base.drop_collection.call_count, 1)
        self.assertIn('administracion_cuadrilla', self.base.list_collection_names())

    def test_borrado_sin_confirmaciones_no_conecta(self):
        with patch('sys.argv', ['preparar_integracion_produccion.py', '--eliminar-incompletas']), self.assertRaises(RuntimeError):
            preparador.main()


if __name__ == '__main__':
    main()
