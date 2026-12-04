# Demostración local del registro por invitaciones

Esta demostración usa Django y las pantallas, formularios, permisos y servicios reales de AgroKODIT. Solo cambia la configuración: SQLite en memoria, cuentas ficticias y privacidad de demostración. No depende del previsualizador de Planillera ni lee `settings.py`, `datos.py` o credenciales de Atlas.

## Iniciar

Desde la raíz del proyecto, en PowerShell:

```powershell
.\.venv\Scripts\python.exe -B manage.py demostrar_registro --settings=agrokodit.settings_demostracion
```

Abrir **http://127.0.0.1:8001/accounts/login/** en una ventana privada dedicada, sin otras demos abiertas en ese mismo origen. No instalar esta demo como PWA ni utilizarla con información real. El servidor solo escucha en la laptop; no usar `0.0.0.0`, túneles ni enlaces públicos. Si el puerto está ocupado por otra demo, detener ese proceso primero; no confundirlo con el servidor principal de `:8000`.

El comando comprueba el aislamiento antes de preparar datos. Crea las tablas de los modelos actuales con `run_syncdb` y aplica las migraciones de las aplicaciones propias de Django **solo a SQLite en memoria**. No ejecuta las migraciones Djongo de `administracion`, no escribe archivos de base de datos y no modifica las referencias de integridad. No es un nuevo ensayo de 0019 sobre MongoDB.

Se inicia el servidor de desarrollo normal de Django, sin recarga automática ni hilos, para conservar la misma conexión en memoria. Los cambios de archivos requieren reiniciarlo. No utilizar `manage.py runserver` por separado para esta demo: faltaría preparar su base efímera.

## Cuentas y recorrido

| Perfil ficticio | RUT de acceso | Contraseña exclusivamente de demostración |
|---|---|---|
| Recursos Humanos | `15151515-0` | `AgroKODIT-demo-2026!` |
| Administrador | `11111111-1` | `AgroKODIT-demo-2026!` |

1. Entrar como **Recursos Humanos**. Abrir **Invitaciones** desde su navegación, o ir a `/invitaciones/`.
2. Generar una invitación para el RUT ficticio `12.345.678-5`. Copiar el código antes de salir: se muestra una sola vez. No pulsar actualizar sobre la respuesta POST ni generar otro código para el mismo recorrido.
3. Cerrar sesión desde las opciones de usuario. En el login, pulsar **Registrarme**.
4. Introducir el código copiado, el mismo RUT, nombre **Persona**, apellido **Demostración** y una contraseña de prueba, por ejemplo `Cosecha!Local-2026`, repetida en ambos campos.
5. Abrir la política de privacidad: debe indicar **Mi Empresa (Demostración)**, `privacidad@example.invalid` y **exclusivamente para pruebas**. Leer el aviso y marcar su casilla antes de registrar.
6. Tras la confirmación, iniciar sesión con `12345678-5` y la contraseña elegida. La cuenta tiene cargo **Temporero/a**, sin permisos de administración ni asignación laboral automática.
7. Cerrar sesión y volver a entrar como RR. HH. En Trabajadores, seleccionar **Pendientes de asignación**, o abrir `/recursos-humanos/?asignacion=pendientes`. Debe aparecer **Persona Demostración**. En Invitaciones, el código debe figurar como **Utilizada**.

El código no puede crear una segunda cuenta. Se conservan CSRF, comprobación del RUT, contraseña segura, caducidad, uso único y límites de intentos. La sesión debe cerrarse entre roles; no se permite autorregistrarse teniendo otra cuenta autenticada. Un trabajador recién registrado no puede registrar cosechas hasta recibir una asignación válida.

Si se repite el recorrido durante la misma ejecución, el RUT ya existe y el código ya se utilizó: ese rechazo es correcto. Para repetir desde cero, detener esta demo con **Ctrl+C** y ejecutar nuevamente el mismo comando. Esto descarta únicamente su memoria local, nunca datos de Atlas.

## Aislamiento y alcance

- Los interruptores de invitaciones y autorregistro se activan únicamente en `agrokodit/settings_demostracion.py`. No se establecen variables de entorno ni se modifica la configuración principal.
- Los PDF y la nueva trazabilidad permanecen apagados. La política ficticia se carga mediante una plantilla exclusiva de demostración; la política normal permanece intacta.
- Las cookies tienen nombres exclusivos de demo. La ventana privada dedicada evita además mezclar almacenamiento/PWA de demostraciones anteriores. No borrar datos de la PWA real para realizar esta prueba.
- No se generan invitaciones, cosechas ni asignaciones automáticamente. Solo se preparan las dos cuentas indicadas.
- Al cerrar el proceso desaparecen cuentas, sesiones e invitaciones de esta ejecución. Guardar una copia del código no permite recuperarlo en la siguiente ejecución.
- Este recorrido comprueba la integración local de la interfaz; no demuestra por sí solo transacciones ni concurrencia de MongoDB. El ensayo MongoDB previo es una validación separada.

## Comprobaciones locales

Preparar y comprobar la configuración sin abrir servidor (la memoria se descarta al terminar):

```powershell
.\.venv\Scripts\python.exe -B manage.py demostrar_registro --settings=agrokodit.settings_demostracion --comprobar
```

Pruebas Django del aislamiento, recorrido con CSRF y regresión del registro:

```powershell
.\.venv\Scripts\python.exe -B manage.py test administracion.tests.tests_demostracion_registro administracion.tests.tests_autorregistro administracion.tests.tests_configuracion_registro --settings=agrokodit.settings_demostracion
```

Prueba de navegador Edge con perfil nuevo y servidor de demostración propio, en celular/escritorio y ambos temas (cerrar antes la demo que ocupe `:8001`):

```powershell
node administracion/tests_responsivo.js --solo-autorregistro --demo-registro-normal
```

Las diferencias de integridad de la base principal se mantienen como tarea independiente: [Revisión de integridad de 0019](REVISION_INTEGRIDAD_0019.md). No requieren alterar la referencia para demostrar el registro local.

## Archivos de esta preparación

- Nuevos: `agrokodit/settings_demostracion.py`; `administracion/management/__init__.py`; `administracion/management/commands/__init__.py`; `administracion/management/commands/demostrar_registro.py`.
- Nuevos: `herramientas/locales/plantillas_demo/registration/privacidad.html`; `administracion/tests/tests_demostracion_registro.py`; este documento y `REVISION_INTEGRIDAD_0019.md`.
- Actualizados: `administracion/tests/tests_autorregistro.py` (respetar el nombre configurado de la cookie CSRF); `administracion/tests_responsivo.js` (ensayar el nuevo servidor con el recorrido existente); `docs/INVITACIONES.md` (enlaces).
- Sin cambios: configuración principal, modelos, migraciones, servicios de negocio, referencia histórica y previsualizador.

Resultados locales de esta preparación: **431 pruebas Django** con conexiones de red/MongoDB bloqueadas; **47 pruebas específicas** usando la configuración nueva desde `manage.py`; recorrido completo en Edge con RR. HH. y Temporero, tamaños 320/390/768/1440 y temas claro/oscuro. Se revisaron capturas del login móvil y del trabajador pendiente en escritorio. No se conectó a Atlas.
