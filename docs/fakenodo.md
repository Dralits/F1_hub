# Fakenodo: Zenodo simulado para desarrollo y pruebas

WI: [#2 WI-fakenodo](https://github.com/Dralits/F1_hub/issues/2) · Subissues: #11/#12/#13, #15, #16, #17

## Qué es

Fakenodo es un servicio HTTP que imita las respuestas básicas de la API de depósitos de Zenodo. Sirve para desarrollar y probar la integración con Zenodo sin depender de Zenodo real, de su sandbox ni de un token de acceso. No intenta replicar Zenodo entero: solo los endpoints que usa `app/features/zenodo/services.py` y las reglas de DOI y versionado que les afectan.

## Decisión: feature interna y no contenedor separado

El enunciado admite dos formas de construirlo: una feature (`rosemary feature:create fakenodo`, registrada en `features_dev`) o un contenedor aparte en `docker/docker-compose.dev.yml`. **Hemos elegido la feature.** Motivos:

1. **Funciona en todos los entornos sin infraestructura extra.** La misma app lo sirve en Docker, en Vagrant y en una instalación local. Un contenedor solo existiría en Docker, y en Vagrant o en local habría que arrancarlo a mano.
2. **Los tests no necesitan red ni servicios.** Con el cliente de pruebas de Flask los tests ejercitan el `ZenodoService` real contra fakenodo sin levantar ningún servidor (`app/features/fakenodo/tests/test_integration.py`). Con un contenedor, el CI tendría que construirlo y arrancarlo como servicio.
3. **Sigue la arquitectura del proyecto.** Es una feature más de `app/features/`, con la estructura de rosemary (rutas, servicio, repositorio, tests), y se activa o desactiva desde `[tool.splent]`.
4. **No llega a producción.** Al estar solo en `features_dev`, en producción no se carga y la app habla con Zenodo real.

Lo que se pierde frente al contenedor es el aislamiento: fakenodo comparte proceso con la app. Para un doble de pruebas de desarrollo nos parece aceptable. La app se llama a sí misma por HTTP, y el servidor de desarrollo de Flask es multihilo, así que no se bloquea (comprobado con `/zenodo/test`).

## Cómo activarlo

Basta con apuntar la variable que la app ya usa, `ZENODO_API_URL`, a fakenodo. No hay ninguna variable paralela:

```env
ZENODO_API_URL=http://localhost:5000/fakenodo/api/deposit/depositions
```

Los ficheros `.env.docker.example`, `.env.local.example` y `.env.vagrant.example` ya la incluyen. `ZENODO_ACCESS_TOKEN` no hace falta: sin token, `ZenodoService` no envía el parámetro `access_token`, y fakenodo acepta cualquier token o ninguno. Para volver al sandbox de Zenodo se quita la línea y se configura un token.

Las URLs usan `localhost:5000` porque es desde donde la propia app ve fakenodo (dentro del contenedor `web`, en Vagrant y en local).

## Endpoints

Prefijo: `/fakenodo/api/deposit/depositions`, el mismo esquema que `https://zenodo.org/api/deposit/depositions`.

| Método y ruta | Qué hace | Respuesta |
|---|---|---|
| `GET /` | Lista los depósitos | 200 |
| `POST /` | Crea un depósito borrador (`{"metadata": {...}}`) | 201 |
| `GET /<id>` | Devuelve un depósito y su DOI | 200 / 404 |
| `PUT /<id>` | Sustituye los metadatos. **No cambia el DOI** | 200 / 400 / 404 |
| `DELETE /<id>` | Borra un borrador | 204 / 403 si está publicado / 404 |
| `GET /<id>/files` | Lista los ficheros | 200 / 404 |
| `POST /<id>/files` | Sube un fichero (`multipart/form-data`, campos `file` y `name`) | 201 / 400 si está publicado o el nombre está repetido |
| `DELETE /<id>/files/<file_id>` | Quita un fichero de un borrador | 204 / 400 / 404 |
| `POST /<id>/actions/publish` | Publica y asigna DOI | 202 / 400 |
| `POST /<id>/actions/newversion` | Abre un borrador de nueva versión | 201 / 400 |

Los errores siguen el formato de Zenodo: `{"status": <código>, "message": "<texto>"}`. Como en Zenodo, `newversion` devuelve el depósito original y el borrador nuevo va en `links.latest_draft`.

Además hay dos páginas web: `/fakenodo` (lista de depósitos) y `/fakenodo/records/<id>` (registro con DOI, concept DOI, ficheros y versiones). Es la página a la que enlaza el dataset.

## Reglas de Zenodo que reproduce

- Un depósito nace como borrador (`state: "unsubmitted"`) y sin DOI.
- Publicar exige al menos un fichero y asigna el DOI. La primera publicación fija también el **concept DOI**, que comparten todas las versiones.
- **Editar solo metadatos no genera DOI nuevo**, esté publicado o no.
- **Cambiar o añadir ficheros y publicar genera una versión nueva con DOI nuevo y el mismo concept DOI.** Los ficheros de un depósito publicado no se pueden tocar: hay que pasar por `actions/newversion`.
- Publicar una versión nueva cuyos ficheros (nombre y MD5) son iguales a los de la anterior se rechaza con 400: eso sería una edición de metadatos, no una versión.
- Un registro tiene como mucho un borrador abierto: pedir `newversion` otra vez devuelve el mismo.
- Los DOIs son deterministas: `10.5281/fakenodo.<id>` para cada versión y `10.5281/fakenodo.<conceptrecid>` para el concepto.

Simplificación respecto a Zenodo: para editar un depósito publicado, Zenodo exige llamar antes a `actions/edit`. Fakenodo acepta el `PUT` directamente.

## Almacenamiento

Fakenodo no usa la base de datos de la aplicación: no tiene modelo, migración ni seeder. Guarda los depósitos en `<WORKING_DIR>/uploads/fakenodo/depositions.json`, así sobreviven a la recarga automática del servidor de desarrollo, y `rosemary clear:uploads` los borra junto con los ficheros de los datasets. En los tests (`TESTING`) se guardan en memoria, con un almacén limpio por test. No se guarda el contenido de los ficheros, solo nombre, tamaño y MD5.

## Cambios en la integración con Zenodo

- `app/features/zenodo/services.py`:
  - `get_zenodo_record_url(id)` construye el enlace al registro a partir de `ZENODO_API_URL`: `zenodo.org/records/<id>`, `sandbox.zenodo.org/records/<id>` o `/fakenodo/records/<id>`. Si la URL de la API es `localhost`, que el navegador no siempre alcanza (en Docker se entra por nginx en el puerto 80), se usa el host de la petición.
  - Sin `ZENODO_ACCESS_TOKEN` no se envía `access_token`.
  - Métodos nuevos: `update_metadata` (`PUT`, mismo DOI), `create_new_version`, `delete_file`, `publish_new_version` y `publish_new_version_from_paths`. Los dos últimos son el flujo para cuando cambian los ficheros de un dataset publicado: versión nueva, reemplazo de ficheros, metadatos actuales, publicación y DOI nuevo. El segundo recibe los ficheros como pares `(nombre, ruta)`.
- `view_dataset.html` y `DataSet.get_zenodo_url()` ya no llevan `zenodo.org` ni `sandbox.zenodo.org` escritos a mano: usan `get_zenodo_record_url`.

## Edición de un dataset publicado

El propietario de un dataset publicado lo edita en `/dataset/<id>/edit`. Se llega con el botón **Edit dataset** de la página del dataset o con el icono del lápiz en **My datasets**. Puede cambiar los metadatos (título, descripción, tipo de publicación, DOI de la publicación y etiquetas), quitar modelos UVL y añadir otros. Los autores todavía no se pueden editar.

`DataSetService.edit_dataset` aplica la regla de Zenodo:

- **Solo cambian los metadatos:** `update_metadata` sobre el mismo depósito. El DOI no cambia.
- **Cambian los ficheros** (alguno quitado, añadido o reemplazado por otro con contenido distinto): `publish_new_version_from_paths` publica una versión nueva, con DOI nuevo y el mismo concept DOI. El dataset pasa a apuntar al depósito y al DOI nuevos, y se guarda un `DOIMapping` del DOI anterior al nuevo para que los enlaces antiguos redirijan a la versión actual.
- Reemplazar un fichero por otro idéntico (mismo nombre y MD5) no cuenta como cambio de ficheros.

Primero se habla con Zenodo y después se toca la base de datos. Los ficheros nuevos esperan en una carpeta temporal hasta que Zenodo los acepta. Si Zenodo falla, se hace rollback y en local no cambia nada.

Limitación con el Zenodo real: para editar los metadatos de un depósito ya publicado, Zenodo exige `actions/edit` antes del `PUT` y `actions/publish` después. Fakenodo acepta el `PUT` directamente, así que la edición de solo metadatos está pensada para fakenodo.

## Pruebas

| Fichero | Qué cubre |
|---|---|
| `app/features/fakenodo/tests/test_unit.py` | DOIs deterministas y comparación de ficheros |
| `app/features/fakenodo/tests/test_repository.py` | Almacenamiento en memoria y en JSON (persistencia entre instancias, fichero corrupto) |
| `app/features/fakenodo/tests/test_service.py` | Reglas de dominio, con la de **metadatos → mismo DOI / ficheros → DOI nuevo con el mismo concept DOI** |
| `app/features/fakenodo/tests/test_integration.py` | Endpoints HTTP (códigos y formato JSON), páginas, y `ZenodoService` real contra fakenodo sin token: el flujo de subida de un dataset, la edición, la versión nueva y `/zenodo/test` |
| `app/features/zenodo/tests/test_unit.py` y `test_service.py` | URL del registro según la configuración y métodos nuevos del cliente |
| `app/features/dataset/tests/test_edit_dataset.py` | Pantalla de edición de punta a punta contra fakenodo, sin token: solo el propietario edita; metadatos → mismo DOI; añadir, quitar o reemplazar modelos → DOI nuevo con el mismo concept DOI y redirección desde el DOI antiguo; ediciones inválidas o un fallo de Zenodo no cambian nada. Necesita MariaDB |

Los tests de fakenodo no necesitan MariaDB porque usan su propia app de testing (`app/features/fakenodo/tests/conftest.py`). Se ejecutan con el resto en el workflow de tests de GitHub Actions:

```bash
pytest app/features/fakenodo app/features/zenodo
```
