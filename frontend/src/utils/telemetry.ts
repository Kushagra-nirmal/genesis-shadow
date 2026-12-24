/**
 * Utilities for formatting and validating hardware telemetry metrics and timestamps.
 */

export function formatUptime(seconds?: number | null, hours?: number | null): string {
  let totalHours: number | null = null;
  if (typeof hours === 'number' && Number.isFinite(hours) && hours >= 0) {
    totalHours = hours;
  } else if (typeof seconds === 'number' && Number.isFinite(seconds) && seconds >= 0) {
    totalHours = seconds / 3600;
  }

  if (totalHours === null || !Number.isFinite(totalHours)) {
    return 'Unavailable';
  }
  return `${totalHours.toFixed(1)} hrs`;
}

export function formatTelemetryTimestamp(rawTs?: string | Date | null): string {
  if (!rawTs) return 'Unavailable';
  const date = new Date(rawTs);
  const time = date.getTime();
  if (isNaN(time)) return 'Unavailable';

  // Sanity check future timestamp (clock drift > 5 min into the future)
  const now = Date.now();
  if (time > now + 300000) {
    return 'Clock desynchronized';
  }

  return date.toLocaleTimeString();
}
