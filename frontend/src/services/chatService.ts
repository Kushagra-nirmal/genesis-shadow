import { api } from './apiClient';
import type { Conversation, ChatMessage, LLMStatus } from '../types';

export const chatService = {
  async getLlmStatus(): Promise<LLMStatus> {
    const raw = await api.get<any>('/llm/status');
    const isConnected = raw.connected ?? (raw.status === 'online' && raw.model_available_locally !== false);
    return {
      connected: isConnected,
      model: raw.model || 'llama3.2:1b',
      ollama_url: raw.ollama_url || `http://${raw.host || '127.0.0.1'}:${raw.port || 11434}`,
      details: raw,
    };
  },

  async listConversations(): Promise<Conversation[]> {
    const res = await api.get<any[]>('/conversations');
    return (res || []).map((c) => ({
      id: String(c.id),
      title: c.title,
      store_messages: c.store_messages ?? false,
      opt_in_context: c.store_messages ?? false,
      created_at: c.created_at,
      updated_at: c.updated_at || c.created_at,
      messages: [],
    }));
  },

  async getMessages(conversationId: string | number): Promise<ChatMessage[]> {
    const res = await api.get<any[]>(`/conversations/${encodeURIComponent(String(conversationId))}/messages`);
    return (res || []).map((m) => ({
      id: m.id,
      conversation_id: String(m.conversation_id || conversationId),
      role: m.role || 'user',
      content: m.content || '',
      created_at: m.created_at || new Date().toISOString(),
    }));
  },

  async getConversation(conversationId: string | number): Promise<Conversation> {
    const messages = await this.getMessages(conversationId);
    return {
      id: String(conversationId),
      title: `Chat ${conversationId}`,
      store_messages: false,
      opt_in_context: false,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      messages,
    };
  },

  async createConversation(title: string = 'New Conversation', storeMessages: boolean = false): Promise<Conversation> {
    const res = await api.post<any>('/conversations', {
      title,
      store_messages: storeMessages,
    });
    return {
      id: String(res.id),
      title: res.title,
      store_messages: res.store_messages ?? storeMessages,
      opt_in_context: res.store_messages ?? storeMessages,
      created_at: res.created_at,
      updated_at: res.created_at,
      messages: [],
    };
  },

  async sendMessage(
    conversationId: string | number,
    content: string,
    _role?: string
  ): Promise<ChatMessage> {
    const res = await api.post<any>(`/conversations/${encodeURIComponent(String(conversationId))}/messages`, {
      content,
    });
    return {
      id: String(Date.now()),
      conversation_id: String(conversationId),
      role: 'assistant',
      content: res.reply || '',
      created_at: new Date().toISOString(),
    };
  },
};
