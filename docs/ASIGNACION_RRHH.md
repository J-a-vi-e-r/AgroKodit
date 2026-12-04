# Asignación inicial desde Recursos Humanos

## Uso

1. Entrar con un perfil activo **Recursos Humanos**.
2. Abrir **Personal → Asignación: Pendientes de asignación → Filtrar**.
3. Pulsar **Asignar a cuadrilla** en un temporero activo.
4. Seleccionar una cuadrilla, revisar su cuartel y confirmar la incorporación.
5. Al guardar, se vuelve a pendientes. El trabajador sale de ese filtro y conserva su QR e historial.

El estado pendiente se obtiene del cargo Temporero/a, cuartel sin asignar y cuenta
sin privilegios administrativos. No se añadió ningún campo. Los inactivos pueden
seguir apareciendo como pendientes, pero no tienen esta acción hasta reactivarlos.
Un integrante con relaciones incoherentes se rechaza; este flujo no las repara.

## Alcance y seguridad

- Se reutilizan `Trabajador`, `MiembroCuadrilla`, `Cuadrilla`, sus validaciones y el diseño de RR. HH.
- No existe en los modelos una restricción de cuarteles propia de RR. HH.; puede seleccionar las cuadrillas existentes válidas. No se inventó una propiedad por usuario.
- Una cuadrilla debe conservar un cuartel válido y una planillera activa; el pago colectivo exige huerto BIN, conforme al modelo existente.
- Solo este rol puede usar la ruta nueva. `is_staff` por sí solo no autoriza.
- El servidor toma al trabajador de la ruta, revalida cuenta, cargo y relaciones, y rechaza campos adicionales y selecciones repetidas o inválidas.
- No permite trasladar a personas ya asignadas ni crear o editar cuadrillas.
- Solo actualiza el cuartel actual y crea su integrante. No modifica cuentas, QR, entregas, jornadas, tarifas, repartos ni trazabilidades.
- En MongoDB utiliza una transacción real de PyMongo con sesión; no confía en `transaction.atomic()` de Djongo. Verifica los índices únicos existentes sin crearlos ni repararlos.
- Si no hay soporte de transacciones o estructura válida, falla sin recurrir a dos escrituras independientes. Una respuesta incierta pide actualizar la lista, y el reintento no duplica el integrante.
- La configuración y el servidor habituales no se han cambiado ni reiniciado. No se requieren migraciones.

## Archivos

| Archivo | Cambio |
|---|---|
| `administracion/personal.py` | Extrae la comprobación de pendiente ya utilizada por el listado. |
| `administracion/views.py` | Reutiliza esa comprobación y habilita la acción solo en candidatos de RR. HH. |
| `administracion/urls.py` | Añade la ruta limitada de asignación. |
| `administracion/asignaciones_personal.py` | Formulario, elegibilidad, permisos y escritura atómica. |
| `administracion/asignaciones_views.py` | GET/POST con CSRF, mensajes y retorno a pendientes. |
| `administracion/templates/administracion/trabajadores.html` | Botón de asignación. |
| `administracion/templates/administracion/asignar_cuadrilla_rrhh.html` | Formulario con confirmación explícita y estados vacíos. |
| `administracion/static/administracion/js/asignar_cuadrilla.js` | Indicador de espera y prevención del doble envío. |
| `administracion/tests/tests_asignaciones_rrhh.py` | Casos de seguridad, integridad y rollback aislados en SQLite. |
| `herramientas/locales/previsualizar_planillera.py` | Una persona ficticia pendiente exclusivamente con `--asignacion-rrhh`. |
| `administracion/tests_responsivo.js` | Prueba del formulario real de Django y capturas, solo contra la fixture SQLite. |
| `pruebas/ensayo_asignacion_rrhh_mongo.py` | MongoDB temporal propio en localhost; prueba transacciones y concurrencia reales sin migraciones. |

Recorrido: **formulario con CSRF → validación de rol, pendiente y cuadrilla →
transacción de cuartel e integrante → confirmación → listado actualizado**.

## Comprobaciones

```powershell
.\.venv\Scripts\python.exe -B herramientas/locales/previsualizar_planillera.py --test
node administracion/tests_responsivo.js --solo-asignacion-rrhh
# Portable local ya disponible; no se descarga ni se conecta a Atlas:
.\.venv\Scripts\python.exe -B pruebas/ensayo_asignacion_rrhh_mongo.py --ejecutar --mongod "$env:TEMP\agrokodit-repro-schema-vlq0pujv\bin\mongod.exe"
```

Las pruebas Django utilizan SQLite en memoria y bloquean conexiones externas.
El ensayo MongoDB exige Django 3.1.12, Djongo 1.3.7 y MongoDB 8.0.38; inicia un
proceso nuevo, verifica su PID, carpeta y destino localhost, y bloquea cualquier
conexión ajena. Construye únicamente su fixture nueva, sin migraciones. Conserva
el directorio temporal para diagnóstico y detiene solo su proceso al terminar.

Se verificaron la asignación, el rechazo del doble envío, el rollback real entre
las escrituras con reintento posterior y dos solicitudes simultáneas sobre el mismo
trabajador. Los índices y el historial ficticio anterior permanecieron intactos.
Esto no es una prueba de rendimiento ni una escritura en Atlas.

## Capturas con datos ficticios

| Móvil | Escritorio |
|---|---|
| [Claro](capturas/asignacion_rrhh/rrhh-asignacion-light-320.png) | [Claro](capturas/asignacion_rrhh/rrhh-asignacion-light-1440.png) |
| [Oscuro](capturas/asignacion_rrhh/rrhh-asignacion-dark-320.png) | [Oscuro](capturas/asignacion_rrhh/rrhh-asignacion-dark-1440.png) |
