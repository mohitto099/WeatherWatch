"""
main.py - WeatherWatch API

GET /api/weather?city=X              cache hit  -> {"status": "cached", "data": {...}}
                                     cache miss -> triggers the Airflow DAG and returns
                                                   {"status": "triggered", "run_id": "..."} immediately
GET /api/pipeline/status/{run_id}    live stage of the running pipeline (React polls this)
GET /api/weather/latest?city=X       newest stored record (call once status is "done")
GET /api/weather/recent?limit=8      cities anyone searched recently, newest first
GET /api/analytics/summary?window=1M Spark results for all cities (1W, 1M, 6M or 1Y)
GET /api/analytics/trend?city=X&days=30  daily average temperature + rolling 7-day average
GET /api/weather/by-coords?lat=X&lon=Y  weather by coordinates (reverse-geocoded)
GET /health
"""

import os
import threading
from datetime import datetime

from dotenv import load_dotenv

load_dotenv()  # must run before the modules below read their settings

from fastapi import FastAPI, HTTPException, Query  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

import airflow_client as af  # noqa: E402
import db  # noqa: E402
import requests  # noqa: E402
from geo import canonical_city, reverse_geocode  # noqa: E402
from status import build_status  # noqa: E402

CACHE_MINUTES = int(os.getenv("CACHE_MINUTES", "15"))

app = FastAPI(title="WeatherWatch API")

allowed_origins_env = os.getenv("ALLOWED_ORIGINS", "*")
allowed_origins = [o.strip() for o in allowed_origins_env.split(",") if o.strip()] or ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

# city -> run_id of a pipeline run we started. Stops a double-click (or React
# dev-mode double request) from launching two pipelines for the same city.
_inflight: dict[str, str] = {}
_lock = threading.Lock()


def _clean_city(city: str) -> str:
    city = city.strip()
    if not city:
        raise HTTPException(status_code=400, detail="city must not be empty")
    return city


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/api/weather")
def get_weather(city: str = Query(..., max_length=100)):
    typed = _clean_city(city)
    city = canonical_city(typed)   # "Washington" -> "Washington, D.C." (the name the pipeline stores)

    try:
        cached = db.get_fresh_record(city, CACHE_MINUTES)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Database unavailable: {e}")

    if cached:
        return {"status": "cached", "data": cached}

    key = city.lower()
    try:
        with _lock:
            existing = _inflight.get(key)
            if existing:
                try:
                    run = af.get_dag_run(existing)
                    if run["state"] in ("queued", "running"):
                        return {"status": "triggered", "run_id": existing, "city": city}
                except af.AirflowError:
                    pass  # stale entry - fall through and start a fresh run
            run_id = af.trigger_dag_run(typed)   # the pipeline geocodes the typed name itself
            _inflight[key] = run_id
    except af.AirflowError as e:
        raise HTTPException(status_code=502, detail=str(e))

    return {"status": "triggered", "run_id": run_id, "city": city}


@app.get("/api/pipeline/status/{run_id}")
def pipeline_status(run_id: str):
    try:
        run = af.get_dag_run(run_id)
        tasks = af.get_task_instances(run_id)
    except af.RunNotFound:
        raise HTTPException(status_code=404, detail="Unknown run_id")
    except af.AirflowError as e:
        raise HTTPException(status_code=502, detail=str(e))

    result = build_status(run["state"], tasks)
    result["run_id"] = run_id
    result["city"] = (run.get("conf") or {}).get("city")
    return result


@app.get("/api/weather/recent")
def recent_weather(limit: int = Query(8, ge=1, le=24)):
    """Cities anyone has searched recently, newest first (powers the cards under the search box)."""
    try:
        return {"data": db.list_recent(limit)}
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Database unavailable: {e}")


@app.get("/api/analytics/summary")
def analytics_summary(window: str = Query("1M", pattern="^(1W|1M|6M|1Y)$")):
    """Spark results for every analysed city over one window. data is null until the Spark job has run."""
    try:
        return {"data": db.get_analytics(window)}
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Database unavailable: {e}")


@app.get("/api/analytics/trend")
def analytics_trend(city: str = Query(..., max_length=100), days: int = Query(30, ge=7, le=365)):
    """Daily average temperature (with rolling 7-day average) for the chart."""
    try:
        return {"city": city, "data": db.get_trend(_clean_city(city), days)}
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Database unavailable: {e}")


@app.get("/api/weather/latest")
def latest_weather(city: str = Query(..., max_length=100)):
    city = canonical_city(_clean_city(city))
    try:
        record = db.get_latest_record(city)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Database unavailable: {e}")
    if not record:
        raise HTTPException(status_code=404, detail=f"No stored weather for '{city}'")
    return {"data": record}


@app.get("/api/weather/by-coords")
def weather_by_coords(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
):
    """
    Get current weather for given coordinates.
    Rounds lat/lon to 2 decimal places to avoid duplicate records from GPS drift.
    Reverse-geocodes to get a city name for display.
    Returns the same JSON structure as the city-based endpoint.
    """
    # Round to 2 decimal places to avoid cache misses from minor GPS drift
    lat = round(lat, 2)
    lon = round(lon, 2)

    # Reverse geocode to get a display name
    location = reverse_geocode(lat, lon)
    city = location["city"]
    country = location.get("country", "")

    # Fetch weather from Open-Meteo
    FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
    REQUIRED_CURRENT_FIELDS = [
        "temperature_2m",
        "relative_humidity_2m",
        "surface_pressure",
        "wind_speed_10m",
        "weather_code",
    ]
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": ",".join(REQUIRED_CURRENT_FIELDS),
        "timezone": "auto",
    }

    try:
        resp = requests.get(FORECAST_URL, params=params, timeout=10)
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail="Weather API returned an error")
        data = resp.json()
        current = data.get("current")
        if not current:
            raise HTTPException(status_code=502, detail="Weather API response missing 'current' block")
        missing = [f for f in REQUIRED_CURRENT_FIELDS if f not in current]
        if missing:
            raise HTTPException(status_code=502, detail=f"Weather API response missing fields: {missing}")
    except requests.RequestException as e:
        raise HTTPException(status_code=502, detail=f"Failed to fetch weather: {e}")

    # Build response in the same format as the stored records
    # Use the WMO mapping from db.py
    WMO = {
        0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
        45: "Fog", 48: "Freezing fog",
        51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle",
        56: "Freezing drizzle", 57: "Heavy freezing drizzle",
        61: "Light rain", 63: "Rain", 65: "Heavy rain",
        66: "Freezing rain", 67: "Heavy freezing rain",
        71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
        80: "Light rain showers", 81: "Rain showers", 82: "Violent rain showers",
        85: "Light snow showers", 86: "Heavy snow showers",
        95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Severe thunderstorm with hail",
    }

    weather_code = current["weather_code"]
    record = {
        "city": city,
        "country": country,
        "latitude": lat,
        "longitude": lon,
        "temperature": current["temperature_2m"],
        "humidity": current["relative_humidity_2m"],
        "pressure": current["surface_pressure"],
        "wind_speed": current["wind_speed_10m"],
        "weather_code": weather_code,
        "condition": WMO.get(weather_code, "Unknown"),
        "observation_time": current["time"],
        "fetched_at": datetime.utcnow().isoformat() + "Z",
    }

    return {"data": record}
