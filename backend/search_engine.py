import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Literal

DayType = Literal["workday", "saturday", "sunday"]

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "database.sqlite"

# Stałe święta państwowe w Polsce (miesiąc, dzień)
FIXED_PL_HOLIDAYS = {
    (1, 1),   # Nowy Rok
    (1, 6),   # Trzech Króli
    (5, 1),   # Święto Pracy
    (5, 3),   # Święto Konstytucji 3 Maja
    (8, 15),  # Wniebowzięcie NMP
    (11, 1),  # Wszystkich Świętych
    (11, 11), # Święto Niepodległości
    (12, 25), # Boże Narodzenie (1. dzień)
    (12, 26), # Boże Narodzenie (2. dzień)
}


def _easter_sunday(year: int) -> date:
    """Oblicza datę Wielkanocy algorytmem Meeusa/Jonesa/Butchera."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def resolve_day_type(target_date: date | None = None) -> DayType:
    """Określa typ dnia rozkładowego (workday / saturday / sunday) dla podanej daty."""
    d = target_date or date.today()
    easter = _easter_sunday(d.year)
    easter_ord = easter.toordinal()

    # Święta ruchome: Poniedziałek Wielkanocny (+1) oraz Boże Ciało (+60)
    movable_holidays = {
        date.fromordinal(easter_ord + 1),
        date.fromordinal(easter_ord + 60),
    }

    if d.weekday() == 6 or (d.month, d.day) in FIXED_PL_HOLIDAYS or d in movable_holidays:
        return "sunday"
    if d.weekday() == 5:
        return "saturday"
    return "workday"


def time_to_minutes(time_str: str) -> int:
    hours, minutes = map(int, time_str.split(":"))
    return hours * 60 + minutes


@contextmanager
def get_db_connection():
    if not DB_PATH.exists():
        raise FileNotFoundError(
            f"Nie znaleziono pliku bazy danych: {DB_PATH}. Uruchom najpierw scraper/db_loader.py."
        )
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def search_stops(query: str | None = None) -> list[dict]:
    """Zwraca listę przystanków posortowaną alfabetycznie (z obsługą polskich znaków)."""
    with get_db_connection() as conn:
        rows = conn.execute("SELECT id, name FROM stops ORDER BY name ASC").fetchall()

    stops = [{"id": row["id"], "name": row["name"]} for row in rows]
    if query:
        q = query.strip().casefold()
        stops = [s for s in stops if q in s["name"].casefold()]

    return stops


def find_direct_connections(
    from_stop_id: int,
    to_stop_id: int,
    day_type: DayType | None = None,
    target_date: date | None = None,
    after_time: str | None = None,
    limit: int = 20,
) -> dict:
    """
    Wyszukuje bezpośrednie połączenia autobusowe z przystanku A do B.
    """
    effective_day_type = day_type or resolve_day_type(target_date)
    effective_time = after_time or datetime.now().strftime("%H:%M")
    after_minutes = time_to_minutes(effective_time)

    sql = """
        SELECT
            r.line_number,
            r.direction,
            r.day_type,
            r.valid_from,
            t.course_number,
            t.variant_symbol,
            t.variant_description,
            s_from.name AS from_stop_name,
            rs_from.pole AS from_pole,
            st_from.departure_time AS departure_time,
            st_from.departure_minutes AS departure_minutes,
            s_to.name AS to_stop_name,
            rs_to.pole AS to_pole,
            st_to.departure_time AS arrival_time,
            st_to.departure_minutes AS arrival_minutes,
            (st_to.stop_order - st_from.stop_order) AS intermediate_stops
        FROM stop_times st_from
        JOIN stop_times st_to
            ON st_from.trip_id = st_to.trip_id
        JOIN trips t
            ON t.id = st_from.trip_id
        JOIN routes r
            ON r.id = t.route_id
        JOIN stops s_from
            ON s_from.id = st_from.stop_id
        JOIN stops s_to
            ON s_to.id = st_to.stop_id
        LEFT JOIN route_stops rs_from
            ON rs_from.route_id = r.id AND rs_from.stop_order = st_from.stop_order
        LEFT JOIN route_stops rs_to
            ON rs_to.route_id = r.id AND rs_to.stop_order = st_to.stop_order
        WHERE st_from.stop_id = ?
          AND st_to.stop_id = ?
          AND st_from.stop_order < st_to.stop_order
          AND r.day_type = ?
          AND st_from.departure_minutes >= ?
        ORDER BY st_from.departure_minutes ASC, st_to.departure_minutes ASC
        LIMIT ?
    """

    with get_db_connection() as conn:
        rows = conn.execute(
            sql, (from_stop_id, to_stop_id, effective_day_type, after_minutes, limit)
        ).fetchall()

    connections = []
    for row in rows:
        duration_minutes = (row["arrival_minutes"] - row["departure_minutes"]) % 1440
        connections.append(
            {
                "line_number": row["line_number"],
                "direction": row["direction"],
                "course_number": row["course_number"],
                "variant_symbol": row["variant_symbol"],
                "variant_description": row["variant_description"],
                "from_stop": row["from_stop_name"],
                "from_pole": row["from_pole"],
                "departure_time": row["departure_time"],
                "to_stop": row["to_stop_name"],
                "to_pole": row["to_pole"],
                "arrival_time": row["arrival_time"],
                "duration_minutes": duration_minutes,
                "intermediate_stops": row["intermediate_stops"],
                "valid_from": row["valid_from"],
            }
        )

    return {
        "day_type": effective_day_type,
        "after_time": effective_time,
        "count": len(connections),
        "connections": connections,
    }


def get_stop_departures(
    stop_id: int,
    day_type: DayType | None = None,
    target_date: date | None = None,
    after_time: str | None = None,
    limit: int = 25,
) -> dict:
    """Wirtualna tablica odjazdów z pojedynczego przystanku."""
    effective_day_type = day_type or resolve_day_type(target_date)
    effective_time = after_time or datetime.now().strftime("%H:%M")
    after_minutes = time_to_minutes(effective_time)

    sql = """
        SELECT
            r.line_number,
            r.direction,
            t.course_number,
            t.variant_symbol,
            t.variant_description,
            s.name AS stop_name,
            rs.pole AS pole,
            st.departure_time
        FROM stop_times st
        JOIN trips t ON t.id = st.trip_id
        JOIN routes r ON r.id = t.route_id
        JOIN stops s ON s.id = st.stop_id
        LEFT JOIN route_stops rs
            ON rs.route_id = r.id AND rs.stop_order = st.stop_order
        WHERE st.stop_id = ?
          AND r.day_type = ?
          AND st.departure_minutes >= ?
        ORDER BY st.departure_minutes ASC
        LIMIT ?
    """

    with get_db_connection() as conn:
        rows = conn.execute(
            sql, (stop_id, effective_day_type, after_minutes, limit)
        ).fetchall()

    departures = [
        {
            "line_number": row["line_number"],
            "direction": row["direction"],
            "course_number": row["course_number"],
            "variant_symbol": row["variant_symbol"],
            "variant_description": row["variant_description"],
            "pole": row["pole"],
            "departure_time": row["departure_time"],
        }
        for row in rows
    ]

    return {
        "stop_id": stop_id,
        "day_type": effective_day_type,
        "after_time": effective_time,
        "departures": departures,
    }