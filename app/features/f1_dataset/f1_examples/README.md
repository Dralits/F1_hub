# Archivos de ejemplo F1

Resultados reales de seis Grandes Premios de la temporada 2024, usados por `F1DatasetSeeder`
para crear tres datasets de ejemplo:

| Dataset | Archivos |
| --- | --- |
| Europa 2024 | `europa_2024.csv` (Mónaco e Italia en un mismo archivo) |
| Carreras nocturnas 2024 | `gp_singapur_2024.csv`, `gp_las_vegas_2024.csv` |
| Carreras con lluvia 2024 | `gp_canada_2024.csv`, `gp_sao_paulo_2024.csv` |

## Origen de los datos

- **Resultados** (piloto, equipo, posición de salida y final, vueltas completadas y vuelta rápida):
  API pública [Jolpica F1](https://github.com/jolpica/jolpica-f1) (sucesora de Ergast),
  `https://api.jolpi.ca/ergast/f1/2024/<ronda>/results.json`.
- **Datos del evento** (longitud del circuito, carrera nocturna, lluvia, safety car y bandera roja):
  información pública de cada carrera.
- **Temperatura de pista**: valor **aproximado**, ya que la API no la proporciona.
- Las columnas opcionales `velocidad_maxima_kmh`, `velocidad_media_kmh`, `parada_boxes_mas_rapida_s` y
  `adelantamientos` se dejan vacías porque la fuente no las ofrece.

## Criterios de conversión

- `num_vueltas` son las vueltas completadas por el ganador.
- Un piloto no clasificado (abandono, no tomó la salida o descalificado) tiene `abandono=true` y
  `posicion_final` vacía. Un piloto clasificado que no terminó la carrera mantiene su posición con
  `abandono=true`.
