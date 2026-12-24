import { describe, it, expect } from 'vitest';
import { formatUptime, formatTelemetryTimestamp } from '../utils/telemetry';

describe('Telemetry Utilities & Sanity Validation', () => {
  describe('formatUptime', () => {
    it('formats valid seconds to hours', () => {
      expect(formatUptime(3600)).toBe('1.0 hrs');
      expect(formatUptime(7200)).toBe('2.0 hrs');
      expect(formatUptime(5400)).toBe('1.5 hrs');
    });

    it('formats valid direct hours', () => {
      expect(formatUptime(null, 12.5)).toBe('12.5 hrs');
      expect(formatUptime(undefined, 0)).toBe('0.0 hrs');
    });

    it('handles null, undefined, NaN, and negative values safely without returning NaN', () => {
      expect(formatUptime(null)).toBe('Unavailable');
      expect(formatUptime(undefined)).toBe('Unavailable');
      expect(formatUptime(NaN)).toBe('Unavailable');
      expect(formatUptime(-100)).toBe('Unavailable');
      expect(formatUptime(Infinity)).toBe('Unavailable');
      expect(formatUptime(-Infinity)).toBe('Unavailable');
    });
  });

  describe('formatTelemetryTimestamp', () => {
    it('formats valid timestamp string', () => {
      const ts = new Date('2026-11-01T10:00:00Z').toISOString();
      const formatted = formatTelemetryTimestamp(ts);
      expect(formatted).not.toBe('Unavailable');
      expect(formatted).not.toBe('Invalid Date');
    });

    it('returns Unavailable for missing, null, or malformed strings', () => {
      expect(formatTelemetryTimestamp(null)).toBe('Unavailable');
      expect(formatTelemetryTimestamp(undefined)).toBe('Unavailable');
      expect(formatTelemetryTimestamp('')).toBe('Unavailable');
      expect(formatTelemetryTimestamp('not-a-valid-date')).toBe('Unavailable');
    });

    it('detects far-future timestamps (clock desynchronization)', () => {
      const farFuture = new Date(Date.now() + 24 * 3600 * 1000).toISOString();
      expect(formatTelemetryTimestamp(farFuture)).toBe('Clock desynchronized');
    });
  });
});
