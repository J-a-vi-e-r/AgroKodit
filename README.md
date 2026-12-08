# AgroKODIT

Aplicación Django para organizar la cosecha agrícola: trabajadores, ubicaciones, cuadrillas, entregas y ganancias. Esta copia contiene la **aplicación habitual actual**, incluidas las mejoras ya integradas de Mi perfil y tema compartido, sin su base real ni credenciales. Las carpetas de candidatas, prototipos y evidencias se conservan fuera de la exportación compartible.

Para descargar y ejecutar la demostración en Windows: **[INICIO_RAPIDO.md](INICIO_RAPIDO.md)**.

## Roles y funciones

| Perfil | Funciones principales |
|---|---|
| Administrador | Predios, huertos, cuarteles, tarifas, cuadrillas y supervisión. El rol de negocio requiere pertenencia explícita al grupo `Administrador AgroKODIT`; `is_staff` no basta. |
| Recursos Humanos | Personal, invitaciones cuando están habilitadas y asignación inicial de temporeros pendientes a cuadrillas elegibles. |
| Jefe de Cuadrilla | Consulta operativa de sus propias cuadrillas, integrantes y producción autorizada. |
| Planillera/o | Registro QR o manual, entregas y bines; captura offline y sincronización con UUID y permisos comprobados en servidor. |
| Temporero/a | QR propio, resúmenes de producción/ganancias y Mi actividad: calendario y ventana de siete días. |

El acceso «Registrarme» está siempre visible. Completar el registro exige invitación válida y servicio habilitado con sus controles de privacidad, caducidad y uso único. **Invitaciones, autorregistro y reportes PDF no se habilitan por clonar el proyecto.** Una ganancia confirmada no significa pago realizado; los importes desconocidos se distinguen de cero. No se incluye asistencia ni recuperación de contraseña operativa por correo.

## Instalación local

Entorno existente verificado: Python 3.11, Django 3.1.12, Djongo 1.3.7 y PyMongo 3.11.4. Las versiones declaradas se conservan en `requirements.txt`; no actualizarlas como parte de la instalación. Node y Edge son opcionales para las pruebas de navegador existentes. No hay paquetes npm que instalar para usar la aplicación.

PowerShell, desde la carpeta que contiene `manage.py`:

```powershell
python --version # Debe indicar Python 3.11.x.
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

### Explorar los cinco roles sin Atlas

```powershell
.\.venv\Scripts\python.exe -B herramientas\locales\previsualizar_planillera.py --jefe-cuadrilla --recursos-humanos --tarjetas-temporero
```

Abrir **http://127.0.0.1:8001/accounts/login/** en una ventana privada dedicada. Son pantallas reales con datos ficticios y SQLite en memoria; cerrar con Ctrl+C descarta esos datos. La consola muestra las cuentas ficticias y la clave de demostración. No usar esas credenciales fuera de este entorno.

Para demostrar específicamente invitaciones y autorregistro, existe otra configuración aislada:

```powershell
.\.venv\Scripts\python.exe -B manage.py demostrar_registro --settings=agrokodit.settings_demostracion
```

Utiliza el mismo puerto: ejecutar solo una demostración a la vez. Sus interruptores y política ficticia pertenecen únicamente a esa demostración. No implica activar el servicio habitual ni una revisión legal para datos reales.

### Configuración habitual: requiere un entorno propio

La copia no entrega `agrokodit/settings.py` ni `agrokodit/datos.py`. Solo en un **clon nuevo**, copiar `settings.example.py` a `settings.py` y `datos.example.py` a `datos.py`, sin sobrescribir configuraciones existentes. Los ejemplos leen variables del proceso:

- `DJANGO_SECRET_KEY`: clave privada propia, distinta de la demostración.
- `MONGO_USER`, `MONGO_PASS`, `MONGO_CLUSTER`: credenciales y host de un entorno expresamente autorizado; no pedir ni reutilizar los del autor.
- `AGROKODIT_DB_NAME`: base propia; el ejemplo usa `agrokodit_colaboracion` por defecto.
- `DJANGO_DEBUG=1` solamente para desarrollo local; el ejemplo mantiene localhost como destino HTTP permitido.

Los ejemplos no cargan `.env` automáticamente ni contienen conexión utilizable. La ausencia de variables impide iniciar esa configuración. No ejecutar migraciones o verificadores de producción por seguir este README: el aprovisionamiento de otra base se revisa por separado. Para el informe y las capturas basta SQLite.

Se conservan `0001`–`0021` y el código de pruebas. **DatosCuenta, Mi perfil y el tema compartido ya forman parte de esta copia habitual.** La demo crea su esquema SQLite desde los modelos actuales; no ejecuta migraciones en Atlas ni demuestra su compatibilidad allí. El lanzador opcional `iniciar_local.py` conserva la opción local de conexión de 60 segundos; no es necesario para SQLite ni habilita invitaciones.

### Instalación desde cero comprobada — 7 de diciembre de 2026

Una exportación limpia de las fuentes incluidas en esta entrega se
instaló en una **.venv nueva de Python 3.11.9**, sin copiar el entorno anterior.
`pip install -r requirements.txt` y `pip check` terminaron correctamente; se
conservaron las siete versiones declaradas y SQLite fue 3.45.1. PyMongo construyó
su wheel durante la instalación; no se instalaron ni actualizaron herramientas
del sistema como parte de esta comprobación.

El comando de demo anterior arrancó en 127.0.0.1:8001. Login y panel de los cinco
roles, Mi perfil para todos, Personal/Cuadrillas de Administrador e Historial de
Temporero completaron **13 comprobaciones HTTP**, además de logout y 30 recursos
locales. «Registrarme» apareció y el servicio apagado respondió 503 controlado.
Se usaron cuentas ficticias, cookies en memoria separadas por rol y barreras de
diagnóstico externas al proyecto que bloquearon settings privados y red externa.
No se consultó Atlas, utilizó la sesión personal ni modificó el servidor habitual.

Esto comprueba instalación y navegación HTTP, no una nueva revisión visual o de
JavaScript/PWA. Los recursos CDN del navegador no se comprobaron. No se repitieron
suites completas. Esta entrega incorpora esas mejoras; la comprobación no acredita
el estado de ninguna base Atlas. El informe detallado y los registros de instalación
se conservan localmente fuera de la entrega compartible.

## Documentación y comprobaciones

- [Guía de uso](docs/GUIA_USO.md) y [estructura](docs/ESTRUCTURA_PROYECTO.md).
- [Esquema MongoDB: código y evidencia por entorno](docs/ESQUEMA_MONGODB.md).
- [PWA y límites offline](docs/PWA.md), [invitaciones](docs/INVITACIONES.md) y [asignación inicial RR. HH.](docs/ASIGNACION_RRHH.md).
- [Preparación del repositorio y colaboración](docs/COMPARTIR_REPOSITORIO.md).

Regresión aislada de Historial/Temporero, con barreras de red:

```powershell
.\.venv\Scripts\python.exe -B pruebas\ensayo_historial_temporero.py --sqlite
```

No usar `manage.py test` con la configuración habitual sin comprobar antes su destino. Los ensayos Mongo y verificadores productivos requieren revisión y autorización independientes. Algunas herramientas opcionales y documentos conservan referencias a capturas/prototipos excluidos; no son requisitos para ejecutar las pantallas. La documentación histórica no acredita que una función pendiente esté activa.

## Antes de compartir

No añadir con `git add -f` archivos ignorados. Mantener fuera credenciales, bases, sesiones, colas offline exportadas, registros y capturas con información personal. El repositorio público contiene únicamente la entrega de fuentes revisada. Conservar las licencias de recursos existentes en `administracion/static/administracion/vendor/`.
