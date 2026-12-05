import json
import os
import re
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PARSED_DIR = BASE_DIR / "parsed"
PROJECT_ROOT = BASE_DIR.parent
DB_PATH = PROJECT_ROOT / "database.sqlite"
TMP_DB_PATH = PROJECT_ROOT / "database.sqlite.tmp"


def normalize_stop_name(raw_name: str) -> tuple[str, str | None]:
    """
    Rozdziela nazwę przystanku i numer słupka:
    'Skawina Rynek (01)' -> ('Skawina Rynek', '01')
    'Rzozów Baseny 01'   -> ('Rzozów Baseny', '01')
    'Skawina SCK'        -> ('Skawina SCK', None)
    """
    cleaned = " ".join(raw_name.split())
    match = re.match(r"^(.*?)\s*\(?(\d{2})\)?$", cleaned)
    if match:
        return match.group(1).strip(), match.group(2)
    return cleaned, None


def time_to_minutes(time_str: str) -> int:
    """Zamienia '06:35' na liczbę minut od północy (395)."""
    hours, minutes = map(int, time_str.split(":"))
    return hours * 60 + minutes


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        PRAGMA journal_mode = WAL;
        PRAGMA foreign_keys = ON;

        CREATE TABLE stops (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE
        );

        CREATE TABLE routes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            line_number TEXT NOT NULL,
            direction TEXT NOT NULL,
            day_type TEXT NOT NULL,
            valid_from TEXT
        );

        CREATE TABLE route_stops (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            route_id INTEGER NOT NULL,
            stop_id INTEGER NOT NULL,
            stop_order INTEGER NOT NULL,
            pole TEXT,
            FOREIGN KEY (route_id) REFERENCES routes(id) ON DELETE CASCADE,
            FOREIGN KEY (stop_id) REFERENCES stops(id) ON DELETE CASCADE
        );

        CREATE TABLE trips (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            route_id INTEGER NOT NULL,
            course_number TEXT,
            variant_symbol TEXT,
            variant_description TEXT,
            FOREIGN KEY (route_id) REFERENCES routes(id) ON DELETE CASCADE
        );

        CREATE TABLE stop_times (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            trip_id INTEGER NOT NULL,
            stop_id INTEGER NOT NULL,
            stop_order INTEGER NOT NULL,
            departure_time TEXT NOT NULL,
            departure_minutes INTEGER NOT NULL,
            FOREIGN KEY (trip_id) REFERENCES trips(id) ON DELETE CASCADE,
            FOREIGN KEY (stop_id) REFERENCES stops(id) ON DELETE CASCADE
        );

        -- Indeksy przyspieszające wyszukiwanie połączeń z A do B
        CREATE INDEX idx_routes_day ON routes(day_type, line_number);
        CREATE INDEX idx_stop_times_lookup ON stop_times(stop_id, departure_minutes, trip_id);
        CREATE INDEX idx_stop_times_trip ON stop_times(trip_id, stop_order);
        """
    )


def get_or_create_stop(cursor: sqlite3.Cursor, stop_cache: dict[str, int], clean_name: str) -> int:
    if clean_name in stop_cache:
        return stop_cache[clean_name]

    cursor.execute("INSERT OR IGNORE INTO stops (name) VALUES (?)", (clean_name,))
    cursor.execute("SELECT id FROM stops WHERE name = ?", (clean_name,))
    stop_id = cursor.fetchone()[0]
    stop_cache[clean_name] = stop_id
    return stop_id


def build_database() -> None:
    if not PARSED_DIR.exists():
        raise FileNotFoundError(f"Brak katalogu ze sparsowanymi plikami: {PARSED_DIR}")

    json_files = sorted(
        p for p in PARSED_DIR.glob("*.json") if not p.name.endswith("_errors.json")
    )
    if not json_files:
        raise RuntimeError("Nie znaleziono żadnych poprawnych plików JSON w scraper/parsed/.")

    if TMP_DB_PATH.exists():
        TMP_DB_PATH.unlink()

    conn = sqlite3.connect(TMP_DB_PATH)
    cursor = conn.cursor()
    init_schema(conn)

    stop_cache: dict[str, int] = {}
    stats = {"files": 0, "routes": 0, "trips": 0, "stop_times": 0}

    try:
        for json_file in json_files:
            payload = json.loads(json_file.read_text(encoding="utf-8"))
            stats["files"] += 1

            for route in payload.get("routes", []):
                cursor.execute(
                    """
                    INSERT INTO routes (line_number, direction, day_type, valid_from)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        route["line_number"],
                        route["direction"],
                        route["day_type"],
                        route.get("valid_from"),
                    ),
                )
                route_id = cursor.lastrowid
                stats["routes"] += 1

                # Zapis przystanków na trasie z zachowaniem kolejności i numeru słupka
                ordered_stop_ids: list[int] = []
                for order_idx, raw_stop in enumerate(route["stops"]):
                    clean_name, pole = normalize_stop_name(raw_stop)
                    stop_id = get_or_create_stop(cursor, stop_cache, clean_name)
                    ordered_stop_ids.append(stop_id)

                    cursor.execute(
                        """
                        INSERT INTO route_stops (route_id, stop_id, stop_order, pole)
                        VALUES (?, ?, ?, ?)
                        """,
                        (route_id, stop_id, order_idx, pole),
                    )

                # Zapis poszczególnych kursów i godzin odjazdów
                for trip in route.get("trips", []):
                    times = trip.get("times", [])
                    if not any(t is not None for t in times):
                        continue

                    cursor.execute(
                        """
                        INSERT INTO trips (route_id, course_number, variant_symbol, variant_description)
                        VALUES (?, ?, ?, ?)
                        """,
                        (
                            route_id,
                            trip.get("course_number"),
                            trip.get("variant_symbol"),
                            trip.get("variant_description"),
                        ),
                    )
                    trip_id = cursor.lastrowid
                    stats["trips"] += 1

                    stop_time_rows = []
                    for order_idx, time_val in enumerate(times):
                        if time_val is None:
                            continue
                        stop_time_rows.append(
                            (
                                trip_id,
                                ordered_stop_ids[order_idx],
                                order_idx,
                                time_val,
                                time_to_minutes(time_val),
                            )
                        )

                    cursor.executemany(
                        """
                        INSERT INTO stop_times (trip_id, stop_id, stop_order, departure_time, departure_minutes)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        stop_time_rows,
                    )
                    stats["stop_times"] += len(stop_time_rows)

        conn.commit()
    except Exception:
        conn.close()
        if TMP_DB_PATH.exists():
            TMP_DB_PATH.unlink()
        raise

    conn.close()

    # Atomowa podmiana pliku produkcyjnego bazy danych
    os.replace(TMP_DB_PATH, DB_PATH)

    print("Baza danych SQLite została zaktualizowana pomyślnie:")
    print(f"  - Plik bazy:          {DB_PATH}")
    print(f"  - Przetworzone linie: {stats['files']}")
    print(f"  - Unikalne przystanki:{len(stop_cache)}")
    print(f"  - Tabele rozkładów:   {stats['routes']}")
    print(f"  - Kursy:              {stats['trips']}")
    print(f"  - Wpisy odjazdów:     {stats['stop_times']}")


if __name__ == "__main__":
    build_database()