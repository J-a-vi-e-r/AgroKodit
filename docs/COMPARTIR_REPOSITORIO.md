# Primera entrega de AgroKODIT

**Actualización del 4 de diciembre de 2026:** el propietario autorizó publicar esta entrega estable en el repositorio **público** [J-a-vi-e-r/AgroKodit](https://github.com/J-a-vi-e-r/AgroKodit). La condición inicial de privacidad quedó sustituida por esa decisión. Se conservan todas las exclusiones de datos, configuración y trabajo candidato. La preparación local descrita abajo es el antecedente de esta publicación.

Alcance: fuentes de la aplicación habitual para colaborar en el informe y PPT. No publicar una web ni conectar al compañero a la base real. La candidata, prototipos, datos y evidencias permanecen locales.

## Preparación local

1. Comprobar Git antes de inicializar; en esta copia no había `.git`, archivos rastreados ni historial. Crear solo el repositorio local `main`, sin remoto, commit o push en esta etapa.
2. Revisar `.gitignore`: settings/datos privados, .venv, bases, referencias JSON, sesiones, logs, respaldos, candidatas, prototipos, artefactos y capturas quedan excluidos. No se borra nada.
3. Conservar migraciones habituales 0001–0020, fuentes, pruebas, requirements, iconos/JS/CSS y licencias. Los documentos internos de diagnóstico y producción quedan locales; las guías generales permanecen compartibles.
4. Revisar la lista exacta de archivos elegibles y buscar secretos, coincidencias con las credenciales locales y archivos binarios inesperados, sin imprimir valores. Guardar inventario/huellas/resultados solo en `artefactos/entrega_github/`, ignorado por Git.
5. Exportar esa lista a una carpeta temporal nueva, sin settings/datos locales. Ejecutar allí comprobaciones SQLite, sin red ni cambios en el servidor habitual. No integrar la candidata.

Los ejemplos de configuración no son copias de las credenciales. Una demostración usa claves y cuentas ficticias explícitas; no confundir esos ejemplos con credenciales reales. No se considera suficiente buscar solo la palabra «password»: deben revisarse también archivos elegibles, exclusiones y el índice.

## Destino y publicación autorizados

1. Destino autorizado: `https://github.com/J-a-vi-e-r/AgroKodit.git`. Comprobar que siga vacío antes del primer envío; no sobrescribir trabajo remoto existente.
2. La visibilidad pública fue elegida expresamente por el propietario. No activar Pages ni despliegues. Se comparte código, no se publica un servidor Django.
3. Revisar localmente `git status --short --untracked-files=all` y `git add --dry-run .`. Comprobar que los archivos excluidos no aparecen. Un escaneo local reduce riesgos, pero no garantiza detectar cualquier secreto futuro.
4. Con la revisión aprobada: crear el primer commit en `main`, mensaje `Versión inicial de AgroKODIT`, comprobar la entrega staged y añadir el remoto correcto sin sustituir otro diferente. No utilizar force; verificar después que `main` local y remoto coinciden.
5. No incluir tokens en la URL de `origin`; autenticar con el mecanismo habitual de GitHub. El propietario ya autorizó el envío inicial; las verificaciones previas siguen siendo obligatorias.

No usar `git add -f`, `git reset --hard`, `git clean`, `push --force` ni borrar historial para resolver una alerta. Si se detecta un secreto después de versionarlo, detener el envío y revisar tanto su revocación como el historial afectado.

## Invitar al compañero

Para conceder colaboración con escritura: **Settings → Collaborators → Add people**. Buscar su usuario GitHub y enviar la invitación; debe aceptarla. No necesita tu contraseña, token ni credenciales de MongoDB. Al ser público, cualquiera puede leer la entrega sin invitación.

En repositorios de una cuenta personal, un colaborador privado recibe lectura/escritura; no es propietario. Es suficiente para subir documentos o proponer cambios. Trabajar en una rama y abrir pull request ayuda a revisar el trabajo antes de mezclarlo. Si necesitas permiso estrictamente de solo lectura, revisar la opción de una organización con rol **Read** en vez de asumir que existe ese selector en un repositorio personal.

Fuentes oficiales: [crear repositorio](https://docs.github.com/en/repositories/creating-and-managing-repositories/creating-a-new-repository), [invitar colaborador](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/repository-access-and-collaboration/inviting-collaborators-to-a-personal-repository), [permisos personales](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/repository-access-and-collaboration/permission-levels-for-a-personal-account-repository).

## Límites

Las instrucciones de producción y las auditorías privadas no se comparten en esta primera entrega. No se proporciona respaldo de MongoDB ni una base SQLite existente. La demostración reconstruye únicamente datos ficticios en memoria; no prepara ni altera Atlas. Las mejoras candidatas y 0021 requieren su propia revisión antes de integrarse.

## Resultado local — 4 de diciembre de 2026

- Git local inicializado en `main`; sin índice preparado, commits, objetos históricos ni remoto. No se sobrescribió un repositorio existente.
- Lista elegible: **258 archivos**, aproximadamente **3,14 MB**, con las **20 migraciones habituales**. El inventario exacto y SHA-256 de cada archivo están en `artefactos/entrega_github/revision.json`, que queda fuera de Git.
- Escaneo de todos los textos elegibles, incluido UTF-16, con comparación contra los secretos locales y búsqueda de tokens/URI. Ninguna coincidencia real pendiente. Los RUT/cuentas de pruebas son fixtures ficticias; los dos iconos PWA son los únicos binarios incluidos. No se entregan capturas ni exportaciones de usuarios.
- `git check-ignore -v` confirmó las exclusiones y `git add --dry-run .` enumeró los 258 archivos sin añadirlos al índice.
- Copia limpia temporal: sin settings/datos privados, candidata, prototipos, .venv o base SQLite existente. Pasaron configuración incompleta rechazada, ejemplos con valores ficticios y banderas apagadas, `demostrar_registro --comprobar`, previsualización de cinco roles con `--check` y **62 pruebas SQLite de Historial/Temporero**. Las conexiones de red y MongoDB estuvieron bloqueadas. No se abrió un servidor.
- Desde esa misma copia pasaron `node administracion/tests_qr.js` (generación/decodificación y 9 casos del lector), `node pruebas/tests_sesion_interfaz.cjs` (17 casos) y `node pruebas/tests_preparacion_pwa.js`.
- En la exportación limpia, Django Client autenticó exclusivamente cuentas ficticias SQLite: los cinco paneles de Administrador, RR. HH., Jefe, Planillera y Temporero respondieron 200, con red bloqueada y sin importar los settings/datos habituales.
- `python -m pip check`: sin conflictos en el entorno existente; las siete versiones instaladas coinciden con requirements. No se ejecutó una instalación nueva desde Internet ni se actualizaron dependencias.
- Auditor local: cuatro casos ficticios aprobaron exclusiones, detección de credencial en UTF-16, token y recuperación sin divulgar valores.

Estos resultados corresponden a la preparación inicial. Para la publicación se añade `INICIO_RAPIDO.md` y se revisa nuevamente la lista exacta y sus secretos. La autorización del commit/push no incluye acceder a Atlas. Revisar nuevamente si se añaden archivos, documentos o capturas en cualquier entrega posterior.

La guía rápida se comprobó además en una exportación limpia con una **.venv nueva de Python 3.11.9**: instalación desde `requirements.txt` y `pip check` correctos; demostración con red externa bloqueada, login HTTP 200 y cinco cuentas ficticias impresas. Se ensayaron clone/pull lineal en repositorios Git locales desechables y la extracción ZIP mediante PowerShell. Se cerró únicamente el servidor de ese ensayo. La salida redirigida requirió modo sin búfer para observar el arranque; no se modificó la aplicación. Las suites previas se conservan como evidencia porque no cambió su código.
