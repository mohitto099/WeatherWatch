import React, { useState, useEffect } from "react";
import { useGeolocation } from "../hooks/useGeolocation.js";

const SUGGESTIONS = ["Mumbai", "London", "Tokyo", "New York"];

export default function SearchBar({ onSearch, onGeoSearch, busy }) {
  const [value, setValue] = useState("");
  const { coords, loading: geoLoading, error: geoError, requestLocation } = useGeolocation();

  const submit = (e) => {
    e.preventDefault();
    onSearch(value);
  };

  const handleGeoClick = () => {
    requestLocation();
  };

  useEffect(() => {
    if (coords) {
      onGeoSearch(coords.latitude, coords.longitude);
    }
  }, [coords, onGeoSearch]);

  const isGeoBusy = busy || geoLoading;

  return (
    <div className="search">
      <form onSubmit={submit} className="search-row">
        <input
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder="Search a city, e.g. Mumbai"
          aria-label="City name"
          maxLength={100}
          disabled={isGeoBusy}
        />
        <button type="submit" disabled={isGeoBusy || !value.trim()}>
          {busy ? "Working..." : "Get weather"}
        </button>
      </form>

      <div className="geo-row">
        <button
          type="button"
          className="geo-btn"
          onClick={handleGeoClick}
          disabled={isGeoBusy}
          aria-label="Use my current location"
        >
          {geoLoading ? "Locating..." : "Use My Location"}
        </button>
        {geoError && <span className="geo-error" role="alert">{geoError}</span>}
      </div>

      <div className="chips">
        <span>Try:</span>
        {SUGGESTIONS.map((c) => (
          <button
            key={c}
            type="button"
            className="chip"
            disabled={busy}
            onClick={() => {
              setValue(c);
              onSearch(c);
            }}
          >
            {c}
          </button>
        ))}
      </div>
    </div>
  );
}
