# Predios: regresion con ObjectId en el backend oficial

Rama: `ensayo/django52-base-vacia`, base de codigo `9983037` mas el diff local.
Fecha de verificacion: 9 de diciembre de 2026. Sin commit, push ni despliegue.

## Causa y reproduccion

La base desechable inicialmente no tenia predios. El formulario real del navegador
realizo un POST a `/predios/crear/`: respondio 302 y guardo exactamente un documento.
El GET de destino y otro GET posterior a `/predios/` respondieron 500.
Se capturaron dos excepciones `django.urls.exceptions.NoReverseMatch`:

```text
Reverse for 'editar_predio' with arguments '(ObjectId(...),)' not found.
Pattern: predios/editar/(?P<predio_id>[0-9]+)/\Z
```

La plantilla `predios.html:90` construye el action de edicion de cada registro.
Las rutas exigian enteros y el modelo oficial usa ObjectId. Por ello una lista
vacia renderizaba correctamente y la lista con el primer predio ya no.
El 500 estaba en el GET posterior al guardado, no en una insercion fallida.
Esto reproduce los sintomas reportados; no se inspecciono Render ni Atlas.

## Correccion acotada

- `administracion/urls.py`: solo los parametros de editar/eliminar Predio pasan
  de int a str para poder construir las URLs con ObjectId.
- `administracion/integridad.py`: obtener_geografico usa to_python del PK cuando
  su tipo es ObjectIdAutoField. Conserva la validacion entera positiva anterior
  para los otros tipos de PK y responde 404 ante una clave invalida.
- No cambian plantillas, permisos, validacion de campos, esquema o migraciones.

## Resultado observado

| Comprobacion | Antes | Despues |
|---|---|---|
| GET Predios vacio | 200 | 200 |
| POST real, un solo clic | 302 | 302 |
| GET tras guardar | 500 | 200 |
| GET nuevo del listado | 500 | 200 |
| Documentos Predio en MongoDB | 1 | 1 |
| Excepciones HTTP 500 | 2 NoReverseMatch | 0 |

Ejecucion corregida: **22 comprobaciones Python y 5 de navegador aprobadas**.
Ademas del guardado real: GET repetidos sin modificar el documento; edicion del
mismo predio sin duplicarlo; identificadores invalidos/inexistentes con 404;
formulario invalido con 400; falta de CSRF con 403; anonimo y cuenta sin grupo
administrativo sin acceso. No se alteraron assertions para admitir un 500.

Entorno: Windows, Python 3.11.9, Django 5.2.20, django-mongodb-backend 5.2.4,
PyMongo 4.20.2, MongoDB 8.0.38 replica set localhost nuevo y Edge/CDP aislado.
DEBUG=False. Cinco migraciones iniciales aplicadas solo en esa base nueva.
Los scripts y formularios son los del proyecto; no se reemplazaron manejadores.
El CDN de Bootstrap original se cargo en el navegador para usar el modal real.
No se reutilizaron cuentas, cookies ni almacenamiento habitual.

El primer intento del ejecutor no alcanzo el POST: el desplazamiento suave hacia
el boton dejo desfasadas las coordenadas del clic automatizado. Se corrigio solo
el ejecutor con desplazamiento instantaneo antes de medir su posicion. La
reproduccion del fallo de producto y la verificacion posterior usan ese mismo
mecanismo. No se anadieron pausas fijas para ocultarlo.

## Repetir con datos exclusivamente locales

Desde la raiz de la rama, usando el MongoDB portable ya existente:

```powershell
$mongod = Join-Path $env:LOCALAPPDATA 'AgroKODIT/detalle_personal/2026-12-06_431d73c4/bin/mongod.exe'
$salida = Join-Path $env:TEMP ('agrokodit-predios-' + [guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -B pruebas\ensayo_predios_backend_oficial.py --mongod $mongod --salida $salida --ejecutar
```

El ejecutor exige una carpeta de salida nueva; crea/verifica una instancia y base
aleatoria exclusivas de localhost y rechaza configuracion privada. Usa un perfil
Edge nuevo y el puerto web 8012 (debe estar libre). Al terminar cierra su servidor,
MongoDB y navegador. No realiza acciones en Atlas ni usa settings_atlas_ensayo.

Evidencias locales excluidas de Git:
`artefactos/predios_backend_oficial_2026-12-09_a576c35aa8/`.
Incluyen resultados antes/despues, trazas, capturas y referencia de los dos archivos
anteriores. No contienen URI, contrasenas, hashes de cuenta ni datos reales.

## Limites

No se prueba aqui la eliminacion efectiva de un predio ni se adapta el resto de
la geografia. Las rutas de Huerto y Cuartel que siguen declarando int quedan fuera
de este arreglo. No se afirma proteccion contra solicitudes concurrentes ni que
se haya corregido la version desplegada. No se hicieron migraciones reales,
cambios de indices, lecturas o escrituras en Atlas.
