from .apoyo_administrador import administrador_ficticio
"""Registro público en SQLite en memoria y transacciones Mongo simuladas; sin red."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
from threading import Barrier, RLock
from unittest.mock import patch
import uuid

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, OperationFailure

from .. import autorregistro, invitaciones
from ..models import InvitacionTrabajador, Trabajador

CONFIGURACION = dict(INVITACIONES_ACTIVAS=True, AUTORREGISTRO_ACTIVO=True,
    PRIVACIDAD_RESPONSABLE='Responsable ficticio de pruebas',
    PRIVACIDAD_CONTACTO='privacidad@example.invalid',
    PRIVACIDAD_POLITICA_REVISADA=True,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])


def datos(codigo):
    return dict(codigo=codigo, rut='12.345.678-5', nombre='Persona', apellido='Ficticia',
                password1='Montana!2026-segura', password2='Montana!2026-segura', privacidad='on')


@override_settings(**CONFIGURACION)
class AutorregistroTests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user(username='emisor-ficticio', is_staff=True)
        administrador_ficticio(self.admin)
        self.invitacion, self.codigo = invitaciones.emitir_invitacion(usuario=self.admin, rut='12345678-5')
        self.datos = datos(self.codigo)
        self.url = reverse('registro_invitacion')

    def test_get_publico_no_reserva_ni_consume_y_no_expone_secretos(self):
        respuesta = self.client.get(self.url, {'codigo': self.codigo})
        self.assertEqual(respuesta.status_code, 200)
        self.assertNotContains(respuesta, self.codigo)
        self.assertNotContains(respuesta, self.invitacion.codigo_hash)
        self.assertIn('no-store', respuesta['Cache-Control'])
        self.assertEqual(respuesta['Referrer-Policy'], 'no-referrer')
        self.invitacion.refresh_from_db()
        self.assertEqual(self.invitacion.estado, 'PENDIENTE')
        self.assertEqual(User.objects.count(), 1)

    def test_alta_solo_temporero_sin_asignacion_y_puede_iniciar_sesion(self):
        respuesta = self.client.post(self.url, self.datos)
        self.assertRedirects(respuesta, reverse('login'))
        persona = User.objects.get(username='12345678-5')
        trabajador = Trabajador.objects.get(usuario=persona)
        self.assertTrue(persona.check_password(self.datos['password1']))
        self.assertTrue(persona.is_active)
        self.assertFalse(persona.is_staff or persona.is_superuser)
        self.assertEqual((trabajador.cargo, trabajador.cuartel_asignado_id), ('Temporero/a', None))
        self.assertIsInstance(trabajador.qr_uuid, uuid.UUID)
        self.assertFalse(persona.groups.exists() or persona.user_permissions.exists())
        self.invitacion.refresh_from_db()
        self.assertEqual(self.invitacion.estado, 'UTILIZADA')
        self.assertIsNotNone(self.invitacion.utilizada_en)
        self.assertTrue(self.client.login(username='12345678-5', password=self.datos['password1']))

    def test_codigo_utilizado_no_crea_otra_cuenta(self):
        autorregistro.registrar(self.datos)
        antes = list(User.objects.values()), list(Trabajador.objects.values()), list(InvitacionTrabajador.objects.values())
        self.assertEqual(self.client.post(self.url, self.datos).status_code, 400)
        self.assertEqual(antes, (list(User.objects.values()), list(Trabajador.objects.values()), list(InvitacionTrabajador.objects.values())))

    def test_vencida_revocada_reservada_o_cargo_manipulado_no_crean(self):
        for cambios in ({'vence_en': timezone.now()-timedelta(seconds=1)},
                        {'estado': 'REVOCADA'}, {'estado': 'EN_PROCESO'}, {'cargo': 'Administrador'}):
            with self.subTest(cambios=cambios):
                InvitacionTrabajador.objects.filter(pk=self.invitacion.pk).update(**cambios)
                self.assertEqual(self.client.post(self.url, self.datos).status_code, 400)
                self.assertEqual(User.objects.count(), 1)
                self.invitacion.save()

    def test_rut_equivocado_e_invalido_no_reservan(self):
        for rut in ('99999999-9', '12345678-0', 'texto'):
            with self.subTest(rut=rut):
                self.assertEqual(self.client.post(self.url, dict(self.datos, rut=rut)).status_code, 400)
        self.invitacion.refresh_from_db()
        self.assertEqual(self.invitacion.estado, 'PENDIENTE')

    def test_codigo_falso_no_consulta_si_el_rut_tiene_cuenta(self):
        with patch.object(invitaciones, '_rut_disponible') as comprobar:
            self.assertEqual(self.client.post(self.url, dict(self.datos, codigo='A'*43)).status_code, 400)
        comprobar.assert_not_called()

    def test_credenciales_duplicadas_incluso_antiguas_e_inactivas_no_consumen(self):
        User.objects.create_user(username='12.345.678-5', is_active=False)
        self.assertEqual(self.client.post(self.url, self.datos).status_code, 400)
        self.invitacion.refresh_from_db()
        self.assertEqual(self.invitacion.estado, 'PENDIENTE')
        self.assertFalse(Trabajador.objects.exists())

    def test_error_despues_de_crear_usuario_revierte_usuario_y_reserva(self):
        with patch.object(Trabajador.objects, 'create', side_effect=DatabaseError('simulado')):
            self.assertEqual(self.client.post(self.url, self.datos).status_code, 503)
        self.assertEqual(User.objects.count(), 1)
        self.invitacion.refresh_from_db()
        self.assertEqual((self.invitacion.estado, self.invitacion.reserva_uuid), ('PENDIENTE', None))
        self.assertEqual(self.client.post(self.url, self.datos).status_code, 302)

    def test_error_al_consumir_revierte_ambas_cuentas_y_permite_reintentar(self):
        with patch.object(invitaciones, 'confirmar_uso', side_effect=ValidationError('Fallo controlado')):
            self.assertEqual(self.client.post(self.url, self.datos).status_code, 400)
        self.assertEqual(User.objects.count(), 1)
        self.assertFalse(Trabajador.objects.exists())
        self.invitacion.refresh_from_db()
        self.assertEqual(self.invitacion.estado, 'PENDIENTE')
        autorregistro.registrar(self.datos)

    def test_campos_privilegiados_o_repetidos_se_rechazan(self):
        for campo in ('cargo', 'is_staff', 'is_superuser', 'usuario_id', 'cuartel_id', 'emisor'):
            with self.subTest(campo=campo):
                self.assertEqual(self.client.post(self.url, dict(self.datos, **{campo: 'Administrador'})).status_code, 400)
        self.assertEqual(self.client.post(self.url, dict(self.datos, rut=['12345678-5', '99999999-9'])).status_code, 400)
        self.assertEqual(User.objects.count(), 1)

    def test_claves_debiles_no_coincidentes_y_privacidad_requerida(self):
        for cambios in ({'password1': '1234567890', 'password2': '1234567890'},
                        {'password1': 'password123', 'password2': 'password123'},
                        {'password1': 'Persona12345', 'password2': 'Persona12345'},
                        {'password2': 'OtraClave!diferente'}, {'privacidad': ''}, {'nombre': ''}):
            with self.subTest(campos=tuple(cambios)):
                self.assertEqual(self.client.post(self.url, dict(self.datos, **cambios)).status_code, 400)
        self.assertEqual(User.objects.count(), 1)

    def test_csrf_obligatorio_incluso_anonimo(self):
        cliente = Client(enforce_csrf_checks=True)
        self.assertEqual(cliente.post(self.url, self.datos).status_code, 403)
        respuesta = cliente.get(self.url)
        token = cliente.cookies[settings.CSRF_COOKIE_NAME].value
        self.assertEqual(cliente.post(self.url, self.datos, HTTP_X_CSRFTOKEN=token).status_code, 302)

    def test_usuarios_autenticados_no_registran_otra_identidad(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, self.datos).status_code, 403)
        self.assertEqual(User.objects.count(), 1)

    def test_interruptores_y_privacidad_bloquean_sin_consultar_invitaciones(self):
        for configuracion in ({'AUTORREGISTRO_ACTIVO': False}, {'INVITACIONES_ACTIVAS': False},
                              {'PRIVACIDAD_RESPONSABLE': ''}, {'PRIVACIDAD_CONTACTO': ''},
                              {'PRIVACIDAD_RESPONSABLE': None}, {'PRIVACIDAD_CONTACTO': False},
                              {'PRIVACIDAD_RESPONSABLE': '  '}, {'PRIVACIDAD_CONTACTO': '  '},
                              {'AUTORREGISTRO_ACTIVO': '1'}, {'INVITACIONES_ACTIVAS': '1'},
                              {'PRIVACIDAD_POLITICA_REVISADA': False}, {'PRIVACIDAD_POLITICA_REVISADA': 'true'}):
            with self.subTest(configuracion=configuracion), override_settings(**configuracion):
                with patch.object(invitaciones, '_comprobar_almacenamiento') as consultar:
                    self.assertEqual(self.client.get(self.url).status_code, 503)
                    self.assertEqual(self.client.post(self.url, self.datos).status_code, 503)
                consultar.assert_not_called()
                self.assertContains(self.client.get(reverse('login')), 'id="registrarmeLogin"', count=1)

    def test_sin_plantilla_de_politica_conserva_enlace_y_bloquea_registro_sin_consumir(self):
        from django.template import TemplateDoesNotExist, TemplateSyntaxError
        antes = list(InvitacionTrabajador.objects.values())
        for error in (TemplateDoesNotExist('politica ausente'), TemplateSyntaxError('politica incorrecta')):
            with self.subTest(tipo=type(error).__name__), patch.object(autorregistro, 'get_template', side_effect=error), patch.object(autorregistro, 'registrar') as registrar:
                self.assertContains(self.client.get(reverse('login')), 'id="registrarmeLogin"', count=1)
                self.assertEqual(self.client.get(self.url).status_code, 503)
                self.assertEqual(self.client.post(self.url, self.datos).status_code, 503)
                registrar.assert_not_called()
        self.assertEqual(antes, list(InvitacionTrabajador.objects.values()))

    def test_politica_no_revisada_muestra_aviso_aunque_haya_responsable_y_contacto(self):
        with override_settings(PRIVACIDAD_POLITICA_REVISADA=False):
            respuesta = self.client.get(reverse('politica_privacidad'))
            self.assertContains(respuesta, 'Documento pendiente de completar y revisar')

    def test_login_ofrece_registro_existente_sin_consultar_ni_exponer_invitaciones(self):
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as consultas:
            respuesta = self.client.get(reverse('login'))
        self.assertTrue(respuesta.context['autorregistro_disponible'])
        self.assertContains(respuesta, 'id="registrarmeLogin"', count=1)
        self.assertContains(respuesta, 'href="' + self.url + '"')
        self.assertContains(respuesta, '<span>Registrarme</span>')
        html = respuesta.content.decode()
        self.assertGreater(html.index('id="registrarmeLogin"'), html.index('</form>'))
        self.assertFalse(any('administracion_invitaciontrabajador' in c['sql'].lower() for c in consultas))
        self.assertNotContains(respuesta, self.codigo)
        self.assertNotContains(respuesta, self.invitacion.codigo_hash)

    def test_registro_manual_conserva_formulario_y_vuelta_al_login_sin_consumir(self):
        antes = list(InvitacionTrabajador.objects.values())
        respuesta = self.client.get(self.url)
        self.assertContains(respuesta, 'id="registroInvitacion"')
        self.assertContains(respuesta, 'id="id_codigo"')
        self.assertContains(respuesta, 'Volver al inicio de sesión')
        self.assertContains(respuesta, 'href="' + reverse('login') + '"')
        self.assertEqual(antes, list(InvitacionTrabajador.objects.values()))
        self.assertEqual(User.objects.count(), 1)

    def test_login_normal_csrf_funciona_con_el_boton_disponible(self):
        self.admin.set_password('Solo-prueba-login-2026!')
        self.admin.save(update_fields=['password'])
        cliente = Client(enforce_csrf_checks=True)
        self.assertContains(cliente.get(reverse('login')), 'id="registrarmeLogin"')
        respuesta = cliente.post(reverse('login'), {'username': self.admin.username,
            'password': 'Solo-prueba-login-2026!'}, HTTP_X_CSRFTOKEN=cliente.cookies[settings.CSRF_COOKIE_NAME].value)
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(respuesta.url, reverse('inicio'))
        self.assertEqual(cliente.session['_auth_user_id'], str(self.admin.pk))
        self.invitacion.refresh_from_db()
        self.assertEqual(self.invitacion.estado, 'PENDIENTE')

    def test_errores_del_motor_no_exponen_consultas_o_datos_sensibles(self):
        secreto = 'mongodb://informacion-privada'
        with patch.object(autorregistro, 'registrar', side_effect=OperationFailure(secreto, code=20)):
            respuesta = self.client.post(self.url, self.datos)
        self.assertEqual(respuesta.status_code, 503)
        for valor in (secreto, self.codigo, self.datos['password1']):
            self.assertNotContains(respuesta, valor, status_code=503)
        self.assertContains(respuesta, 'Intenta iniciar sesión', status_code=503)

    def test_limite_de_intentos_no_escribe_cuentas_y_no_usa_x_forwarded_for(self):
        for _ in range(20):
            self.assertEqual(self.client.post(self.url, {}).status_code, 400)
        self.assertEqual(self.client.post(self.url, self.datos, HTTP_X_FORWARDED_FOR='otra-direccion').status_code, 429)
        self.assertEqual(User.objects.count(), 1)
        self.invitacion.refresh_from_db()
        self.assertEqual(self.invitacion.estado, 'PENDIENTE')

    def test_politica_publica_sin_secretos_y_enlace_presente(self):
        respuesta = self.client.get(reverse('politica_privacidad'))
        self.assertContains(respuesta, CONFIGURACION['PRIVACIDAD_RESPONSABLE'])
        self.assertContains(respuesta, 'no acredita cumplimiento legal')
        self.assertContains(self.client.get(self.url), reverse('politica_privacidad'))
        self.assertEqual(self.client.post(reverse('politica_privacidad'), {}).status_code, 405)

    def test_enlace_generado_no_contiene_codigo_en_query_del_servidor(self):
        self.client.force_login(self.admin)
        respuesta = self.client.post(reverse('invitaciones'), {'rut': '99999999-9'})
        self.assertContains(respuesta, 'copiarEnlaceInvitacion')
        self.assertContains(respuesta, 'data-registro="'+self.url+'"')
        self.assertNotIn('codigo_generado', dict(self.client.session))


def _valor(doc, clave):
    for parte in clave.split('.'):
        doc = doc.get(parte) if isinstance(doc, dict) else None
    return doc


def _coincide(doc, filtro):
    for campo, esperado in filtro.items():
        valor = _valor(doc, campo)
        if isinstance(esperado, dict):
            if '$gt' in esperado and (valor is None or valor <= esperado['$gt']): return False
            if '$ne' in esperado and valor == esperado['$ne']: return False
            if '$in' in esperado and valor not in esperado['$in']: return False
        elif valor != esperado: return False
    return True


class Coleccion:
    def __init__(self, base, nombre, documentos, unicos=()):
        self.base, self.nombre, self.documentos, self.unicos = base, nombre, documentos, unicos

    def list_indexes(self):
        return [{'key': {campo: 1}, 'unique': True} for campo in self.unicos]

    def find_one(self, filtro, proyeccion=None, sort=None, session=None):
        filas = sorted(self.documentos, key=lambda d: d.get('id', 0), reverse=True) if sort else self.documentos
        return next((deepcopy(d) for d in filas if _coincide(d, filtro)), None)

    def find(self, filtro, proyeccion=None, session=None):
        return [deepcopy(d) for d in self.documentos if _coincide(d, filtro)]

    def _escribir(self, sesion):
        if sesion is None or not sesion.activa:
            raise AssertionError('Escritura sin transacción')
        self.base.escrituras.append(self.nombre)
        if self.base.fallar == self.nombre:
            raise OperationFailure('Fallo ficticio', code=20)

    def find_one_and_update(self, filtro, cambio, return_document=ReturnDocument.BEFORE, session=None):
        self._escribir(session)
        for doc in self.documentos:
            if _coincide(doc, filtro):
                anterior = deepcopy(doc)
                doc.update(cambio.get('$set', {}))
                if '$inc' in cambio:
                    doc['auto']['seq'] += cambio['$inc']['auto.seq']
                return deepcopy(doc if return_document == ReturnDocument.AFTER else anterior)

    def insert_one(self, doc, session=None):
        self._escribir(session)
        if any(any(anterior.get(c) == doc.get(c) for c in self.unicos) for anterior in self.documentos):
            raise DuplicateKeyError('Duplicado ficticio')
        self.documentos.append(deepcopy(doc))


class Sesion:
    def __init__(self, base):
        self.base, self.activa = base, False
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def with_transaction(self, operacion, **opciones):
        self.base.opciones = opciones
        with self.base.cerrojo:
            copia = {n: deepcopy(c.documentos) for n, c in self.base.tablas.items()}
            self.activa = True
            try:
                operacion(self)
                if self.base.fallar == 'commit': raise OperationFailure('Commit abortado ficticio', code=20)
            except Exception:
                for n, c in self.base.tablas.items(): c.documentos[:] = copia[n]
                raise
            finally:
                self.activa = False


class BaseSimulada:
    def __init__(self):
        self.tablas, self.escrituras, self.cerrojo = {}, [], RLock()
        self.fallar = None
        self.client = self
    def __getitem__(self, nombre): return self.tablas[nombre]
    def list_collection_names(self): return list(self.tablas)
    def start_session(self):
        if self.fallar == 'sesion': raise OperationFailure('Sesiones no disponibles', code=20)
        return Sesion(self)


@override_settings(**CONFIGURACION)
class AutorregistroMongoTests(SimpleTestCase):
    def setUp(self):
        from djongo.base import DatabaseWrapper
        self.backend = DatabaseWrapper({'NAME': 'solo_simulado', 'ENGINE': 'djongo', 'TIME_ZONE': None}, alias='solo_simulado')
        self.base = BaseSimulada()
        self.backend.connection = self.base
        ahora = timezone.now()
        self.codigo = 'A'*43
        self.invitacion = dict(id=uuid.uuid4().hex, codigo_hash=invitaciones.huella_codigo(self.codigo),
            rut='12345678-5', emisor_id=1, cargo='Temporero/a', creada_en=invitaciones._fecha_mongo(ahora),
            vence_en=invitaciones._fecha_mongo(ahora+timedelta(days=1)),
            estado='PENDIENTE', reserva_uuid=None, reservada_en=None, utilizada_en=None)
        self.datos = datos(self.codigo)
        metas = []
        for modelo, documentos, unicos in (
            (InvitacionTrabajador, [self.invitacion], ('id', 'codigo_hash')),
            (User, [{'id': 1, 'username': 'emisor-ficticio'}], ('id', 'username')),
            (Trabajador, [], ('rut', 'usuario_id', 'qr_uuid'))):
            tabla = modelo._meta.db_table
            self.base.tablas[tabla] = Coleccion(self.base, tabla, documentos, unicos)
            meta = {'name': tabla, 'fields': {f.column: {'type_code': f.db_type(self.backend)}
                                            for f in modelo._meta.concrete_fields}}
            if modelo is User: meta['auto'] = {'field_names': ['id'], 'seq': 1}
            metas.append(meta)
        self.base.tablas['__schema__'] = Coleccion(self.base, '__schema__', metas)
        for contexto in (patch.object(autorregistro, 'connection', self.backend),
                         patch.object(invitaciones, 'connection', self.backend),
                         patch.object(self.backend, 'ensure_connection'),
                         patch('socket.socket.connect', side_effect=AssertionError('Sin red')),
                         patch('pymongo.MongoClient', side_effect=AssertionError('Sin Atlas'))):
            contexto.start(); self.addCleanup(contexto.stop)

    def foto(self):
        return {n: deepcopy(c.documentos) for n, c in self.base.tablas.items()}

    def test_transaccion_completa_usa_serializacion_real_djongo_y_consumo_unico(self):
        autorregistro.registrar(self.datos)
        usuario = self.base[User._meta.db_table].documentos[-1]
        persona = self.base[Trabajador._meta.db_table].documentos[0]
        self.assertEqual((usuario['id'], usuario['username']), (2, '12345678-5'))
        self.assertTrue(User(password=usuario['password']).check_password(self.datos['password1']))
        self.assertFalse(usuario['is_staff'] or usuario['is_superuser'])
        self.assertEqual(persona['cargo'], 'Temporero/a')
        self.assertIsNone(persona['cuartel_asignado_id'])
        self.assertIsInstance(persona['qr_uuid'], uuid.UUID)
        from bson import BSON
        BSON.encode(usuario)
        BSON.encode(persona)
        self.assertEqual(self.base[InvitacionTrabajador._meta.db_table].documentos[0]['estado'], 'UTILIZADA')
        self.assertEqual(self.base.opciones['write_concern'].document, {'w': 'majority'})
        self.assertEqual(self.base.opciones['read_concern'].document, {'level': 'snapshot'})
        foto = self.foto()
        with self.assertRaises(ValidationError): autorregistro.registrar(self.datos)
        self.assertEqual(self.foto(), foto)

    def test_fallos_revierten_usuario_trabajador_invitacion_y_contador(self):
        for fase in (User._meta.db_table, Trabajador._meta.db_table, '__schema__', 'commit', 'sesion'):
            with self.subTest(fase=fase):
                antes = self.foto()
                self.base.fallar = fase
                with self.assertRaises(OperationFailure): autorregistro.registrar(self.datos)
                self.assertEqual(self.foto(), antes)
        self.base.fallar = None
        autorregistro.registrar(self.datos)
        self.assertEqual(len(self.base[Trabajador._meta.db_table].documentos), 1)

    def test_fallo_durante_confirmacion_revierte_y_permite_reintento(self):
        antes = self.foto()
        with patch.object(invitaciones, 'confirmar_uso', side_effect=ValidationError('ficticio')):
            with self.assertRaises(ValidationError): autorregistro.registrar(self.datos)
        self.assertEqual(self.foto(), antes)
        autorregistro.registrar(self.datos)

    def test_dos_solicitudes_simultaneas_solo_crean_un_usuario_y_trabajador(self):
        barrera = Barrier(2)
        def intentar(_):
            barrera.wait(timeout=10)
            try:
                autorregistro.registrar(self.datos)
                return True
            except ValidationError:
                return False
        with ThreadPoolExecutor(max_workers=2) as ejecutor:
            self.assertEqual(sum(ejecutor.map(intentar, range(2))), 1)
        self.assertEqual(len(self.base[User._meta.db_table].documentos), 2)
        self.assertEqual(len(self.base[Trabajador._meta.db_table].documentos), 1)

    def test_indice_unico_ausente_no_inicia_escrituras(self):
        for modelo, campo in ((User, 'username'), (Trabajador, 'rut'), (Trabajador, 'usuario_id'),
                              (Trabajador, 'qr_uuid'), (InvitacionTrabajador, 'codigo_hash')):
            with self.subTest(campo=campo):
                coleccion = self.base[modelo._meta.db_table]
                original = coleccion.unicos
                coleccion.unicos = tuple(c for c in original if c != campo)
                antes = self.foto()
                with self.assertRaises(ValidationError): autorregistro.registrar(self.datos)
                self.assertEqual(self.base.escrituras, [])
                self.assertEqual(self.foto(), antes)
                coleccion.unicos = original

    def test_metadatos_o_contador_incompatibles_se_rechazan_sin_reparacion(self):
        meta = self.base['__schema__'].documentos[1]
        original = deepcopy(meta)
        for cambio in ({'fields': {}}, {'auto': {'field_names': ['id'], 'seq': 0}},
                       {'auto': {'field_names': ['id'], 'seq': '1'}}):
            with self.subTest(cambio=tuple(cambio)):
                meta.update(cambio)
                with self.assertRaises(ValidationError): autorregistro.registrar(self.datos)
                self.assertEqual(self.base.escrituras, [])
                meta.clear(); meta.update(deepcopy(original))

    def test_contadores_int64_reales_de_mongo_son_compatibles(self):
        from bson.int64 import Int64
        self.base['__schema__'].documentos[1]['auto']['seq'] = Int64(1)
        self.base[User._meta.db_table].documentos[0]['id'] = Int64(1)
        autorregistro.registrar(self.datos)
        self.assertEqual(len(self.base[Trabajador._meta.db_table].documentos), 1)

    def test_dos_codigos_para_el_mismo_rut_no_crean_cuentas_duplicadas(self):
        otro = 'B'*43
        invitacion = deepcopy(self.invitacion)
        invitacion.update(id=uuid.uuid4().hex, codigo_hash=invitaciones.huella_codigo(otro))
        self.base[InvitacionTrabajador._meta.db_table].documentos.append(invitacion)
        autorregistro.registrar(self.datos)
        antes = self.foto()
        # Incluso si se omite el prechequeo, el índice es la defensa final.
        with patch.object(invitaciones, '_rut_disponible'), self.assertRaises(DuplicateKeyError):
            autorregistro.registrar(datos(otro))
        self.assertEqual(self.foto(), antes)
        self.assertEqual(self.base[InvitacionTrabajador._meta.db_table].documentos[1]['estado'], 'PENDIENTE')

    def test_caducidad_durante_registro_revierte_la_cuenta_completa(self):
        antes = self.foto()
        ahora = timezone.now()
        def consumir(**argumentos):
            with patch.object(invitaciones.timezone, 'now', return_value=ahora+timedelta(days=2)):
                return confirmar(**argumentos)
        confirmar = invitaciones.confirmar_uso
        with patch.object(invitaciones, 'confirmar_uso', side_effect=consumir):
            with self.assertRaises(ValidationError): autorregistro.registrar(self.datos)
        self.assertEqual(self.foto(), antes)
