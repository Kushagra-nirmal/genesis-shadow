import React, { useState, useEffect } from 'react';
import {
  Shield,
  ShieldCheck,
  ShieldAlert,
  Lock,
  Key,
  Server,
  CheckCircle2,
  XCircle,
  FileText,
  AlertTriangle,
  RefreshCw,
  Search,
} from 'lucide-react';
import { Header } from '../components/layout/Header';
import { StatusBadge } from '../components/common/StatusBadge';
import { ConfirmDialog } from '../components/common/ConfirmDialog';
import { LoadingSpinner } from '../components/common/LoadingSpinner';
import { EmptyState } from '../components/common/EmptyState';
import { securityService } from '../services/securityService';
import { deviceService } from '../services/deviceService';
import { useAuth } from '../context/AuthContext';
import type { ProposalResponse, AuditLogResponse, Device } from '../types';

function sanitizeAuditDetails(details: any): string {
  if (!details || typeof details !== 'object') return '';
  const sanitized: Record<string, any> = Array.isArray(details) ? [...details] : { ...details };
  for (const key of Object.keys(sanitized)) {
    if (/token|bearer|secret|password|api_key|credential/i.test(key)) {
      sanitized[key] = '***REDACTED***';
    }
  }
  return JSON.stringify(sanitized);
}

export const SecurityPage: React.FC = () => {
  const { isUnlocked, lock } = useAuth();

  const [approvals, setApprovals] = useState<ProposalResponse[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogResponse[]>([]);
  const [devices, setDevices] = useState<Device[]>([]);
  const [auditFilter, setAuditFilter] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Consequential Decision Dialog
  const [decisionConfig, setDecisionConfig] = useState<{
    isOpen: boolean;
    proposal: ProposalResponse | null;
    decision: 'APPROVED' | 'REJECTED';
  }>({
    isOpen: false,
    proposal: null,
    decision: 'APPROVED',
  });
  const [isDeciding, setIsDeciding] = useState(false);

  useEffect(() => {
    if (!isUnlocked) return;
    loadSecurityData();
  }, [isUnlocked]);

  const loadSecurityData = async () => {
    setIsLoading(true);
    setError(null);
    try {
      const [apprList, audits, devList] = await Promise.all([
        securityService.listApprovals(),
        securityService.listAuditLogs(),
        deviceService.listDevices(),
      ]);
      setApprovals(apprList);
      setAuditLogs(audits);
      setDevices(devList);
    } catch (err: any) {
      setError(err.message || 'Failed to load security center data');
    } finally {
      setIsLoading(false);
    }
  };

  const requestDecision = (proposal: ProposalResponse, decision: 'APPROVED' | 'REJECTED') => {
    setDecisionConfig({
      isOpen: true,
      proposal,
      decision,
    });
  };

  const handleConfirmDecision = async () => {
    if (!decisionConfig.proposal) return;
    setIsDeciding(true);
    try {
      await securityService.decideApproval(decisionConfig.proposal.approval_id, {
        decision: decisionConfig.decision,
        reason: `Explicitly ${decisionConfig.decision.toLowerCase()} via unified assistant interface.`,
      });
      setDecisionConfig({ isOpen: false, proposal: null, decision: 'APPROVED' });
      await loadSecurityData();
    } catch (err: any) {
      setError(err.message || 'Failed to submit decision');
    } finally {
      setIsDeciding(false);
    }
  };

  const pendingApprovals = approvals.filter((a) => a.status === 'PENDING');
  const filteredAudits = auditLogs.filter((a) => {
    if (!auditFilter.trim()) return true;
    const q = auditFilter.toLowerCase();
    return (
      a.event_type.toLowerCase().includes(q) ||
      a.actor.toLowerCase().includes(q) ||
      a.audit_id.toLowerCase().includes(q)
    );
  });

  return (
    <div className="flex-1 flex flex-col">
      <Header
        title="Security & Device Trust Center"
        subtitle="Gateway isolation, cryptographic approvals, device trust, and immutable audit logs"
      />

      <div className="p-8 space-y-8 max-w-7xl mx-auto w-full">
        {/* Security Posture Status Cards */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="p-5 rounded-2xl bg-slate-900/60 border border-slate-800 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Gateway Loopback
              </span>
              <span className="w-2.5 h-2.5 rounded-full bg-emerald-400 animate-pulse" />
            </div>
            <div className="text-xl font-bold text-slate-100 font-mono">127.0.0.1:8000</div>
            <p className="text-xs text-slate-400">
              Numeric loopback interface enforced. Remote and LAN bindings strictly forbidden.
            </p>
          </div>

          <div className="p-5 rounded-2xl bg-slate-900/60 border border-slate-800 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Execution Status
              </span>
              <span className="px-2 py-0.5 rounded text-[10px] font-mono bg-indigo-950 text-indigo-300 border border-indigo-800">
                HTTP 501
              </span>
            </div>
            <div className="text-xl font-bold text-amber-400">Disabled</div>
            <p className="text-xs text-slate-400">
              Autonomous device execution disabled by policy in Phase 4.2.
            </p>
          </div>

          <div className="p-5 rounded-2xl bg-slate-900/60 border border-slate-800 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Token Memory Isolation
              </span>
              <ShieldCheck className="w-4 h-4 text-emerald-400" />
            </div>
            <div className="text-xl font-bold text-emerald-400">Zero Persistent Storage</div>
            <p className="text-xs text-slate-400">
              Bearer tokens reside in React memory state only. Refreshing locks session.
            </p>
          </div>
        </div>

        {error && (
          <div className="p-4 bg-rose-950/40 border border-rose-900 text-rose-300 rounded-xl text-xs flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* Pending Action Approvals Section */}
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300 flex items-center gap-2">
                <Shield className="w-4 h-4 text-indigo-400" />
                Pending Action Approvals ({pendingApprovals.length})
              </h3>
              <p className="text-xs text-slate-500">
                Action proposals requiring cryptographic user consent
              </p>
            </div>
            <button
              onClick={loadSecurityData}
              disabled={isLoading}
              className="px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 border border-slate-800 text-slate-300 text-xs flex items-center gap-1.5 transition"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isLoading ? 'animate-spin' : ''}`} />
              <span>Refresh</span>
            </button>
          </div>

          {pendingApprovals.length === 0 ? (
            <div className="p-6 rounded-xl border border-dashed border-slate-800 bg-slate-900/30 text-center text-xs text-slate-500">
              No pending action proposals requiring approval.
            </div>
          ) : (
            <div className="space-y-3">
              {pendingApprovals.map((p) => (
                <div
                  key={p.approval_id}
                  className="p-5 rounded-xl border border-amber-900/60 bg-amber-950/15 flex flex-col md:flex-row items-start md:items-center justify-between gap-4"
                >
                  <div className="space-y-1.5 flex-1">
                    <div className="flex items-center gap-2">
                      <StatusBadge status={p.status} type="approval" />
                      <span className="font-mono text-xs font-semibold text-slate-200">
                        {p.action_type}
                      </span>
                      <StatusBadge status={p.risk_assessment} type="risk" />
                    </div>

                    <p className="text-xs text-slate-300 font-mono">
                      Target Device: {p.device_id} | Binding Hash: {p.action_binding_hash.slice(0, 16)}...
                    </p>

                    <div className="text-[11px] text-slate-400 bg-slate-950/60 p-2.5 rounded-lg border border-slate-800/80 font-mono">
                      Params: {JSON.stringify(p.parameters)}
                    </div>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      onClick={() => requestDecision(p, 'APPROVED')}
                      className="px-3.5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium flex items-center gap-1.5 transition shadow-sm"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      <span>Approve</span>
                    </button>
                    <button
                      onClick={() => requestDecision(p, 'REJECTED')}
                      className="px-3.5 py-2 rounded-lg bg-rose-950/60 hover:bg-rose-900/60 text-rose-300 text-xs font-medium border border-rose-800 flex items-center gap-1.5 transition"
                    >
                      <XCircle className="w-3.5 h-3.5" />
                      <span>Reject</span>
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Enrolled Devices Trust Table */}
        <div className="space-y-4">
          <div>
            <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300 flex items-center gap-2">
              <Key className="w-4 h-4 text-indigo-400" />
              Device Identity & Trust List ({devices.length})
            </h3>
            <p className="text-xs text-slate-500">
              Devices enrolled with cryptographic identity in SQLite
            </p>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/50 overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-950 text-slate-400 uppercase tracking-wider text-[10px] border-b border-slate-800">
                  <tr>
                    <th className="py-3 px-4">Device Name</th>
                    <th className="py-3 px-4">Device ID</th>
                    <th className="py-3 px-4">Type</th>
                    <th className="py-3 px-4">Status</th>
                    <th className="py-3 px-4">Enrolled At</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {devices.map((d) => (
                    <tr key={d.id} className="hover:bg-slate-800/40 transition">
                      <td className="py-3 px-4 font-semibold text-slate-200">{d.name}</td>
                      <td className="py-3 px-4 font-mono text-slate-400">{d.id}</td>
                      <td className="py-3 px-4 text-slate-400">{d.device_type}</td>
                      <td className="py-3 px-4">
                        {d.revoked ? (
                          <span className="px-2 py-0.5 rounded text-[10px] bg-rose-950 text-rose-300 border border-rose-800">
                            REVOKED
                          </span>
                        ) : (
                          <span className="px-2 py-0.5 rounded text-[10px] bg-emerald-950 text-emerald-300 border border-emerald-800">
                            TRUSTED
                          </span>
                        )}
                      </td>
                      <td className="py-3 px-4 text-slate-500 font-mono">
                        {new Date(d.created_at).toLocaleDateString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>

        {/* Immutable Audit Log Section */}
        <div className="space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300 flex items-center gap-2">
                <FileText className="w-4 h-4 text-indigo-400" />
                Immutable Audit Log ({auditLogs.length})
              </h3>
              <p className="text-xs text-slate-500">
                Tamper-evident system activity and authorization records
              </p>
            </div>

            <div className="relative w-64">
              <Search className="w-3.5 h-3.5 absolute left-3 top-2.5 text-slate-500" />
              <input
                type="text"
                placeholder="Filter audit events..."
                value={auditFilter}
                onChange={(e) => setAuditFilter(e.target.value)}
                className="w-full pl-8 pr-3 py-1.5 bg-slate-950 border border-slate-800 rounded-lg text-xs text-slate-200 placeholder-slate-500 focus:outline-none focus:border-indigo-500"
              />
            </div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/50 overflow-hidden">
            <div className="overflow-x-auto max-h-96">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-950 text-slate-400 uppercase tracking-wider text-[10px] border-b border-slate-800 sticky top-0">
                  <tr>
                    <th className="py-3 px-4">Event Type</th>
                    <th className="py-3 px-4">Actor</th>
                    <th className="py-3 px-4">Details</th>
                    <th className="py-3 px-4">Timestamp</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60 font-mono text-[11px]">
                  {filteredAudits.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="py-8 text-center text-slate-500 font-sans">
                        No matching audit events found.
                      </td>
                    </tr>
                  ) : (
                    filteredAudits.map((a) => {
                      const isAuthFailed = a.event_type === 'API_AUTHENTICATION_FAILED';
                      return (
                        <tr key={a.audit_id} className={`transition ${isAuthFailed ? 'bg-amber-950/10 hover:bg-amber-950/20' : 'hover:bg-slate-800/30'}`}>
                          <td className="py-3 px-4 font-semibold">
                            {isAuthFailed ? (
                              <span className="px-1.5 py-0.5 rounded text-[10px] font-mono bg-amber-950 text-amber-300 border border-amber-800">
                                AUTH REJECTED
                              </span>
                            ) : (
                              <span className="text-indigo-400">{a.event_type}</span>
                            )}
                          </td>
                          <td className="py-3 px-4 text-slate-300">{a.actor}</td>
                          <td className="py-3 px-4 text-slate-400 max-w-md truncate font-sans text-xs">
                            {sanitizeAuditDetails(a.details)}
                          </td>
                          <td className="py-3 px-4 text-slate-500 whitespace-nowrap">
                            {new Date(a.timestamp).toLocaleString()}
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>

      {/* Decision Confirmation Dialog */}
      <ConfirmDialog
        isOpen={decisionConfig.isOpen}
        title={`Confirm Decision: ${decisionConfig.decision}`}
        message={`Are you sure you want to mark action proposal "${decisionConfig.proposal?.action_type}" as ${decisionConfig.decision}?`}
        variant={decisionConfig.decision === 'APPROVED' ? 'info' : 'warning'}
        confirmLabel={decisionConfig.decision}
        isLoading={isDeciding}
        onConfirm={handleConfirmDecision}
        onCancel={() => setDecisionConfig((prev) => ({ ...prev, isOpen: false }))}
      />
    </div>
  );
};
