# Inicio rápido de AgroKODIT · Windows y PowerShell

Para explorar las pantallas y preparar el informe o PPT se utiliza una demostración con datos ficticios. **No necesitas credenciales de Atlas ni archivos privados del autor.**

Requisito: Python **3.11** disponible mediante `python`. Git solo es necesario para la alternativa de clonación. Abre PowerShell en la carpeta donde quieras guardar el proyecto.

## 1. Descargar: elige una alternativa

**A. Clonar con Git**

```powershell
git clone https://github.com/J-a-vi-e-r/AgroKodit.git
cd AgroKodit
```

**B. Descargar ZIP**

Abre [el repositorio](https://github.com/J-a-vi-e-r/AgroKodit), selecciona **Code → Download ZIP** y extrae el archivo. Entra en la carpeta extraída que contiene `manage.py` y abre allí PowerShell. No ejecutes el proyecto dentro del ZIP.

## 2. Crear el entorno e instalar

Desde la carpeta que contiene `manage.py`:

```powershell
python --version
```

Debe indicar **Python 3.11.x**. Si muestra otra versión o no encuentra Python, instala o selecciona Python 3.11 antes de continuar.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

No es necesario activar el entorno ni cambiar la política de ejecución de PowerShell. La instalación requiere conexión a Internet para descargar las dependencias.

`pip check` debe indicar **No broken requirements found.** No cambies las versiones
de `requirements.txt` si la instalación falla; conserva el error para revisarlo.

## 3. Iniciar la demostración de los cinco roles

```powershell
.\.venv\Scripts\python.exe -B herramientas\locales\previsualizar_planillera.py --jefe-cuadrilla --recursos-humanos --tarjetas-temporero
```

Abre **http://127.0.0.1:8001/accounts/login/** en una ventana privada del navegador. La terminal imprime los usuarios ficticios y la contraseña de demostración para Administrador, Recursos Humanos, Jefe de Cuadrilla, Planillera y Temporero. Mantén esa terminal abierta mientras utilizas la aplicación.

Esta demostración usa SQLite en memoria: **pierde sus datos al detener el proceso**. No importa los settings privados, no utiliza Atlas y no necesita ejecutar migraciones manualmente. Ejecuta una sola demostración en el puerto 8001 a la vez. Para más opciones consulta [README.md](README.md).

Si 8001 está ocupado, conserva ese proceso y elige otro puerto local libre:

```powershell
$env:AGROKODIT_PUERTO_PRUEBAS = '18091'
.\.venv\Scripts\python.exe -B herramientas\locales\previsualizar_planillera.py --jefe-cuadrilla --recursos-humanos --tarjetas-temporero
```

En ese caso abre **http://127.0.0.1:18091/accounts/login/**. La línea final de la
demo todavía anuncia 8001: el puerto efectivo lo muestra **Starting development
server at**. No uses 8000 ni 8011 para esta comprobación. Para volver al puerto
predeterminado, con la demo detenida: `Remove-Item Env:AGROKODIT_PUERTO_PRUEBAS -ErrorAction SilentlyContinue`.

## 4. Detener

En la terminal del servidor, pulsa **Ctrl+C**.

## 5. Actualizar

**Si clonaste con Git:** detén el servidor y, desde la carpeta del proyecto, comprueba que no tienes cambios locales pendientes:

```powershell
git status --short
git pull --ff-only
```

Usa `git pull --ff-only` cuando `git status --short` esté vacío. Si tienes cambios, o Git avisa que las ramas divergieron, detente y coordina cómo conservarlos; no los sobrescribas. Si cambió `requirements.txt`, repite el comando de instalación antes de iniciar la demostración.

**Si descargaste ZIP:** descarga la versión nueva y extráela en **otra carpeta**. Crea allí un entorno nuevo siguiendo el paso 2; conserva aparte tu trabajo anterior. Esa copia no tiene historial Git: **`git pull` no funciona en una descarga ZIP**.

## Comprobación de esta guía

El 7/12/2026 se verificaron entorno nuevo, instalación y `pip check` con Python
3.11.9; el comando de demo en 8001 autenticó los cinco roles sobre SQLite ficticio.
Los resultados corresponden a una exportación limpia de las fuentes que incorpora
esta entrega, con 0021/Mi perfil. No se comprobó nuevamente la descarga Git/ZIP
ni el renderizado visual durante aquella verificación. La demostración no utiliza
la configuración privada ni acredita el estado de una base Atlas.
