import importlib

from django.contrib.auth.models import User
from django.db import IntegrityError, connection, transaction
from django.db.migrations.loader import MigrationLoader
from django.test import TestCase, TransactionTestCase, override_settings

from ..models import DatosCuenta, Trabajador


class DatosCuentaTests(TestCase):
    def test_opcional_sin_trabajador_y_unicidad_del_propietario(self):
        cuenta = User.objects.create_user(username='cuenta-antigua-ficticia')
        self.assertFalse(DatosCuenta.objects.exists())
        datos = DatosCuenta.objects.create(usuario=cuenta)
        self.assertEqual(datos.telefono, '')
        self.assertEqual(datos.telefono_emergencia, '')
        self.assertEqual(datos.version_aviso_presentado, '')
        self.assertIsNone(datos.aviso_presentado_en)
        self.assertFalse(Trabajador.objects.exists())
        with self.assertRaises(IntegrityError), transaction.atomic():
            DatosCuenta.objects.create(usuario=cuenta)

    def test_migracion_solo_crea_una_coleccion_sin_alterar_identidad(self):
        migracion = importlib.import_module('administracion.migrations.0021_datos_cuenta').Migration('0021_datos_cuenta', 'administracion')
        self.assertEqual(len(migracion.operations), 1)
        self.assertEqual(migracion.operations[0].name, 'DatosCuenta')
        self.assertIn(('administracion', '0020_tarifa_clave_automatica'), migracion.dependencies)
        self.assertNotIn('telefono', {f.name for f in User._meta.fields})
        self.assertNotIn('telefono', {f.name for f in Trabajador._meta.fields})


class MigracionDatosCuentaSQLiteTests(TransactionTestCase):
    def test_aplicacion_real_0021_con_estado_anterior_y_cuenta_ficticia(self):
        self.assertEqual(connection.vendor, 'sqlite', 'Este caso necesita el runner SQLite aislado.')
        cuenta = User.objects.create_user(username='anterior-0021-ficticio', email='anterior@example.invalid')
        anterior = list(User.objects.values())
        self.assertFalse(DatosCuenta.objects.exists())
        # Solo la base efímera del test: representar el estado previo sin DatosCuenta.
        with connection.schema_editor() as editor:
            editor.delete_model(DatosCuenta)
        try:
            with override_settings(MIGRATION_MODULES={}):
                loader = MigrationLoader(connection)
                estado = loader.project_state([('administracion', '0020_tarifa_clave_automatica')])
                migracion = loader.get_migration('administracion', '0021_datos_cuenta')
                with connection.schema_editor() as editor:
                    migracion.apply(estado, editor)
            self.assertEqual(list(User.objects.values()), anterior)
            self.assertFalse(DatosCuenta.objects.exists())
            nuevo = DatosCuenta.objects.create(usuario=cuenta)
            self.assertEqual((nuevo.telefono, nuevo.telefono_emergencia, nuevo.version_aviso_presentado), ('', '', ''))
            self.assertIsNone(nuevo.aviso_presentado_en)
            with self.assertRaises(IntegrityError), transaction.atomic():
                DatosCuenta.objects.create(usuario=cuenta)
        finally:
            if DatosCuenta._meta.db_table not in connection.introspection.table_names():
                with connection.schema_editor() as editor:
                    editor.create_model(DatosCuenta)
