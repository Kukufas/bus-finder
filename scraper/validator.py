import re

TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

def validate_timetable(data: dict) -> list[str]:
    errors = []
    routes = data.get("routes", [])
    
    if not routes:
        errors.append("Brak jakichkolwiek tras w wygenerowanym pliku JSON.")
        return errors

    for route in routes:
        line = route.get("line_number", "?")
        day = route.get("day_type", "?")
        stops = route.get("stops", [])
        
        if len(stops) < 2:
            errors.append(f"[{line} / {day}] Mniej niż 2 przystanki na trasie.")
            continue

        for trip in route.get("trips", []):
            course = trip.get("course_number", "?")
            times = trip.get("times", [])

            if len(times) != len(stops):
                errors.append(
                    f"[{line} / {day} / kurs {course}] Liczba godzin ({len(times)}) "
                    f"nie zgadza się z liczbą przystanków ({len(stops)})."
                )

            for idx, t in enumerate(times):
                if t is not None and not TIME_PATTERN.match(t):
                    errors.append(
                        f"[{line} / {day} / kurs {course}] Nieprawidłowa godzina '{t}' "
                        f"na przystanku '{stops[idx]}'."
                    )

    return errors