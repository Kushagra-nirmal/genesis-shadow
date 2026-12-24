import React, { useState, useEffect } from 'react';
import {
  CheckSquare,
  Plus,
  AlertTriangle,
  Shield,
  Clock,
  ArrowRight,
  XCircle,
  FileText,
  Activity,
  Layers,
} from 'lucide-react';
import { Header } from '../components/layout/Header';
import { StatusBadge } from '../components/common/StatusBadge';
import { ConfirmDialog } from '../components/common/ConfirmDialog';
import { LoadingSpinner } from '../components/common/LoadingSpinner';
import { EmptyState } from '../components/common/EmptyState';
import { taskService } from '../services/taskService';
import { useAuth } from '../context/AuthContext';
import type { TaskPlanResponse, SubTaskResponse } from '../types';

export const TasksPage: React.FC = () => {
  const { isUnlocked } = useAuth();

  const [plans, setPlans] = useState<TaskPlanResponse[]>([]);
  const [selectedPlan, setSelectedPlan] = useState<TaskPlanResponse | null>(null);
  const [goalInput, setGoalInput] = useState('');
  const [statusFilter, setStatusFilter] = useState<string>('ALL');
  const [isLoading, setIsLoading] = useState(false);
  const [isCreating, setIsCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Cancellation modal
  const [cancelModalOpen, setCancelModalOpen] = useState(false);
  const [isCancelling, setIsCancelling] = useState(false);

  useEffect(() => {
    if (!isUnlocked) return;
    loadPlans();
  }, [isUnlocked, statusFilter]);

  const loadPlans = async () => {
    setIsLoading(true);
    setError(null);
    try {
      const list = await taskService.listTaskPlans({
        status: statusFilter === 'ALL' ? undefined : statusFilter,
      });
      setPlans(list);
      if (list.length > 0 && !selectedPlan) {
        setSelectedPlan(list[0]);
      } else if (selectedPlan) {
        // Refresh currently selected plan
        const updated = list.find((p) => p.id === selectedPlan.id);
        if (updated) setSelectedPlan(updated);
      }
    } catch (err: any) {
      setError(err.message || 'Failed to load task plans');
    } finally {
      setIsLoading(false);
    }
  };

  const handleCreatePlan = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!goalInput.trim()) return;

    setIsCreating(true);
    setError(null);
    try {
      const newPlan = await taskService.createTaskPlan({
        goal: goalInput.trim(),
      });
      setPlans([newPlan, ...plans]);
      setSelectedPlan(newPlan);
      setGoalInput('');
    } catch (err: any) {
      setError(err.message || 'Failed to decompose goal into task plan');
    } finally {
      setIsCreating(false);
    }
  };

  const handleConfirmCancel = async () => {
    if (!selectedPlan) return;
    setIsCancelling(true);
    try {
      const cancelled = await taskService.cancelTaskPlan(selectedPlan.id);
      setSelectedPlan(cancelled);
      setPlans(plans.map((p) => (p.id === cancelled.id ? cancelled : p)));
      setCancelModalOpen(false);
    } catch (err: any) {
      setError(err.message || 'Failed to cancel plan');
    } finally {
      setIsCancelling(false);
    }
  };

  return (
    <div className="flex-1 flex flex-col h-full overflow-hidden">
      <Header
        title="Task Plan Management"
        subtitle="Autonomous goal decomposition, dependency DAGs, and risk classification"
      />

      <div className="flex-1 flex overflow-hidden">
        {/* Left: Plans List */}
        <div className="w-80 bg-slate-950/60 border-r border-slate-800 flex flex-col justify-between shrink-0">
          <div className="p-4 border-b border-slate-800 space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">Plans</h3>
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="bg-slate-900 border border-slate-800 text-slate-300 text-[11px] rounded px-2 py-1 focus:outline-none"
              >
                <option value="ALL">All Status</option>
                <option value="PENDING">PENDING</option>
                <option value="IN_PROGRESS">IN_PROGRESS</option>
                <option value="COMPLETED">COMPLETED</option>
                <option value="CANCELLED">CANCELLED</option>
              </select>
            </div>
          </div>

          <div className="flex-1 overflow-y-auto p-2 space-y-1.5">
            {isLoading ? (
              <LoadingSpinner size="sm" label="Loading plans..." />
            ) : plans.length === 0 ? (
              <p className="text-xs text-slate-500 text-center py-6">No task plans found</p>
            ) : (
              plans.map((p) => (
                <button
                  key={p.id}
                  onClick={() => setSelectedPlan(p)}
                  className={`w-full text-left p-3 rounded-xl text-xs font-medium transition duration-150 flex flex-col gap-2 ${
                    selectedPlan?.id === p.id
                      ? 'bg-indigo-950/70 border border-indigo-800/80 text-indigo-200'
                      : 'text-slate-400 hover:text-slate-200 hover:bg-slate-900 border border-slate-800/60'
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <StatusBadge status={p.status} type="plan" />
                    <StatusBadge status={p.risk_level} type="risk" />
                  </div>
                  <p className="text-slate-200 font-semibold truncate">{p.goal}</p>
                  <div className="flex items-center justify-between text-[10px] text-slate-500">
                    <span>{p.subtasks?.length || 0} subtasks</span>
                    <span>{new Date(p.created_at).toLocaleDateString()}</span>
                  </div>
                </button>
              ))
            )}
          </div>
        </div>

        {/* Right: Plan Details & Subtasks DAG */}
        <div className="flex-1 flex flex-col bg-slate-900/30 overflow-y-auto p-8 space-y-6">
          {/* Top Form: Generate New Task Plan */}
          <div className="p-5 rounded-2xl bg-slate-900/80 border border-slate-800 shadow-sm">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2">
              Generate New Autonomous Task Plan
            </h3>
            <form onSubmit={handleCreatePlan} className="flex gap-3">
              <input
                type="text"
                value={goalInput}
                onChange={(e) => setGoalInput(e.target.value)}
                placeholder="Describe your goal (e.g. Inspect system disk usage and clean temporary logs)..."
                disabled={isCreating}
                className="flex-1 px-4 py-2.5 bg-slate-950 border border-slate-700 rounded-xl text-xs text-slate-200 placeholder-slate-500 focus:outline-none focus:border-indigo-500"
              />
              <button
                type="submit"
                disabled={!goalInput.trim() || isCreating}
                className="px-5 py-2.5 bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white rounded-xl text-xs font-medium transition flex items-center gap-2"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>{isCreating ? 'Decomposing...' : 'Create Plan'}</span>
              </button>
            </form>
          </div>

          {/* Safety Notice */}
          <div className="p-4 rounded-xl border border-indigo-900/60 bg-indigo-950/40 flex items-center justify-between text-xs">
            <div className="flex items-center gap-3">
              <Shield className="w-5 h-5 text-indigo-400 shrink-0" />
              <div>
                <span className="font-semibold text-slate-200">Execution Disabled (HTTP 501): </span>
                <span className="text-slate-400">
                  Plans and DAGs are generated for tracking and inspection. Execution triggers are strictly blocked in Phase 4.2.
                </span>
              </div>
            </div>
            <span className="text-[10px] font-mono text-indigo-300 bg-indigo-950 px-2 py-1 rounded border border-indigo-800">
              SAFE MODE
            </span>
          </div>

          {error && (
            <div className="p-3 bg-rose-950/40 border border-rose-900 rounded-xl text-rose-300 text-xs flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {selectedPlan ? (
            <div className="space-y-6">
              {/* Plan Header Card */}
              <div className="p-6 rounded-2xl bg-slate-900/60 border border-slate-800 space-y-4">
                <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
                  <div>
                    <span className="text-xs font-mono text-slate-500">Plan ID: {selectedPlan.id}</span>
                    <h2 className="text-lg font-bold text-slate-100 mt-0.5">{selectedPlan.goal}</h2>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    <StatusBadge status={selectedPlan.status} type="plan" />
                    <StatusBadge status={selectedPlan.risk_level} type="risk" />

                    {selectedPlan.status !== 'CANCELLED' && selectedPlan.status !== 'COMPLETED' && (
                      <button
                        onClick={() => setCancelModalOpen(true)}
                        className="px-3 py-1.5 rounded-lg bg-rose-950/60 hover:bg-rose-900/60 text-rose-300 text-xs font-medium border border-rose-800 flex items-center gap-1.5 transition ml-2"
                      >
                        <XCircle className="w-3.5 h-3.5" />
                        <span>Cancel Plan</span>
                      </button>
                    )}
                  </div>
                </div>

                <p className="text-xs text-slate-300 leading-relaxed bg-slate-950/50 p-3 rounded-xl border border-slate-800/80">
                  {selectedPlan.summary || selectedPlan.intent}
                </p>

                {selectedPlan.clarification_prompt && (
                  <div className="p-3 rounded-xl bg-amber-950/30 border border-amber-900 text-amber-200 text-xs">
                    <strong>Clarification needed: </strong>
                    {selectedPlan.clarification_prompt}
                  </div>
                )}
              </div>

              {/* Subtasks DAG / Ordered Sequence */}
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-4 flex items-center gap-2">
                  <Layers className="w-4 h-4 text-indigo-400" />
                  Subtask Dependency Sequence ({selectedPlan.subtasks?.length || 0})
                </h3>

                {selectedPlan.subtasks && selectedPlan.subtasks.length > 0 ? (
                  <div className="space-y-3">
                    {selectedPlan.subtasks.map((st, index) => (
                      <div
                        key={st.id || index}
                        className="p-5 rounded-xl border border-slate-800 bg-slate-900/50 space-y-3 hover:border-slate-700 transition"
                      >
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-2">
                            <span className="w-6 h-6 rounded-lg bg-indigo-950 border border-indigo-800 text-indigo-300 text-xs font-mono font-bold flex items-center justify-center">
                              {st.order_index ?? index + 1}
                            </span>
                            <h4 className="text-sm font-semibold text-slate-200">{st.title}</h4>
                          </div>

                          <div className="flex items-center gap-2">
                            <StatusBadge status={st.status} type="plan" />
                            {st.action_type && (
                              <span className="px-2 py-0.5 rounded bg-slate-800 text-[10px] font-mono text-slate-300">
                                {st.action_type}
                              </span>
                            )}
                          </div>
                        </div>

                        <p className="text-xs text-slate-400 leading-relaxed">{st.description}</p>

                        {/* DAG Dependency Link Display */}
                        <div className="flex flex-wrap items-center gap-3 pt-2 text-[11px] text-slate-500 border-t border-slate-800/60">
                          <div className="flex items-center gap-1">
                            <span className="font-semibold text-slate-400">Dependencies:</span>
                            {st.dependencies && st.dependencies.length > 0 ? (
                              <span className="font-mono text-indigo-400">{st.dependencies.join(', ')}</span>
                            ) : (
                              <span className="text-slate-500">None (Root action)</span>
                            )}
                          </div>

                          {st.requires_approval && (
                            <span className="px-2 py-0.5 rounded bg-amber-950/60 border border-amber-800 text-amber-300 font-medium">
                              Requires User Approval
                            </span>
                          )}

                          {st.completion_criteria && (
                            <div className="text-slate-400 truncate max-w-sm">
                              Criteria: {st.completion_criteria}
                            </div>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <EmptyState
                    title="No subtasks in plan"
                    description="This plan does not contain any subtasks."
                    icon={<Layers className="w-8 h-8 text-slate-500" />}
                  />
                )}
              </div>
            </div>
          ) : (
            <EmptyState
              title="Select a task plan"
              description="Choose a task plan from the sidebar or enter a new goal to generate a plan."
              icon={<CheckSquare className="w-8 h-8 text-slate-500" />}
            />
          )}
        </div>
      </div>

      {/* Cancel Plan Confirmation Dialog */}
      <ConfirmDialog
        isOpen={cancelModalOpen}
        title="Confirm Plan Cancellation"
        message={`Are you sure you want to cancel plan: "${selectedPlan?.goal}"? Any pending approvals linked to this plan will be automatically expired.`}
        variant="danger"
        confirmLabel="Cancel Plan"
        isLoading={isCancelling}
        onConfirm={handleConfirmCancel}
        onCancel={() => setCancelModalOpen(false)}
      />
    </div>
  );
};
