"""Validation of F1 Grand Prix CSV files.

A file holds one row per driver and Grand Prix, and may hold several Grands
Prix: the rows of a race share its ``temporada`` and ``nombre_gran_premio``,
and repeat the event columns. Every row is checked for the rules of the
team's founding charter:

* structure: the required headers are there and there is at least one row;
* types and ranges: booleans, positive numbers, a valid date in its season;
* consistency: a race's event data is the same on all its rows, its drivers
  and grid positions are unique, and its classified drivers hold positions
  1, 2, 3... with no gaps, so that the podium is well formed.

The module only needs the standard library, so it can be tested without the
Flask app or a database. Messages are meant for the user who uploads the file
and point at the line and column at fault.
"""

import csv
import io
import os
import re
from dataclasses import dataclass, field
from datetime import date

from app.features.f1_dataset.metrics import aggregate_races, summarize_race

ALLOWED_EXTENSION = ".csv"
MAX_ERRORS = 20
FIRST_SEASON = 1950

# Columns that describe the Grand Prix. They are repeated, with the same
# values, on every row of a race.
EVENT_COLUMNS = (
    "nombre_gran_premio",
    "temporada",
    "fecha",
    "pais",
    "ciudad",
    "circuito",
    "num_vueltas",
    "longitud_circuito_km",
    "nocturna",
    "lluvia",
    "temperatura_pista_c",
    "safety_car_deployed",
    "red_flag",
)
REQUIRED_DRIVER_COLUMNS = ("piloto", "equipo", "posicion_salida", "posicion_final", "abandono")
OPTIONAL_DRIVER_COLUMNS = (
    "vueltas_completadas",
    "vuelta_rapida_s",
    "velocidad_maxima_kmh",
    "velocidad_media_kmh",
    "parada_boxes_mas_rapida_s",
    "adelantamientos",
)
REQUIRED_COLUMNS = EVENT_COLUMNS + REQUIRED_DRIVER_COLUMNS
KNOWN_COLUMNS = REQUIRED_COLUMNS + OPTIONAL_DRIVER_COLUMNS

TRUE_VALUES = {"true", "1", "si", "sí", "yes"}
FALSE_VALUES = {"false", "0", "no"}

INTEGER_PATTERN = re.compile(r"[+-]?[0-9]+")
DECIMAL_PATTERN = re.compile(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)")
DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class _TooManyErrors(Exception):
    """Raised by the error collector when a file has more than MAX_ERRORS errors."""


class _Errors:
    def __init__(self):
        self.messages: list[str] = []
        self.truncated = False

    def add(self, message: str) -> None:
        if len(self.messages) >= MAX_ERRORS:
            self.truncated = True
            raise _TooManyErrors()
        self.messages.append(message)

    def __bool__(self) -> bool:
        return bool(self.messages)


@dataclass
class F1ValidationResult:
    """What validating a file gives: its errors, or what it holds.

    ``races`` has one summary per Grand Prix, in the order they appear in the
    file, and is only filled when the file is valid.
    """

    errors: list[str] = field(default_factory=list)
    races: list[dict] = field(default_factory=list)
    total_rows: int = 0

    @property
    def is_valid(self) -> bool:
        return not self.errors


# --------------------------------------------------------------------------
# Field parsers. Each returns the parsed value or raises ValueError with the
# reason, which the caller turns into a message with the line and column.
# --------------------------------------------------------------------------


def _text(value: str) -> str:
    if not value:
        raise ValueError("no puede estar vacío")
    return value


def _int(value: str, minimum: int) -> int:
    # Python's int() would also take "1_000" or non-ASCII digits.
    if not INTEGER_PATTERN.fullmatch(value):
        raise ValueError(f"debe ser un número entero, no '{value}'")
    number = int(value)
    if number < minimum:
        raise ValueError(f"debe ser un entero mayor o igual que {minimum}, no {number}")
    return number


def _positive_int(value: str) -> int:
    return _int(value, 1)


def _non_negative_int(value: str) -> int:
    return _int(value, 0)


def _positive_float(value: str) -> float:
    # Python's float() would also take "1e3", "inf", "nan" or "1_000.5".
    if not DECIMAL_PATTERN.fullmatch(value):
        raise ValueError(f"debe ser un número (con punto decimal), no '{value}'")
    number = float(value)
    if number <= 0:
        raise ValueError(f"debe ser un número positivo, no '{value}'")
    return number


def _bool(value: str) -> bool:
    lowered = value.lower()
    if lowered in TRUE_VALUES:
        return True
    if lowered in FALSE_VALUES:
        return False
    raise ValueError(f"debe ser un valor lógico (true/false), no '{value}'")


def _season(value: str) -> int:
    return _int(value, FIRST_SEASON)


def _date(value: str) -> date:
    # date.fromisoformat() would also take "20240901" or "2024-W35-7".
    message = f"debe ser una fecha con formato AAAA-MM-DD, no '{value}'"
    if not DATE_PATTERN.fullmatch(value):
        raise ValueError(message)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(message) from None


PARSERS = {
    "nombre_gran_premio": _text,
    "temporada": _season,
    "fecha": _date,
    "pais": _text,
    "ciudad": _text,
    "circuito": _text,
    "num_vueltas": _positive_int,
    "longitud_circuito_km": _positive_float,
    "nocturna": _bool,
    "lluvia": _bool,
    "temperatura_pista_c": _positive_float,
    "safety_car_deployed": _bool,
    "red_flag": _bool,
    "piloto": _text,
    "equipo": _text,
    "posicion_salida": _positive_int,
    "posicion_final": _positive_int,
    "abandono": _bool,
    "vueltas_completadas": _non_negative_int,
    "vuelta_rapida_s": _positive_float,
    "velocidad_maxima_kmh": _positive_float,
    "velocidad_media_kmh": _positive_float,
    "parada_boxes_mas_rapida_s": _positive_float,
    "adelantamientos": _non_negative_int,
}

# Columns that may be left empty on a row. posicion_final may only be empty for
# a driver who retired; that is checked separately.
NULLABLE_COLUMNS = set(OPTIONAL_DRIVER_COLUMNS) | {"posicion_final"}


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------


def has_allowed_extension(filename: str) -> bool:
    return os.path.splitext(filename or "")[1].lower() == ALLOWED_EXTENSION


def validate_f1_csv(path: str) -> F1ValidationResult:
    """Validate the F1 CSV file at ``path``."""
    if not has_allowed_extension(path):
        return F1ValidationResult(errors=[f"El archivo debe tener extensión {ALLOWED_EXTENSION}."])
    with open(path, "rb") as handle:
        content = handle.read()
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return F1ValidationResult(errors=["El archivo debe estar codificado en UTF-8."])
    return validate_f1_csv_text(text)


def validate_dataset_files(files: list[tuple[str, str]]) -> tuple[dict | None, list[str]]:
    """Validate all the CSV files of a dataset and compute its metrics.

    ``files`` are ``(name, path)`` pairs. Returns ``(metrics, [])``, with the
    values of ``F1Dataset``'s metric columns, or ``(None, errors)``. Besides
    each file's own rules, a Grand Prix may only be in one file of a dataset.
    """
    races, errors = [], []
    total_rows = 0
    seen: dict = {}
    for name, path in files:
        result = validate_f1_csv(path)
        errors.extend(f"{name}: {error}" for error in result.errors)
        for race in result.races:
            key = (race["season"], race["grand_prix"])
            if key in seen:
                errors.append(
                    f"{name}: el Gran Premio '{race['grand_prix']}' ({race['season']}) ya está en {seen[key]}."
                )
            else:
                seen[key] = name
                races.append(race)
        total_rows += result.total_rows
    if errors:
        return None, errors
    return aggregate_races(races, total_rows), []


def validate_f1_csv_text(text: str) -> F1ValidationResult:
    """Validate the content of an F1 CSV file."""
    errors = _Errors()
    try:
        parsed_rows = _parse(text, errors)
        if not errors:
            races = _group_races(parsed_rows)
            for race_rows in races.values():
                _check_race(race_rows, errors)
    except _TooManyErrors:
        pass

    if errors:
        messages = list(errors.messages)
        if errors.truncated:
            messages.append(f"Hay más errores; se muestran solo los primeros {MAX_ERRORS}.")
        return F1ValidationResult(errors=messages)

    return F1ValidationResult(
        races=[summarize_race([row for _line, row in rows]) for rows in races.values()],
        total_rows=len(parsed_rows),
    )


# --------------------------------------------------------------------------
# Steps
# --------------------------------------------------------------------------


def _parse(text: str, errors: _Errors) -> list[tuple[int, dict]]:
    """Check the header and parse every row. Returns ``(line, row)`` pairs."""
    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration:
        errors.add("El archivo está vacío.")
        return []
    except csv.Error as exc:
        errors.add(f"Línea 1: el CSV no está bien formado ({exc}).")
        return []

    columns = [name.strip().lower() for name in header]
    duplicated = sorted({name for name in columns if name and columns.count(name) > 1})
    if duplicated:
        errors.add(f"La cabecera tiene columnas repetidas: {', '.join(duplicated)}.")
    missing = [name for name in REQUIRED_COLUMNS if name not in columns]
    if missing:
        errors.add(f"Faltan columnas obligatorias en la cabecera: {', '.join(missing)}.")
    if errors:
        return []

    indexes = {name: columns.index(name) for name in KNOWN_COLUMNS if name in columns}
    rows = []
    try:
        for values in reader:
            line = reader.line_num
            if not any(value.strip() for value in values):
                continue
            if len(values) != len(columns):
                errors.add(f"Línea {line}: tiene {len(values)} columnas y la cabecera {len(columns)}.")
                continue
            row = _parse_row(line, values, indexes, errors)
            if row is not None:
                rows.append((line, row))
    except csv.Error as exc:
        errors.add(f"Línea {reader.line_num}: el CSV no está bien formado ({exc}).")

    if not rows and not errors:
        errors.add("El archivo no tiene filas de datos, solo la cabecera.")
    return rows


def _parse_row(line: int, values: list[str], indexes: dict, errors: _Errors):
    row = {}
    ok = True
    for name, index in indexes.items():
        raw = values[index].strip()
        if not raw and name in NULLABLE_COLUMNS:
            row[name] = None
            continue
        try:
            row[name] = PARSERS[name](raw)
        except ValueError as exc:
            errors.add(f"Línea {line}, columna {name}: {exc}.")
            ok = False
    for name in OPTIONAL_DRIVER_COLUMNS:
        row.setdefault(name, None)
    if not ok:
        return None

    if row["fecha"].year != row["temporada"]:
        errors.add(f"Línea {line}: la fecha {row['fecha'].isoformat()} no es de la temporada {row['temporada']}.")
        ok = False
    if row["posicion_final"] is None and not row["abandono"]:
        errors.add(f"Línea {line}, columna posicion_final: solo puede quedar vacía si el piloto abandonó.")
        ok = False
    if row["vueltas_completadas"] is not None and row["vueltas_completadas"] > row["num_vueltas"]:
        errors.add(
            f"Línea {line}, columna vueltas_completadas: {row['vueltas_completadas']} supera "
            f"el número de vueltas de la carrera ({row['num_vueltas']})."
        )
        ok = False
    average, top = row["velocidad_media_kmh"], row["velocidad_maxima_kmh"]
    if average is not None and top is not None and average > top:
        errors.add(f"Línea {line}: la velocidad media ({average}) supera a la máxima ({top}).")
        ok = False
    return row if ok else None


def _group_races(rows: list[tuple[int, dict]]) -> dict:
    """Group the rows by Grand Prix, keeping the order of the file."""
    races: dict = {}
    for line, row in rows:
        races.setdefault((row["temporada"], row["nombre_gran_premio"]), []).append((line, row))
    return races


def _race_name(row: dict) -> str:
    return f"'{row['nombre_gran_premio']}' ({row['temporada']})"


def _check_race(rows: list[tuple[int, dict]], errors: _Errors) -> None:
    first_line, first = rows[0]
    name = _race_name(first)

    for line, row in rows[1:]:
        for column in EVENT_COLUMNS:
            if row[column] != first[column]:
                errors.add(
                    f"Línea {line}, columna {column}: no coincide con la línea {first_line} "
                    f"del mismo Gran Premio {name}."
                )

    _check_unique(rows, "piloto", f"El piloto '{{value}}' aparece más de una vez en el Gran Premio {name}", errors)
    _check_unique(
        rows, "posicion_salida", f"La posición de salida {{value}} se repite en el Gran Premio {name}", errors
    )
    _check_unique(rows, "posicion_final", f"La posición final {{value}} se repite en el Gran Premio {name}", errors)

    positions = sorted(row["posicion_final"] for _line, row in rows if row["posicion_final"] is not None)
    if not positions:
        errors.add(f"El Gran Premio {name} no tiene ningún piloto clasificado (posicion_final).")
    elif len(set(positions)) == len(positions) and positions != list(range(1, len(positions) + 1)):
        errors.add(
            f"Las posiciones finales del Gran Premio {name} deben ser consecutivas desde 1 "
            f"(se han encontrado {', '.join(str(p) for p in positions)})."
        )


def _check_unique(rows: list[tuple[int, dict]], column: str, message: str, errors: _Errors) -> None:
    seen: dict = {}
    for line, row in rows:
        value = row[column]
        if value is None:
            continue
        if value in seen:
            errors.add(f"Línea {line}: {message.format(value=value)} (ya en la línea {seen[value]}).")
        else:
            seen[value] = line
