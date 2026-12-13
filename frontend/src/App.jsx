import { useEffect, useState, useCallback } from "react";
import AnalyticsPanel from "./components/AnalyticsPanel.jsx";
import RecentCities from "./components/RecentCities.jsx";
import SearchBar from "./components/SearchBar.jsx";
import StepTracker from "./components/StepTracker.jsx";
import WeatherBackground from "./components/WeatherBackground.jsx";
import WeatherCard from "./components/WeatherCard.jsx";
import { useRecent } from "./useRecent.js";
import { usePipeline } from "./usePipeline.js";
import { getWeatherByCoords } from "./api.js";
import { isNightAt, sceneKind } from "./weatherUtils.js";

const IDLE_SCENE = { kind: "idle", night: false };

export default function App() {
  const { phase, city, stages, message, data, source, elapsedMs, error, search } = usePipeline();
  const recent = useRecent(phase === "done" ? `${data?.city}:${data?.fetched_at}` : "");
  const busy = phase === "loading" || phase === "running";

  // Separate state for geolocation-based weather data
  const [geoData, setGeoData] = useState(null);
  const [geoError, setGeoError] = useState(null);
  const [geoLoading, setGeoLoading] = useState(false);

  // The background follows the weather of the city on screen, and keeps the last scene while a new search runs.
  const [scene, setScene] = useState(IDLE_SCENE);

  // Determine what data to show: geoData takes priority, then pipeline data
  const displayData = geoData ?? data;
  const displaySource = geoData ? "geolocation" : source;
  const displayPhase = geoData ? "done" : phase;
  const displayError = geoError ?? error;

  useEffect(() => {
    if (displayPhase === "done" && displayData) {
      setScene({ kind: sceneKind(displayData.weather_code), night: isNightAt(displayData.observation_time) });
    }
  }, [displayPhase, displayData]);

  const pickRecent = (name) => {
    window.scrollTo({ top: 0, behavior: "smooth" });
    // Clear geolocation data when user picks a recent city
    setGeoData(null);
    setGeoError(null);
    search(name);
  };

  // Handle geolocation-based weather fetch
  const handleGeoSearch = useCallback(async (lat, lon) => {
    setGeoLoading(true);
    setGeoError(null);
    try {
      const result = await getWeatherByCoords(lat, lon);
      if (result?.data) {
        setGeoData(result.data);
        // Clear any previous pipeline error when geo succeeds
        setGeoError(null);
      }
    } catch (e) {
      // Error handling - don't clear existing weather data
      setGeoError(e.message || "Failed to fetch weather for your location.");
    } finally {
      setGeoLoading(false);
    }
  }, []);

  // Pass combined busy state to SearchBar
  const isBusy = busy || geoLoading;

  return (
    <>
      <WeatherBackground kind={scene.kind} night={scene.night} />
      <main className="page">
        <header className="hero">
          <h1>WeatherWatch</h1>
          <p>An on-demand data pipeline: Airflow, PostgreSQL and Spark</p>
        </header>

        <SearchBar
          onSearch={search}
          onGeoSearch={handleGeoSearch}
          busy={isBusy}
        />

        {displayPhase === "loading" && <p className="status">{message}</p>}

        {displayPhase === "running" && <StepTracker stages={stages} message={message} />}

        {displayPhase === "error" && displayError && (
          <>
            {stages.some((s) => s.state !== "pending") && <StepTracker stages={stages} message="" failed />}
            <div className="card error" role="alert">
              {displayError}
            </div>
          </>
        )}

        {displayPhase === "done" && displayData && (
          <WeatherCard data={displayData} source={displaySource} elapsedMs={elapsedMs} />
        )}

        <RecentCities
          cities={recent}
          activeCity={displayPhase === "done" ? displayData?.city : city}
          busy={isBusy}
          onPick={pickRecent}
        />

        <AnalyticsPanel focusCity={displayPhase === "done" ? displayData?.city : null} />

        <footer style={{ marginTop: '40px', paddingTop: '20px', borderTop: '1px solid var(--line)', textAlign: 'center', fontSize: '0.8rem', color: 'var(--muted)' }}>
          Developed by Mohit Kotwal · <a href="https://github.com/mohitto099/WeatherWatch" target="_blank" rel="noopener noreferrer" style={{ color: 'var(--muted)', textDecoration: 'underline' }}>GitHub</a>
        </footer>
      </main>
    </>
  );
}