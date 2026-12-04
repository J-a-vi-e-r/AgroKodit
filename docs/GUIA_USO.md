# Guía de uso de AgroKODIT

Guía basada en las rutas, permisos, servicios y pantallas del código actual. No se consultó MongoDB Atlas ni se verificó qué migraciones o funciones están activadas en un servidor concreto. Una función preparada en el código no se considera automáticamente disponible en producción.

## 1. Acceso y navegación

1. Abre la dirección de AgroKODIT indicada por la administración. En desarrollo local suele ser `http://127.0.0.1:8000/`.
2. En el login, completa los datos de acceso de tu cuenta y pulsa **Ingresar al Sistema**. El icono del ojo permite mostrar u ocultar la contraseña.
3. Puedes marcar **Mantener mi sesión iniciada (24 horas)**. Para Planillera/o también autoriza preparar la jornada offline después de autenticar la cuenta. No permite iniciar sesión por primera vez sin internet ni amplía indefinidamente una autorización vencida.
4. El sistema dirige al panel correspondiente al rol. Escribir otra dirección no concede permisos adicionales.
5. Utiliza el botón de tema para cambiar entre claro y oscuro. Para salir, usa **Cerrar sesión** o **Salir**, según el panel.

| Rol | Acceso principal |
| --- | --- |
| Administrador | Panel principal `/` y menú de administración. |
| Recursos Humanos | `/recursos-humanos/`. |
| Jefe/a de Cuadrilla | `/jefe-cuadrilla/`. |
| Planillera/o | `/planillera/`, secciones **Entregas** y **Bines**. |
| Temporero/a | `/`, sección **Mi jornada**, y **Mi QR** en `/mi-qr/`. |

En computador, el administrador utiliza la barra lateral; en celular, el menú hamburguesa. Planillera/o y Temporero/a tienen accesos inferiores en celular y secciones en la navbar de escritorio.

La recuperación de contraseña del login muestra **Próximamente Disponible**: todavía no es un proceso de recuperación por correo operativo. Si no puedes entrar, contacta al administrador.

## 2. Administrador

### Qué puede hacer

- Crear y gestionar predios, huertos y cuarteles.
- Configurar la unidad, tarifa y estado de cosecha de los huertos.
- Gestionar personal, incluidas las cuentas de Recursos Humanos.
- Crear y editar cuadrillas, asignando cuartel, modalidad de pago, planillera, integrantes y jefe cuando esa asignación esté habilitada.

### Preparar la estructura de trabajo

1. En **Gestión de Predios**, pulsa **Nuevo Predio**, completa nombre y ubicación y guarda.
2. En **Gestión de Huertos**, crea un huerto asociado al predio. Revisa su estado, unidad y tarifa.
3. En **Gestión de Cuarteles**, crea el cuartel, selecciona su huerto e indica las hectáreas.
4. Para revisar o modificar un elemento, utiliza **Ver Detalles** y **Opciones** en su tarjeta.
5. En el **Panel Principal**, utiliza **Cambiar Tarifa** en la tarjeta del huerto para actualizar su configuración. Las tarifas de las entregas ya registradas se conservan.

### Gestionar personal y cuadrillas

1. En **Personal y Trabajadores**, utiliza **Nuevo Trabajador** para crear una cuenta y su perfil. Para una cuenta de RR. HH., elige **Recursos Humanos**.
2. Asigna el cuartel correspondiente a los temporeros que integrarán una cuadrilla.
3. Abre **Gestión de Cuadrillas** y completa **Nueva Cuadrilla**: nombre, cuartel, modalidad, planillera, jefe si está disponible e integrantes.
4. Pulsa **Crear cuadrilla**. Para incorporar trabajadores, deben estar activos, en el mismo cuartel y sin otra cuadrilla.
5. Para cambiar una existente, pulsa **Editar** en su tarjeta. Se abre un modal; **Guardar cambios** actualiza esa tarjeta sin convertir el formulario de creación en uno de edición.

Una cuadrilla admite como máximo un jefe responsable; un jefe puede supervisar varias. La planillera también puede tener varias cuadrillas. La asignación de jefes depende de que 0017 y su estructura estén disponibles; si aparece el aviso correspondiente, debe revisarlo quien administra el despliegue.

### Restricciones y pendientes

- Una cuadrilla con **pago individual** puede pertenecer a huertos de cualquiera de las unidades disponibles. **Colectivo por bin** requiere un huerto configurado por BIN.
- Si hoy ya existe actividad, cambiar el cuartel o la modalidad puede bloquearse para conservar la jornada. Los cambios no deben reinterpretar pagos anteriores.
- La eliminación de predios, huertos o cuarteles se bloquea si hay elementos asociados, cosechas o trazabilidad que deban conservarse. No se debe intentar forzarla.
- La gestión habitual de trabajadores utiliza desactivación, no borrado del historial. Los registros históricos también tienen restricciones en Django Admin.
- El formulario habitual no sirve para otorgar privilegios administrativos a una cuenta.
- El panel principal muestra huertos y su configuración; todavía no es un panel de gráficos administrativos con estadísticas y filtros avanzados.
- Los reportes PDF de jornada están preparados, pero requieren la validación y activación descritas al final de esta guía.

## 3. Recursos Humanos

### Qué puede hacer

Consultar y gestionar cuentas de Temporero/a, Planillera/o y Jefe/a de Cuadrilla; registrar personal, asignar cuarteles, desactivar o reactivar cuentas y consultar sus QR.

### Registrar y asignar personal

1. Entra en **Recursos Humanos**.
2. Pulsa **Nuevo Trabajador** y completa RUT, nombre, apellido, cargo y contraseña inicial, respetando las validaciones del formulario. No se muestran ejemplos de contraseñas en esta guía.
3. La asignación inicial es opcional. Si corresponde, selecciona predio, huerto y cuartel y pulsa **Guardar Trabajador**.
4. En la tarjeta, abre **Opciones** para cambiar el cargo o cuartel y pulsa **Guardar Cambios**.
5. Utiliza **Ver Detalles** para consultar el perfil y **Ver e imprimir QR** para abrir la tarjeta y su botón **Imprimir QR**.

Si un trabajador ya pertenece a una cuadrilla, el administrador debe retirarlo o reorganizarla antes de trasladarlo a un cuartel incompatible. Si una planillera o jefe tiene cuadrillas asignadas, cambiar su cargo requiere resolver esas asignaciones primero.

### Desactivar y reactivar

1. En **Estado**, selecciona **Todos**, **Activos** o **Inactivos** y pulsa **Filtrar**.
2. Abre **Opciones** en la tarjeta y pulsa **Desactivar** o **Reactivar**.
3. Comprueba el estado de la cuenta. Se conservan sus cosechas, ganancias, QR, asignaciones e historial.
4. Si la persona regresa, busca su cuenta inactiva y reactívala; no vuelvas a registrarla con el mismo RUT.

Las tarjetas de planilleras y jefes muestran sus cuadrillas y cuarteles asignados, no una única ubicación supuesta.

### Restricciones y pendientes

- RR. HH. no administra cuentas de RR. HH., cuentas administrativas ni privilegios: eso corresponde al administrador.
- No crea ni edita cuadrillas desde este panel, no modifica cosechas y no altera tarifas históricas ni repartos.
- No puede cambiar su propio cargo ni desactivar su propia cuenta desde la gestión de personal.
- La edición actual se centra en cargo y cuartel; no es un editor completo de todos los datos de la cuenta.
- Las invitaciones y el autorregistro de temporeros están preparados, pero desactivados por defecto y pendientes de su activación verificada. El alta directa se conserva. Las temporadas y los informes laborales descargables siguen pendientes.

## 4. Jefe/a de Cuadrilla

### Qué puede hacer

Consultar sus cuadrillas, integrantes actuales, producción diaria y semanal, entregas individuales o aportes colectivos y bines completados. Es un panel de consulta.

### Consultar producción

1. Entra en **Mis Cuadrillas**.
2. Selecciona una **Cuadrilla**, elige una **Fecha de consulta** de hoy o anterior y pulsa **Consultar**.
3. En **Resumen**, revisa la producción del día elegido y la de la semana desde el lunes hasta esa fecha. Las cantidades se separan por unidad.
4. En **Integrantes**, consulta quiénes pertenecen actualmente a la cuadrilla.
5. En **Registros**, revisa **Entregas de la semana** y **Bines completados de la semana**. Utiliza **Anterior** y **Siguiente** si hay varias páginas.

### Restricciones y pendientes

- Solo puede consultar cuadrillas que el administrador le haya asignado. Si no aparecen, debe solicitar la asignación.
- No registra ni modifica cosechas, bines, pagos o integrantes; tampoco cierra jornadas ni obtiene permisos administrativos por ser jefe.
- Una entrega individual medida en BIN no es automáticamente un bin completado por cuadrilla: son registros distintos y se muestran por separado.
- Las entregas antiguas sin vínculo con una jornada de cuadrilla no se atribuyen usando las asignaciones actuales. Eso limita la consulta de ciertos datos históricos.
- Este panel no tiene gestión de asistencia ni exportación propia de informes. La falta de cosechas en una fecha no confirma una ausencia.

## 5. Planillera/o

### Qué puede hacer

Identificar trabajadores autorizados, registrar entregas, consultar el resumen de sus cuadrillas, registrar bines completados y confirmar el cierre actual por cuadrilla y día. También dispone de registro offline limitado a una entrega de 1 CAPACHO, individual o como aporte colectivo.

### Preparar la jornada

1. Inicia sesión con internet. Para trabajar offline, marca **Mantener mi sesión iniciada (24 horas)** en el login.
2. Espera el estado **Jornada lista** antes de salir de cobertura. La preparación reúne las asignaciones autorizadas; no supone que trabajas con una sola cuadrilla.
3. La aplicación comprueba automáticamente los datos al abrirse, recuperar conexión o volver a utilizarse; evita repetir descargas cuando no hay cambios. Puede aplazar la actualización mientras registras una entrega.
4. Si hay un problema, utiliza el menú de opciones: **Recuperación y ayuda → Actualizar datos**. Es una acción de recuperación, no un paso obligatorio para cada entrega.

Para usar la cámara o instalar la PWA desde un celular se necesita una dirección segura compatible con el navegador, normalmente HTTPS. El `localhost` de un computador no es una dirección para acceder a él desde otro dispositivo.

### Registrar una entrega con QR

1. En **Entregas**, pulsa **Escanear QR** y concede permiso de cámara.
2. Apunta al QR permanente del trabajador. Al detectar un identificador válido, se libera la cámara antes de consultar y aparece **Identificando trabajador...**.
3. Revisa el nombre y, si hace falta, **Ver asignación**. Un QR no concede autorización por sí solo.
4. Para CAPACHO, la cantidad queda fija en 1. Si es un aporte colectivo, la acción principal es **Registrar 1 capacho**. Para kilos, cajas y bines individuales, introduce una cantidad válida en la unidad indicada.
5. Confirma la entrega. Con conexión se intenta guardar en Django y se espera su confirmación; después queda listo el siguiente escaneo, sin recargar toda la página.
6. Si la identificación falla o elegiste a otra persona, vuelve a escanear o utiliza **Cancelar y volver a escanear** cuando esté disponible.

La protección habitual es de 60 segundos entre entregas del mismo trabajador, salvo configuración distinta del servidor. La cuenta regresiva corresponde al seleccionado; otro trabajador puede registrarse inmediatamente. El bloqueo de doble clic y la identificación única de cada entrega son protecciones independientes. Reintentar la misma operación no debe crear otra cosecha.

### Buscar manualmente

1. Abre **Buscar trabajador** e introduce nombre o RUT; el RUT se formatea automáticamente.
2. Pulsa **Buscar**. Si coinciden varios nombres autorizados, elige el correcto usando nombre, cuadrilla y cuartel. El RUT busca una coincidencia exacta.
3. Revisa la asignación y registra igual que en el flujo QR. También existe **Seleccionar de la lista** como alternativa.

Con internet se comprueba el permiso vigente. Sin internet solo se busca en el catálogo autorizado y vigente descargado. No encontrar a alguien offline no demuestra que no esté registrado en la empresa. Si cambió de cuadrilla o cuartel, recupera conexión y actualiza los datos antes de insistir.

Un integrante de cuadrilla debe pertenecer a una asignada a esta planillera y tener una ubicación coherente. Un trabajador sin cuadrilla necesita un cuartel autorizado para ella. Conocer un nombre o RUT no permite saltarse estas reglas.

### Trabajar sin conexión y sincronizar

1. Mantén el mismo dispositivo, navegador y dirección donde preparaste la jornada.
2. Registra únicamente entregas de **1 CAPACHO**, mediante QR o búsqueda local. Kilos, cajas y bines no tienen registro offline en esta etapa.
3. El aviso amarillo indica que la entrega se guardó localmente, no que ya esté confirmada en el servidor. Abre la tarjeta **Entregas pendientes** para ver su contador y detalle.
4. Al recuperar internet, la sincronización se intenta automáticamente cuando corresponde. **Opciones de jornada → Datos y pendientes → Sincronizar pendientes** permite solicitarla manualmente.
5. Si la sesión venció, vuelve al login con la misma cuenta. Los pendientes se conservan; el servidor vuelve a comprobar permisos, asignaciones, cantidades e intervalos.
6. Si hay conflicto de asignación, tarifa o jornada, conserva el pendiente y solicita revisión. No lo recrees como una entrega distinta ni borres el almacenamiento del navegador.

La autorización offline tiene una vigencia limitada y puede necesitar renovación con internet. El vencimiento no elimina las entregas pendientes. Un pendiente local se retira únicamente tras confirmar su entrega. **Guardar respaldo** permite guardar una copia local para recuperación; no es un envío automático al administrador. La información de soporte está en **Recuperación y ayuda → Revisar un problema**.

### Bines, pagos y cierre actual

1. Abre **Bines** y selecciona la cuadrilla. Solo aparecen las asignadas a tu cuenta.
2. Revisa cuartel, modalidad, entregas, trabajadores con entregas, bines del día y pendientes de tu cuenta en este dispositivo.
3. Pulsa **+1 bin** por cada bin completado de la cuadrilla. Esta acción requiere conexión y es independiente del aporte individual de capachos.
4. Consulta **Trabajadores y ganancias**, **Entregas de hoy** y **Bines de hoy** para revisar el detalle sin mezclar unidades.
5. Antes de cerrar, sincroniza y verifica los pendientes de todos los dispositivos usados. El contador local no permite conocer los pendientes de otros celulares.
6. Con el cierre actual, abre **Cerrar jornada**, marca la confirmación y pulsa **Confirmar cierre de jornada**. El servicio exige una jornada con bines y, si es colectiva, aportes. El cierre impide añadir nuevas entregas y bines a esa jornada de cuadrilla.

| Modalidad | Cómo se interpreta la producción |
| --- | --- |
| Individual por entregas | Cada trabajador gana según cantidad y tarifa histórica de sus entregas. Los bines completados de cuadrilla son producción, sin un segundo pago. |
| Colectivo por bin | Los capachos son aportes, sin pago individual adicional. El valor de los bines registrados se distribuye proporcionalmente a los capachos de cada trabajador de esa jornada. Antes del cierre, el reparto es provisional. |

**Restricciones y pendientes:** no puede administrar personal, alterar tarifas históricas ni registrar para trabajadores ajenos. No hay registro offline de bines completados ni cierre offline. El nuevo botón **Finalizar jornada** con reporte PDF depende de una activación separada; no debe confundirse con el cierre actual ni presentarse como disponible de forma general.

## 6. Temporero/a

### Qué puede hacer

Consultar su producción y ganancias de hoy y de esta semana, su ubicación y tarifa actual, y mostrar su propio QR permanente para que lo escanee la planillera.

### Revisar la jornada y mostrar el QR

1. Entra en **Mi jornada**.
2. Revisa las cuatro tarjetas: **Producción de hoy**, **Ganancia confirmada hoy**, **Producción semanal** y **Ganancia confirmada semanal**.
3. Comprueba cada unidad por separado: 1 bin y 2 capachos no equivalen a 3 unidades de una misma producción.
4. Si aparece **Pendiente de cierre**, ese reparto colectivo todavía no se incluye en las ganancias confirmadas. Los importes históricos desconocidos tampoco se inventan.
5. Abre **Ubicación y tarifa actual** para consultar la asignación. La tarifa actual es informativa y no reemplaza la aplicada a entregas anteriores.
6. Pulsa **Mi QR**, segundo acceso de la barra inferior en celular o sección de la navbar en computador, y muestra el código a la planillera desde otro dispositivo.

El QR conserva el mismo identificador aunque cambien las asignaciones. No contiene RUT, nombre o tarifa y no permite iniciar sesión. Después de abrirlo con una sesión válida, puede estar disponible offline hasta el vencimiento autorizado; no implica tener el panel de ganancias completo disponible sin conexión. Cerrar sesión retira la copia local del QR.

### Restricciones y pendientes

- Solo consulta su información: no registra sus propias cosechas ni modifica asignaciones, tarifas o pagos.
- **Ganancia confirmada** representa el cálculo de las entregas y repartos confirmados; no constituye un comprobante de transferencia o pago bancario.
- Las únicas secciones principales actuales son **Mi jornada** y **Mi QR**. No existe todavía un historial completo por temporadas, calendario de producción/asistencia ni informe personal descargable.
- Un día sin cosechas no demuestra una ausencia. La asistencia confirmada y la separación de temporadas requieren desarrollo adicional.
- No hay todavía registro público por invitación ni edición de contacto de emergencia por el trabajador.

## 7. Funciones preparadas o pendientes

| Función | Situación en el código revisado |
| --- | --- |
| Nuevo cierre y PDF con `ReporteJornada` | Existen modelo, migración 0018, servicios, vistas y controles. La función está desactivada por defecto mediante `COSECHA_REPORTES_ACTIVOS`; requiere verificar esquema, índices, ensayo y activación autorizada. No se comprobó su estado en Atlas. |
| Consulta de PDF por administrador y planillera responsable | Preparada dentro de la función anterior. No se presenta como un reporte ya disponible en el funcionamiento habitual. Consultar un PDF preliminar no debe cerrar una jornada. |
| Recuperación de contraseña desde el login | La interfaz indica que está pendiente; no documentar un envío de correo operativo. |
| Gráficos administrativos y filtros estadísticos avanzados | Pendientes; no confundir las tarjetas actuales de huertos con ese panel. |
| Temporadas, calendario, asistencia e informes laborales | Pendientes. Los registros de cosecha existentes no equivalen a asistencia confirmada. |
| Invitaciones de un solo uso y registro público | Propuesta futura; sigue utilizándose el alta directa por administración/RR. HH. |
| Offline de otras unidades, bines completados y cierre | No incluido en el alcance offline actual de 1 CAPACHO por entrega. |

El cierre actual pide revisar y sincronizar antes de confirmar, pero no debe describirse como una garantía global de que todos los celulares estén al día. El flujo de cierre con reporte añade comprobaciones del dispositivo y revisión explícita de otros equipos; aun así, el servidor no puede inspeccionar pendientes que nunca se han enviado desde otro dispositivo.

## 8. Recorrido sugerido para la presentación

Preparar previamente un entorno de demostración con datos ficticios y cuentas de los cinco roles, sin mostrar credenciales ni realizar pruebas sobre datos reales. Revisar de antemano permisos, asignaciones, conexión y cámara.

Para el recorrido QR/offline, preparar al menos dos trabajadores autorizados con pago individual por CAPACHO o aportes colectivos de capachos. Las otras unidades pueden mostrarse con conexión.

1. **Administrador:** mostrar predio, huerto, tarifa y cuartel; abrir la gestión de una cuadrilla para explicar planillera, jefe, integrantes y modalidad. Cancelar la edición si no se necesita guardar cambios.
2. **RR. HH.:** consultar personal y filtros de activos/inactivos, mostrar asignaciones y el QR imprimible. Explicar que desactivar conserva el historial. Si se demuestra la acción, usar una cuenta ficticia y reactivarla después.
3. **Temporero/a:** abrir **Mi jornada** y **Mi QR**. Mostrar que el QR identifica al trabajador sin ser una contraseña.
4. **Planillera/o:** con la jornada preparada, escanear ese QR, revisar el nombre y registrar 1 capacho ficticio. Mostrar la confirmación y la cámara lista para el siguiente trabajador. Explicar la espera para el mismo trabajador sin intentar forzarla.
5. **Offline:** usar otro trabajador autorizado o esperar a que termine la cuenta regresiva del mismo; quitar internet, registrar 1 capacho ficticio y mostrar el pendiente. Recuperar conexión y comprobar su confirmación y el contador, sin crear otra entrega para reintentar.
6. **Cuadrilla:** mostrar **Bines**, registrar un bin ficticio si corresponde al caso y explicar la diferencia entre pago individual y reparto colectivo. Solo cerrar al final de todas las pruebas y después de revisar los dispositivos; no cerrar por consultar el resumen.
7. **Jefe/a de Cuadrilla:** consultar esa cuadrilla, fecha, integrantes y registros diarios/semanales. Terminar mostrando la actualización del resumen del temporero con conexión.
8. **Pendientes del proyecto:** explicar brevemente los gráficos, temporadas, asistencia y recuperación de contraseña. El PDF y el nuevo cierre solo se demuestran si previamente se validaron y activaron en el entorno de demostración; en otro caso se presentan como preparados y pendientes.

Para la estructura técnica y ubicación de las herramientas, consultar [ESTRUCTURA_PROYECTO.md](ESTRUCTURA_PROYECTO.md). Para el alcance del nuevo cierre y su activación pendiente, consultar [REPORTES_0018.md](REPORTES_0018.md).
