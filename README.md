# AgroKODIT

[Acceder a la aplicación publicada](https://agrokodit.onrender.com/)

AgroKODIT organiza el trabajo de cosecha cuando varias cuadrillas operan a la vez y la conectividad en terreno es irregular. Permite identificar a cada trabajador, registrar su producción y revisar cómo se obtuvieron las ganancias de la jornada.

Esta aplicación académica utiliza exclusivamente datos ficticios. El acceso requiere una cuenta autorizada. Cuando el registro está disponible, exige una invitación válida.

## Trabajo por rol

| Rol | Responsabilidades |
|---|---|
| Administración | Gestiona predios, huertos, cuarteles, personal, tarifas y cuadrillas. Consulta estadísticas, actividad y reportes. |
| Recursos Humanos | Gestiona personal, invitaciones y asignaciones dentro de su autorización. |
| Jefe de cuadrilla | Revisa producción, toma asistencia y registra observaciones de sus cuadrillas. |
| Planillera/o | Identifica por QR o búsqueda, registra entregas y bines, sincroniza pendientes y confirma el cierre. Consulta sus registros operativos. |
| Temporero/a | Consulta su QR, historial de producción y ganancias personales. |

La producción se distingue por unidad. El sistema conserva tarifas históricas y separa ganancias individuales y repartos colectivos. Las ganancias calculadas no acreditan pago. Los reportes PDF y otras opciones dependen de la configuración.

## Arquitectura

Django 5.2 procesa permisos y operaciones con el backend oficial de MongoDB. Las plantillas, Bootstrap y JavaScript forman la interfaz. La PWA usa un service worker e IndexedDB para conservar entregas pendientes de sincronización. ReportLab genera los PDF bajo demanda.

| Ruta | Contenido |
|---|---|
| `agrokodit/` | Configuración, rutas y entradas WSGI y ASGI |
| `administracion/` | Modelos, servicios, vistas, plantillas, recursos, migraciones y pruebas funcionales |
| `pruebas/` | Configuración de pruebas y comprobaciones de integración |
| `docs/` | Instalación y despliegue |

## Ejecución local

Consulta primero la [guía de instalación](docs/INSTALACION.md) para preparar Python, la clave local, la réplica MongoDB y la primera cuenta. Con el entorno virtual activo, desde la raíz del proyecto ejecuta:

```sh
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Abre http://127.0.0.1:8000/. Para ejecutar las pruebas con la réplica local disponible y Node.js instalado:

```sh
python -m pip install -r requirements-pruebas.txt
python manage.py test administracion.tests pruebas --noinput
node pruebas/recursos.cjs
```

La [guía de despliegue](docs/DESPLIEGUE.md) describe la configuración HTTPS, la activación de módulos y las comprobaciones posteriores.
