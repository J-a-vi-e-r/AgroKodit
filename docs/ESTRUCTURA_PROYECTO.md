# Estructura de AgroKODIT

Esta guía explica la organización actual y propone posibles mejoras para después. Todas las rutas parten de la carpeta que contiene `manage.py`.

Crear este documento no cambia el funcionamiento del sistema ni autoriza mover archivos, ejecutar herramientas de producción o modificar bases de datos.

## 1. Carpetas y archivos principales

| Ubicación | Para qué sirve |
| --- | --- |
| `manage.py` | Punto de entrada de los comandos de Django. Debe permanecer en la raíz. |
| `requirements.txt` | Describe las dependencias del proyecto. No se deben actualizar como parte de una limpieza. |
| `agrokodit/` | Configuración del proyecto, rutas generales y archivos de entrada del servidor (`asgi.py` y `wsgi.py`). |
| `agrokodit/settings.py` y `datos.py` | Configuración principal y datos sensibles de conexión. No publicar sus valores ni trasladarlos durante esta etapa. |
| `agrokodit/settings_pruebas.py` | Configuración independiente para `agrokodit_pruebas`, mediante variables de entorno. No es una copia sobrante de la configuración principal. |
| `administracion/` | Aplicación principal: modelos, formularios, vistas, permisos, personal, cosechas, pagos colectivos, QR, trazabilidad y reportes. |
| `administracion/migrations/` | Historial de cambios de los modelos. Conservar todos los archivos y sus dependencias, incluidas las migraciones pendientes de aplicación. |
| `administracion/tests/` | Paquete de 37 módulos Python con nombre `test*.py` en esta revisión; no contar `__init__.py` ni el auxiliar `apoyo_administrador.py`. Los casos generales están en `test_general.py`; los demás archivos conservan sus nombres `tests_*.py`. |
| `administracion/templates/` | Páginas y componentes compartidos. Incluye el login en `registration/` y los paneles en `administracion/`. |
| `administracion/static/administracion/` | CSS, JavaScript, recursos PWA y bibliotecas QR de terceros. Sus rutas están referenciadas por plantillas y scripts. |
| `administracion/templatetags/` | Funciones de presentación utilizadas por las plantillas, como formatos de cantidades y dinero. |
| `.venv/` | Entorno Python con las dependencias instaladas. No contiene la lógica del negocio, pero es necesario para trabajar con las versiones actuales. |
| `docs/` | Documentación explicativa y guías de uso, PWA, ensayos e integración. Los documentos técnicos de la raíz ya están agrupados aquí. |
| `herramientas/locales/` | Herramientas locales reorganizadas. Por ahora contiene solo la vista previa con SQLite en memoria; las demás herramientas conservan sus ubicaciones. |
| `pruebas/` | Pruebas auxiliares: 6 módulos Python `tests_*.py`, 3 scripts JS/CJS `tests*` y guiones de comprobación manual. Ver el criterio de conteo de la sección 2. |

Los archivos `__init__.py`, aunque estén vacíos, identifican paquetes Python. No deben eliminarse por parecer innecesarios.

## 2. Dónde están las pruebas

El inventario cuenta **archivos**, no casos ejecutados. Se revisan las carpetas indicadas, sin incluir `.venv`, dependencias, archivos generados ni copias de `candidatas/`.

| Ubicación y patrón | Archivos actuales | Descubrimiento o ejecución |
| --- | ---: | --- |
| `administracion/tests/test*.py` | 37 | Suite Django `administracion.tests`; incluye `test_general.py` y 36 módulos `tests_*.py`. |
| `pruebas/tests_*.py` | 6 | Módulos auxiliares de `unittest`, con datos simulados y comprobaciones locales. |
| Raíz: `tests_*.py` | 3 | `tests_ejecutor_migraciones.py`, `tests_integracion_0016.py` y `tests_indice_jornada_produccion.py`. Sus dependencias y rutas se conservan. |
| `administracion/tests*.js` | 3 | `tests_qr.js`, `tests_cuadrillas.js` y `tests_responsivo.js`, ejecutados con Node. |
| `pruebas/tests*.js` y `pruebas/tests*.cjs` | 3 | `tests_preparacion_pwa.js`, `tests_sesion_interfaz.cjs` y `tests_selects_dinamicos.cjs`, ejecutados con Node. |

Los 6 módulos Python de `pruebas/` son `tests_preparar_integracion.py`, `tests_verificar_etapa.py`, `tests_ensayo_0019.py`, `tests_autorregistro_ensayo.py`, `tests_verificacion_0019.py` y `tests_arranque_registro_local.py`. Los dos primeros se trasladaron en la primera reorganización; no son todo el contenido actual de la carpeta.

No se cuentan como módulos de pruebas `__init__.py`, `apoyo_administrador.py`, las fixtures, los servidores auxiliares ni los guiones manuales de revisión/ensayo. Estos recursos siguen siendo necesarios. La suite JavaScript de navegador tiene varios modos: ejecutar un modo no equivale a comprobarlos todos.

### Archivos, casos y resultados

El descubrimiento aislado de `administracion.tests` en esta revisión encuentra **589 casos Django, con 589 identificadores distintos**. El criterio es `DiscoverRunner.build_suite(...).countTestCases()`: cuenta invocaciones de prueba de `unittest`, no assertions ni iteraciones de `subTest`. No incluye los casos auxiliares de la raíz o `pruebas/`, ni los escenarios JavaScript.

Descubrir casos no demuestra que hayan pasado. Las cifras de ejecuciones anteriores que aparecen en otras guías son resultados históricos, no el inventario actual. En particular, la reorganización original trasladó 16 archivos Python y comparó los mismos 316 casos antes y después, sin duplicados ni reducción de cobertura; se conserva ese antecedente.

### Cómo se encuentran y ejecutan las pruebas

Los módulos auxiliares se pueden seleccionar o descubrir desde la raíz, sin confundirlos con la suite Django:

```powershell
.\.venv\Scripts\python.exe -B -m unittest pruebas.tests_preparar_integracion pruebas.tests_verificar_etapa
.\.venv\Scripts\python.exe -B -m unittest discover -s pruebas -t . -p "tests_*.py"
```

`pruebas/__init__.py` identifica el paquete. Los archivos auxiliares conservan también su ejecución directa y sus importaciones de las herramientas de la raíz. Antes de ejecutar un guion `ensayo_*` o una herramienta de Atlas, revisar su alcance: no se ejecutan por estar junto a los tests.

Las pruebas Django están en `administracion.tests`, con un `__init__.py` que no reexporta clases. No existe un `administracion/tests.py` paralelo. El lanzador aislado usa `DiscoverRunner` para descubrir el paquete, sin una lista manual de módulos:

```powershell
.\.venv\Scripts\python.exe -B herramientas/locales/previsualizar_planillera.py --test
```

Ese comando configura SQLite en memoria y bloquea las conexiones de red durante las pruebas. No utiliza la configuración principal de Atlas y no debe sustituirse por `manage.py test` con los settings habituales. En un entorno Django aislado ya configurado pueden seleccionarse módulos como `administracion.tests.tests_login`.

Los scripts JavaScript se ejecutan explícitamente; no los descubre `unittest`:

```powershell
node administracion/tests_qr.js
node administracion/tests_cuadrillas.js
node administracion/tests_responsivo.js
node pruebas/tests_preparacion_pwa.js
node pruebas/tests_sesion_interfaz.cjs
node pruebas/tests_selects_dinamicos.cjs
```

La suite responsiva normal utiliza Edge y una fixture SQLite local. Sus modos adicionales deben seleccionarse explícitamente; esta limpieza no autoriza modos dirigidos al servidor habitual ni ensayos Atlas. Los perfiles y capturas de una comprobación aislada deben quedar en una ubicación temporal separada.

Una prueba local con SQLite o MongoDB simulado no sustituye un ensayo real con Djongo/MongoDB; este requiere un destino desechable o de ensayo protegido y autorizado. No se han movido pruebas ni herramientas en esta limpieza.

**Seguimiento de Enter en Predios:** se reprodujo de forma controlada una carrera del ensayo: la clase `show` aparece antes de que Bootstrap termine de abrir el modal y ajuste el foco. El ensayo ahora espera `shown.bs.modal` antes de enfocar; la regresión falló con la espera anterior y pasó con la nueva, junto con cinco repeticiones finales y 33 pruebas relacionadas. No se modificó el producto. El fallo histórico carece de trazas, por lo que no puede atribuirse retrospectivamente con certeza a esa carrera.

## 3. Herramientas auxiliares

Estos scripts no son necesarios para atender cada petición de la aplicación. Se utilizan manualmente para desarrollo, comprobación o integración.

| Archivo | Propósito y precaución |
| --- | --- |
| `herramientas/locales/previsualizar_planillera.py` | Prepara una vista previa con datos ficticios y SQLite en memoria; también permite ejecutar la suite local de pruebas. No reutiliza la configuración principal de Atlas. Añade explícitamente la raíz del proyecto a las importaciones para funcionar desde su nueva ubicación. |
| `administracion/servidor_pruebas_cuadrillas.py` | Prueba rutas y plantillas reales de Django con SQLite desechable y conexiones externas bloqueadas. |
| `probar_migraciones_atlas.py` | Ensaya operaciones concretas de migración y servicios en `agrokodit_ensayo`. Tiene comprobaciones de identidad y permisos; sus modos de ensayo pueden escribir datos ficticios. |
| `verificar_conexion_pruebas.py` | Valida la configuración de la base `agrokodit_pruebas`; el modo `--conectar` consulta conexión y permisos y requiere autorización previa. No es el ejecutor de `agrokodit_ensayo`. |
| `preparar_integracion_produccion.py` | Inspecciona la preparación de producción. También contiene una eliminación limitada de dos colecciones, protegida por confirmaciones explícitas. No es una herramienta de limpieza general. |
| `verificar_etapa_produccion.py` | Comprueba mediante lecturas el estado de las etapas 0010–0015 y compara referencias de integridad. Puede guardar una referencia local. |
| `verificar_integracion_0016.py` | Revisa mediante lecturas las etapas 0016 y 0017, sus referencias y el plan de migración. Su nombre no refleja todo su alcance actual. No aplica las migraciones. |
| `crear_indice_jornada_produccion.py` | Puede crear un índice específico en producción cuando se solicita expresamente y supera sus comprobaciones. No aplica migraciones ni debe ejecutarse para ordenar carpetas. |

Antes de utilizar una herramienta, consultar su guía y distinguir si solo inspecciona, escribe archivos locales o modifica una base. El nombre del script no basta para decidir que sea seguro ejecutarlo.

Las guías técnicas están ahora en `docs/`: [EJECUTOR_MIGRACIONES.md](EJECUTOR_MIGRACIONES.md), [PRUEBAS_ATLAS.md](PRUEBAS_ATLAS.md), [PROCEDIMIENTO_PRODUCCION.md](PROCEDIMIENTO_PRODUCCION.md), [PWA.md](PWA.md) y [REPORTES_0018.md](REPORTES_0018.md).

## 4. Archivos que deben conservar su ubicación actual

- El núcleo de Django: `manage.py`, `agrokodit/`, `administracion/models.py`, `apps.py`, `admin.py`, `urls.py` y los módulos que importan las vistas y servicios.
- Las migraciones, plantillas, archivos estáticos, etiquetas de plantillas y archivos `__init__.py`.
- Los ejecutores auxiliares hasta adaptar sus rutas: varios calculan la ubicación de `.venv` y de las migraciones a partir de su propio archivo, o importan otros scripts de la raíz.
- Los recursos PWA, lectores QR, scripts offline y mecanismos de recuperación. El service worker y el código de la jornada comparten referencias de recursos y versiones de caché.
- Los archivos `referencia_integracion_0010.json`, `referencia_0015_pre0016.json` y `referencia_pre0017_actual.json`. Se utilizan para comparar integridad; no son temporales ni equivalen a un respaldo completo de la base.

Tener varios módulos de servicios o de QR no significa que sean duplicados. Por ejemplo, `services.py` y `servicios_cuadrillas.py` atienden procesos diferentes; `lector_qr.js`, `mi_qr.js` e `imprimir_qr.js` tienen responsabilidades distintas.

## 5. Estado de organización y siguientes etapas

1. **Documentación (etapa realizada):** las cinco guías técnicas de la raíz se trasladaron a `docs/` y se actualizaron sus referencias. Los comandos siguen ejecutándose desde la raíz. No se movieron herramientas ni pruebas.
2. **Herramientas (primera parte realizada):** solo `herramientas/locales/previsualizar_planillera.py` se trasladó desde la raíz; se ajustaron su importación del proyecto y el lanzador de navegador. Las pruebas no se movieron. Los ejecutores de Atlas, producción y migraciones siguen en la raíz; su reorganización requiere otra autorización. El servidor auxiliar de cuadrillas permanece en `administracion/`.
3. **Pruebas (dos partes realizadas):** en aquella etapa se trasladaron dos pruebas auxiliares a `pruebas/` y 16 archivos Python de la aplicación a `administracion/tests/`, con los casos generales en `test_general.py`. El inventario ampliado actual se describe en la sección 2. Se conservaron todos los casos y se adaptaron las importaciones, una ruta de iconos, el lanzador local y las referencias documentales. Las tres pruebas auxiliares restantes de la raíz y los JavaScript de `administracion/` siguen donde estaban y requieren otra autorización para reorganizarse.
4. **Referencias de integridad:** valorar una carpeta `referencias/`, conservando los archivos originales y actualizando los comandos documentados. No descartarlas por corresponder a una migración antigua.
5. **Archivos generados:** los directorios `__pycache__/` y sus `.pyc` pueden regenerarse. Su eventual limpieza debe hacerse como una tarea separada, con la aplicación detenida. No confundirlos con los cachés PWA o IndexedDB del navegador.
6. **Posibles legados:** `db.sqlite3` no es la base principal configurada, que utiliza Djongo. Su contenido no se ha verificado en esta etapa; conservarlo hasta confirmar que no se necesita.

Cada reorganización debe ser pequeña y comprobable. Primero se revisan las dependencias; después se solicita y aplica el cambio correspondiente. Esta guía no modifica asignaciones, cosechas, pagos, permisos ni datos locales pendientes.

El nombre `herramientas/locales/` podría simplificarse a `herramientas/`, pero por ahora distingue la vista previa aislada de las herramientas de Atlas y producción pendientes de organizar. Simplificarlo exigiría volver a ajustar importaciones, documentación y el lanzador de navegador; en esta etapa se conserva su ubicación.
