# Búsqueda con Elasticsearch

Issue: [#8 Integrate Elasticsearch into search](https://github.com/Dralits/F1_hub/issues/8)

El explorador (`/explore`) busca en Elasticsearch en lugar de con `ILIKE` de SQL:

- **Relevancia.** "Best match first" es el orden por defecto: una coincidencia en el título pesa más que una en la descripción o en un fichero. Siguen disponibles "Newest first" y "Oldest first".
- **Coincidencias resaltadas** en el título, la descripción y, debajo, el resto de campos: autores, ficheros y su contenido, modelos UVL, pilotos...
- **Facetas.** Los resultados se cuentan por etiqueta, autor, tipo de publicación y año. Al pulsar un valor se filtra por él, y al pulsarlo de nuevo se quita.

**Si Elasticsearch no está configurado, no responde o el índice aún no existe, el explorador usa la búsqueda SQL de antes** (sin facetas ni resaltado).

## Qué se indexa y cuándo

Un documento por dataset publicado (con DOI): título, descripción, autores, etiquetas, tipo de publicación, fecha, ficheros con su contenido (los primeros 100.000 caracteres) y lo propio de cada tipo, que aporta su modelo con los hooks `search_document`, `search_text_fields` y `search_filters` (modelos UVL; pilotos, equipos, circuitos... de F1).

El índice se actualiza solo al confirmar (commit) la creación, edición o borrado de un dataset (`app/features/explore/indexing.py`). Un fallo de Elasticsearch nunca impide guardar: se registra en el log.

Para reconstruirlo entero desde la base de datos:

```bash
rosemary search:reindex          # Docker de desarrollo y Vagrant
flask search-reindex             # producción, donde no está rosemary
```

Los entrypoints de Docker lo ejecutan al arrancar (en segundo plano, esperando a que Elasticsearch arranque) y Vagrant al provisionar.

## Entornos y memoria

Elasticsearch necesita **en torno a 1 GB de RAM** con el heap de 512 MB configurado (`ES_JAVA_OPTS`). Es un solo nodo sin seguridad, solo accesible desde la red interna.

| Entorno | Dónde |
|---|---|
| Docker (desarrollo) | Servicio `elasticsearch` en `docker/docker-compose.dev.yml` |
| Docker (producción) | Servicio `elasticsearch` en `docker/docker-compose.prod.yml` |
| Vagrant | `vagrant/02_install_elasticsearch.yml`; la VM pasa de 2 a 4 GB de RAM |

La aplicación lo encuentra con la variable `ELASTICSEARCH_URL`, que ya ponen el compose y Vagrant. Sin ella se usa la búsqueda SQL.

## Tests

`app/features/explore/tests/test_search_*.py` usan un motor falso (`FakeEngine` en `conftest.py`), así que no necesitan Elasticsearch.
