"""Escenarios reales; solo invocar desde el ejecutor MongoDB desechable protegido."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
import uuid


def comprobar(base, rrhh, plan, grupo, cuartel):
    from django.db import connection, connections, IntegrityError
    from django.core.exceptions import ValidationError
    from django.contrib.auth.models import User
    from administracion import personal, invitaciones
    from administracion.models import (Predio, Huerto, Cuartel, Trabajador, Cuadrilla, Tarifa,
                                        InvitacionTrabajador, RegistroCosecha, BinCuadrilla)
    from administracion.servicios_cuadrillas import guardar_cuadrilla, registrar_bin
    from administracion.services import registrar_cosecha
    assert base.name.startswith('agrokodit_asignacion_') and base.client.address[0] == '127.0.0.1'
    assert connection.vendor == 'djongo' and connection.connection.name == base.name
    indices = {t: list(base[t].list_indexes()) for t in base.list_collection_names()}
    historial = {m._meta.db_table: list(base[m._meta.db_table].find()) for m in (RegistroCosecha,)}
    resultados = {}

    def datos(n):
        cuerpo=str(18000000+n)
        resto=11-sum(int(c)*(2+i%6) for i,c in enumerate(cuerpo[::-1]))%11
        rut=cuerpo+'-'+('0' if resto==11 else 'K' if resto==10 else str(resto))
        return dict(rut=rut, nombre='Persona ficticia', apellido='Creaciones', password='Solo-Ensayo-Creaciones-2026!',
                    cargo='Temporero/a', cuartel_id=str(cuartel.pk))

    def paralelo(funciones):
        barrera=Barrier(2)
        def ejecutar(f):
            try:
                barrera.wait(timeout=15)
                f()
                return 'creado'
            except (ValidationError, IntegrityError):
                return 'rechazado'
            finally: connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(ejecutar, funciones))

    d=datos(1)
    uno=lambda:personal.registrar_personal(usuario=rrhh, datos=d)
    estado=paralelo((uno,uno))
    assert sorted(estado)==['creado','rechazado']
    assert Trabajador.objects.filter(pk=d['rut']).count()==1 and User.objects.filter(username=d['rut']).count()==1
    try: uno();raise AssertionError('Alta repetida aceptada')
    except ValidationError:pass
    persona=Trabajador.objects.get(pk=d['rut'])
    assert persona.usuario.is_active and not persona.usuario.is_staff and not persona.usuario.is_superuser
    resultados['trabajador_concurrencia_y_repeticion']=estado
    print('OK trabajador: dos solicitudes reales, una cuenta y un perfil; repetición controlada.',flush=True)
    diferentes=paralelo((lambda:personal.registrar_personal(usuario=rrhh,datos=datos(2)),
                         lambda:personal.registrar_personal(usuario=rrhh,datos=datos(3))))
    assert diferentes==['creado','creado']
    fallo=datos(4)
    contador=base['__schema__'].find_one({'name':User._meta.db_table})['auto']['seq']
    with patch.object(personal,'_insertar_trabajador_personal',side_effect=RuntimeError('Fallo ficticio')):
        try:personal.registrar_personal(usuario=rrhh,datos=fallo);raise AssertionError('No falló')
        except RuntimeError as e:assert str(e)=='Fallo ficticio'
    assert not User.objects.filter(username=fallo['rut']).exists() and not Trabajador.objects.filter(pk=fallo['rut']).exists()
    assert base['__schema__'].find_one({'name':User._meta.db_table})['auto']['seq']==contador
    personal.registrar_personal(usuario=rrhh,datos=fallo)
    resultados['trabajador_rollback_real_y_reintento']=True
    print('OK trabajador: rollback de cuenta, trabajador y contador; reintento correcto.',flush=True)

    clave=uuid.uuid4();rut=datos(10)['rut']
    emitir=lambda:invitaciones.emitir_invitacion(usuario=rrhh,rut=rut,operacion_uuid=clave)
    estado=paralelo((emitir,emitir))
    assert sorted(estado)==['creado','rechazado'] and InvitacionTrabajador.objects.filter(pk=clave).count()==1
    try:emitir();raise AssertionError('Se emitió otra invitación')
    except ValidationError:pass
    invitaciones.emitir_invitacion(usuario=rrhh,rut=rut,operacion_uuid=uuid.uuid4())
    assert InvitacionTrabajador.objects.filter(rut=rut).count()==2
    resultados['invitaciones_misma_operacion']=estado
    print('OK invitaciones: un código para el mismo envío; una operación nueva puede emitir otro.',flush=True)

    from django.test import override_settings
    from administracion import autorregistro
    with override_settings(INVITACIONES_ACTIVAS=True,AUTORREGISTRO_ACTIVO=True,
            PRIVACIDAD_RESPONSABLE='Entidad ficticia de ensayo',PRIVACIDAD_CONTACTO='pruebas@example.invalid',
            PRIVACIDAD_POLITICA_REVISADA=True,
            TEMPLATES=[{'BACKEND':'django.template.backends.django.DjangoTemplates','APP_DIRS':True}]):
        def invitado(n):
            d=datos(n)
            inv,codigo=invitaciones.emitir_invitacion(usuario=rrhh,rut=d['rut'])
            return inv,dict(codigo=codigo,rut=d['rut'],nombre=d['nombre'],apellido=d['apellido'],
                password1=d['password'],password2=d['password'],privacidad='on')
        inv,d=invitado(20)
        estado=paralelo((lambda:autorregistro.registrar(d),lambda:autorregistro.registrar(d)))
        assert sorted(estado)==['creado','rechazado'] and Trabajador.objects.filter(pk=d['rut']).count()==1
        inv.refresh_from_db();assert inv.estado=='UTILIZADA'
        inv,fallido=invitado(21)
        original=autorregistro._documento
        def documento(o):
            if isinstance(o,Trabajador) and o.pk==fallido['rut']:raise RuntimeError('Fallo ficticio de autorregistro')
            return original(o)
        with patch.object(autorregistro,'_documento',documento):
            try:autorregistro.registrar(fallido);raise AssertionError('No falló el alta')
            except RuntimeError as e:assert str(e)=='Fallo ficticio de autorregistro'
        inv.refresh_from_db()
        assert inv.estado=='PENDIENTE' and not User.objects.filter(username=fallido['rut']).exists()
        autorregistro.registrar(fallido)
        resultados['autorregistro_uso_unico_concurrencia_rollback_y_reintento']=True
        print('OK autorregistro real: concurrencia sobre un código, rollback y reintento sin duplicados.',flush=True)

    admin=User.objects.create_user(username='admin-creaciones-ficticio',is_staff=True)
    clave=uuid.uuid4()
    cuadrilla=dict(nombre='Grupo de ensayo',cuartel=str(cuartel.pk),modalidad_pago='INDIVIDUAL',
        planillera=str(plan.pk),trabajadores=[],operacion_uuid=str(clave))
    crear=lambda:guardar_cuadrilla(usuario=admin,datos=cuadrilla)
    estado=paralelo((crear,crear))
    assert sorted(estado)==['creado','rechazado'] and Cuadrilla.objects.filter(pk=clave).count()==1
    guardar_cuadrilla(usuario=admin,datos={**cuadrilla,'operacion_uuid':str(uuid.uuid4())})
    resultados['cuadrillas_uuid_sin_integrantes']=estado
    print('OK cuadrillas sin integrantes: clave repetida rechazada; nueva clave permite otra con igual nombre.',flush=True)
    from administracion import persistencia_cuadrilla
    from administracion.models import MiembroCuadrilla, AsignacionJefeCuadrilla
    jefe=User.objects.create_user(username='jefe-creaciones-ficticio')
    Trabajador.objects.create(rut=datos(50)['rut'],usuario=jefe,cargo='Jefe/a de Cuadrilla')
    clave=uuid.uuid4()
    con_miembros={**cuadrilla,'operacion_uuid':str(clave),'trabajadores':[datos(2)['rut']],'jefe':str(jefe.pk)}
    with patch.object(persistencia_cuadrilla,'_insertar_miembro',side_effect=RuntimeError('Fallo ficticio integrante')):
        try:guardar_cuadrilla(usuario=admin,datos=con_miembros);raise AssertionError('No falló')
        except RuntimeError as e:assert str(e)=='Fallo ficticio integrante'
    assert not Cuadrilla.objects.filter(pk=clave).exists()
    assert not MiembroCuadrilla.objects.filter(pk=datos(2)['rut']).exists()
    assert not AsignacionJefeCuadrilla.objects.filter(pk=clave).exists()
    guardar_cuadrilla(usuario=admin,datos=con_miembros)
    assert MiembroCuadrilla.objects.get(pk=datos(2)['rut']).cuadrilla_id==clave
    assert AsignacionJefeCuadrilla.objects.get(pk=clave).jefe_id==jefe.pk
    claves=[uuid.uuid4(),uuid.uuid4()]
    estado=paralelo(tuple(lambda k=k:guardar_cuadrilla(usuario=admin,datos={**cuadrilla,
        'operacion_uuid':str(k),'trabajadores':[datos(3)['rut']]}) for k in claves))
    assert sorted(estado)==['creado','rechazado']
    assert Cuadrilla.objects.filter(pk__in=claves).count()==1
    assert MiembroCuadrilla.objects.filter(pk=datos(3)['rut']).count()==1
    resultados['cuadrillas_miembros_jefe_rollback_y_concurrencia']=True
    print('OK cuadrillas: rollback real de grupo e integrantes; reintento con jefe; integrante concurrente sin grupo huérfano.',flush=True)

    # Estas entidades carecen de clave de operación. El contenido igual no es una
    # identidad: reproducir la carencia sin imponer unicidad de nombre al negocio.
    for modelo,campos in ((Predio,dict(nombre='Ubicación repetida ficticia',ubicacion='Ensayo')),
        (Huerto,dict(nombre='Huerto repetido ficticio',predio_id=cuartel.huerto.predio_id)),
        (Cuartel,dict(nombre='Cuartel repetido ficticio',huerto_id=cuartel.huerto_id,hectareas=1))):
        antes=modelo.objects.filter(nombre=campos['nombre']).count()
        assert paralelo((lambda:modelo.objects.create(**campos),lambda:modelo.objects.create(**campos)))==['creado','creado']
        assert modelo.objects.filter(nombre=campos['nombre']).count()==antes+2
        resultados[modelo.__name__]='SIN GARANTÍA de reintento en servidor: dos creaciones; requiere clave de operación única'

    # Los servicios reales mantienen UUID, reserva por trabajador y bloqueo de jornada.
    clave=uuid.uuid4()
    entrega=lambda:registrar_cosecha(usuario=plan,trabajador_rut=persona.pk,cantidad=1,entrega_uuid=clave)
    estado=paralelo((entrega,entrega))
    assert 'creado' in estado and RegistroCosecha.objects.filter(entrega_uuid=clave).count()==1
    anterior=RegistroCosecha.objects.get(entrega_uuid=clave)
    registro,creado=entrega()
    assert not creado and registro.pk==anterior.pk and registro.tarifa_aplicada==anterior.tarifa_aplicada
    resultados['cosecha_uuid_y_reintento_tras_acuse_perdido']=True
    clave_bin=uuid.uuid4()
    bin_f=lambda:registrar_bin(usuario=plan,cuadrilla_id=grupo.pk,entrega_uuid=clave_bin)
    estado=paralelo((bin_f,bin_f))
    assert 'creado' in estado and BinCuadrilla.objects.filter(pk=clave_bin).count()==1
    assert bin_f()[1] is False
    nuevo=uuid.uuid4()
    assert registrar_bin(usuario=plan,cuadrilla_id=grupo.pk,entrega_uuid=nuevo)[1] is True
    resultados['bines_uuid_y_dos_operaciones_distintas']=True
    # Dos trabajadores distintos pueden entregar una unidad cada uno. Sin un
    # índice natural, get_or_create puede crear dos filas de tarifa equivalentes.
    nuevo_huerto=Huerto.objects.create(nombre='Huerto carrera catálogo ficticio',predio_id=cuartel.huerto.predio_id,tipo_unidad='BIN',tarifa_pago=15000)
    nuevo_cuartel=Cuartel.objects.create(nombre='Cuartel carrera ficticio',huerto=nuevo_huerto,hectareas=1)
    guardar_cuadrilla(usuario=admin,datos={**cuadrilla,'operacion_uuid':str(uuid.uuid4()),'cuartel':str(nuevo_cuartel.pk)})
    ruts=[]
    for n in (30,31):
        d={**datos(n),'cuartel_id':str(nuevo_cuartel.pk)}
        personal.registrar_personal(usuario=rrhh,datos=d);ruts.append(d['rut'])
    barrera_tarifa=Barrier(2);guardar_tarifa=Tarifa.save
    nombre_tarifa='Cosecha huerto {} · BIN'.format(nuevo_huerto.pk)
    def tarifa_concurrente(objeto,*a,**kw):
        if objeto.nombre==nombre_tarifa:barrera_tarifa.wait(timeout=15)
        return guardar_tarifa(objeto,*a,**kw)
    claves_entrega=[uuid.uuid4(),uuid.uuid4()]
    with patch.object(Tarifa,'save',tarifa_concurrente):
        estado=paralelo(tuple(lambda i=i:registrar_cosecha(usuario=plan,trabajador_rut=ruts[i],cantidad=1,
                         entrega_uuid=claves_entrega[i]) for i in (0,1)))
    assert estado==['creado','creado']
    assert Tarifa.objects.filter(nombre=nombre_tarifa,precio=15000,tipo_unidad='bin',activa__in=[False]).count()==2
    assert RegistroCosecha.objects.filter(entrega_uuid__in=claves_entrega,cantidad=1,tarifa_aplicada=15000).count()==2
    resultados['dos_entregas_legitimas_distintos_trabajadores']=True
    resultados['tarifa_automatica']='SIN GARANTÍA natural: carrera real forzada produce 2 tarifas equivalentes; entregas legítimas distintas'
    for tabla,antes in indices.items():assert list(base[tabla].list_indexes())==antes
    for tabla,documentos in historial.items():
        for d in documentos:assert base[tabla].find_one({'_id':d['_id']})==d
    assert 'django_migrations' not in base.list_collection_names()
    resultados['indices_e_historial_previos_conservados']=True
    print('OK cosechas y bines: UUID repetido no duplica; acuse perdido reutiliza clave. Índices e historial intactos.',flush=True)
    return resultados
