import { api } from './apiClient';
import type { TaskPlanResponse, TaskPlanRequest } from '../types';

export const taskService = {
  async createTaskPlan(input: TaskPlanRequest): Promise<TaskPlanResponse> {
    return api.post<TaskPlanResponse>('/tasks/plan', input);
  },

  async listTaskPlans(params?: { status?: string; risk?: string }): Promise<TaskPlanResponse[]> {
    return api.get<TaskPlanResponse[]>('/tasks/plans', { params });
  },

  async getTaskPlan(planId: string): Promise<TaskPlanResponse> {
    return api.get<TaskPlanResponse>(`/tasks/plans/${encodeURIComponent(planId)}`);
  },

  async cancelTaskPlan(planId: string): Promise<TaskPlanResponse> {
    return api.post<TaskPlanResponse>(`/tasks/plans/${encodeURIComponent(planId)}/cancel`);
  },

  // SECURITY ARCHITECTURE RULE:
  // Action execution is deliberately disabled (HTTP 501 Not Implemented).
  // This client strictly does not call POST /actions/execute/{id}.
};
