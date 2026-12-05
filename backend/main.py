from datetime import date
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from search_engine import (
    DayType,
    find_direct_connections,
    get_stop_departures,
    search_stops,
)

app = FastAPI(
    title="Skawina Bus Finder API",
    description="Wyszukiwarka połączeń Skawińskiej Komunikacji Gminnej (linie S1–S11)",
    version="1.0.0",
)

# Zezwolenie na zapytania z frontendu (PWA)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


class StopOut(BaseModel):
    id: int
    name: str


class ConnectionOut(BaseModel):
    line_number: str
    direction: str
    course_number: str | None
    variant_symbol: str | None
    variant_description: str | None
    from_stop: str
    from_pole: str | None
    departure_time: str
    to_stop: str
    to_pole: str | None
    arrival_time: str
    duration_minutes: int
    intermediate_stops: int
    valid_from: str | None


class ConnectionsResponse(BaseModel):
    day_type: DayType
    after_time: str
    count: int
    connections: list[ConnectionOut]


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/stops", response_model=list[StopOut])
def api_get_stops(
    q: str | None = Query(default=None, description="Fragment nazwy przystanku do wyszukania")
):
    try:
        return search_stops(query=q)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.get("/connections", response_model=ConnectionsResponse)
def api_get_connections(
    from_stop_id: int = Query(..., description="ID przystanku początkowego"),
    to_stop_id: int = Query(..., description="ID przystanku końcowego"),
    time: str | None = Query(
        default=None,
        pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
        description="Godzina odjazdu w formacie HH:MM (domyślnie aktualny czas)",
    ),
    travel_date: date | None = Query(
        default=None,
        alias="date",
        description="Data podróży YYYY-MM-DD (automatycznie dobiera dzień roboczy/sobotę/niedzielę)",
    ),
    day_type: DayType | None = Query(
        default=None,
        description="Jawne wymuszenie typu dnia: workday, saturday lub sunday",
    ),
    limit: int = Query(default=20, ge=1, le=50),
):
    if from_stop_id == to_stop_id:
        raise HTTPException(
            status_code=400,
            detail="Przystanek początkowy i końcowy muszą być różne.",
        )

    try:
        return find_direct_connections(
            from_stop_id=from_stop_id,
            to_stop_id=to_stop_id,
            day_type=day_type,
            target_date=travel_date,
            after_time=time,
            limit=limit,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.get("/departures/{stop_id}")
def api_get_departures(
    stop_id: int,
    time: str | None = Query(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$"),
    travel_date: date | None = Query(default=None, alias="date"),
    day_type: DayType | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=60),
):
    try:
        return get_stop_departures(
            stop_id=stop_id,
            day_type=day_type,
            target_date=travel_date,
            after_time=time,
            limit=limit,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc))