"""Unit tests for the f1_dataset feature.

Pure logic only — no Flask app, no database. Anything that needs persistence
or the test client belongs in test_service.py or test_integration.py.

They cover the F1 CSV validator (structure, types and ranges, consistency of
each Grand Prix) and the metrics computed from a valid file.
"""

import csv
import io

import pytest

from app.features.f1_dataset.metrics import aggregate_races
from app.features.f1_dataset.validators import (
    MAX_ERRORS,
    REQUIRED_COLUMNS,
    has_allowed_extension,
    validate_f1_csv,
    validate_f1_csv_text,
)

pytestmark = pytest.mark.unit

HEADER = list(REQUIRED_COLUMNS) + [
    "vueltas_completadas",
    "vuelta_rapida_s",
    "velocidad_maxima_kmh",
    "velocidad_media_kmh",
    "parada_boxes_mas_rapida_s",
    "adelantamientos",
]

MONZA = {
    "nombre_gran_premio": "Gran Premio de Italia",
    "temporada": "2024",
    "fecha": "2024-09-01",
    "pais": "Italia",
    "ciudad": "Monza",
    "circuito": "Autodromo Nazionale Monza",
    "num_vueltas": "53",
    "longitud_circuito_km": "5.793",
    "nocturna": "false",
    "lluvia": "false",
    "temperatura_pista_c": "42.5",
    "safety_car_deployed": "true",
    "red_flag": "false",
}

DRIVERS = [
    # piloto, equipo, salida, final, abandono, vueltas, vuelta rápida, v. máx, v. media, boxes, adelantamientos
    ("Charles Leclerc", "Ferrari", "4", "1", "false", "53", "81.432", "349.1", "247.8", "2.4", "3"),
    ("Oscar Piastri", "McLaren", "2", "2", "false", "53", "81.101", "350.3", "247.5", "2.2", "1"),
    ("Lando Norris", "McLaren", "1", "3", "false", "53", "81.300", "348.0", "247.0", "2.9", "0"),
    ("Max Verstappen", "Red Bull", "8", "4", "false", "53", "81.900", "345.2", "246.1", "2.5", "5"),
    ("Alex Albon", "Williams", "9", "", "true", "30", "", "", "", "", "0"),
]


def _row(event: dict, driver: tuple) -> dict:
    keys = [
        "piloto",
        "equipo",
        "posicion_salida",
        "posicion_final",
        "abandono",
        "vueltas_completadas",
        "vuelta_rapida_s",
        "velocidad_maxima_kmh",
        "velocidad_media_kmh",
        "parada_boxes_mas_rapida_s",
        "adelantamientos",
    ]
    return {**event, **dict(zip(keys, driver))}


def _rows(event=MONZA, drivers=DRIVERS) -> list[dict]:
    return [_row(event, driver) for driver in drivers]


def _csv(rows: list[dict], header=HEADER) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([row.get(column, "") for column in header])
    return buffer.getvalue()


def _errors(text: str) -> list[str]:
    result = validate_f1_csv_text(text)
    assert not result.is_valid, "the file was expected to be rejected"
    return result.errors


# --------------------------------------------------------------------------
# Valid files and metrics
# --------------------------------------------------------------------------


def test_valid_file_is_accepted():
    result = validate_f1_csv_text(_csv(_rows()))

    assert result.is_valid, result.errors
    assert result.total_rows == 5
    assert len(result.races) == 1


def test_race_summary_has_event_data():
    race = validate_f1_csv_text(_csv(_rows())).races[0]

    assert race["grand_prix"] == "Gran Premio de Italia"
    assert race["season"] == 2024
    assert race["date"] == "2024-09-01"
    assert race["country"] == "Italia"
    assert race["city"] == "Monza"
    assert race["circuit"] == "Autodromo Nazionale Monza"
    assert race["laps"] == 53
    assert race["track_length_km"] == 5.793
    assert race["night"] is False
    assert race["rain"] is False
    assert race["track_temperature_c"] == 42.5
    assert race["safety_car"] is True
    assert race["red_flag"] is False


def test_race_summary_has_results():
    race = validate_f1_csv_text(_csv(_rows())).races[0]

    assert race["drivers"] == 5
    assert race["retirements"] == 1
    assert race["pole"] == {"driver": "Lando Norris", "team": "McLaren"}
    assert race["winner"] == {"driver": "Charles Leclerc", "team": "Ferrari"}
    assert [p["driver"] for p in race["podium"]] == ["Charles Leclerc", "Oscar Piastri", "Lando Norris"]
    assert [c["position"] for c in race["classification"]] == [1, 2, 3, 4]


def test_race_summary_has_performance_metrics():
    race = validate_f1_csv_text(_csv(_rows())).races[0]

    assert race["fastest_lap"] == {"driver": "Oscar Piastri", "team": "McLaren", "time_s": 81.101}
    assert race["top_speed"] == {"driver": "Oscar Piastri", "team": "McLaren", "speed_kmh": 350.3}
    assert race["best_average_speed"] == {"driver": "Charles Leclerc", "team": "Ferrari", "speed_kmh": 247.8}
    assert race["fastest_pit_stop"] == {"driver": "Oscar Piastri", "team": "McLaren", "time_s": 2.2}
    assert race["best_start"] == {"driver": "Max Verstappen", "team": "Red Bull", "positions_gained": 4}
    assert race["most_overtakes"] == {"driver": "Max Verstappen", "team": "Red Bull", "overtakes": 5}


def test_optional_columns_can_be_left_out():
    header = list(REQUIRED_COLUMNS)
    result = validate_f1_csv_text(_csv(_rows(), header=header))

    assert result.is_valid, result.errors
    race = result.races[0]
    assert race["fastest_lap"] is None
    assert race["top_speed"] is None
    assert race["fastest_pit_stop"] is None
    assert race["most_overtakes"] is None
    assert race["best_start"] == {"driver": "Max Verstappen", "team": "Red Bull", "positions_gained": 4}


def test_several_grands_prix_in_one_file():
    singapore = {
        **MONZA,
        "nombre_gran_premio": "Gran Premio de Singapur",
        "fecha": "2024-09-22",
        "pais": "Singapur",
        "ciudad": "Singapur",
        "circuito": "Marina Bay",
        "num_vueltas": "62",
        "nocturna": "true",
        "lluvia": "true",
    }
    result = validate_f1_csv_text(_csv(_rows() + _rows(event=singapore)))

    assert result.is_valid, result.errors
    assert [race["grand_prix"] for race in result.races] == ["Gran Premio de Italia", "Gran Premio de Singapur"]
    assert result.races[1]["night"] is True


def test_header_is_case_and_space_insensitive_and_unknown_columns_are_ignored():
    header = [f" {column.upper()} " for column in HEADER] + ["comentario"]
    text = _csv(_rows(), header=HEADER + ["comentario"]).splitlines()
    text[0] = ",".join(header)

    result = validate_f1_csv_text("\n".join(text) + "\n")

    assert result.is_valid, result.errors


@pytest.mark.parametrize("value, expected", [("TRUE", True), ("1", True), ("sí", True), ("No", False), ("0", False)])
def test_boolean_spellings(value, expected):
    rows = [{**row, "lluvia": value} for row in _rows()]

    result = validate_f1_csv_text(_csv(rows))

    assert result.is_valid, result.errors
    assert result.races[0]["rain"] is expected


def test_decimal_formats():
    rows = [{**row, "longitud_circuito_km": "5.", "temperatura_pista_c": "+42"} for row in _rows()]

    result = validate_f1_csv_text(_csv(rows))

    assert result.is_valid, result.errors
    assert result.races[0]["track_length_km"] == 5.0
    assert result.races[0]["track_temperature_c"] == 42.0


def test_quoted_values_with_commas():
    rows = [{**row, "ciudad": "Monza, Lombardía"} for row in _rows()]
    text = _csv(rows)
    assert '"Monza, Lombardía"' in text

    result = validate_f1_csv_text(text)

    assert result.is_valid, result.errors
    assert result.races[0]["city"] == "Monza, Lombardía"


def test_windows_line_endings(tmp_path):
    path = tmp_path / "monza.csv"
    path.write_bytes(_csv(_rows()).replace("\n", "\r\n").encode("utf-8"))

    result = validate_f1_csv(str(path))

    assert result.is_valid, result.errors
    assert result.total_rows == 5


def test_blank_lines_are_skipped_and_lines_keep_their_number():
    lines = _csv(_rows()).splitlines()
    lines.insert(2, "")
    rows_with_error = "\n".join(lines).replace("Oscar Piastri,McLaren,2,", "Oscar Piastri,McLaren,cero,") + "\n"

    errors = _errors(rows_with_error)

    assert errors == ["Línea 4, columna posicion_salida: debe ser un número entero, no 'cero'."]


def test_no_overtakes_recognises_nobody():
    rows = [{**row, "adelantamientos": "0"} for row in _rows()]

    race = validate_f1_csv_text(_csv(rows)).races[0]

    assert race["most_overtakes"] is None


def test_no_places_gained_means_no_best_start():
    drivers = [
        ("Charles Leclerc", "Ferrari", "1", "1", "false", "53", "", "", "", "", ""),
        ("Oscar Piastri", "McLaren", "2", "2", "false", "53", "", "", "", "", ""),
    ]

    race = validate_f1_csv_text(_csv(_rows(drivers=drivers))).races[0]

    assert race["best_start"] is None
    assert race["pole"] == {"driver": "Charles Leclerc", "team": "Ferrari"}


def test_file_with_utf8_bom(tmp_path):
    path = tmp_path / "monza.csv"
    path.write_bytes(_csv(_rows()).encode("utf-8-sig"))

    assert validate_f1_csv(str(path)).is_valid


# --------------------------------------------------------------------------
# Structure
# --------------------------------------------------------------------------


def test_empty_file_is_rejected():
    assert _errors("") == ["El archivo está vacío."]


def test_header_only_is_rejected():
    assert _errors(",".join(HEADER) + "\n") == ["El archivo no tiene filas de datos, solo la cabecera."]


def test_missing_required_columns_are_listed():
    header = [column for column in HEADER if column not in ("circuito", "abandono")]

    errors = _errors(_csv(_rows(), header=header))

    assert errors == ["Faltan columnas obligatorias en la cabecera: circuito, abandono."]


def test_repeated_column_is_rejected():
    errors = _errors(_csv(_rows(), header=HEADER + ["piloto"]))

    assert "La cabecera tiene columnas repetidas: piloto." in errors


def test_row_with_wrong_number_of_columns():
    text = _csv(_rows()) + "solo,tres,valores\n"

    errors = _errors(text)

    assert errors == [f"Línea 7: tiene 3 columnas y la cabecera {len(HEADER)}."]


def test_wrong_extension(tmp_path):
    path = tmp_path / "monza.json"
    path.write_text(_csv(_rows()), encoding="utf-8")

    assert validate_f1_csv(str(path)).errors == ["El archivo debe tener extensión .csv."]


def test_not_utf8(tmp_path):
    path = tmp_path / "monza.csv"
    path.write_bytes(_csv(_rows()).replace("Italia", "Itàlia").encode("latin-1"))

    assert validate_f1_csv(str(path)).errors == ["El archivo debe estar codificado en UTF-8."]


@pytest.mark.parametrize(
    "filename, allowed",
    [("monza.csv", True), ("MONZA.CSV", True), ("monza.uvl", False), ("monza.csv.txt", False), ("", False)],
)
def test_has_allowed_extension(filename, allowed):
    assert has_allowed_extension(filename) is allowed


# --------------------------------------------------------------------------
# Types and ranges
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "column, value, message",
    [
        ("num_vueltas", "0", "debe ser un entero mayor o igual que 1, no 0"),
        ("num_vueltas", "53.5", "debe ser un número entero, no '53.5'"),
        ("longitud_circuito_km", "-5", "debe ser un número positivo, no '-5'"),
        ("num_vueltas", "1_000", "debe ser un número entero, no '1_000'"),
        ("longitud_circuito_km", "5,793", "debe ser un número (con punto decimal), no '5,793'"),
        ("longitud_circuito_km", "0", "debe ser un número positivo, no '0'"),
        ("temperatura_pista_c", "nan", "debe ser un número (con punto decimal), no 'nan'"),
        ("temperatura_pista_c", "inf", "debe ser un número (con punto decimal), no 'inf'"),
        ("temperatura_pista_c", "4e1", "debe ser un número (con punto decimal), no '4e1'"),
        ("lluvia", "quizás", "debe ser un valor lógico (true/false), no 'quizás'"),
        ("fecha", "01/09/2024", "debe ser una fecha con formato AAAA-MM-DD, no '01/09/2024'"),
        ("fecha", "20240901", "debe ser una fecha con formato AAAA-MM-DD, no '20240901'"),
        ("fecha", "2024-02-30", "debe ser una fecha con formato AAAA-MM-DD, no '2024-02-30'"),
        ("temporada", "1949", "debe ser un entero mayor o igual que 1950, no 1949"),
        ("circuito", "", "no puede estar vacío"),
    ],
)
def test_invalid_event_values(column, value, message):
    rows = _rows()
    rows[0] = {**rows[0], column: value}

    errors = _errors(_csv(rows))

    assert f"Línea 2, columna {column}: {message}." in errors


@pytest.mark.parametrize(
    "column, value, message",
    [
        ("posicion_salida", "0", "debe ser un entero mayor o igual que 1, no 0"),
        ("vueltas_completadas", "-1", "debe ser un entero mayor o igual que 0, no -1"),
        ("vuelta_rapida_s", "0", "debe ser un número positivo, no '0'"),
        ("adelantamientos", "muchos", "debe ser un número entero, no 'muchos'"),
        ("piloto", "", "no puede estar vacío"),
    ],
)
def test_invalid_driver_values(column, value, message):
    rows = _rows()
    rows[1] = {**rows[1], column: value}

    errors = _errors(_csv(rows))

    assert f"Línea 3, columna {column}: {message}." in errors


def test_date_must_belong_to_the_season():
    rows = [{**row, "fecha": "2023-09-03"} for row in _rows()]

    errors = _errors(_csv(rows))

    assert "Línea 2: la fecha 2023-09-03 no es de la temporada 2024." in errors


def test_final_position_can_only_be_empty_for_a_retirement():
    rows = _rows()
    rows[0] = {**rows[0], "posicion_final": ""}

    errors = _errors(_csv(rows))

    assert "Línea 2, columna posicion_final: solo puede quedar vacía si el piloto abandonó." in errors


def test_completed_laps_cannot_exceed_race_laps():
    rows = _rows()
    rows[0] = {**rows[0], "vueltas_completadas": "54"}

    errors = _errors(_csv(rows))

    assert (
        "Línea 2, columna vueltas_completadas: 54 supera el número de vueltas de la carrera (53)." in errors
    )


def test_average_speed_cannot_exceed_top_speed():
    rows = _rows()
    rows[0] = {**rows[0], "velocidad_media_kmh": "400"}

    errors = _errors(_csv(rows))

    assert "Línea 2: la velocidad media (400.0) supera a la máxima (349.1)." in errors


# --------------------------------------------------------------------------
# Consistency of a Grand Prix
# --------------------------------------------------------------------------


def test_event_data_must_match_on_every_row_of_a_race():
    rows = _rows()
    rows[2] = {**rows[2], "circuito": "Imola"}

    errors = _errors(_csv(rows))

    assert errors == [
        "Línea 4, columna circuito: no coincide con la línea 2 del mismo Gran Premio 'Gran Premio de Italia' (2024)."
    ]


def test_driver_cannot_repeat_in_a_race():
    rows = _rows()
    rows[1] = {**rows[1], "piloto": "Charles Leclerc"}

    errors = _errors(_csv(rows))

    assert (
        "Línea 3: El piloto 'Charles Leclerc' aparece más de una vez en el Gran Premio "
        "'Gran Premio de Italia' (2024) (ya en la línea 2)." in errors
    )


def test_grid_position_cannot_repeat_in_a_race():
    rows = _rows()
    rows[1] = {**rows[1], "posicion_salida": "4"}

    errors = _errors(_csv(rows))

    assert (
        "Línea 3: La posición de salida 4 se repite en el Gran Premio 'Gran Premio de Italia' (2024) "
        "(ya en la línea 2)." in errors
    )


def test_final_position_cannot_repeat_in_a_race():
    rows = _rows()
    rows[1] = {**rows[1], "posicion_final": "1"}

    errors = _errors(_csv(rows))

    assert (
        "Línea 3: La posición final 1 se repite en el Gran Premio 'Gran Premio de Italia' (2024) "
        "(ya en la línea 2)." in errors
    )


def test_final_positions_must_be_consecutive_from_one():
    rows = _rows()
    rows[3] = {**rows[3], "posicion_final": "5"}

    errors = _errors(_csv(rows))

    assert errors == [
        "Las posiciones finales del Gran Premio 'Gran Premio de Italia' (2024) deben ser consecutivas desde 1 "
        "(se han encontrado 1, 2, 3, 5)."
    ]


def test_race_needs_a_classified_driver():
    drivers = [("Alex Albon", "Williams", "9", "", "true", "30", "", "", "", "", "0")]

    errors = _errors(_csv(_rows(drivers=drivers)))

    assert errors == [
        "El Gran Premio 'Gran Premio de Italia' (2024) no tiene ningún piloto clasificado (posicion_final)."
    ]


def test_same_name_in_another_season_is_another_race():
    monza_2023 = {**MONZA, "temporada": "2023", "fecha": "2023-09-03"}

    result = validate_f1_csv_text(_csv(_rows() + _rows(event=monza_2023)))

    assert result.is_valid, result.errors
    assert [race["season"] for race in result.races] == [2024, 2023]


# --------------------------------------------------------------------------
# Dataset-level metrics
# --------------------------------------------------------------------------


def test_race_summary_lists_every_participant():
    race = validate_f1_csv_text(_csv(_rows())).races[0]

    assert race["participants"][-1] == {"driver": "Alex Albon", "team": "Williams"}
    assert len(race["participants"]) == 5


def test_aggregate_races_of_a_dataset():
    singapore = {
        **MONZA,
        "nombre_gran_premio": "Gran Premio de Singapur",
        "fecha": "2024-09-22",
        "pais": "Singapur",
        "ciudad": "Singapur",
        "circuito": "Marina Bay",
        "num_vueltas": "62",
        "nocturna": "true",
        "safety_car_deployed": "false",
    }
    monza_2023 = {**MONZA, "temporada": "2023", "fecha": "2023-09-03", "safety_car_deployed": "false"}
    result = validate_f1_csv_text(_csv(_rows() + _rows(event=singapore) + _rows(event=monza_2023)))

    metrics = aggregate_races(result.races, result.total_rows)

    assert metrics["seasons"] == [2023, 2024]
    assert metrics["circuits"] == ["Autodromo Nazionale Monza", "Marina Bay"]
    assert metrics["countries"] == ["Italia", "Singapur"]
    assert metrics["winners"] == ["Charles Leclerc"]
    assert "Alex Albon" in metrics["drivers"]  # retired, but took part
    assert metrics["teams"] == ["Ferrari", "McLaren", "Red Bull", "Williams"]
    assert metrics["grand_prix_count"] == 3
    assert metrics["total_rows"] == 15
    assert metrics["total_laps"] == 53 + 62 + 53
    assert metrics["has_rain"] is False
    assert metrics["has_night_race"] is True
    assert metrics["has_safety_car"] is True
    assert metrics["has_red_flag"] is False
    assert metrics["race_summaries"] == result.races


def test_aggregate_of_no_races():
    metrics = aggregate_races([], 0)

    assert metrics["seasons"] == []
    assert metrics["grand_prix_count"] == 0
    assert metrics["has_rain"] is False


# --------------------------------------------------------------------------
# Error reporting
# --------------------------------------------------------------------------


def test_errors_are_capped():
    rows = [{**row, "num_vueltas": "x"} for row in _rows()] * 6  # 30 bad rows

    errors = _errors(_csv(rows))

    assert len(errors) == MAX_ERRORS + 1
    assert errors[-1] == f"Hay más errores; se muestran solo los primeros {MAX_ERRORS}."


def test_exactly_max_errors_has_no_truncation_notice():
    rows = [{**row, "num_vueltas": "x"} for row in _rows()] * 4  # 20 bad rows

    errors = _errors(_csv(rows))

    assert len(errors) == MAX_ERRORS
    assert all(error.startswith("Línea") for error in errors)
