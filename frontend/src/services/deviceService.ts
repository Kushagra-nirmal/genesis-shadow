import { api } from './apiClient';
import type { Device, CapabilityAssessment, HealthStatus } from '../types';

export const deviceService = {
  async getSystemHealth(): Promise<HealthStatus> {
    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timeoutId = controller ? setTimeout(() => controller.abort(), 3500) : null;
    try {
      return await api.get<HealthStatus>('/health', {
        skipAuth: true,
        signal: controller?.signal,
      });
    } finally {
      if (timeoutId) clearTimeout(timeoutId);
    }
  },

  async listDevices(): Promise<Device[]> {
    const raw = await api.get<any[]>('/devices');
    return (raw || []).map((d) => ({
      ...d,
      id: d.id || d.device_id || '',
      device_id: d.device_id || d.id || '',
      created_at: d.created_at || d.registered_at || new Date().toISOString(),
      revoked: d.revoked ?? (d.identity_status === 'REVOKED' || !d.is_active),
    }));
  },

  async getDevice(deviceId: string): Promise<Device> {
    const d = await api.get<any>(`/devices/${encodeURIComponent(deviceId)}`);
    return {
      ...d,
      id: d.id || d.device_id || '',
      device_id: d.device_id || d.id || '',
      created_at: d.created_at || d.registered_at || new Date().toISOString(),
      revoked: d.revoked ?? (d.identity_status === 'REVOKED' || !d.is_active),
    };
  },

  async getDeviceCapability(deviceId: string): Promise<CapabilityAssessment> {
    const raw = await api.get<any>(`/devices/${encodeURIComponent(deviceId)}/capability`);
    if (!raw) return raw;
    const tier = raw.tier || raw.classification || 'INSUFFICIENT_DATA';
    const reasonsList = Array.isArray(raw.reasons) ? raw.reasons.join('; ') : (raw.reason || '');
    const cpu = raw.metrics_used?.cpu_percent ?? raw.cpu_percent ?? null;
    const ram = raw.metrics_used?.memory_percent ?? raw.ram_percent_used ?? null;
    const disk = raw.metrics_used?.disk_percent ?? raw.disk_percent_used ?? null;
    const battery = raw.metrics_used?.battery_percent ?? raw.battery_percent ?? null;

    return {
      device_id: raw.device_id || deviceId,
      tier,
      evaluated_at: raw.evaluated_at || new Date().toISOString(),
      reason: reasonsList || 'No capability evaluation reasons provided.',
      metrics_used: {
        cpu_percent: cpu,
        memory_percent: ram,
        disk_percent: disk,
        battery_percent: battery,
      },
    };
  },
};
