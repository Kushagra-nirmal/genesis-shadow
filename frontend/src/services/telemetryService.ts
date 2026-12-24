import { api } from './apiClient';
import type { Telemetry, TelemetryExplanation } from '../types';
export { formatUptime, formatTelemetryTimestamp } from '../utils/telemetry';

export const telemetryService = {
  async getLatestTelemetry(deviceId: string): Promise<Telemetry | null> {
    try {
      const raw = await api.get<any>(`/devices/${encodeURIComponent(deviceId)}/telemetry/latest`);
      if (!raw) return null;

      const rawUptimeHours = raw.snapshot?.system?.uptime_hours ?? raw.uptime_hours;
      const rawUptimeSeconds = raw.uptime_seconds ?? (typeof rawUptimeHours === 'number' ? rawUptimeHours * 3600 : null);
      const recordedAt = raw.recorded_at || raw.timestamp || raw.snapshot?.captured_at || '';

      return {
        id: raw.id,
        device_id: raw.device_id || deviceId,
        cpu_percent: typeof raw.cpu_percent === 'number' && Number.isFinite(raw.cpu_percent)
          ? raw.cpu_percent
          : (raw.snapshot?.cpu?.percent_usage ?? 0),
        memory_percent: typeof raw.memory_percent === 'number' && Number.isFinite(raw.memory_percent)
          ? raw.memory_percent
          : (raw.snapshot?.memory?.percent_used ?? 0),
        disk_percent: typeof raw.disk_percent === 'number' && Number.isFinite(raw.disk_percent)
          ? raw.disk_percent
          : (raw.snapshot?.disk?.percent_used ?? 0),
        battery_percent: raw.battery_percent ?? raw.snapshot?.battery?.percent ?? null,
        is_charging: raw.is_charging ?? raw.snapshot?.battery?.is_plugged_in ?? null,
        uptime_seconds: rawUptimeSeconds,
        uptime_hours: typeof rawUptimeHours === 'number' ? rawUptimeHours : (typeof rawUptimeSeconds === 'number' ? rawUptimeSeconds / 3600 : null),
        recorded_at: recordedAt,
        timestamp: raw.timestamp || recordedAt,
        snapshot: raw.snapshot,
        network_type: raw.network_type || null,
        created_at: raw.created_at || recordedAt,
      };
    } catch (err: any) {
      if (err.status === 404) {
        return null;
      }
      throw err;
    }
  },

  async explainTelemetry(deviceId: string): Promise<TelemetryExplanation | null> {
    try {
      const res = await api.get<any>(`/devices/${encodeURIComponent(deviceId)}/telemetry/explain`);
      if (!res) return null;
      return {
        ...res,
        explanation: res.explanation || res.summary || '',
        summary: res.summary || res.explanation || '',
        recommendations: res.recommendations || [],
        generated_at: res.generated_at || new Date().toISOString(),
      };
    } catch (err: any) {
      if (err.status === 404) {
        return null;
      }
      throw err;
    }
  },
};
