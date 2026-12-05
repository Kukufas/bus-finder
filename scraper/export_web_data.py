import json
import sqlite3
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "database.sqlite"
OUT_PATH = PROJECT_ROOT / "frontend" / "timetable.json"


def export_for_web() -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    stops = [
        {"id": row["id"], "name": row["name"]}
        for row in conn.execute("SELECT id, name FROM stops ORDER BY name ASC")
    ]

    trips_rows = conn.execute(
        """
        SELECT
            t.id AS trip_id,
            r.line_number,
            r.direction,
            r.day_type,
            r.valid_from,
            t.course_number,
            t.variant_symbol,
            t.variant_description
        FROM trips t
        JOIN routes r ON r.id = t.route_id
        """
    ).fetchall()

    stop_times_rows = conn.execute(
        """
        SELECT
            st.trip_id,
            st.stop_id,
            rs.pole,
            st.departure_time,
            st.departure_minutes
        FROM stop_times st
        JOIN trips t ON t.id = st.trip_id
        LEFT JOIN route_stops rs
            ON rs.route_id = t.route_id AND rs.stop_order = st.stop_order
        ORDER BY st.trip_id ASC, st.stop_order ASC
        """
    ).fetchall()

    conn.close()

    times_by_trip: dict[int, list[dict]] = {}
    for row in stop_times_rows:
        times_by_trip.setdefault(row["trip_id"], []).append(
            {
                "id": row["stop_id"],
                "pole": row["pole"],
                "time": row["departure_time"],
                "min": row["departure_minutes"],
            }
        )

    trips = []
    for t in trips_rows:
        seq = times_by_trip.get(t["trip_id"], [])
        if len(seq) < 2:
            continue
        trips.append(
            {
                "line": t["line_number"],
                "dir": t["direction"],
                "day": t["day_type"],
                "valid": t["valid_from"],
                "course": t["course_number"],
                "sym": t["variant_symbol"],
                "desc": t["variant_description"],
                "stops": seq,
            }
        )

    payload = {"stops": stops, "trips": trips}
    OUT_PATH.write_text(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False),
        encoding="utf-8",
    )
    size_kb = OUT_PATH.stat().st_size / 1024
    print(f"Wyeksportowano {OUT_PATH} ({size_kb:.1f} KB, kursów: {len(trips)})")


if __name__ == "__main__":
    export_for_web()