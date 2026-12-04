"""Inicia el flujo real de invitaciones únicamente en SQLite local desechable."""
import sys

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connections, transaction

from administracion.models import Trabajador


CUENTAS = (('15151515-0', 'Recursos Humanos'), ('11111111-1', 'Administrador'))
CLAVE_FICTICIA = 'AgroKODIT-demo-2026!'


def comprobar_aislamiento():
    # Validar antes de abrir la base, preparar tablas o crear cuentas.
    if (getattr(settings, 'SETTINGS_MODULE', '') != 'agrokodit.settings_demostracion'
            or 'agrokodit.settings' in sys.modules or 'agrokodit.datos' in sys.modules
            or set(settings.DATABASES) != {'default'} or settings.DATABASE_ROUTERS):
        raise CommandError('Usa exclusivamente --settings=agrokodit.settings_demostracion.')
    base = settings.DATABASES['default']
    conexion = connections['default'].settings_dict
    # También admite la base compartida en memoria del ejecutor de pruebas de Django.
    nombres_memoria = (':memory:', 'file:memorydb_default?mode=memory&cache=shared')
    if any(c.get('ENGINE') != 'django.db.backends.sqlite3' or c.get('NAME') not in nombres_memoria
           for c in (base, conexion)):
        raise CommandError('La demostración requiere SQLite exclusivamente en memoria.')
    if (settings.MIGRATION_MODULES != {'administracion': None}
            or settings.ROOT_URLCONF != 'agrokodit.urls'
            or settings.COSECHA_REPORTES_ACTIVOS is not False
            or settings.COSECHA_TRAZABILIDAD_ACTIVA is not False):
        raise CommandError('Configuración de demostración inesperada; no se prepararon datos.')


def preparar_cuentas():
    comprobar_aislamiento()
    with transaction.atomic():
        for rut, cargo in CUENTAS:
            usuario, creado = User.objects.get_or_create(username=rut, defaults={
                'first_name': 'Cuenta ficticia', 'last_name': cargo,
                'is_staff': cargo == 'Administrador', 'is_active': True,
            })
            if creado:
                usuario.set_password(CLAVE_FICTICIA)
                usuario.save(update_fields=['password'])
            perfil, _ = Trabajador.objects.get_or_create(usuario=usuario, defaults={'rut': rut, 'cargo': cargo})
            if cargo == 'Administrador':
                from django.contrib.auth.models import Group
                from administracion.permisos import GRUPO_ADMINISTRADOR
                grupo, _ = Group.objects.get_or_create(name=GRUPO_ADMINISTRADOR)
                usuario.groups.add(grupo)
            if (perfil.rut != rut or perfil.cargo != cargo or not usuario.is_active
                    or usuario.is_staff != (cargo == 'Administrador') or usuario.is_superuser
                    or not usuario.check_password(CLAVE_FICTICIA)):
                raise CommandError('Una cuenta local no coincide con la demostración; no se reemplazó.')


class Command(BaseCommand):
    help = 'Demostración de registro con pantallas reales, sin Atlas y solo en 127.0.0.1:8001.'
    # Las comprobaciones de Django se ejecutan después del control de aislamiento.
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument('--comprobar', action='store_true',
                            help='Prepara y comprueba SQLite ficticia sin iniciar el servidor.')

    def handle(self, *args, **options):
        comprobar_aislamiento()
        self.check()
        call_command('migrate', database='default', run_syncdb=True, interactive=False, verbosity=0)
        preparar_cuentas()
        self.stdout.write('DEMOSTRACIÓN LOCAL: http://127.0.0.1:8001/accounts/login/')
        self.stdout.write('RR. HH. ficticio: 15151515-0 | Administrador ficticio: 11111111-1')
        self.stdout.write('Clave exclusiva de demostración: ' + CLAVE_FICTICIA)
        self.stdout.write('SQLite en memoria: al detener este proceso desaparecen todos los datos de esta demo.')
        if not options['comprobar']:
            # Sin hilos ni recarga: conservar la misma conexión SQLite en memoria.
            call_command('runserver', '127.0.0.1:8001', use_reloader=False, use_threading=False)
