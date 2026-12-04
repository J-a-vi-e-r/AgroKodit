"""Pruebas del comando de producción con MongoDB simulado, sin red ni credenciales."""
from contextlib import ExitStack, redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
import subprocess
import sys
from unittest import TestCase
from unittest.mock import MagicMock, patch
import uuid

import crear_indice_jornada_produccion as comando
from probar_migraciones_atlas import capturar_estado, ErrorEjecucion
from tests_ejecutor_migraciones import BaseSimulada
import tests_integracion_0016 as plantillas


class IndiceProduccionTests(TestCase):
    def setUp(self):
        self.contexto = ExitStack()
        self.addCleanup(self.contexto.close)
        for ruta in ('socket.socket.connect', 'socket.create_connection', 'socket.getaddrinfo'):
            self.contexto.enter_context(patch(ruta, side_effect=AssertionError('Sin red ni DNS')))
        self.contexto.enter_context(redirect_stdout(StringIO()))
        plantilla = plantillas.Referencia0017Tests()
        plantilla.setUp()
        try:
            copia = deepcopy(plantilla.copia)
        finally:
            plantilla.doCleanups()
        usuario = copia['auth_user']['documentos'][0]
        trabajador = copia['administracion_trabajador']['documentos'][0]
        cosecha = copia[comando.COLECCION]['documentos'][0]
        traza = copia['administracion_trazabilidadcosecha']['documentos'][0]
        for numero in range(2, 5):
            copia['auth_user']['documentos'].append(dict(usuario, _id='usuario' + str(numero), id=numero))
        for numero in range(2, 4):
            copia['administracion_trabajador']['documentos'].append(dict(trabajador, _id='trabajador' + str(numero),
                rut='ficticio' + str(numero), usuario_id=numero, qr_uuid=uuid.uuid4()))
        for numero in range(2, 12):
            clave = uuid.uuid4()
            copia[comando.COLECCION]['documentos'].append(dict(cosecha, _id='cosecha' + str(numero), entrega_uuid=clave))
            if numero <= 3:
                copia['administracion_trazabilidadcosecha']['documentos'].append(dict(traza, _id='traza' + str(numero), entrega_uuid=clave))
        copia[comando.COLECCION]['indices'] = [i for i in copia[comando.COLECCION]['indices'] if list(i['key'].items()) != comando.CLAVES]
        self.base = BaseSimulada()
        self.base.name = comando.BASE
        for tabla, datos in copia.items():
            self.base.create_collection(tabla)
            self.base[tabla].documentos = deepcopy(datos['documentos'])
            self.base[tabla].indices = deepcopy(datos['indices'])
        self.auth = {
            'authenticatedUsers': [{'user': 'usuario-ficticio', 'db': 'admin'}],
            'authenticatedUserRoles': [{'role': 'readWrite', 'db': comando.BASE}],
            'authenticatedUserPrivileges': [{'resource': {'db': comando.BASE, 'collection': ''},
                'actions': ['find', 'insert', 'update', 'remove', 'listCollections', 'listIndexes', 'createCollection', 'createIndex', 'dropCollection']}],
        }
        self.cliente = MagicMock()
        self.cliente.__getitem__.return_value = self.base
        self.cliente.admin.command.return_value = {'authInfo': self.auth}
        self.antes = capturar_estado(self.base)
        self.crear = self.contexto.enter_context(patch.object(self.base[comando.COLECCION], 'create_index',
            wraps=self.base[comando.COLECCION].create_index))
        # Cualquier escritura que no sea el índice autorizado hace fallar las pruebas.
        self.contexto.enter_context(patch.object(self.base, 'create_collection', side_effect=AssertionError('No crear colecciones')))
        for tabla in self.base.list_collection_names():
            for metodo in ('insert_one', 'update_one', 'update_many'):
                self.contexto.enter_context(patch.object(self.base[tabla], metodo, side_effect=AssertionError('No modificar documentos')))
            if tabla != comando.COLECCION:
                self.contexto.enter_context(patch.object(self.base[tabla], 'create_index', side_effect=AssertionError('Índice no autorizado')))

    def ejecutar(self):
        comando.ejecutar(self.cliente, 'usuario-ficticio')

    def test_creacion_exacta_conserva_las_11_cosechas_3_trazas_y_todos_los_documentos(self):
        self.ejecutar()
        self.crear.assert_called_once_with([('jornada_cuadrilla_id', 1)],
            name='registrocosecha_jornada_cuadrilla_idx', unique=False, sparse=False)
        self.assertEqual(self.cliente.admin.command.call_count, 2)
        self.cliente.__getitem__.assert_called_once_with('agrokodit_db')
        despues = capturar_estado(self.base)
        for tabla in self.antes:
            self.assertEqual(self.antes[tabla]['documentos'], despues[tabla]['documentos'])
            if tabla != comando.COLECCION:
                self.assertEqual(self.antes[tabla]['indices'], despues[tabla]['indices'])
        self.assertEqual(len(despues[comando.COLECCION]['documentos']), 11)
        self.assertEqual(len(despues['administracion_trazabilidadcosecha']['documentos']), 3)
        self.assertNotIn('administracion_asignacionjefecuadrilla', despues)

    def test_repeticion_no_modifica_un_indice_ya_creado_correctamente(self):
        self.ejecutar()
        antes = capturar_estado(self.base)
        self.ejecutar()
        self.assertEqual(self.crear.call_count, 1)
        self.assertEqual(capturar_estado(self.base), antes)

    def test_identidad_roles_y_privilegios_ajenos_rechazados_antes_de_escribir(self):
        alteraciones = (
            {'authenticatedUsers': [{'user': 'otro', 'db': 'admin'}]},
            {'authenticatedUserRoles': [{'role': 'readWrite', 'db': 'agrokodit_ensayo'}]},
            {'authenticatedUserRoles': [{'role': 'atlasAdmin', 'db': 'admin'}]},
            {'authenticatedUserPrivileges': self.auth['authenticatedUserPrivileges'] + [
                {'resource': {'db': 'otra_base', 'collection': ''}, 'actions': ['find']}]},
        )
        for cambios in alteraciones:
            with self.subTest(cambios=cambios):
                self.cliente.admin.command.return_value = {'authInfo': dict(self.auth, **cambios)}
                with self.assertRaises(comando.RevisionDetenida):
                    self.ejecutar()
        self.crear.assert_not_called()
        self.assertEqual(capturar_estado(self.base), self.antes)

    def test_revocacion_de_permisos_antes_de_crear_detiene_la_operacion(self):
        self.cliente.admin.command.side_effect = [{'authInfo': self.auth}, {'authInfo': {}}]
        with self.assertRaises(comando.RevisionDetenida):
            self.ejecutar()
        self.crear.assert_not_called()

    def test_destino_de_ensayo_y_cambio_de_conteos_no_se_aceptan(self):
        self.base.name = 'agrokodit_ensayo'
        with self.assertRaises(comando.RevisionDetenida):
            self.ejecutar()
        self.base.name = comando.BASE
        self.base[comando.COLECCION].documentos.pop()
        with self.assertRaises(comando.RevisionDetenida):
            self.ejecutar()
        self.crear.assert_not_called()

    def test_otra_configuracion_no_crea_cliente_y_no_revela_credenciales(self):
        for nombre in ('agrokodit_ensayo', 'agrokodit_pruebas', 'otra_base'):
            with self.assertRaises(comando.RevisionDetenida):
                comando.opciones_produccion({'ENGINE': 'djongo', 'NAME': nombre, 'CLIENT': {'password': 'secreto-ficticio'}})
        opciones, usuario = comando.opciones_produccion({'ENGINE': 'djongo', 'NAME': comando.BASE,
            'CLIENT': {'host': 'mongodb+srv://usuario-ficticio:secreto-ficticio@cluster.ficticio.mongodb.net/agrokodit_db'}})
        self.assertEqual(usuario, 'usuario-ficticio')
        self.assertFalse(opciones['connect'])

    def test_otro_indice_faltante_y_0017_parcial_detienen_la_creacion(self):
        for tabla in ('administracion_huerto', 'administracion_asignacionjefecuadrilla'):
            with self.subTest(tabla=tabla):
                base = deepcopy(self.antes)
                if tabla == 'administracion_huerto':
                    self.base[tabla].indices.clear()
                else:
                    self.base.colecciones[tabla] = self.base['administracion_huerto']
                with self.assertRaises(comando.RevisionDetenida):
                    self.ejecutar()
                for nombre in list(self.base.colecciones):
                    if nombre not in base: del self.base.colecciones[nombre]
                self.base['administracion_huerto'].indices = deepcopy(base['administracion_huerto']['indices'])
        self.crear.assert_not_called()

    def test_no_reemplaza_indices_incompatibles_nombres_ocupados_o_equivalentes(self):
        indices = self.base[comando.COLECCION].indices
        casos = [
            {'name': comando.NOMBRE, 'key': {'jornada_cuadrilla_id': 1}, 'unique': True},
            {'name': comando.NOMBRE, 'key': {'jornada_cuadrilla_id': 1}, 'sparse': True},
            {'name': comando.NOMBRE, 'key': {'jornada_cuadrilla_id': 1}, 'partialFilterExpression': {}},
            {'name': comando.NOMBRE, 'key': {'otra_columna': 1}},
            {'name': 'otro_nombre', 'key': {'jornada_cuadrilla_id': 1}},
        ]
        for indice in casos:
            with self.subTest(indice=indice):
                indices.append(indice)
                with self.assertRaises(comando.RevisionDetenida):
                    self.ejecutar()
                indices.pop()
        self.crear.assert_not_called()

    def test_cambios_concurrentes_detienen_la_operacion_antes_de_escribir(self):
        modificado = deepcopy(self.antes)
        modificado[comando.COLECCION]['documentos'][0]['cantidad'] = 'cambio-no-autorizado'
        with patch.object(comando, 'capturar_estado', side_effect=[self.antes, modificado]):
            with self.assertRaises(ErrorEjecucion):
                self.ejecutar()
        self.crear.assert_not_called()

    def test_cambio_posterior_se_detecta_sin_borrar_el_indice_ni_intentar_reparar(self):
        captura = comando.capturar_estado
        contador = 0
        def leer(base):
            nonlocal contador
            contador += 1
            copia = captura(base)
            if contador == 3:
                copia['administracion_trazabilidadcosecha']['documentos'][0]['estado'] = 'alterado'
            return copia
        with patch.object(comando, 'capturar_estado', side_effect=leer):
            with self.assertRaises(ErrorEjecucion):
                self.ejecutar()
        self.assertEqual(self.crear.call_count, 1)
        self.assertEqual(self.base['administracion_trazabilidadcosecha'].documentos,
                         self.antes['administracion_trazabilidadcosecha']['documentos'])

    def test_cli_sin_autorizacion_o_con_opcion_de_migracion_no_conecta(self):
        for argumentos, codigo in (([], 1), (['--crear', '--solo-0017'], 2)):
            resultado = subprocess.run([sys.executable, '-B', str(Path(comando.__file__)), *argumentos], capture_output=True, text=True)
            self.assertEqual(resultado.returncode, codigo)
            self.assertNotIn('password', resultado.stdout.lower())
        self.assertNotIn('agrokodit.settings', sys.modules)
        self.assertNotIn('agrokodit.datos', sys.modules)


if __name__ == '__main__':
    import unittest
    unittest.main()
