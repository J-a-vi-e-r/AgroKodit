# Ensayo manual de migraciones en Atlas

> Los comandos se ejecutan desde la raíz del proyecto, donde está `manage.py`, no desde `docs/`. Los enlaces Markdown son relativos a este documento.

## Validar únicamente 0017 sobre el ensayo posterior a 0016

No ejecutar el flujo inicial `--ejecutar` en la base que ya contiene los ensayos anteriores.
Los comandos siguientes están preparados; el asistente no los ha ejecutado contra Atlas.
Se reutiliza exclusivamente **agrokodit_ensayo**. El usuario configurado debe tener solo
`readWrite` en esa base, sin roles ni privilegios sobre `agrokodit_db`, `agrokodit_pruebas`
u otras bases. No crear otra base ni copiar datos reales.

En una terminal PowerShell nueva, desde la carpeta del proyecto:

```powershell
$env:AGROKODIT_ENSAYO_HOST = Read-Host 'Solo el host del clúster Atlas, sin URI'
$env:AGROKODIT_ENSAYO_USER = Read-Host 'Usuario exclusivo de agrokodit_ensayo'
$claveEnsayo = Read-Host 'Contraseña exclusiva del ensayo' -AsSecureString
$env:AGROKODIT_ENSAYO_PASSWORD = [System.Net.NetworkCredential]::new('', $claveEnsayo).Password
Remove-Variable claveEnsayo
```

Las variables pertenecen a esa terminal; no compartir su contenido ni guardarlas en
archivos. Si ya están configuradas, no hay que sustituirlas. `DJANGO_SETTINGS_MODULE`
debe estar ausente: el ejecutor lo rechaza si está definido. No importa `settings.py`,
`datos.py` ni credenciales de otros entornos.

**Primero, revisión de solo lectura** (conecta a Atlas, pero no escribe):

```powershell
.\.venv\Scripts\python.exe -B probar_migraciones_atlas.py --revisar-0017
```

Comprueba el cliente real de Djongo, identidad y privilegios efectivos, el grafo
0011–0016 y el esquema equivalente posterior a 0016. Revisa campos, relaciones,
índices, contadores, UUID y QR. No registra entradas en `django_migrations`.
Rechaza una colección de asignaciones ya existente, aunque esté vacía, metadatos
parciales o colecciones ajenas con documentos. No repara ni limpia automáticamente.

Si informa **Índices previos incompletos**, el diagnóstico muestra cada colección,
las columnas y su orden, la unicidad esperada y si el índice está ausente, tiene otra
unicidad, es sparse o filtrado. No depende del nombre del índice. No muestra filtros,
nombres recibidos del servidor, documentos ni credenciales, ni omite validaciones.

Se reprodujo localmente una diferencia concreta de 0015: `preparar_aportes`, en su
ruta PyMongo, añade `jornada_cuadrilla_id` y sus metadatos, pero no crea su índice.
El estado Django sí lo declara implícitamente porque es un ForeignKey con
`db_index=True`. Si el diagnóstico real confirma que falta solo
`administracion_registrocosecha: (jornada_cuadrilla_id, 1)`, la corrección propuesta
es crear únicamente ese índice no único y completo en agrokodit_ensayo, previa
autorización y comprobación de identidad/destino/permisos. No es el índice único del
UUID ni requiere cambiar datos, borrar o recrear la colección, repetir 0015 o editar
su historial. Si aparece otro índice o una definición distinta, revisar ese resultado
antes de proponer una operación. La revisión nunca corrige índices automáticamente.

### Crear exclusivamente el índice de jornada autorizado

Ya está preparado este modo específico para la corrección autorizada. Ejecutarlo
desde la misma terminal PowerShell donde están configuradas las variables del ensayo:

```powershell
.\.venv\Scripts\python.exe -B probar_migraciones_atlas.py --crear-indice-jornada
```

**Este comando escribe solo el índice en agrokodit_ensayo.** Verifica el mismo cliente
de Django, destino e identidad y exige privilegios exclusivos sobre esa base. Captura
en memoria todos los documentos, metadatos, contadores e índices anteriores. Valida
que el único cambio necesario sea el índice autorizado, sin omitir otros controles;
revalida permisos y ausencia de cambios concurrentes justo antes de crearlo.

Crea únicamente `{jornada_cuadrilla_id: 1}` en `administracion_registrocosecha`, con nombre
`registrocosecha_jornada_cuadrilla_idx`, `unique=False` y `sparse=False`, sin filtro parcial.
No escribe documentos ni metadatos de `__schema__`, no ejecuta 0017 ni datos ficticios,
y no elimina ni reemplaza ningún índice. Si existe una definición incompatible o el
nombre pertenece a otro índice, se detiene. Si ya existe un índice completo equivalente,
aunque tenga otro nombre, verifica el estado y termina sin escribir.

Después compara exactamente todos los documentos e índices anteriores y permite una
sola adición: ese índice. También repite la validación del estado posterior a 0016.
El asistente solo ejecutó pruebas locales; este comando no se ejecutó contra Atlas.
No registrar datos ni mantener otro proceso de escritura en agrokodit_ensayo durante
la comprobación, porque cualquier cambio concurrente provoca la detención.

Si termina correctamente, ejecutar por separado esta revisión **de solo lectura**:

```powershell
.\.venv\Scripts\python.exe -B probar_migraciones_atlas.py --revisar-0017
```

Si aparece un error, conservar su fase y detenerse: la creación del índice podría
haber terminado aunque falle una comprobación posterior. No borrar, reemplazar ni
aplicar migraciones para resolverlo. 0017 permanece pendiente y requiere su propia
autorización; ninguno de los dos comandos anteriores la ejecuta.

**Después de revisar el resultado y autorizar el ensayo real**, este comando escribe
exclusivamente en agrokodit_ensayo:

```powershell
.\.venv\Scripts\python.exe -B probar_migraciones_atlas.py --solo-0017
```

Revalida permisos antes de cada fase de escritura. Aplica solo las operaciones de
0017; no ejecuta 0011–0016 ni inventa historial. Crea la colección de asignaciones y
verifica que `cuadrilla_id` tenga índice único completo y `jefe_id` uno no único.
Compara todos los documentos e índices anteriores tras la operación.

Luego crea cuentas con contraseña inutilizable, un predio, huerto, cuartel, tres
trabajadores y tres cuadrillas **nuevos y ficticios**. Un jefe recibe dos cuadrillas
y otro la tercera. Comprueba rechazo físico de una segunda asignación para la misma
cuadrilla, acceso propio y rechazo de consulta ajena, y la edición administrativa
de una asignación nueva (cambiar, quitar y restaurar). Registra una entrega ficticia
para comprobar también el panel. No abre sesiones persistentes ni un servidor web.

Al terminar compara otra vez documentos, UUID, QR, tarifas, trazas e índices previos.
Solo admite altas ficticias y el avance de los contadores correspondientes. Los datos
nuevos quedan para inspección. Si falla, detenerse y conservar la fase y el diagnóstico:
Djongo no garantiza rollback; no repetir el comando ni borrar para forzarlo.
El ensayo remoto sigue pendiente hasta ejecutarlo con autorización.

Pruebas locales, sin red ni configuración principal:

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests_ejecutor_migraciones tests_integracion_0016
.\.venv\Scripts\python.exe -B herramientas/locales/previsualizar_planillera.py --test
```

Al terminar de usar la terminal, cerrarla o retirar el secreto de su entorno:

```powershell
Remove-Item Env:AGROKODIT_ENSAYO_PASSWORD
```

## Flujo inicial histórico: solo para una base de ensayo vacía

Ejecutar únicamente después de revisar el alcance y con las variables
`AGROKODIT_ENSAYO_*` descritas arriba configuradas en la misma terminal PowerShell.
El ejecutor no importa la configuración ni credenciales principales.

```powershell
.\.venv\Scripts\python.exe -B probar_migraciones_atlas.py --ejecutar
```

El programa exige Django 3.1.12, Djongo 1.3.7, el Python de `.venv`, un usuario
exclusivo del ensayo y el destino `agrokodit_ensayo`. Verifica los privilegios
efectivos del cliente de Django antes de escribir y antes de las migraciones nuevas.
No consulta ni escribe en `agrokodit_db`.

Se requiere que **no haya documentos previos en ninguna colección de pruebas**,
incluido el historial de migraciones. Una colección vacía creada desde Atlas es válida.
Este requisito evita alterar datos ajenos y ejecutar migraciones antiguas sobre
contenido ya existente. Si la base tiene contenido, detenerse y revisar: no limpiarla
ni borrar colecciones para forzar la ejecución.

El flujo prepara el esquema hasta 0010, crea usuarios con contraseñas inutilizables,
terrenos y dos entregas ficticias. Después aplica 0011 y 0012 y verifica:

- UUID diferentes y conservación de cantidad, fecha y relaciones antiguas.
- Unidad y tarifa desconocidas en `NULL`.
- Índice único completo y rechazo físico al intentar repetir un UUID.
- Registro nuevo mediante el servicio de planillera, tarifa histórica y reintento sin duplicado.

No usa `--fake`, no cambia las migraciones, no borra bases ni colecciones y no
realiza limpieza automática. El esquema equivalente a 0010 se prepara con PyMongo
solo tras comprobar que la base está vacía; no se repiten migraciones históricas
ni se inventa su historial.
El rechazo esperado de un UUID duplicado forma parte de la prueba. Cualquier otro
error detiene inmediatamente el flujo, conservando el estado para investigarlo.
No se garantiza rollback en Djongo. No ejecutar simultáneamente el panel ni otros
procesos de escritura contra esta base durante el ensayo.

Al terminar, los datos ficticios permanecen para inspección. Una segunda ejecución
será rechazada al encontrar documentos previos. Si una fase falla, compartir solo
su nombre y los tipos de error mostrados; nunca URI, contraseña ni documentos.

Las pruebas de seguridad del ejecutor se pueden repetir **sin conexión**:

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests_ejecutor_migraciones
```

Estas pruebas usan simulaciones con red y DNS bloqueados. No ejecutan el flujo real
ni demuestran aún compatibilidad de las migraciones con MongoDB remoto.
