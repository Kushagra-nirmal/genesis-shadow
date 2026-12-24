import { api } from './apiClient';
import type {
  PersonalMemory,
  MemoryConflictPair,
  PersonalMemorySuggestionCreate,
  PersonalMemoryCorrection,
  MemoryConflictResolution,
  ContextPreviewRequest,
  ContextPreviewResponse,
} from '../types';

export const memoryService = {
  async listMemories(params?: {
    status?: string;
    category?: string;
    query?: string;
  }): Promise<PersonalMemory[]> {
    return api.get<PersonalMemory[]>('/memories', { params });
  },

  async getMemory(id: string): Promise<PersonalMemory> {
    return api.get<PersonalMemory>(`/memories/${encodeURIComponent(id)}`);
  },

  async suggestMemory(input: PersonalMemorySuggestionCreate): Promise<PersonalMemory> {
    return api.post<PersonalMemory>('/memories/suggest', input);
  },

  async approveMemory(id: string): Promise<PersonalMemory> {
    return api.post<PersonalMemory>(`/memories/${encodeURIComponent(id)}/approve`);
  },

  async rejectMemory(id: string): Promise<PersonalMemory> {
    return api.post<PersonalMemory>(`/memories/${encodeURIComponent(id)}/reject`);
  },

  async archiveMemory(id: string): Promise<PersonalMemory> {
    return api.post<PersonalMemory>(`/memories/${encodeURIComponent(id)}/archive`);
  },

  async correctMemory(id: string, correction: PersonalMemoryCorrection): Promise<PersonalMemory> {
    return api.put<PersonalMemory>(`/memories/${encodeURIComponent(id)}`, correction);
  },

  async resolveConflict(id: string, resolution: MemoryConflictResolution): Promise<PersonalMemory> {
    return api.post<PersonalMemory>(`/memories/${encodeURIComponent(id)}/resolve`, resolution);
  },

  async deleteMemory(id: string): Promise<void> {
    return api.delete<void>(`/memories/${encodeURIComponent(id)}`);
  },

  async listConflicts(): Promise<MemoryConflictPair[]> {
    return api.get<MemoryConflictPair[]>('/memories/conflicts');
  },

  async previewContext(request: ContextPreviewRequest): Promise<ContextPreviewResponse> {
    return api.post<ContextPreviewResponse>('/context/preview', request);
  },
};
