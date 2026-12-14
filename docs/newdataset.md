# Nuevo tipo de dataset: `BaseDataset` y `F1Dataset`

WI: [#1 newdataset](https://github.com/Dralits/F1_hub/issues/1) · Subissues: #18 (`BaseDataset`), #19 (modelo, validación y formularios de F1), #20 (explorador, vista y Zenodo), #21 (seeders, tests y documentación)

## Qué es

uvlhub solo conocía un tipo de dataset: modelos de características en UVL. Este bloque generaliza el dataset en una clase base, `BaseDataset`, y añade un segundo tipo, `F1Dataset`: datasets de resultados de Grandes Premios de Fórmula 1 en CSV, según el dominio del acta fundacional (`doc/Acta_Fundacional_EGC.pdf`). Los datasets UVL siguen funcionando igual y ahora son la subclase `UVLDataset`.

El código común (subida a Zenodo, edición, explorador, API, carrito, descargas, perfil) trabaja con `BaseDataset` y no nombra ningún tipo. Lo propio de cada tipo lo aportan su subclase y su feature.

## Decisión: herencia con tabla unida

Usamos la herencia con tabla unida (*joined table inheritance*) de SQLAlchemy:

- `data_set` guarda lo común a todos los tipos y el discriminador `dataset_type` (`"uvl"`, `"f1"`).
- Cada tipo tiene su tabla hija, `uvl_dataset` y `f1_dataset`, cuya clave primaria `id` es a la vez clave ajena a `data_set.id` (`ON DELETE CASCADE`).
- Una consulta sobre `BaseDataset` devuelve cada dataset ya como su subclase.

```mermaid
classDiagram
    BaseDataset <|-- UVLDataset
    BaseDataset <|-- F1Dataset
    BaseDataset "1" --> "1" DSMetaData
    BaseDataset "1" --> "*" Hubfile
    UVLDataset "1" --> "*" FeatureModel
    class BaseDataset {
        data_set
        id, user_id, ds_meta_data_id, created_at
        dataset_type
    }
    class UVLDataset {
        uvl_dataset
    }
    class F1Dataset {
        f1_dataset
        métricas agregadas de sus carreras
    }
```

Motivos:

1. **Lo común sigue en un solo sitio.** Metadatos, autores, ficheros, DOI, visitas, descargas y carrito cuelgan de `data_set`. El explorador, la API y el perfil hacen una sola consulta para todos los tipos.
2. **Cada tipo tiene sus columnas con su tipo y sus restricciones.** Con una tabla única, `data_set` tendría columnas de F1 vacías en cada dataset UVL, y ninguna podría ser `NOT NULL`.
3. **Un tipo nuevo es una tabla nueva.** Se añade con su migración y no toca `data_set` ni a los demás tipos.

El coste es un `JOIN` más al cargar un dataset, que no nos preocupa con este volumen de datos.

### Migraciones

| Migración | Qué hace |
|---|---|
| `002_polymorphic_base_dataset.py` | Añade `dataset_type` a `data_set` y marca como `uvl` los datasets existentes. Crea `uvl_dataset` con una fila por dataset y hace que `feature_model` apunte a ella. Hace que los ficheros (`file`) cuelguen directamente de `data_set` y que `feature_model_id` pase a ser opcional, porque un CSV de F1 no tiene modelo de características |
| `003_f1_dataset.py` | Crea `f1_dataset`. El `downgrade` se niega si quedan datasets F1, porque sin su tabla romperían cualquier consulta de datasets |

`DataSet` sigue existiendo como alias de `UVLDataset` para el código y los tests heredados de uvlhub.

## El contrato de `BaseDataset`

El código común llama a estos métodos (*hooks*) y cada tipo sobrescribe los que necesita ([app/features/dataset/models.py](../app/features/dataset/models.py)):

| Hook | Quién lo usa | `BaseDataset` | `UVLDataset` | `F1Dataset` |
|---|---|---|---|---|
| `get_dataset_type_label()` | Páginas, explorador, carrito | `"Dataset"` | `"UVL"` | `"F1"` |
| `get_zenodo_keywords()` | Metadatos del depósito en Zenodo | `["f1hub"]` | `["uvlhub"]` | `["f1hub", "formula1"]` |
| `get_file_extension()` | Edición: qué ficheros acepta | `""` | `".uvl"` | `".csv"` |
| `check_files(files)` | Edición y creación desde el carrito: errores de los ficheros que tendría el dataset | `[]` | `[]` | Valida los CSV juntos |
| `refresh_from_files(files)` | Edición y creación desde el carrito: recalcula lo que se deriva de los ficheros | Nada | Nada | Recalcula las métricas |
| `link_new_file(name)` | Edición y carrito: columnas extra del `Hubfile` de un fichero nuevo | `{}` | Crea su `FeatureModel` | `{}` |
| `search_conditions(word)` | Búsqueda de texto SQL | `[]` | Título, fichero, descripción... de los modelos | Pilotos, equipos, circuitos, países |
| `explore_conditions(filters)` | Filtros del explorador en SQL | `[]` | Oculta los UVL sin modelos | Filtros F1 |
| `search_text_fields()`, `search_document()`, `search_filters(filters)` | Lo mismo en Elasticsearch (ver [elasticsearch.md](elasticsearch.md)) | Vacíos | Modelos UVL | Métricas F1 |
| `files()` | Todo lo que lista ficheros | `hubfiles` | `hubfiles` o los de sus modelos | `hubfiles` |
| `to_dict()` | Resultados del explorador | Datos comunes y `dataset_type` | Igual | Añade `f1_metrics` |

`files` es una lista de pares `(nombre, ruta)`.

El explorador recorre `BaseDataset` y todas sus subclases (`BaseDataset.__mapper__.self_and_descendants`) y aplica las condiciones de cada una. Por eso **las condiciones de un tipo solo pueden excluir datasets de otros tipos si el usuario ha usado los filtros de ese tipo**: filtrar por un piloto deja solo datasets F1, pero sin filtros F1 la condición de F1 no excluye nada.

La subida no pasa por hooks. Cada tipo tiene su servicio con un `create_from_form` que crea el dataset en una transacción, y se lo pasa como `creator_fn` a `DataSetService.upload_dataset`. Este hace la parte común: mueve los ficheros a la carpeta del dataset, crea el depósito en Zenodo (o fakenodo), sube los ficheros, publica y guarda el DOI.

### Registro de tipos

Cada feature declara su tipo en su `init_feature()` con `register_dataset_type` ([app/features/dataset/registry.py](../app/features/dataset/registry.py)):

| Campo de `DatasetType` | Para qué |
|---|---|
| `identity` | El valor de `dataset_type` |
| `label` | Nombre visible |
| `upload_endpoint` | Enlace "Upload *label* dataset" de la barra lateral |
| `order` | Orden en la barra lateral y en el selector del explorador |
| `view_template` | Parte propia del tipo en la página del dataset (ficheros, métricas...) |
| `explore_filters_template` | Filtros extra del explorador, visibles al elegir el tipo |

Las plantillas comunes preguntan al registro (`get_dataset_types()`, `get_view_template()`) en vez de nombrar los tipos.

## Cómo añadir un tipo de dataset

1. Crear la feature con `rosemary feature:create <tipo>` y añadirla a `features` en `[tool.splent]` de `pyproject.toml`.
2. Definir la subclase de `BaseDataset`: `__tablename__`, `id` como clave ajena a `data_set.id` con `ondelete="CASCADE"`, sus columnas y `__mapper_args__ = {"polymorphic_identity": "<tipo>"}`.
3. Escribir la migración con la tabla hija. El `downgrade` debe negarse si quedan datasets de ese tipo.
4. Sobrescribir los hooks que hagan falta: como mínimo la etiqueta, la extensión y las palabras clave de Zenodo. Si el tipo calcula datos de sus ficheros, también `check_files` y `refresh_from_files`.
5. Hacer el formulario heredando de `BaseDatasetForm` y el servicio con `create_from_form`, que crea todo con `commit=False` y confirma una sola vez. La ruta `POST` de subida llama a `DataSetService().upload_dataset(..., creator_fn=...)`.
6. Añadir los endpoints que validan cada fichero y lo guardan en la carpeta temporal del usuario, y el que lo borra de ella.
7. Registrar el tipo en `init_feature()` con sus plantillas de vista y, si tiene, de filtros.
8. Añadir el seeder, los tests y, si cambian los datos sembrados, las expectativas de los tests de Selenium de `public`, `explore`, `dataset` y `profile`.

No hace falta tocar el explorador, la edición, el carrito, la descarga, la API ni la integración con Zenodo.

## `F1Dataset`

La feature es `app/features/f1_dataset/`.

### Formato de los CSV

Cada fila es un piloto en un Gran Premio, y un archivo puede tener varios Grandes Premios. El archivo debe estar en UTF-8 (se admite BOM). La cabecera no distingue mayúsculas ni espacios y las columnas desconocidas se ignoran. Los ejemplos están en `app/features/f1_dataset/f1_examples/`.

| Grupo | Columnas |
|---|---|
| Evento (obligatorias, con el mismo valor en todas las filas de una carrera) | `nombre_gran_premio`, `temporada`, `fecha`, `pais`, `ciudad`, `circuito`, `num_vueltas`, `longitud_circuito_km`, `nocturna`, `lluvia`, `temperatura_pista_c`, `safety_car_deployed`, `red_flag` |
| Piloto (obligatorias) | `piloto`, `equipo`, `posicion_salida`, `posicion_final`, `abandono` |
| Piloto (opcionales, pueden faltar o quedar vacías) | `vueltas_completadas`, `vuelta_rapida_s`, `velocidad_maxima_kmh`, `velocidad_media_kmh`, `parada_boxes_mas_rapida_s`, `adelantamientos` |

Una carrera se identifica por `temporada` y `nombre_gran_premio`. Reglas de [validators.py](../app/features/f1_dataset/validators.py):

- **Tipos:**
  - La temporada es un entero desde 1950 y la fecha va en formato `AAAA-MM-DD`, del mismo año que la temporada.
  - Los enteros y decimales no admiten notación científica ni separadores, y el decimal va con punto.
  - Los valores lógicos se escriben `true/false`, `1/0`, `si/no` o `yes/no`.
- **Por fila:**
  - `posicion_final` solo puede quedar vacía si `abandono` es verdadero.
  - `vueltas_completadas` no puede superar `num_vueltas`.
  - La velocidad media no puede superar la máxima.
- **Por carrera:**
  - Los datos del evento coinciden en todas sus filas.
  - No se repiten pilotos, posiciones de salida ni posiciones finales.
  - Hay al menos un clasificado, y las posiciones finales van seguidas desde 1.
- **Por dataset:** un Gran Premio solo puede estar en uno de sus archivos.

Los errores están en español, indican línea y columna y se cortan en 20 por archivo.

### Métricas

Las métricas se guardan en columnas de `f1_dataset`, agregadas por dataset, porque un dataset puede tener archivos de varias carreras ([metrics.py](../app/features/f1_dataset/metrics.py)):

| Columnas | Contenido |
|---|---|
| `seasons`, `circuits`, `countries`, `drivers`, `teams`, `winners` | Listas JSON de valores distintos, ordenadas |
| `grand_prix_count`, `total_rows`, `total_laps` | Recuentos |
| `has_rain`, `has_night_race`, `has_safety_car`, `has_red_flag` | Si alguna de sus carreras lo tuvo |
| `race_summaries` | Un resumen JSON por carrera: datos del evento, pole, ganador, podio, clasificación, abandonos, vuelta rápida, velocidad máxima y media, parada más rápida, mejor salida y más adelantamientos. Si una columna opcional viene vacía, su métrica es `null` |

Se calculan al subir, al editar los ficheros (`refresh_from_files`) y al sembrar, nunca al leer. Así el explorador filtra sin abrir los CSV.

### Subida

1. En `/f1_dataset/upload`, el Dropzone envía cada CSV a `POST /f1_dataset/file/upload`. Allí se valida enseguida: si es válido se guarda en la carpeta temporal del usuario y se muestra cuántos Grandes Premios tiene; si no, se borra y se muestran sus errores. `POST /f1_dataset/file/delete` lo quita.
2. Al enviar el formulario (`F1DatasetForm`: metadatos comunes y nombres de los CSV), `F1DatasetService.create_from_form` vuelve a validar todos los archivos juntos. Después crea, en una sola transacción, los metadatos, los autores, el `F1Dataset` con sus métricas y los `Hubfile`.
3. `DataSetService.upload_dataset` lo publica en Zenodo o fakenodo como cualquier otro tipo.

### Edición, vista, explorador y API

- **Edición.** Usa la misma pantalla que UVL (`DataSetEditForm`) y la regla de DOI de [fakenodo.md](fakenodo.md). Si cambian los ficheros, `check_files` los valida y `refresh_from_files` recalcula las métricas. Si solo cambian los metadatos, las métricas no se tocan.
- **Página del dataset** (`f1_dataset/_view_dataset.html`): una tarjeta con las métricas, la lista de ficheros y los resultados por Gran Premio. La vista previa de un CSV es una tabla.
- **Explorador.** Hay un selector de tipo. Con F1 elegido aparecen los filtros:
  - Temporada, circuito, país, piloto y equipo, con las opciones sacadas de los datasets F1 publicados.
  - Lluvia, carrera nocturna, safety car y bandera roja.

  La búsqueda de texto también encuentra pilotos, equipos, circuitos y países. Todo esto funciona igual con SQL y con Elasticsearch.
- **API.** `/api/v1/datasets/` sirve datasets de todos los tipos e incluye `dataset_type`.
- **Portada.** El contador "feature models" pasa a ser "files", porque ya no todos los ficheros son modelos.

## Datos de ejemplo

`F1DatasetSeeder` ([seeders.py](../app/features/f1_dataset/seeders.py)) se ejecuta después de los usuarios y de los datasets UVL (`priority = 3`). Crea tres datasets F1 publicados con resultados reales de 2024: "Europa 2024", "Carreras nocturnas 2024" y "Carreras con lluvia 2024".

- Usan los `deposition_id` 5 a 7, a continuación de los cuatro datasets UVL.
- El primero y el tercero son de `user1` y el segundo de `user2`.
- El seeder valida los archivos con el mismo validador que la subida y falla si alguno no es válido.

El origen de los datos y cómo se convirtieron están en [f1_examples/README.md](../app/features/f1_dataset/f1_examples/README.md).

Los tests de Selenium de `public`, `explore`, `dataset` y `profile` cuentan estos datasets. **Cualquier cambio en los seeders obliga a actualizar esas expectativas.**

## Pruebas

| Fichero | Qué cubre |
|---|---|
| `app/features/f1_dataset/tests/test_unit.py` | Validador y métricas: formatos aceptados, cada regla de fila, carrera y archivo, resúmenes y agregación, y el corte de errores |
| `app/features/f1_dataset/tests/test_service.py` | Validación de los archivos de un dataset en conjunto: métricas combinadas, errores con el nombre del archivo y Gran Premio repetido entre archivos |
| `app/features/f1_dataset/tests/test_repository.py` | Persistencia polimórfica: métricas por defecto, ida y vuelta a través de la clase base, el repositorio base lista los dos tipos y el borrado en cascada de la fila hija |
| `app/features/f1_dataset/tests/test_integration.py` | De punta a punta contra fakenodo: subida (validación por archivo, creación y publicación), edición (solo metadatos frente a ficheros), listados, descarga en ZIP, API, página del dataset y explorador |
| `app/features/f1_dataset/tests/test_seeders.py` | Los archivos de ejemplo son válidos y contienen las carreras esperadas, y el seeder crea los datasets con sus métricas y ficheros |
| `app/features/f1_dataset/tests/test_selenium.py` | E2E en el navegador: subida, página del dataset y filtros del explorador. Se ejecuta con `rosemary test f1_dataset --e2e` |
| `app/features/f1_dataset/tests/locustfile.py` | Carga sobre la página de subida F1 |
| `app/features/dataset/tests/test_build_dataset.py`, `test_cart.py` | Carrito y creación de datasets desde él, también con ficheros F1 |

Toda la batería de UVL sigue pasando sin cambios en su comportamiento. Los tests que dependen de los datos sembrados se actualizaron para contar también los datasets F1.

```bash
pytest app/features/f1_dataset app/features/dataset app/features/explore
```

## Limitaciones conocidas

- **Rutas de subida inconsistentes.** Las carpetas temporales y `ZenodoService.upload_file` usan `UPLOADS_DIR`, y las carpetas de los datasets usan `WORKING_DIR/uploads`. Conviene unificarlas. Es anterior a este bloque y quedó fuera de él. Los tests fijan las dos variables (fixture `uploads`).
- **Solo CSV.** El acta fija CSV para los datos de F1. JSON podría añadirse más adelante con otro validador.
