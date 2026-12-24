import { api } from './apiClient';
import type { ProposalResponse, DecisionCreate, AuditLogResponse } from '../types';

export const securityService = {
  async listApprovals(status?: string): Promise<ProposalResponse[]> {
    return api.get<ProposalResponse[]>('/approvals', { params: status ? { status } : undefined });
  },

  async decideApproval(approvalId: string, decision: DecisionCreate): Promise<ProposalResponse> {
    return api.post<ProposalResponse>(`/approvals/${encodeURIComponent(approvalId)}/decide`, decision);
  },

  async listAuditLogs(): Promise<AuditLogResponse[]> {
    return api.get<AuditLogResponse[]>('/audit');
  },
};
