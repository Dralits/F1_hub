"""Metrics of the Grands Prix of an F1 dataset.

``summarize_race`` gives the results of one race (podium, fastest lap...) as
JSON types, so they can be stored as is; a metric whose optional column is
empty is ``None``. ``aggregate_races`` combines every race of a dataset into
the values stored on it for searching and filtering.
"""

from typing import Optional


def _driver(row: dict) -> dict:
    return {"driver": row["piloto"], "team": row["equipo"]}


def _best(rows: list[dict], column: str, lowest: bool, key: str) -> Optional[dict]:
    """The driver with the lowest (or highest) value of a column; ``None`` if empty or the highest is 0."""
    candidates = [row for row in rows if row[column] is not None]
    if not candidates:
        return None
    pick = min if lowest else max
    best = pick(candidates, key=lambda row: row[column])
    if not lowest and best[column] == 0:
        return None
    return {**_driver(best), key: best[column]}


def _best_start(classified: list[dict]) -> Optional[dict]:
    """The classified driver who gained the most places from the grid."""
    gains = [(row["posicion_salida"] - row["posicion_final"], row) for row in classified]
    if not gains:
        return None
    gained, row = max(gains, key=lambda item: item[0])
    if gained <= 0:
        return None
    return {**_driver(row), "positions_gained": gained}


def summarize_race(rows: list[dict]) -> dict:
    """Summary of one Grand Prix. ``rows`` are its parsed, valid rows."""
    event = rows[0]
    classified = sorted((row for row in rows if row["posicion_final"] is not None), key=lambda r: r["posicion_final"])
    classification = [{"position": row["posicion_final"], **_driver(row)} for row in classified]
    pole = min(rows, key=lambda row: row["posicion_salida"])

    return {
        "grand_prix": event["nombre_gran_premio"],
        "season": event["temporada"],
        "date": event["fecha"].isoformat(),
        "country": event["pais"],
        "city": event["ciudad"],
        "circuit": event["circuito"],
        "laps": event["num_vueltas"],
        "track_length_km": event["longitud_circuito_km"],
        "night": event["nocturna"],
        "rain": event["lluvia"],
        "track_temperature_c": event["temperatura_pista_c"],
        "safety_car": event["safety_car_deployed"],
        "red_flag": event["red_flag"],
        "drivers": len(rows),
        "participants": [_driver(row) for row in rows],
        "retirements": sum(1 for row in rows if row["abandono"]),
        "pole": _driver(pole),
        "winner": _driver(classified[0]),
        "podium": classification[:3],
        "classification": classification,
        "fastest_lap": _best(rows, "vuelta_rapida_s", lowest=True, key="time_s"),
        "top_speed": _best(rows, "velocidad_maxima_kmh", lowest=False, key="speed_kmh"),
        "best_average_speed": _best(rows, "velocidad_media_kmh", lowest=False, key="speed_kmh"),
        "fastest_pit_stop": _best(rows, "parada_boxes_mas_rapida_s", lowest=True, key="time_s"),
        "best_start": _best_start(classified),
        "most_overtakes": _best(rows, "adelantamientos", lowest=False, key="overtakes"),
    }


def _distinct(values) -> list:
    return sorted(set(values))


def aggregate_races(races: list[dict], total_rows: int) -> dict:
    """The values of ``F1Dataset``'s metric columns, from the summaries of all its races."""
    return {
        "seasons": _distinct(race["season"] for race in races),
        "circuits": _distinct(race["circuit"] for race in races),
        "countries": _distinct(race["country"] for race in races),
        "drivers": _distinct(entry["driver"] for race in races for entry in race["participants"]),
        "teams": _distinct(entry["team"] for race in races for entry in race["participants"]),
        "winners": _distinct(race["winner"]["driver"] for race in races),
        "grand_prix_count": len(races),
        "total_rows": total_rows,
        "total_laps": sum(race["laps"] for race in races),
        "has_rain": any(race["rain"] for race in races),
        "has_night_race": any(race["night"] for race in races),
        "has_safety_car": any(race["safety_car"] for race in races),
        "has_red_flag": any(race["red_flag"] for race in races),
        "race_summaries": races,
    }
