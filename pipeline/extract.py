"""
extract.py
----------
Stage 1 of the pipeline: EXTRACT + VALIDATE (merged, per the simplified 4-task DAG).

Responsibilities:
- Resolve a city name to lat/lon (Open-Meteo Geocoding API)
- Call Open-Meteo's forecast API for current weather at that location
- Validate the HTTP response and check required fields are present

Raises WeatherAPIError on any failure so the caller (run_pipeline.py / later,
the Airflow task) can catch it, log it, and stop the pipeline cleanly rather
than passing bad data downstream.
"""

import os
import logging
import requests

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
WEATHERAPI_URL = "https://api.weatherapi.com/v1/current.json"

REQUIRED_CURRENT_FIELDS = [
    "temperature_2m",
    "relative_humidity_2m",
    "surface_pressure",
    "wind_speed_10m",
    "weather_code",
]


class WeatherAPIError(Exception):
    """Raised when the city can't be resolved or the weather API fails/returns bad data."""
    pass


def _map_weatherapi_code_to_wmo(code: int) -> int:
    """Map WeatherAPI.com condition codes to standard Open-Meteo WMO codes."""
    mapping = {
        1000: 0,     # Clear/Sunny -> Clear sky
        1003: 2,     # Partly cloudy -> Partly cloudy
        1006: 3,     # Cloudy -> Overcast
        1009: 3,     # Overcast -> Overcast
        1030: 45,    # Mist -> Fog
        1063: 61,    # Patchy rain possible -> Light rain
        1066: 71,    # Patchy snow possible -> Light snow
        1069: 61,    # Patchy sleet possible -> Light rain
        1072: 56,    # Patchy freezing drizzle possible -> Freezing drizzle
        1087: 95,    # Thundery outbreaks possible -> Thunderstorm
        1114: 75,    # Blowing snow -> Heavy snow
        1117: 75,    # Blizzard -> Heavy snow
        1135: 45,    # Fog -> Fog
        1147: 48,    # Freezing fog -> Freezing fog
        1150: 51,    # Patchy light drizzle -> Light drizzle
        1153: 51,    # Light drizzle -> Light drizzle
        1168: 56,    # Freezing drizzle -> Freezing drizzle
        1171: 57,    # Heavy freezing drizzle -> Heavy freezing drizzle
        1180: 61,    # Patchy light rain -> Light rain
        1183: 61,    # Light rain -> Light rain
        1186: 63,    # Moderate rain at times -> Rain
        1189: 63,    # Moderate rain -> Rain
        1192: 65,    # Heavy rain at times -> Heavy rain
        1195: 65,    # Heavy rain -> Heavy rain
        1198: 66,    # Light freezing rain -> Freezing rain
        1201: 67,    # Moderate or heavy freezing rain -> Heavy freezing rain
        1204: 61,    # Light sleet -> Light rain
        1207: 65,    # Moderate or heavy sleet -> Heavy rain
        1210: 71,    # Patchy light snow -> Light snow
        1213: 71,    # Light snow -> Light snow
        1216: 73,    # Patchy moderate snow -> Snow
        1219: 73,    # Moderate snow -> Snow
        1222: 75,    # Patchy heavy snow -> Heavy snow
        1225: 75,    # Heavy snow -> Heavy snow
        1237: 77,    # Ice pellets -> Snow grains
        1240: 80,    # Light rain shower -> Light rain showers
        1243: 81,    # Moderate or heavy rain shower -> Rain showers
        1246: 82,    # Torrential rain shower -> Violent rain showers
        1249: 80,    # Light sleet showers -> Light rain showers
        1252: 81,    # Moderate or heavy sleet showers -> Rain showers
        1255: 85,    # Light snow showers -> Light snow showers
        1258: 86,    # Moderate or heavy snow showers -> Heavy snow showers
        1261: 85,    # Light showers of ice pellets -> Light snow showers
        1264: 86,    # Moderate or heavy showers of ice pellets -> Heavy snow showers
        1273: 95,    # Patchy light rain with thunder -> Thunderstorm
        1276: 95,    # Moderate or heavy rain with thunder -> Thunderstorm
        1279: 95,    # Patchy light snow with thunder -> Thunderstorm
        1282: 95,    # Moderate or heavy snow with thunder -> Thunderstorm
    }
    return mapping.get(code, 0)


def fetch_weatherapi(query: str) -> dict:
    """Call WeatherAPI.com for current weather. Returns normalized dict matching extract() shape."""
    api_key = os.getenv("WEATHERAPI_KEY")
    if not api_key:
        raise WeatherAPIError("WEATHERAPI_KEY not set")

    params = {
        "key": api_key,
        "q": query,
        "aqi": "no",
    }
    resp = requests.get(WEATHERAPI_URL, params=params, timeout=6)

    if resp.status_code != 200:
        raise WeatherAPIError(f"WeatherAPI.com returned HTTP {resp.status_code}")

    data = resp.json()
    loc = data.get("location", {})
    cur = data.get("current", {})

    if not loc or not cur:
        raise WeatherAPIError("WeatherAPI.com response missing 'location' or 'current' block")

    condition = cur.get("condition", {})
    weather_code = _map_weatherapi_code_to_wmo(condition.get("code", 1000))

    return {
        "location": {
            "name": loc["name"],
            "country": loc.get("country", ""),
            "latitude": loc["lat"],
            "longitude": loc["lon"],
        },
        "raw": {
            "current": {
                "temperature_2m": cur["temp_c"],
                "relative_humidity_2m": cur["humidity"],
                "surface_pressure": cur["pressure_mb"],
                "wind_speed_10m": cur["wind_kph"],
                "weather_code": weather_code,
                "time": loc["localtime"].replace(" ", "T"),
            },
            "timezone": loc.get("tz_id"),
        },
    }


def geocode_city(city_name: str) -> dict:
    """Resolve a city name to {name, country, latitude, longitude}."""
    resp = requests.get(GEOCODE_URL, params={"name": city_name, "count": 1}, timeout=10)

    if resp.status_code != 200:
        raise WeatherAPIError(f"Geocoding API returned HTTP {resp.status_code} for '{city_name}'")

    data = resp.json()
    results = data.get("results")
    if not results:
        raise WeatherAPIError(f"No location found for city '{city_name}'")

    top = results[0]
    return {
        "name": top["name"],
        "country": top.get("country", ""),
        "latitude": top["latitude"],
        "longitude": top["longitude"],
    }


def fetch_current_weather(latitude: float, longitude: float) -> dict:
    """Call Open-Meteo for current weather at a given lat/lon. Returns raw API JSON."""
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "current": ",".join(REQUIRED_CURRENT_FIELDS),
        "timezone": "auto",
    }
    resp = requests.get(FORECAST_URL, params=params, timeout=10)

    if resp.status_code != 200:
        raise WeatherAPIError(f"Weather API returned HTTP {resp.status_code}")

    data = resp.json()
    current = data.get("current")
    if not current:
        raise WeatherAPIError("Weather API response missing 'current' block")

    missing = [f for f in REQUIRED_CURRENT_FIELDS if f not in current]
    if missing:
        raise WeatherAPIError(f"Weather API response missing fields: {missing}")

    return data


def fetch_current_weather_by_coords(latitude: float, longitude: float) -> dict:
    """Try Open-Meteo first, fall back to WeatherAPI.com on failure. Returns raw 'current' block."""
    try:
        data = fetch_current_weather(latitude, longitude)
        return data["current"]
    except (WeatherAPIError, requests.RequestException) as e:
        logging.warning(f"Open-Meteo fetch failed for ({latitude}, {longitude}): {e}")
        api_key = os.getenv("WEATHERAPI_KEY")
        if not api_key:
            raise WeatherAPIError("Open-Meteo failed and WEATHERAPI_KEY not set for fallback")
        try:
            result = fetch_weatherapi(f"{latitude},{longitude}")
            return result["raw"]["current"]
        except (WeatherAPIError, requests.RequestException) as e2:
            logging.warning(f"WeatherAPI.com fallback failed for ({latitude}, {longitude}): {e2}")
            raise WeatherAPIError(f"Both providers failed: Open-Meteo: {e}; WeatherAPI: {e2}")


def extract(city_name: str) -> dict:
    """
    Full extract stage for one city.
    Returns a dict combining location info + raw current-weather API response.
    Tries Open-Meteo first, falls back to WeatherAPI.com if available.
    """
    # Try Open-Meteo first
    try:
        location = geocode_city(city_name)
        raw_weather = fetch_current_weather(location["latitude"], location["longitude"])
        return {
            "location": location,
            "raw": raw_weather,
        }
    except (WeatherAPIError, requests.RequestException) as e:
        logging.warning(f"Open-Meteo extract failed for '{city_name}': {e}")

    # Fall back to WeatherAPI.com
    api_key = os.getenv("WEATHERAPI_KEY")
    if not api_key:
        raise WeatherAPIError(f"Open-Meteo failed and WEATHERAPI_KEY not set for fallback: {e}")

    try:
        result = fetch_weatherapi(city_name)
        # Normalize to match the shape expected by transform.py
        location = result["location"]
        raw = {
            "current": result["raw"]["current"]
        }
        return {
            "location": location,
            "raw": raw,
        }
    except (WeatherAPIError, requests.RequestException) as e2:
        logging.warning(f"WeatherAPI.com fallback failed for '{city_name}': {e2}")
        raise WeatherAPIError(f"Both providers failed: Open-Meteo: {e}; WeatherAPI: {e2}")


if __name__ == "__main__":
    # Quick manual test: python extract.py
    import json
    result = extract("Mumbai")
    print(json.dumps(result, indent=2))
    