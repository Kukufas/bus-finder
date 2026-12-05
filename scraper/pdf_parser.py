import re
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, Field, field_validator
from google import genai
from google.genai import types
from dotenv import load_dotenv


DayType = Literal["workday", "saturday", "sunday"]

class Trip(BaseModel):
    course_number: str = Field(
        description="Numer kursu z wiersza 'NUMER KURSU' (np. 'S1-1', 'S2-32'). Popraw oczywiste błędy OCR typu '51-13' na 'S1-13'."
    )
    variant_symbol: str | None = Field(
        description="Symbol wariantu z wiersza pod numerem kursu (np. 'k', 'x', 'A', 'K', '-') lub null, jeśli brak."
    )
    variant_description: str | None = Field(
        description="Opis symbolu z legendy na dole strony (np. 'kurs przez Kopanka Kościół') lub null."
    )
    times: list[str | None] = Field(
        description=(
            "Lista godzin odjazdu w formacie HH:MM odpowiadająca 1:1 liście 'stops'. "
            "Jeśli komórka jest pusta lub zawiera znak '|', wpisz null."
        )
    )

    @field_validator("times", mode="before")
    @classmethod
    def normalize_times(cls, values: list[str | None]) -> list[str | None]:
        normalized = []
        for val in values:
            if isinstance(val, str):
                val = val.strip()
                if re.match(r"^\d:\d{2}$", val):
                    val = f"0{val}"
            normalized.append(val)
        return normalized

class RouteSchedule(BaseModel):
    line_number: str = Field(description="Numer linii, np. 'S1', 'S2', 'S11'")
    valid_from: str = Field(description="Data obowiązywania z nagłówka 'Ważny od:', np. '2026-08-01'")
    day_type: DayType = Field(
        description="Typ dnia z nagłówka tabeli: DZIEŃ POWSZEDNI -> 'workday', SOBOTA -> 'saturday', NIEDZIELA I ŚWIĘTA -> 'sunday'"
    )
    direction: str = Field(
        description="Pełny tytuł kierunku z nagłówka tabeli, np. 'POZOWICE SZKOŁA - FACIMIECH KOŚCIÓŁ - SKAWINA'"
    )
    stops: list[str] = Field(
        description="Uporządkowana lista przystanków z lewej kolumny w kolejności od góry do dołu."
    )
    trips: list[Trip] = Field(
        description="Wszystkie kolumny kursów w tej tabeli."
    )

class TimetableDocument(BaseModel):
    routes: list[RouteSchedule] = Field(
        description="Wszystkie tabele kierunków i dni ze wszystkich stron pliku PDF."
    )

def normalize_stop_name(raw_name: str) -> tuple[str, str | None]:
    cleaned = " ".join(raw_name.split())
    match = re.match(r"^(.*?)\s*\(?(\d{2})\)?$", cleaned)
    if match:
        return match.group(1).strip(), match.group(2)
    return cleaned, None

def parse_skawina_pdf(pdf_path: str) -> TimetableDocument:
    load_dotenv()
    client = genai.Client()
    pdf_bytes = Path(pdf_path).read_bytes()

    prompt = """
    Wyodrębnij wszystkie rozkłady jazdy z załączonego pliku PDF Skawińskiej Komunikacji Gminnej.

    Zasady:
    1. Na każdej stronie znajdują się dwie osobne tabele (kierunek 'tam' i 'z powrotem'). Utwórz dla każdej tabeli osobny obiekt w liście 'routes'.
    2. Przypisz 'day_type' na podstawie nagłówka tabeli:
       - 'DZIEŃ POWSZEDNI' -> 'workday'
       - 'SOBOTA' -> 'saturday'
       - 'NIEDZIELA I ŚWIĘTA' -> 'sunday'
    3. Zachowaj dokładną kolejność przystanków z lewej kolumny (nie łącz wierszy).
    4. Wszystkie godziny zapisz jako HH:MM (np. '04:25' zamiast '4:25').
    5. Długość listy 'times' w każdym kursie musi być równa długości listy 'stops'. Dla pustych komórek i znaku '|' wstaw null.
    6. Odczytaj wiersz 'NUMER KURSU' (poprawiając błędne '5' na początku na 'S', np. '51-13' -> 'S1-13') oraz ewentualny symbol pod nim ('k', 'x', 'A', 'K', '-') wraz z jego objaśnieniem z sekcji LEGENDA.
    """

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=[
            types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"),
            prompt
        ],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=TimetableDocument,
            temperature=0.0
        )
    )
    return response.parsed

