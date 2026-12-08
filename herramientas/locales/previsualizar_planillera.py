"""Vista previa local con datos ficticios; no importa settings ni credenciales de Atlas."""
import sys
import os
from pathlib import Path

# Conservar las importaciones del proyecto al ejecutar desde esta subcarpeta.
RAIZ_PROYECTO = Path(__file__).resolve().parents[2]
if str(RAIZ_PROYECTO) not in sys.path:
    sys.path.insert(0, str(RAIZ_PROYECTO))

from django.conf import settings


def main():
    puerto = int(os.environ.get('AGROKODIT_PUERTO_PRUEBAS', '8001'))
    if not 1024 <= puerto <= 65535 or puerto == 8000:
        raise RuntimeError('Puerto de pruebas no permitido; nunca usar el servidor habitual.')
    settings.configure(
        SECRET_KEY='solo-vista-previa-local', DEBUG=True,
        ROOT_URLCONF='agrokodit.urls', ALLOWED_HOSTS=['127.0.0.1', 'localhost', 'testserver'],
        LANGUAGE_CODE='es', TIME_ZONE='America/Santiago', USE_TZ=True,
        COSECHA_INTERVALO_SEGUNDOS=60,
        COSECHA_TRAZABILIDAD_ACTIVA='--trazabilidad' in sys.argv,
        COSECHA_REPORTES_ACTIVOS='--reportes' in sys.argv,
        INVITACIONES_ACTIVAS='--invitaciones' in sys.argv,
        AUTORREGISTRO_ACTIVO='--autorregistro' in sys.argv,
        PRIVACIDAD_RESPONSABLE='Entidad ficticia de demostración' if '--autorregistro' in sys.argv else '',
        PRIVACIDAD_CONTACTO='privacidad@example.invalid' if '--autorregistro' in sys.argv else '',
        # Solo reconoce la política ficticia del proceso local; no configura el servidor principal.
        PRIVACIDAD_POLITICA_REVISADA='--autorregistro' in sys.argv,
        STATIC_URL='/static/', LOGIN_REDIRECT_URL='inicio', LOGOUT_REDIRECT_URL='login',
        SESSION_COOKIE_NAME='agrokodit_sessionid' if '--sesiones' in sys.argv else 'sessionid',
        CSRF_COOKIE_NAME='agrokodit_csrftoken' if '--sesiones' in sys.argv else 'csrftoken',
        DEFAULT_AUTO_FIELD='django.db.models.BigAutoField',
        DATABASES={'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}},
        # Evita las incompatibilidades previas del historial: crea el esquema de prueba actual.
        MIGRATION_MODULES={'administracion': None},
        INSTALLED_APPS=['django.contrib.admin', 'django.contrib.auth', 'django.contrib.contenttypes',
                        'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles', 'administracion'],
        MIDDLEWARE=['django.contrib.sessions.middleware.SessionMiddleware', 'django.middleware.common.CommonMiddleware',
                    'django.middleware.csrf.CsrfViewMiddleware', 'django.contrib.auth.middleware.AuthenticationMiddleware',
                    'django.contrib.messages.middleware.MessageMiddleware'],
        TEMPLATES=[{'BACKEND': 'django.template.backends.django.DjangoTemplates', 'APP_DIRS': True,
                    'OPTIONS': {'context_processors': ['django.template.context_processors.request',
                       'django.contrib.auth.context_processors.auth', 'django.contrib.messages.context_processors.messages']}}],
    )
    import django
    django.setup()
    from django.core.management import call_command
    from django.contrib.auth.models import User
    from administracion.models import Cuartel, Huerto, Predio, Trabajador, Cuadrilla, MiembroCuadrilla
    # Toda la información desaparece al cerrar este proceso.
    assert settings.DATABASES['default']['ENGINE'] == 'django.db.backends.sqlite3'
    assert settings.DATABASES['default']['NAME'] == ':memory:'
    assert 'agrokodit.datos' not in sys.modules and 'agrokodit.settings' not in sys.modules
    if '--test' in sys.argv:
        # Inicializa el bucle local antes de bloquear las conexiones de red en Windows.
        import asyncio
        from unittest.mock import patch
        from django.test.runner import DiscoverRunner
        asyncio.set_event_loop(asyncio.new_event_loop())
        with (
            patch('socket.socket.connect', side_effect=AssertionError('Red deshabilitada')),
            patch('socket.create_connection', side_effect=AssertionError('Red deshabilitada')),
        ):
            errores = DiscoverRunner(verbosity=1).run_tests(['administracion.tests'])
        raise SystemExit(bool(errores))
    call_command('migrate', run_syncdb=True, verbosity=0)
    usuario = User.objects.create_user(username='11111111-1', password='AgroKODIT-demo-2026!')
    Trabajador.objects.create(rut=usuario.username, usuario=usuario, cargo='Planillera/o')
    predio = Predio.objects.create(nombre='Predio de demostración', ubicacion='Datos ficticios')
    huerto = Huerto.objects.create(nombre='Huerto de demostración', predio=predio, tipo_unidad='CAPACHO', tarifa_pago=500)
    cuartel = Cuartel.objects.create(nombre='Cuartel de demostración', huerto=huerto, hectareas=1)
    cosechador = User.objects.create_user(username='22222222-2', password='AgroKODIT-demo-2026!', first_name='Trabajador', last_name='de demostración')
    Trabajador.objects.create(rut=cosechador.username, usuario=cosechador, cargo='Temporero/a', cuartel_asignado=cuartel)
    # Opciones ficticias para comprobar cantidad fija frente a entrada manual.
    for unidad, rut in (('KG', '33333333-3'), ('CAJA', '44444444-4'), ('BIN', '55555555-5')):
        otro_huerto = Huerto.objects.create(nombre='Demostración ' + unidad, predio=predio, tipo_unidad=unidad, tarifa_pago=500)
        otro_cuartel = Cuartel.objects.create(nombre='Cuartel ' + unidad, huerto=otro_huerto, hectareas=1)
        otro_usuario = User.objects.create_user(username=rut, first_name='Demostración', last_name=unidad)
        Trabajador.objects.create(rut=rut, usuario=otro_usuario, cargo='Temporero/a', cuartel_asignado=otro_cuartel)
    # Cuadrilla ficticia independiente: los cuatro ejemplos individuales se conservan.
    huerto_bin = Huerto.objects.create(nombre='Bines por cuadrilla', predio=predio, tipo_unidad='BIN', tarifa_pago=10000)
    cuartel_bin = Cuartel.objects.create(nombre='Cuartel de cuadrilla', huerto=huerto_bin, hectareas=1)
    cuadrilla = Cuadrilla.objects.create(nombre='Cuadrilla de demostración', cuartel=cuartel_bin, planillera=usuario)
    if '--varios-aportes' in sys.argv:
        for rut, nombre in (('99999999-9', 'Aportante ficticio tres'), ('10101010-1', 'Aportante ficticio cuatro')):
            persona = User.objects.create_user(username=rut, first_name=nombre)
            trabajador = Trabajador.objects.create(rut=rut, usuario=persona, cargo='Temporero/a', cuartel_asignado=cuartel_bin)
            MiembroCuadrilla.objects.create(trabajador=trabajador, cuadrilla=cuadrilla)
    for numero, rut in enumerate(('66666666-6', '77777777-7'), 1):
        persona = User.objects.create_user(username=rut, first_name='Integrante', last_name=str(numero))
        trabajador = Trabajador.objects.create(rut=rut, usuario=persona, cargo='Temporero/a', cuartel_asignado=cuartel_bin)
        MiembroCuadrilla.objects.create(trabajador=trabajador, cuadrilla=cuadrilla)
    administrador = User.objects.create_user(username='88888888-8', password='AgroKODIT-demo-2026!', is_staff=True)
    from administracion.tests.apoyo_administrador import administrador_ficticio
    administrador_ficticio(administrador)
    # Asignaciones explícitas ficticias: cada unidad queda autorizada para la demo.
    for rut, nombre in (('22222222-2', 'Individual por capachos'), ('44444444-4', 'Individual por cajas'),
                        ('33333333-3', 'Individual por kilos'), ('55555555-5', 'Individual por bines')):
        trabajador = Trabajador.objects.get(pk=rut)
        grupo = Cuadrilla.objects.create(nombre=nombre, cuartel=trabajador.cuartel_asignado, planillera=usuario, modalidad_pago='INDIVIDUAL')
        MiembroCuadrilla.objects.create(trabajador=trabajador, cuadrilla=grupo)
    if '--varios-capachos' in sys.argv:
        for rut, nombre in (('99999999-9', 'Pedro ficticio'), ('10101010-1', 'Luz ficticia')):
            persona = User.objects.create_user(username=rut, first_name=nombre)
            Trabajador.objects.create(rut=rut, usuario=persona, cargo='Temporero/a', cuartel_asignado=cuartel)
    if '--reportes' in sys.argv:
        # Caso ajeno ficticio: comprobar el aviso de búsqueda sin revelar su perfil.
        sector_ajeno = Cuartel.objects.create(nombre='Sector ajeno ficticio', huerto=huerto, hectareas=1)
        persona_ajena = User.objects.create_user(username='16161616-1', first_name='Vecino fuera de alcance')
        Trabajador.objects.create(rut=persona_ajena.username, usuario=persona_ajena,
                                  cargo='Temporero/a', cuartel_asignado=sector_ajeno)
    if '--jefe-cuadrilla' in sys.argv:
        from administracion.models import AsignacionJefeCuadrilla
        from administracion.services import registrar_cosecha
        from administracion.servicios_cuadrillas import registrar_bin
        import uuid
        jefe = User.objects.create_user(username='12121212-9', password='AgroKODIT-demo-2026!', first_name='Jefe ficticio')
        Trabajador.objects.create(rut=jefe.username, usuario=jefe, cargo='Jefe/a de Cuadrilla')
        ajeno = User.objects.create_user(username='13131313-6', first_name='Otro jefe ficticio')
        Trabajador.objects.create(rut=ajeno.username, usuario=ajeno, cargo='Jefe/a de Cuadrilla')
        for grupo in Cuadrilla.objects.all():
            responsable = ajeno if grupo.nombre == 'Individual por cajas' else jefe
            AsignacionJefeCuadrilla.objects.create(cuadrilla=grupo, jefe=responsable)
            registrar_bin(usuario=usuario, cuadrilla_id=grupo.pk, entrega_uuid=uuid.uuid4())
            for miembro in MiembroCuadrilla.objects.filter(cuadrilla=grupo):
                registrar_cosecha(usuario=usuario, trabajador_rut=miembro.trabajador_id, cantidad=1, entrega_uuid=uuid.uuid4())
        print('Jefe ficticio: 12121212-9 | Misma clave de demostración. Dos cuadrillas asignadas.')
    if '--recursos-humanos' in sys.argv:
        rrhh = User.objects.create_user(username='15151515-0', password='AgroKODIT-demo-2026!', first_name='RRHH ficticio')
        Trabajador.objects.create(rut=rrhh.username, usuario=rrhh, cargo='Recursos Humanos')
        inactivo = User.objects.get(username='55555555-5')
        inactivo.is_active = False
        inactivo.save(update_fields=['is_active'])
        print('Recursos Humanos ficticio: 15151515-0 | Misma clave de demostración. Solo datos de SQLite en memoria.')
    if '--asignacion-rrhh' in sys.argv:
        # Solo la fixture SQLite: ningún dato ni configuración del servidor habitual.
        cuenta_pendiente = User.objects.create_user(username='17171717-5', first_name='Camila', last_name='Ensayo ficticio')
        Trabajador.objects.create(rut=cuenta_pendiente.username, usuario=cuenta_pendiente, cargo='Temporero/a')
    if '--tarjetas-temporero' in sys.argv:
        # Exclusivamente SQLite en memoria: ejemplos históricos para revisar el formato visual.
        from datetime import timedelta
        from django.utils import timezone
        from administracion.models import RegistroCosecha, Tarifa
        perfil = Trabajador.objects.get(usuario=cosechador)
        tarifa_visual = Tarifa.objects.create(nombre='Solo tarjetas ficticias', tipo_unidad='capacho', precio=4000)
        ahora = timezone.now()
        for cantidad, unidad_visual, precio_visual, dias in ((2, 'CAPACHO', 4000, 0), (1, 'BIN', 12000, 0), (1, 'CAPACHO', 600, 1)):
            momento = ahora - timedelta(days=dias)
            registro = RegistroCosecha.objects.create(trabajador=perfil, cuartel=perfil.cuartel_asignado,
                tarifa=tarifa_visual, cantidad=cantidad, unidad_aplicada=unidad_visual,
                tarifa_aplicada=precio_visual, registrada_en=momento)
            RegistroCosecha.objects.filter(pk=registro.pk).update(fecha=timezone.localdate(momento))
    print('DEMO LOCAL: http://127.0.0.1:8001/accounts/login/')
    print('Cuenta ficticia: 11111111-1 | Clave ficticia: AgroKODIT-demo-2026!')
    print('Administrador ficticio: 88888888-8 | Misma clave de demostración. Menú: Gestión de Cuadrillas.')
    print('Temporero ficticio: 22222222-2 | Misma clave de demostración.')
    if '--check' in sys.argv:
        from django.test import Client
        cliente = Client()
        cliente.force_login(usuario)
        assert cliente.get('/planillera/').status_code == 200
        respuesta = cliente.get('/planillera/?pestana=cuadrillas')
        assert respuesta.status_code == 200 and b'Cuadrilla de demostraci' in respuesta.content
        cliente.force_login(administrador)
        assert cliente.get('/cuadrillas/').status_code == 200
        print('Vista previa comprobada; no se inicia el servidor.')
    else:
        if '--sesiones' in sys.argv:
            # Exclusivamente la fixture SQLite: caducidad real sin leer sesiones habituales.
            segunda_planillera = User.objects.create_user(
                username='31313131-9', password='AgroKODIT-demo-2026!')
            Trabajador.objects.create(rut=segunda_planillera.username,
                usuario=segunda_planillera, cargo='Planillera/o')
            from datetime import timedelta
            from django.contrib.sessions.models import Session
            from django.http import JsonResponse
            from django.urls import path
            from django.utils import timezone
            from django.views.decorators.http import require_POST
            from agrokodit.urls import urlpatterns

            @require_POST
            def caducar_ficticia(request):
                assert settings.DATABASES['default']['NAME'] == ':memory:'
                Session.objects.filter(session_key=request.session.session_key).update(
                    expire_date=timezone.now() - timedelta(seconds=1))
                return JsonResponse({'caducada': True})

            urlpatterns.insert(0, path('__pruebas/sesion/caducar/', caducar_ficticia))
        call_command('runserver', f'127.0.0.1:{puerto}', use_reloader=False, use_threading=False)


if __name__ == '__main__':
    main()
