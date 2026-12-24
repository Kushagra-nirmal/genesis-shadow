import React, { useState, useEffect } from 'react';
import {
  Brain,
  CheckCircle2,
  XCircle,
  Archive,
  Trash2,
  Edit3,
  Plus,
  AlertTriangle,
  Eye,
  Search,
  Filter,
} from 'lucide-react';
import { Header } from '../components/layout/Header';
import { StatusBadge } from '../components/common/StatusBadge';
import { ConfirmDialog } from '../components/common/ConfirmDialog';
import { LoadingSpinner } from '../components/common/LoadingSpinner';
import { EmptyState } from '../components/common/EmptyState';
import { memoryService } from '../services/memoryService';
import { useAuth } from '../context/AuthContext';
import type {
  PersonalMemory,
  MemoryConflictPair,
  MemoryCategory,
  ContextPreviewResponse,
} from '../types';

export const MemoryPage: React.FC = () => {
  const { isUnlocked } = useAuth();

  const [activeTab, setActiveTab] = useState<'approved' | 'staged' | 'conflicts' | 'archive'>('approved');
  const [memories, setMemories] = useState<PersonalMemory[]>([]);
  const [conflicts, setConflicts] = useState<MemoryConflictPair[]>([]);
  const [searchQuery, setSearchQuery] = useState('');
  const [categoryFilter, setCategoryFilter] = useState<string>('ALL');
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // New Memory Modal
  const [showAddModal, setShowAddModal] = useState(false);
  const [newContent, setNewContent] = useState('');
  const [newCategory, setNewCategory] = useState<MemoryCategory>('FACT');
  const [newKeyEntity, setNewKeyEntity] = useState('');

  // Edit/Correction Modal
  const [editingMemory, setEditingMemory] = useState<PersonalMemory | null>(null);
  const [editContent, setEditContent] = useState('');
  const [editCategory, setEditCategory] = useState<MemoryCategory>('FACT');
  const [editKeyEntity, setEditKeyEntity] = useState('');

  // Context Assembly Preview
  const [showPreviewModal, setShowPreviewModal] = useState(false);
  const [previewQuery, setPreviewQuery] = useState('What are my preferences and habits?');
  const [previewResult, setPreviewResult] = useState<ContextPreviewResponse | null>(null);
  const [isPreviewLoading, setIsPreviewLoading] = useState(false);

  // Consequential Operation Confirmation
  const [confirmConfig, setConfirmConfig] = useState<{
    isOpen: boolean;
    title: string;
    message: string;
    variant: 'danger' | 'warning' | 'info';
    action: () => Promise<void>;
  }>({
    isOpen: false,
    title: '',
    message: '',
    variant: 'warning',
    action: async () => {},
  });
  const [isConfirmLoading, setIsConfirmLoading] = useState(false);

  useEffect(() => {
    if (!isUnlocked) return;
    loadData();
  }, [isUnlocked, activeTab]);

  const loadData = async () => {
    setIsLoading(true);
    setError(null);
    try {
      if (activeTab === 'conflicts') {
        const confList = await memoryService.listConflicts();
        setConflicts(confList);
      } else {
        let statusFilter: string | undefined;
        if (activeTab === 'approved') statusFilter = 'APPROVED';
        else if (activeTab === 'staged') statusFilter = 'STAGED_FOR_APPROVAL';
        else if (activeTab === 'archive') statusFilter = 'ARCHIVED';

        const list = await memoryService.listMemories({
          status: statusFilter,
          query: searchQuery.trim() || undefined,
        });
        setMemories(list);
      }
    } catch (err: any) {
      setError(err.message || 'Failed to load memories');
    } finally {
      setIsLoading(false);
    }
  };

  const handleStageMemory = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newContent.trim()) return;

    try {
      await memoryService.suggestMemory({
        content: newContent.trim(),
        category: newCategory,
        key_entity: newKeyEntity.trim() || undefined,
      });
      setShowAddModal(false);
      setNewContent('');
      setNewKeyEntity('');
      setActiveTab('staged');
      await loadData();
    } catch (err: any) {
      setError(err.message || 'Failed to stage memory');
    }
  };

  const requestApprove = (mem: PersonalMemory) => {
    setConfirmConfig({
      isOpen: true,
      title: 'Approve Memory',
      message: `Are you sure you want to approve this memory into active LLM context? "${mem.content}"`,
      variant: 'info',
      action: async () => {
        await memoryService.approveMemory(mem.id);
        await loadData();
      },
    });
  };

  const requestReject = (mem: PersonalMemory) => {
    setConfirmConfig({
      isOpen: true,
      title: 'Reject Memory Suggestion',
      message: `Rejecting this staged suggestion will permanently exclude it from context retrieval. Content: "${mem.content}"`,
      variant: 'warning',
      action: async () => {
        await memoryService.rejectMemory(mem.id);
        await loadData();
      },
    });
  };

  const requestArchive = (mem: PersonalMemory) => {
    setConfirmConfig({
      isOpen: true,
      title: 'Archive Memory',
      message: `Archiving this memory will remove it from active prompt context while preserving historical audit trails. Content: "${mem.content}"`,
      variant: 'warning',
      action: async () => {
        await memoryService.archiveMemory(mem.id);
        await loadData();
      },
    });
  };

  const requestDelete = (mem: PersonalMemory) => {
    setConfirmConfig({
      isOpen: true,
      title: 'Permanently Delete Memory',
      message: `Are you sure you want to delete this memory record? This action cannot be undone. Key: "${mem.key_entity || mem.id}"`,
      variant: 'danger',
      action: async () => {
        await memoryService.deleteMemory(mem.id);
        await loadData();
      },
    });
  };

  const startEditMemory = (mem: PersonalMemory) => {
    setEditingMemory(mem);
    setEditContent(mem.content);
    setEditCategory((mem.category as MemoryCategory) || 'FACT');
    setEditKeyEntity(mem.key_entity || '');
  };

  const submitEditMemory = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingMemory || !editContent.trim()) return;

    setConfirmConfig({
      isOpen: true,
      title: 'Confirm Memory Correction',
      message: `Submitting this correction will create a new approved version and supersede the previous record.`,
      variant: 'info',
      action: async () => {
        await memoryService.correctMemory(editingMemory.id, {
          content: editContent.trim(),
          explicitly_approved: true,
          category: editCategory,
          key_entity: editKeyEntity.trim() || undefined,
        });
        setEditingMemory(null);
        await loadData();
      },
    });
  };

  const handleResolveConflict = (conflictMemId: string, resolution: 'REPLACE' | 'COEXIST' | 'CANCEL') => {
    setConfirmConfig({
      isOpen: true,
      title: `Resolve Conflict: ${resolution}`,
      message: `Are you sure you want to resolve this conflict using policy '${resolution}'?`,
      variant: resolution === 'REPLACE' ? 'warning' : 'info',
      action: async () => {
        await memoryService.resolveConflict(conflictMemId, { resolution });
        await loadData();
      },
    });
  };

  const handleRunPreview = async () => {
    if (!previewQuery.trim()) return;
    setIsPreviewLoading(true);
    try {
      const res = await memoryService.previewContext({
        query: previewQuery.trim(),
        max_total_chars: 4000,
      });
      setPreviewResult(res);
    } catch (err: any) {
      setError(err.message || 'Failed to assemble context preview');
    } finally {
      setIsPreviewLoading(false);
    }
  };

  const filteredMemories = memories.filter((m) => {
    if (categoryFilter !== 'ALL' && m.category !== categoryFilter) return false;
    if (searchQuery.trim()) {
      const q = searchQuery.toLowerCase();
      const contentMatch = m.content.toLowerCase().includes(q);
      const entityMatch = (m.key_entity || '').toLowerCase().includes(q);
      return contentMatch || entityMatch;
    }
    return true;
  });

  return (
    <div className="flex-1 flex flex-col">
      <Header
        title="Memory Center"
        subtitle="Manage personal memories, review staged proposals, and inspect prompt context"
      />

      <div className="p-8 space-y-6 max-w-7xl mx-auto w-full">
        {/* Top Control Bar */}
        <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
          {/* Navigation Tabs */}
          <div className="flex bg-slate-900 border border-slate-800 p-1 rounded-xl text-xs font-medium">
            <button
              onClick={() => setActiveTab('approved')}
              className={`px-4 py-2 rounded-lg transition ${
                activeTab === 'approved'
                  ? 'bg-indigo-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              Approved Memories
            </button>
            <button
              onClick={() => setActiveTab('staged')}
              className={`px-4 py-2 rounded-lg transition flex items-center gap-1.5 ${
                activeTab === 'staged'
                  ? 'bg-indigo-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <span>Staged Proposals</span>
            </button>
            <button
              onClick={() => setActiveTab('conflicts')}
              className={`px-4 py-2 rounded-lg transition ${
                activeTab === 'conflicts'
                  ? 'bg-indigo-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              Conflicts
            </button>
            <button
              onClick={() => setActiveTab('archive')}
              className={`px-4 py-2 rounded-lg transition ${
                activeTab === 'archive'
                  ? 'bg-indigo-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              Archive
            </button>
          </div>

          <div className="flex items-center gap-3">
            <button
              onClick={() => {
                setShowPreviewModal(true);
                handleRunPreview();
              }}
              className="px-3.5 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 border border-slate-700 text-slate-200 text-xs font-medium flex items-center gap-2 transition"
            >
              <Eye className="w-3.5 h-3.5 text-indigo-400" />
              <span>Prompt Budget Preview</span>
            </button>

            <button
              onClick={() => setShowAddModal(true)}
              className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium flex items-center gap-2 shadow-sm transition"
            >
              <Plus className="w-4 h-4" />
              <span>Stage New Memory</span>
            </button>
          </div>
        </div>

        {/* Filters and Search (for list views) */}
        {activeTab !== 'conflicts' && (
          <div className="flex flex-col sm:flex-row items-center gap-3 bg-slate-900/40 p-3 rounded-xl border border-slate-800">
            <div className="relative flex-1 w-full">
              <Search className="w-4 h-4 absolute left-3 top-3 text-slate-500" />
              <input
                type="text"
                placeholder="Search memories by content or entity..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="w-full pl-9 pr-4 py-2 bg-slate-950 border border-slate-800 rounded-lg text-xs text-slate-200 placeholder-slate-500 focus:outline-none focus:border-indigo-500"
              />
            </div>

            <div className="flex items-center gap-2 w-full sm:w-auto">
              <Filter className="w-3.5 h-3.5 text-slate-400" />
              <select
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                className="bg-slate-950 border border-slate-800 text-slate-300 text-xs rounded-lg px-3 py-2 focus:outline-none cursor-pointer"
              >
                <option value="ALL">All Categories</option>
                <option value="FACT">FACT</option>
                <option value="PREFERENCE">PREFERENCE</option>
                <option value="CONSTRAINT">CONSTRAINT</option>
                <option value="PROJECT_CONTEXT">PROJECT_CONTEXT</option>
                <option value="NOTE">NOTE</option>
              </select>
            </div>
          </div>
        )}

        {/* Error message */}
        {error && (
          <div className="p-4 bg-rose-950/40 border border-rose-900 text-rose-300 rounded-xl text-xs flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* Main Content Areas */}
        {isLoading ? (
          <LoadingSpinner label="Loading memory entries..." />
        ) : activeTab === 'conflicts' ? (
          /* Conflicts View */
          conflicts.length === 0 ? (
            <EmptyState
              title="No Memory Conflicts"
              description="All memories are consistent and resolved. No conflicting entries found."
              icon={<Brain className="w-8 h-8 text-emerald-400" />}
            />
          ) : (
            <div className="space-y-4">
              {conflicts.map((c, i) => (
                <div key={i} className="p-6 rounded-xl border border-amber-900/60 bg-amber-950/20 space-y-4">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-amber-300 uppercase tracking-wider flex items-center gap-2">
                      <AlertTriangle className="w-4 h-4 text-amber-400" />
                      Conflicting Memory Pair: {c.first.key_entity || 'General'}
                    </span>
                    <span className="text-xs px-2 py-0.5 rounded bg-amber-900/60 text-amber-200 border border-amber-700">
                      Requires Resolution
                    </span>
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div className="p-4 rounded-lg bg-slate-900 border border-slate-800">
                      <span className="text-[11px] font-mono text-slate-400">Existing Memory (ID: {c.first.id.slice(0, 8)}...)</span>
                      <p className="mt-2 text-sm text-slate-200">{c.first.content}</p>
                      <div className="mt-3 flex items-center gap-2">
                        <StatusBadge status={c.first.status} type="memory" />
                        <span className="text-[10px] text-slate-500 font-mono">{c.first.category}</span>
                      </div>
                    </div>

                    <div className="p-4 rounded-lg bg-slate-900 border border-slate-800">
                      <span className="text-[11px] font-mono text-slate-400">Conflicting Candidate (ID: {c.second.id.slice(0, 8)}...)</span>
                      <p className="mt-2 text-sm text-slate-200">{c.second.content}</p>
                      <div className="mt-3 flex items-center gap-2">
                        <StatusBadge status={c.second.status} type="memory" />
                        <span className="text-[10px] text-slate-500 font-mono">{c.second.category}</span>
                      </div>
                    </div>
                  </div>

                  {/* Resolution Buttons */}
                  <div className="flex items-center justify-end gap-3 pt-2">
                    <button
                      onClick={() => handleResolveConflict(c.first.id, 'REPLACE')}
                      className="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium transition"
                    >
                      Replace Existing with Candidate
                    </button>
                    <button
                      onClick={() => handleResolveConflict(c.first.id, 'COEXIST')}
                      className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium border border-slate-700 transition"
                    >
                      Allow Coexistence
                    </button>
                    <button
                      onClick={() => handleResolveConflict(c.first.id, 'CANCEL')}
                      className="px-3 py-1.5 rounded-lg bg-rose-950/60 hover:bg-rose-900/60 text-rose-300 text-xs font-medium border border-rose-800 transition"
                    >
                      Discard Candidate
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )
        ) : filteredMemories.length === 0 ? (
          <EmptyState
            title={`No ${activeTab} memories found`}
            description={
              activeTab === 'staged'
                ? 'No suggested memories are waiting for approval.'
                : 'No memories match your search criteria.'
            }
            icon={<Brain className="w-8 h-8 text-slate-500" />}
            action={
              activeTab === 'staged' ? (
                <button
                  onClick={() => setShowAddModal(true)}
                  className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium transition"
                >
                  Stage a new memory
                </button>
              ) : undefined
            }
          />
        ) : (
          /* Memories List */
          <div className="space-y-3">
            {filteredMemories.map((mem) => (
              <div
                key={mem.id}
                className="p-5 rounded-xl border border-slate-800 bg-slate-900/60 flex flex-col md:flex-row items-start md:items-center justify-between gap-4 hover:border-slate-700 transition"
              >
                <div className="space-y-2 flex-1">
                  <div className="flex items-center gap-2">
                    <StatusBadge status={mem.status} type="memory" />
                    <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300 text-[10px] font-mono">
                      {mem.category}
                    </span>
                    {mem.key_entity && (
                      <span className="text-[11px] font-mono text-indigo-400">
                        entity: {mem.key_entity}
                      </span>
                    )}
                    <span className="text-[11px] text-slate-500 font-mono ml-auto">
                      ID: {mem.id.slice(0, 8)}...
                    </span>
                  </div>

                  <p className="text-sm text-slate-200 font-medium leading-relaxed">{mem.content}</p>

                  <div className="text-[11px] text-slate-500 flex items-center gap-4">
                    <span>Source: {mem.source_type || 'DIRECT_USER'}</span>
                    <span>Created: {new Date(mem.created_at).toLocaleDateString()}</span>
                  </div>
                </div>

                {/* Consequential action buttons */}
                <div className="flex items-center gap-2 shrink-0">
                  {mem.status === 'STAGED_FOR_APPROVAL' && (
                    <>
                      <button
                        onClick={() => requestApprove(mem)}
                        className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium flex items-center gap-1.5 transition"
                        title="Approve into active LLM context"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        <span>Approve</span>
                      </button>

                      <button
                        onClick={() => requestReject(mem)}
                        className="px-3 py-1.5 rounded-lg bg-rose-950/60 hover:bg-rose-900/60 text-rose-300 text-xs font-medium border border-rose-800 flex items-center gap-1.5 transition"
                        title="Reject candidate"
                      >
                        <XCircle className="w-3.5 h-3.5" />
                        <span>Reject</span>
                      </button>
                    </>
                  )}

                  {mem.status === 'APPROVED' && (
                    <>
                      <button
                        onClick={() => startEditMemory(mem)}
                        className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs font-medium border border-slate-700 transition"
                        title="Correct / Edit memory"
                      >
                        <Edit3 className="w-3.5 h-3.5" />
                      </button>

                      <button
                        onClick={() => requestArchive(mem)}
                        className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-400 hover:text-amber-400 text-xs font-medium border border-slate-700 transition"
                        title="Archive memory"
                      >
                        <Archive className="w-3.5 h-3.5" />
                      </button>
                    </>
                  )}

                  <button
                    onClick={() => requestDelete(mem)}
                    className="p-2 rounded-lg bg-slate-800 hover:bg-rose-950/40 text-slate-400 hover:text-rose-400 border border-slate-700 hover:border-rose-900 transition"
                    title="Permanently delete"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}

        {/* Stage New Memory Modal */}
        {showAddModal && (
          <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-xs">
            <div className="w-full max-w-lg bg-slate-900 border border-slate-800 rounded-2xl p-6 shadow-2xl">
              <h3 className="text-base font-semibold text-slate-100">Stage New Memory Proposal</h3>
              <p className="mt-1 text-xs text-slate-400 leading-relaxed">
                Staged memories are safely stored as STAGED_FOR_APPROVAL and excluded from model prompts until you explicitly approve them.
              </p>

              <form onSubmit={handleStageMemory} className="mt-4 space-y-4">
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1">
                    Memory Content
                  </label>
                  <textarea
                    rows={3}
                    value={newContent}
                    onChange={(e) => setNewContent(e.target.value)}
                    placeholder="e.g. I prefer dark theme and Python scripts for backend tasks..."
                    className="w-full px-3 py-2 bg-slate-950 border border-slate-700 rounded-xl text-slate-200 placeholder-slate-500 text-xs focus:outline-none focus:border-indigo-500"
                    required
                  />
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1">
                      Category
                    </label>
                    <select
                      value={newCategory}
                      onChange={(e) => setNewCategory(e.target.value as MemoryCategory)}
                      className="w-full px-3 py-2 bg-slate-950 border border-slate-700 rounded-xl text-slate-200 text-xs focus:outline-none cursor-pointer"
                    >
                      <option value="FACT">FACT</option>
                      <option value="PREFERENCE">PREFERENCE</option>
                      <option value="CONSTRAINT">CONSTRAINT</option>
                      <option value="PROJECT_CONTEXT">PROJECT_CONTEXT</option>
                      <option value="NOTE">NOTE</option>
                    </select>
                  </div>

                  <div>
                    <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1">
                      Key Entity (Optional)
                    </label>
                    <input
                      type="text"
                      value={newKeyEntity}
                      onChange={(e) => setNewKeyEntity(e.target.value)}
                      placeholder="e.g. ui_theme"
                      className="w-full px-3 py-2 bg-slate-950 border border-slate-700 rounded-xl text-slate-200 placeholder-slate-500 text-xs focus:outline-none focus:border-indigo-500"
                    />
                  </div>
                </div>

                <div className="pt-2 flex justify-end gap-3">
                  <button
                    type="button"
                    onClick={() => setShowAddModal(false)}
                    className="px-4 py-2 rounded-xl text-xs font-medium text-slate-300 hover:bg-slate-800 border border-slate-700 transition"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    className="px-4 py-2 rounded-xl text-xs font-medium bg-indigo-600 hover:bg-indigo-500 text-white transition"
                  >
                    Stage Proposal
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* Edit / Correction Modal */}
        {editingMemory && (
          <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-xs">
            <div className="w-full max-w-lg bg-slate-900 border border-slate-800 rounded-2xl p-6 shadow-2xl">
              <h3 className="text-base font-semibold text-slate-100">Correct Memory Record</h3>
              <p className="mt-1 text-xs text-slate-400 leading-relaxed">
                Creates an updated approved memory and marks the existing version (ID: {editingMemory.id.slice(0, 8)}...) as SUPERSEDED.
              </p>

              <form onSubmit={submitEditMemory} className="mt-4 space-y-4">
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1">
                    Corrected Content
                  </label>
                  <textarea
                    rows={3}
                    value={editContent}
                    onChange={(e) => setEditContent(e.target.value)}
                    className="w-full px-3 py-2 bg-slate-950 border border-slate-700 rounded-xl text-slate-200 text-xs focus:outline-none focus:border-indigo-500"
                    required
                  />
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1">
                      Category
                    </label>
                    <select
                      value={editCategory}
                      onChange={(e) => setEditCategory(e.target.value as MemoryCategory)}
                      className="w-full px-3 py-2 bg-slate-950 border border-slate-700 rounded-xl text-slate-200 text-xs focus:outline-none cursor-pointer"
                    >
                      <option value="FACT">FACT</option>
                      <option value="PREFERENCE">PREFERENCE</option>
                      <option value="CONSTRAINT">CONSTRAINT</option>
                      <option value="PROJECT_CONTEXT">PROJECT_CONTEXT</option>
                      <option value="NOTE">NOTE</option>
                    </select>
                  </div>

                  <div>
                    <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1">
                      Key Entity
                    </label>
                    <input
                      type="text"
                      value={editKeyEntity}
                      onChange={(e) => setEditKeyEntity(e.target.value)}
                      className="w-full px-3 py-2 bg-slate-950 border border-slate-700 rounded-xl text-slate-200 text-xs focus:outline-none focus:border-indigo-500"
                    />
                  </div>
                </div>

                <div className="pt-2 flex justify-end gap-3">
                  <button
                    type="button"
                    onClick={() => setEditingMemory(null)}
                    className="px-4 py-2 rounded-xl text-xs font-medium text-slate-300 hover:bg-slate-800 border border-slate-700 transition"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    className="px-4 py-2 rounded-xl text-xs font-medium bg-indigo-600 hover:bg-indigo-500 text-white transition"
                  >
                    Submit Correction
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* Context Preview Modal */}
        {showPreviewModal && (
          <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-xs">
            <div className="w-full max-w-2xl bg-slate-900 border border-slate-800 rounded-2xl p-6 shadow-2xl flex flex-col max-h-[85vh]">
              <div className="flex items-center justify-between pb-3 border-b border-slate-800">
                <div className="flex items-center gap-2">
                  <Eye className="w-5 h-5 text-indigo-400" />
                  <h3 className="text-base font-semibold text-slate-100">Deterministic Prompt Budget Preview</h3>
                </div>
                <button
                  onClick={() => setShowPreviewModal(false)}
                  className="text-slate-400 hover:text-slate-200 text-xs"
                >
                  Close
                </button>
              </div>

              <div className="mt-4 flex gap-2">
                <input
                  type="text"
                  value={previewQuery}
                  onChange={(e) => setPreviewQuery(e.target.value)}
                  placeholder="Enter query for assembly preview..."
                  className="flex-1 px-3 py-2 bg-slate-950 border border-slate-700 rounded-xl text-xs text-slate-200"
                />
                <button
                  onClick={handleRunPreview}
                  disabled={isPreviewLoading}
                  className="px-4 py-2 bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium rounded-xl transition"
                >
                  {isPreviewLoading ? 'Assembling...' : 'Run Preview'}
                </button>
              </div>

              <div className="mt-4 flex-1 overflow-y-auto space-y-4">
                {previewResult ? (
                  <>
                    <div className="grid grid-cols-3 gap-3 text-center">
                      <div className="p-3 bg-slate-950 rounded-xl border border-slate-800">
                        <span className="text-[10px] text-slate-400 uppercase">Total Characters</span>
                        <p className="text-base font-bold text-slate-200">{previewResult.total_chars}</p>
                      </div>
                      <div className="p-3 bg-slate-950 rounded-xl border border-slate-800">
                        <span className="text-[10px] text-slate-400 uppercase">Max Budget</span>
                        <p className="text-base font-bold text-slate-200">{previewResult.budget_max_chars}</p>
                      </div>
                      <div className="p-3 bg-slate-950 rounded-xl border border-slate-800">
                        <span className="text-[10px] text-slate-400 uppercase">Included Memories</span>
                        <p className="text-base font-bold text-emerald-400">
                          {previewResult.included_memory_ids?.length || 0}
                        </p>
                      </div>
                    </div>

                    <div>
                      <h4 className="text-xs font-semibold text-slate-300 uppercase tracking-wider mb-2">
                        Section Breakdown
                      </h4>
                      <div className="space-y-1.5">
                        {Object.entries(previewResult.section_breakdown || {}).map(([secKey, sec]) => (
                          <div
                            key={secKey}
                            className="p-2.5 bg-slate-950 rounded-lg border border-slate-800/80 flex items-center justify-between text-xs"
                          >
                            <span className="font-mono text-indigo-400">{sec.section_name}</span>
                            <div className="flex items-center gap-3 text-slate-400">
                              <span>{sec.item_count} items</span>
                              <span>{sec.char_count} chars</span>
                              {sec.truncated && (
                                <span className="text-amber-400 text-[10px] bg-amber-950 px-1 rounded">
                                  Truncated
                                </span>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>

                    <div>
                      <h4 className="text-xs font-semibold text-slate-300 uppercase tracking-wider mb-2">
                        Full Assembled Prompt
                      </h4>
                      <pre className="p-3 bg-slate-950 border border-slate-800 rounded-xl text-xs font-mono text-slate-300 whitespace-pre-wrap max-h-48 overflow-y-auto">
                        {previewResult.assembled_prompt}
                      </pre>
                    </div>
                  </>
                ) : (
                  <div className="text-center py-8 text-xs text-slate-500">
                    Run preview to inspect prompt budget breakdown.
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {/* Consequential Action Confirmation Dialog */}
        <ConfirmDialog
          isOpen={confirmConfig.isOpen}
          title={confirmConfig.title}
          message={confirmConfig.message}
          variant={confirmConfig.variant}
          isLoading={isConfirmLoading}
          onConfirm={async () => {
            setIsConfirmLoading(true);
            try {
              await confirmConfig.action();
              setConfirmConfig((prev) => ({ ...prev, isOpen: false }));
            } catch (err: any) {
              setError(err.message || 'Operation failed');
            } finally {
              setIsConfirmLoading(false);
            }
          }}
          onCancel={() => setConfirmConfig((prev) => ({ ...prev, isOpen: false }))}
        />
      </div>
    </div>
  );
};
