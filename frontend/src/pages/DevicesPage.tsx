import React, { useState, useEffect } from 'react';
import {
  Activity,
  Cpu,
  HardDrive,
  Battery,
  Server,
  Zap,
  ShieldCheck,
  ShieldAlert,
  Sparkles,
  RefreshCw,
  Info,
} from 'lucide-react';
import { Header } from '../components/layout/Header';
import { MetricCard } from '../components/common/MetricCard';
import { StatusBadge } from '../components/common/StatusBadge';
import { LoadingSpinner } from '../components/common/LoadingSpinner';
import { EmptyState } from '../components/common/EmptyState';
import { deviceService } from '../services/deviceService';
import { telemetryService } from '../services/telemetryService';
import { formatUptime, formatTelemetryTimestamp } from '../utils/telemetry';
import { useAuth } from '../context/AuthContext';
import { useSettings } from '../context/SettingsContext';
import type { Device, Telemetry, CapabilityAssessment, TelemetryExplanation } from '../types';

export const DevicesPage: React.FC = () => {
  const { isUnlocked } = useAuth();
  const { refreshInterval } = useSettings();

  const [devices, setDevices] = useState<Device[]>([]);
  const [selectedDevice, setSelectedDevice] = useState<Device | null>(null);
  const [telemetry, setTelemetry] = useState<Telemetry | null>(null);
  const [capability, setCapability] = useState<CapabilityAssessment | null>(null);
  const [explanation, setExplanation] = useState<TelemetryExplanation | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!isUnlocked) return;
    loadDevices();
  }, [isUnlocked]);

  useEffect(() => {
    if (!selectedDevice) return;
    loadDeviceMetrics(selectedDevice.id);

    const interval = setInterval(() => {
      loadDeviceMetrics(selectedDevice.id, true);
    }, refreshInterval);

    return () => clearInterval(interval);
  }, [selectedDevice, refreshInterval]);

  const loadDevices = async () => {
    setIsLoading(true);
    setError(null);
    try {
      const list = await deviceService.listDevices();
      setDevices(list);
      if (list.length > 0 && !selectedDevice) {
        setSelectedDevice(list[0]);
      }
    } catch (err: any) {
      setError(err.message || 'Failed to fetch enrolled devices');
    } finally {
      setIsLoading(false);
    }
  };

  const loadDeviceMetrics = async (deviceId: string, background: boolean = false) => {
    if (!background) setIsRefreshing(true);
    try {
      const [telem, cap, exp] = await Promise.all([
        telemetryService.getLatestTelemetry(deviceId),
        deviceService.getDeviceCapability(deviceId).catch(() => null),
        telemetryService.explainTelemetry(deviceId).catch(() => null),
      ]);
      setTelemetry(telem);
      setCapability(cap);
      setExplanation(exp);
      setError(null);
    } catch (err: any) {
      setError(err.message || 'Failed to load telemetry metrics');
    } finally {
      if (!background) setIsRefreshing(false);
    }
  };

  return (
    <div className="flex-1 flex flex-col h-full overflow-hidden">
      <Header
        title="Device Telemetry & Monitoring"
        subtitle="Hardware resource monitoring, dynamic capability classification, and AI explanations"
      />

      <div className="flex-1 flex overflow-hidden">
        {/* Left: Device Selection List */}
        <div className="w-80 bg-slate-950/60 border-r border-slate-800 flex flex-col justify-between shrink-0">
          <div className="p-4 border-b border-slate-800 flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Enrolled Devices ({devices.length})
            </h3>
            <button
              onClick={() => selectedDevice && loadDeviceMetrics(selectedDevice.id)}
              disabled={isRefreshing}
              className="p-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-slate-300 transition"
              title="Refresh Telemetry"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isRefreshing ? 'animate-spin text-indigo-400' : ''}`} />
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-2 space-y-1.5">
            {isLoading ? (
              <LoadingSpinner size="sm" label="Loading devices..." />
            ) : devices.length === 0 ? (
              <p className="text-xs text-slate-500 text-center py-6">No enrolled devices</p>
            ) : (
              devices.map((d) => (
                <button
                  key={d.id}
                  onClick={() => setSelectedDevice(d)}
                  className={`w-full text-left p-3.5 rounded-xl text-xs font-medium transition duration-150 flex flex-col gap-2 ${
                    selectedDevice?.id === d.id
                      ? 'bg-indigo-950/70 border border-indigo-800/80 text-indigo-200'
                      : 'text-slate-400 hover:text-slate-200 hover:bg-slate-900 border border-slate-800/60'
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-slate-200">{d.name}</span>
                    {d.revoked ? (
                      <span className="px-1.5 py-0.5 rounded text-[10px] font-mono bg-rose-950 text-rose-300 border border-rose-800">
                        Revoked
                      </span>
                    ) : (
                      <span className="px-1.5 py-0.5 rounded text-[10px] font-mono bg-emerald-950 text-emerald-300 border border-emerald-800">
                        Active
                      </span>
                    )}
                  </div>
                  <div className="flex items-center justify-between text-[10px] text-slate-500 font-mono">
                    <span>Type: {d.device_type}</span>
                    <span>ID: {((d.id || (d as any).device_id || '')).slice(0, 8)}...</span>
                  </div>
                </button>
              ))
            )}
          </div>
        </div>

        {/* Right: Telemetry & Capability View */}
        <div className="flex-1 overflow-y-auto p-8 space-y-6 bg-slate-900/30">
          {error && (
            <div className="p-4 bg-rose-950/30 border border-rose-900 rounded-xl text-rose-300 text-xs">
              {error}
            </div>
          )}

          {selectedDevice ? (
            <div className="space-y-6 max-w-5xl">
              {/* Device Identity Header */}
              <div className="p-6 rounded-2xl bg-slate-900/60 border border-slate-800 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
                <div>
                  <div className="flex items-center gap-2">
                    <h2 className="text-xl font-bold text-slate-100">{selectedDevice.name}</h2>
                    {selectedDevice.revoked ? (
                      <ShieldAlert className="w-5 h-5 text-rose-400" />
                    ) : (
                      <ShieldCheck className="w-5 h-5 text-emerald-400" />
                    )}
                  </div>
                  <p className="mt-1 text-xs text-slate-400 font-mono">
                    Device ID: {selectedDevice.id || (selectedDevice as any).device_id} | Enrolled: {new Date(selectedDevice.created_at || (selectedDevice as any).registered_at || Date.now()).toLocaleString()}
                  </p>
                </div>

                {capability && (
                  <div className="flex items-center gap-2 bg-slate-950 p-2.5 rounded-xl border border-slate-800">
                    <span className="text-xs text-slate-400">Capability Tier:</span>
                    <StatusBadge status={capability.tier} type="capability" />
                  </div>
                )}
              </div>

              {/* Real Hardware Telemetry Gauges */}
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-4 flex items-center gap-2">
                  <Activity className="w-4 h-4 text-indigo-400" />
                  Live Hardware Metrics
                </h3>

                {telemetry ? (
                  <div className="space-y-4">
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                      <MetricCard
                        title="CPU Utilization"
                        value={(telemetry.cpu_percent ?? 0).toFixed(1)}
                        unit="%"
                        percent={telemetry.cpu_percent ?? 0}
                        icon={<Cpu className="w-5 h-5" />}
                        subtitle="Processor Activity"
                      />
                      <MetricCard
                        title="Memory Used"
                        value={(telemetry.memory_percent ?? 0).toFixed(1)}
                        unit="%"
                        percent={telemetry.memory_percent ?? 0}
                        colorScheme="sky"
                        icon={<Activity className="w-5 h-5" />}
                        subtitle="RAM Allocation"
                      />
                      <MetricCard
                        title="Disk Utilization"
                        value={(telemetry.disk_percent ?? 0).toFixed(1)}
                        unit="%"
                        percent={telemetry.disk_percent ?? 0}
                        colorScheme="amber"
                        icon={<HardDrive className="w-5 h-5" />}
                        subtitle="Primary Storage"
                      />
                      <MetricCard
                        title="Battery Level"
                        value={telemetry.battery_percent !== null && telemetry.battery_percent !== undefined ? telemetry.battery_percent.toFixed(0) : 'AC Power'}
                        unit={telemetry.battery_percent !== null && telemetry.battery_percent !== undefined ? '%' : ''}
                        percent={telemetry.battery_percent ?? 100}
                        colorScheme="emerald"
                        icon={telemetry.is_charging ? <Zap className="w-5 h-5" /> : <Battery className="w-5 h-5" />}
                        subtitle={telemetry.is_charging ? 'Connected to Power' : 'Running on Battery'}
                      />
                    </div>

                    <div className="p-4 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-400 flex flex-wrap items-center justify-between gap-3">
                      <span>Uptime: {formatUptime(telemetry.uptime_seconds, telemetry.uptime_hours)}</span>
                      <span>Recorded At: {formatTelemetryTimestamp(telemetry.recorded_at || telemetry.timestamp)}</span>
                      {telemetry.network_type && <span>Network: {telemetry.network_type}</span>}
                    </div>
                  </div>
                ) : (
                  <EmptyState
                    title="Telemetry unavailable"
                    description="Waiting for Windows agent report on this device. Start windows-agent/run_agent.py to publish metrics."
                    icon={<Activity className="w-8 h-8 text-slate-500" />}
                  />
                )}
              </div>

              {/* Dynamic Capability Assessment Card */}
              {capability && (
                <div className="p-6 rounded-2xl bg-slate-900/60 border border-slate-800 space-y-3">
                  <div className="flex items-center justify-between">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400 flex items-center gap-2">
                      <ShieldCheck className="w-4 h-4 text-emerald-400" />
                      Dynamic Capability Assessment
                    </h3>
                    <StatusBadge status={capability.tier} type="capability" />
                  </div>

                  <p className="text-sm text-slate-200 leading-relaxed">{capability.reason}</p>

                  <div className="pt-2 flex flex-wrap gap-4 text-xs text-slate-400 font-mono">
                    {capability.metrics_used?.cpu_percent !== undefined && capability.metrics_used?.cpu_percent !== null && (
                      <span>Evaluated CPU: {capability.metrics_used.cpu_percent}%</span>
                    )}
                    {capability.metrics_used?.memory_percent !== undefined && capability.metrics_used?.memory_percent !== null && (
                      <span>Evaluated RAM: {capability.metrics_used.memory_percent}%</span>
                    )}
                    {capability.metrics_used?.battery_percent !== undefined && capability.metrics_used?.battery_percent !== null && (
                      <span>Evaluated Battery: {capability.metrics_used.battery_percent}%</span>
                    )}
                  </div>
                </div>
              )}

              {/* AI Telemetry Explanation */}
              {explanation && (
                <div className="p-6 rounded-2xl bg-indigo-950/20 border border-indigo-900/50 space-y-3">
                  <div className="flex items-center gap-2 text-indigo-300">
                    <Sparkles className="w-4 h-4" />
                    <h3 className="text-xs font-semibold uppercase tracking-wider">
                      AI Diagnostic Telemetry Summary
                    </h3>
                  </div>

                  <p className="text-xs text-slate-200 leading-relaxed whitespace-pre-wrap">
                    {explanation.explanation}
                  </p>

                  {explanation.recommendations && explanation.recommendations.length > 0 && (
                    <div className="mt-3 pt-3 border-t border-indigo-900/40">
                      <h4 className="text-xs font-semibold text-indigo-300 mb-2">Recommendations:</h4>
                      <ul className="list-disc list-inside space-y-1 text-xs text-slate-300">
                        {explanation.recommendations.map((rec, i) => (
                          <li key={i}>{rec}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}
            </div>
          ) : (
            <EmptyState
              title="No device selected"
              description="Select an enrolled device from the left panel to inspect its live hardware metrics."
              icon={<Server className="w-8 h-8 text-slate-500" />}
            />
          )}
        </div>
      </div>
    </div>
  );
};
