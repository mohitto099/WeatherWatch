import { useState, useCallback } from "react";

/**
 * Hook for browser geolocation.
 * Does NOT auto-prompt on mount; call requestLocation() when the user clicks "Use My Location".
 *
 * Returns:
 *   coords: { latitude, longitude } | null
 *   loading: boolean (true while the browser is locating)
 *   error: string | null (user-facing error message)
 *   requestLocation: () => Promise<void> - triggers the geolocation prompt
 */
export function useGeolocation() {
  const [coords, setCoords] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const requestLocation = useCallback(() => {
    if (!navigator.geolocation) {
      setError("Geolocation is not supported by your browser.");
      return;
    }

    setLoading(true);
    setError(null);

    navigator.geolocation.getCurrentPosition(
      (position) => {
        setCoords({
          latitude: position.coords.latitude,
          longitude: position.coords.longitude,
        });
        setLoading(false);
      },
      (err) => {
        let message;
        switch (err.code) {
          case err.PERMISSION_DENIED: // 1
            message = "Location permission was denied. Please enable it in your browser settings.";
            break;
          case err.POSITION_UNAVAILABLE: // 2
            message = "Location information is unavailable. Please try again.";
            break;
          case err.TIMEOUT: // 3
            message = "Location request timed out. Please try again.";
            break;
          default:
            message = "An unknown error occurred while getting your location.";
        }
        setError(message);
        setLoading(false);
      },
      {
        enableHighAccuracy: false,
        timeout: 10000,
        maximumAge: 300000,
      }
    );
  }, []);

  return { coords, loading, error, requestLocation };
}