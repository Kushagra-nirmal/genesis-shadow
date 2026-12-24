import React, { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import {
  Cpu,
  HardDrive,
  Activity,
  Brain,
  CheckSquare,
  Shield,
  MessageSquare,
  Server,
  ArrowRight,
  ShieldAlert,
} from 'lucide-react';
import { Header } from '../components/layout/Header';
import { MetricCard } from '../components/common/MetricCard';
import { LoadingSpinner } from '../components/common/LoadingSpinner';
import { deviceService } from '../services/deviceService';
import { telemetryService } from '../services/telemetryService';
import { formatUptime, formatTelemetryTimestamp } from '../utils/telemetry';
import { memoryService } from '../services/memoryService';
import { taskService } from '../services/taskService';
import { securityService } from '../services/securityService';
import { useAuth } from '../context/AuthContext';
import { useSettings } from '../context/SettingsContext';
import type { Device, Telemetry, PersonalMemory, TaskPlanResponse, ProposalResponse, AuditLogResponse } from '../types';

export const DashboardPage: React.FC = () => {
  const { isUnlocked } = useAuth();
  const { refreshInterval } = useSettings();

  const [devices, setDevices] = useState<Device[]>([]);
  const [activeTelemetry, setActiveTelemetry] = useState<Telemetry | null>(null);
  const [stagedMemories, setStagedMemories] = useState<PersonalMemory[]>([]);
  const [approvedMemories, setApprovedMemories] = useState<PersonalMemory[]>([]);
  const [taskPlans, setTaskPlans] = useState<TaskPlanResponse[]>([]);
  const [pendingApprovals, setPendingApprovals] = useState<ProposalResponse[]>([]);
  const [recentAudits, setRecentAudits] = useState<AuditLogResponse[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchDashboardData = async () => {
    if (!isUnlocked) return;
    try {
      const [devList, stagedList, appList, plans, approvals, audits] = await Promise.all([
        deviceService.listDevices().catch(() => [] as Device[]),
        memoryService.listMemories({ status: 'STAGED_FOR_APPROVAL' }).catch(() => [] as PersonalMemory[]),
        memoryService.listMemories({ status: 'APPROVED' }).catch(() => [] as PersonalMemory[]),
        taskService.listTaskPlans().catch(() => [] as TaskPlanResponse[]),
        securityService.listApprovals('PENDING').catch(() => [] as ProposalResponse[]),
        securityService.listAuditLogs().catch(() => [] as AuditLogResponse[]),
      ]);

      setDevices(devList);
      setStagedMemories(stagedList);
      setApprovedMemories(appList);
      setTaskPlans(plans);
      setPendingApprovals(approvals);
      setRecentAudits(audits.slice(0, 5));

      // Fetch telemetry for first active device if available
      if (devList.length > 0) {
        const primary = devList.find((d) => !d.revoked) || devList[0];
        const primaryId = primary?.id || (primary as any)?.device_id;
        const telem = primaryId ? await telemetryService.getLatestTelemetry(primaryId).catch(() => null) : null;
        setActiveTelemetry(telem);
      } else {
        setActiveTelemetry(null);
      }
      setError(null);
    } catch (err: any) {
      setError(err.message || 'Error fetching dashboard data');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchDashboardData();
    const interval = setInterval(fetchDashboardData, refreshInterval);
    return () => clearInterval(interval);
  }, [isUnlocked, refreshInterval]);

  const activePlansCount = taskPlans.filter((p) => p.status === 'PENDING' || p.status === 'IN_PROGRESS').length;

  return (
    <div className="flex-1 flex flex-col">
      <Header title="System Overview" subtitle="Real-time status of local assistant and devices" />

      <div className="p-8 space-y-8 max-w-7xl mx-auto w-full">
        {/* Security & Execution Disabled Notice */}
        <div className="p-4 rounded-xl border border-indigo-900/60 bg-indigo-950/30 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-lg bg-indigo-900/40 text-indigo-400">
              <Shield className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-slate-200">Execution Safety Guarantee</h3>
              <p className="text-xs text-slate-400">
                Action execution remains strictly disabled (HTTP 501 Not Implemented). Planning and memory management are active.
              </p>
            </div>
          </div>
          <div className="px-3 py-1 bg-indigo-950 border border-indigo-800 text-indigo-300 rounded-lg text-xs font-mono">
            Phase 4.2 Local
          </div>
        </div>

        {isLoading ? (
          <LoadingSpinner size="lg" label="Loading assistant status..." />
        ) : error ? (
          <div className="p-4 bg-rose-950/30 border border-rose-900 rounded-xl text-rose-300 text-sm">
            {error}
          </div>
        ) : (
          <>
            {/* Real Hardware Telemetry Section */}
            <div>
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-400 flex items-center gap-2">
                  <Activity className="w-4 h-4 text-indigo-400" />
                  Hardware Telemetry
                </h3>
                {devices.length > 0 && (
                  <span className="text-xs text-slate-500 font-mono">
                    Device: {devices[0].name} ({((devices[0].id || (devices[0] as any).device_id || '')).slice(0, 8)}...)
                  </span>
                )}
              </div>

              {activeTelemetry ? (
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                  <MetricCard
                    title="CPU Utilization"
                    value={(activeTelemetry.cpu_percent ?? 0).toFixed(1)}
                    unit="%"
                    percent={activeTelemetry.cpu_percent ?? 0}
                    icon={<Cpu className="w-5 h-5" />}
                    subtitle="Local Processor Load"
                  />
                  <MetricCard
                    title="Memory Usage"
                    value={(activeTelemetry.memory_percent ?? 0).toFixed(1)}
                    unit="%"
                    percent={activeTelemetry.memory_percent ?? 0}
                    colorScheme="sky"
                    icon={<Activity className="w-5 h-5" />}
                    subtitle="System RAM Allocated"
                  />
                  <MetricCard
                    title="Disk Storage"
                    value={(activeTelemetry.disk_percent ?? 0).toFixed(1)}
                    unit="%"
                    percent={activeTelemetry.disk_percent ?? 0}
                    colorScheme="amber"
                    icon={<HardDrive className="w-5 h-5" />}
                    subtitle="Primary Drive Capacity"
                  />
                  <MetricCard
                    title="System Uptime"
                    value={
                      (() => {
                        const up = formatUptime(activeTelemetry.uptime_seconds, activeTelemetry.uptime_hours);
                        return typeof up === 'string' && up.endsWith(' hrs') ? up.replace(' hrs', '') : 'Unavailable';
                      })()
                    }
                    unit={
                      (() => {
                        const up = formatUptime(activeTelemetry.uptime_seconds, activeTelemetry.uptime_hours);
                        return typeof up === 'string' && up.endsWith(' hrs') ? 'hrs' : '';
                      })()
                    }
                    colorScheme="emerald"
                    icon={<Server className="w-5 h-5" />}
                    subtitle={`Recorded: ${formatTelemetryTimestamp(activeTelemetry.recorded_at || activeTelemetry.timestamp)}`}
                  />
                </div>
              ) : (
                <div className="p-6 rounded-xl border border-dashed border-slate-800 bg-slate-900/30 text-center">
                  <Activity className="w-8 h-8 text-slate-500 mx-auto mb-2 opacity-50" />
                  <p className="text-sm font-medium text-slate-300">Telemetry unavailable</p>
                  <p className="text-xs text-slate-500 max-w-sm mx-auto mt-1">
                    Waiting for Windows agent to report metrics. Ensure the agent is running locally with authorized token.
                  </p>
                </div>
              )}
            </div>

            {/* Quick Metrics Grid */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <Link
                to="/memory"
                className="p-5 rounded-xl border border-slate-800 bg-slate-900/60 hover:border-indigo-600/50 transition group flex flex-col justify-between"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-400 uppercase tracking-wider">Memory Center</span>
                  <div className="p-2 bg-indigo-950/60 text-indigo-400 rounded-lg group-hover:scale-105 transition">
                    <Brain className="w-4 h-4" />
                  </div>
                </div>
                <div className="mt-4 flex items-baseline justify-between">
                  <div>
                    <span className="text-3xl font-bold text-slate-100">{approvedMemories.length}</span>
                    <span className="text-xs text-slate-400 ml-2">Active memories</span>
                  </div>
                  {stagedMemories.length > 0 && (
                    <span className="px-2 py-0.5 rounded-full text-xs font-medium bg-amber-950/60 border border-amber-800 text-amber-300">
                      {stagedMemories.length} Staged
                    </span>
                  )}
                </div>
              </Link>

              <Link
                to="/tasks"
                className="p-5 rounded-xl border border-slate-800 bg-slate-900/60 hover:border-indigo-600/50 transition group flex flex-col justify-between"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-400 uppercase tracking-wider">Task Plans</span>
                  <div className="p-2 bg-indigo-950/60 text-indigo-400 rounded-lg group-hover:scale-105 transition">
                    <CheckSquare className="w-4 h-4" />
                  </div>
                </div>
                <div className="mt-4 flex items-baseline justify-between">
                  <div>
                    <span className="text-3xl font-bold text-slate-100">{taskPlans.length}</span>
                    <span className="text-xs text-slate-400 ml-2">Total plans</span>
                  </div>
                  <span className="text-xs text-slate-400 font-medium">
                    {activePlansCount} Active
                  </span>
                </div>
              </Link>

              <Link
                to="/security"
                className="p-5 rounded-xl border border-slate-800 bg-slate-900/60 hover:border-indigo-600/50 transition group flex flex-col justify-between"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-400 uppercase tracking-wider">Security Approvals</span>
                  <div className="p-2 bg-indigo-950/60 text-indigo-400 rounded-lg group-hover:scale-105 transition">
                    <ShieldAlert className="w-4 h-4" />
                  </div>
                </div>
                <div className="mt-4 flex items-baseline justify-between">
                  <div>
                    <span className="text-3xl font-bold text-slate-100">{pendingApprovals.length}</span>
                    <span className="text-xs text-slate-400 ml-2">Pending decisions</span>
                  </div>
                  <span className="text-xs text-emerald-400 font-medium">Loopback 127.0.0.1</span>
                </div>
              </Link>
            </div>

            {/* Quick Actions & Recent Audits */}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
              {/* Quick Actions */}
              <div className="p-6 rounded-xl border border-slate-800 bg-slate-900/40 flex flex-col justify-between">
                <div>
                  <h3 className="text-sm font-semibold text-slate-200 mb-1">Quick Actions</h3>
                  <p className="text-xs text-slate-400 mb-4">Start tasks, conversation, or review memory</p>
                  <div className="space-y-2">
                    <Link
                      to="/chat"
                      className="flex items-center justify-between p-3 rounded-lg bg-slate-900 border border-slate-800 hover:border-slate-700 text-sm text-slate-200 transition"
                    >
                      <div className="flex items-center gap-3">
                        <MessageSquare className="w-4 h-4 text-indigo-400" />
                        <span>Start Local AI Chat</span>
                      </div>
                      <ArrowRight className="w-4 h-4 text-slate-500" />
                    </Link>

                    <Link
                      to="/tasks"
                      className="flex items-center justify-between p-3 rounded-lg bg-slate-900 border border-slate-800 hover:border-slate-700 text-sm text-slate-200 transition"
                    >
                      <div className="flex items-center gap-3">
                        <CheckSquare className="w-4 h-4 text-indigo-400" />
                        <span>Create Task Plan</span>
                      </div>
                      <ArrowRight className="w-4 h-4 text-slate-500" />
                    </Link>

                    <Link
                      to="/memory"
                      className="flex items-center justify-between p-3 rounded-lg bg-slate-900 border border-slate-800 hover:border-slate-700 text-sm text-slate-200 transition"
                    >
                      <div className="flex items-center gap-3">
                        <Brain className="w-4 h-4 text-indigo-400" />
                        <span>Stage New Memory</span>
                      </div>
                      <ArrowRight className="w-4 h-4 text-slate-500" />
                    </Link>
                  </div>
                </div>

                <div className="mt-6 pt-4 border-t border-slate-800 text-[11px] text-slate-500 flex items-center justify-between">
                  <span>Enrolled devices: {devices.length}</span>
                  <Link to="/devices" className="text-indigo-400 hover:underline">Manage devices</Link>
                </div>
              </div>

              {/* Recent Audit Feed */}
              <div className="lg:col-span-2 p-6 rounded-xl border border-slate-800 bg-slate-900/40">
                <div className="flex items-center justify-between mb-4">
                  <div>
                    <h3 className="text-sm font-semibold text-slate-200">Recent Immutable Audit Events</h3>
                    <p className="text-xs text-slate-400">Cryptographically verifiable actions</p>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="hidden sm:inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[10px] font-mono bg-emerald-950 text-emerald-400 border border-emerald-800">
                      <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
                      Session Authenticated
                    </span>
                    <Link to="/security" className="text-xs text-indigo-400 hover:underline">
                      View all audits
                    </Link>
                  </div>
                </div>

                {recentAudits.length > 0 ? (
                  <div className="space-y-2">
                    {recentAudits.map((audit) => {
                      const isAuthFailed = audit.event_type === 'API_AUTHENTICATION_FAILED';
                      return (
                        <div
                          key={audit.audit_id}
                          className={`p-3 rounded-lg border flex items-center justify-between text-xs transition ${
                            isAuthFailed
                              ? 'bg-amber-950/20 border-amber-850/60'
                              : 'bg-slate-900/70 border-slate-800/80'
                          }`}
                        >
                          <div className="flex items-center gap-3">
                            {isAuthFailed ? (
                              <span className="px-2 py-0.5 rounded text-[10px] font-mono font-semibold bg-amber-950 text-amber-300 border border-amber-800">
                                AUTHENTICATION REJECTED
                              </span>
                            ) : (
                              <span className="font-mono text-indigo-400 font-semibold">{audit.event_type}</span>
                            )}
                            <span className="text-slate-400">
                              by <span className="text-slate-300 font-mono">{audit.actor}</span>
                              {isAuthFailed && (
                                <span className="ml-2 text-amber-400/80 text-[11px]">
                                  (Missing/invalid token blocked by gateway)
                                </span>
                              )}
                            </span>
                          </div>
                          <span className="text-slate-500 font-mono text-[11px]">
                            {formatTelemetryTimestamp(audit.timestamp)}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <div className="text-center py-6 text-xs text-slate-500">
                    No audit records logged yet.
                  </div>
                )}
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
};
