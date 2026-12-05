import json
from pathlib import Path
from dotenv import load_dotenv

from drive_sync import check_for_updates, mark_as_synced
from pdf_parser import parse_skawina_pdf
from validator import validate_timetable
from db_loader import build_database
from export_web_data import export_for_web

BASE_DIR = Path(__file__).resolve().parent
PARSED_DIR = BASE_DIR / "parsed"


def run():
    load_dotenv(BASE_DIR.parent / ".env")
    PARSED_DIR.mkdir(parents=True, exist_ok=True)

    updates = check_for_updates()
    if not updates:
        print("Wszystkie rozkłady są aktualne. Kończę pracę.")
        return

    updated_any = False

    for item in updates:
        line = item["line"]
        pdf_path = item["pdf_path"]
        print(f"\nParsowanie linii {line} przez Gemini API...")

        try:
            timetable_doc = parse_skawina_pdf(pdf_path)
            data_dict = timetable_doc.model_dump()

            errors = validate_timetable(data_dict)
            if errors:
                print(f"[OSTRZEŻENIE] Wykryto błędy w danych dla linii {line}:")
                for err in errors:
                    print(f"  - {err}")
                debug_path = PARSED_DIR / f"{line}_errors.json"
                debug_path.write_text(json.dumps(data_dict, indent=2, ensure_ascii=False), encoding="utf-8")
                continue

            output_path = PARSED_DIR / f"{line}.json"
            output_path.write_text(json.dumps(data_dict, indent=2, ensure_ascii=False), encoding="utf-8")

            mark_as_synced(item)
            updated_any = True
            print(f"[OK] Linia {line} zapisana poprawnie do {output_path.name}.")

        except Exception as exc:
            print(f"[BŁĄD] Nie udało się przetworzyć linii {line}: {exc}")

    if updated_any:
        print("\nAktualizuję bazę SQLite i plik timetable.json...")
        build_database()
        export_for_web()


if __name__ == "__main__":
    run()