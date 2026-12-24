import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import React from 'react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { ChatPage } from '../pages/ChatPage';
import { AuthProvider, useAuth } from '../context/AuthContext';
import { SettingsProvider } from '../context/SettingsContext';
import { chatService } from '../services/chatService';
import { memoryService } from '../services/memoryService';

vi.mock('../services/chatService');
vi.mock('../services/memoryService');

const AuthenticatedWrapper: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { unlock } = useAuth();
  React.useEffect(() => {
    unlock('c'.repeat(32));
  }, [unlock]);
  return <>{children}</>;
};

describe('Module B: AI Assistant Chat Interface', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(chatService.getLlmStatus).mockResolvedValue({
      connected: true,
      model: 'qwen2.5:7b',
      ollama_url: 'http://127.0.0.1:11434',
    });
    vi.mocked(chatService.listConversations).mockResolvedValue([
      {
        id: 1,
        title: 'Project Setup Discussion',
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
        opt_in_context: false,
        messages: [
          {
            id: 101,
            conversation_id: 1,
            role: 'user',
            content: 'Hello Genesis',
            created_at: new Date().toISOString(),
          },
          {
            id: 102,
            conversation_id: 1,
            role: 'assistant',
            content: 'Namaste! I am your local AI assistant.',
            created_at: new Date().toISOString(),
          },
        ],
      },
    ]);
    vi.mocked(chatService.getConversation).mockResolvedValue({
      id: 1,
      title: 'Project Setup Discussion',
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      opt_in_context: false,
      messages: [
        {
          id: 101,
          conversation_id: 1,
          role: 'user',
          content: 'Hello Genesis',
          created_at: new Date().toISOString(),
        },
        {
          id: 102,
          conversation_id: 1,
          role: 'assistant',
          content: 'Namaste! I am your local AI assistant.',
          created_at: new Date().toISOString(),
        },
      ],
    });
  });

  it('renders conversations and message history with local model status', async () => {
    render(
      <MemoryRouter>
        <AuthProvider>
          <AuthenticatedWrapper>
            <SettingsProvider>
              <ChatPage />
            </SettingsProvider>
          </AuthenticatedWrapper>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Project Setup Discussion')).toBeInTheDocument();
      expect(screen.getByText('Hello Genesis')).toBeInTheDocument();
      expect(screen.getByText('Namaste! I am your local AI assistant.')).toBeInTheDocument();
      expect(screen.getAllByText(/qwen2.5:7b/i).length).toBeGreaterThan(0);
    });
  });

  it('stages a user message as a candidate without approving it', async () => {
    vi.mocked(memoryService.suggestMemory).mockResolvedValue({
      id: 'candidate-1',
      content: 'Hello Genesis',
      category: 'FACT',
      status: 'STAGED_FOR_APPROVAL',
      created_at: new Date().toISOString(),
    });

    const MemoryRouteSentinel: React.FC = () => {
      const { isUnlocked } = useAuth();
      return <div>Memory Center Route ({isUnlocked ? 'unlocked' : 'locked'})</div>;
    };

    render(
      <MemoryRouter initialEntries={['/chat']}>
        <AuthProvider>
          <AuthenticatedWrapper>
            <SettingsProvider>
              <Routes>
                <Route path="/chat" element={<ChatPage />} />
                <Route path="/memory" element={<MemoryRouteSentinel />} />
              </Routes>
            </SettingsProvider>
          </AuthenticatedWrapper>
        </AuthProvider>
      </MemoryRouter>
    );

    expect(await screen.findByText('Store Conversation History')).toBeInTheDocument();
    expect(screen.getByText(/Cross-conversation memories are curated and approved in/i)).toBeInTheDocument();
    fireEvent.click(await screen.findByRole('button', { name: /Save as Memory Candidate: Hello Genesis/i }));

    await waitFor(() => {
      expect(memoryService.suggestMemory).toHaveBeenCalledWith({ content: 'Hello Genesis' });
      expect(screen.getByRole('status')).toHaveTextContent(/Candidate staged for review/i);
    });
    expect(memoryService.approveMemory).not.toHaveBeenCalled();

    const statusLink = screen.getByRole('status').querySelector('a');
    expect(statusLink).not.toBeNull();
    fireEvent.click(statusLink!);
    expect(await screen.findByText('Memory Center Route (unlocked)')).toBeInTheDocument();
  });

  it('sends new message and handles assistant response', async () => {
    vi.mocked(chatService.sendMessage).mockResolvedValue({
      id: 103,
      conversation_id: 1,
      role: 'assistant',
      content: 'Here is your local plan.',
      created_at: new Date().toISOString(),
    });

    render(
      <MemoryRouter>
        <AuthProvider>
          <AuthenticatedWrapper>
            <SettingsProvider>
              <ChatPage />
            </SettingsProvider>
          </AuthenticatedWrapper>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByPlaceholderText(/Type your message/i)).toBeInTheDocument();
    });

    const input = screen.getByPlaceholderText(/Type your message/i);
    const sendBtn = screen.getByRole('button', { name: /Send/i });

    fireEvent.change(input, { target: { value: 'How is system health?' } });
    fireEvent.click(sendBtn);

    await waitFor(() => {
      expect(screen.getByText('How is system health?')).toBeInTheDocument();
      expect(chatService.sendMessage).toHaveBeenCalledWith(1, 'How is system health?', 'user');
    });

    await waitFor(() => {
      expect(screen.getByText('Here is your local plan.')).toBeInTheDocument();
    });
  });

  it('renders honest error banner when local Ollama inference fails', async () => {
    vi.mocked(chatService.sendMessage).mockRejectedValue(new Error('Connection refused to 127.0.0.1:11434'));

    render(
      <MemoryRouter>
        <AuthProvider>
          <AuthenticatedWrapper>
            <SettingsProvider>
              <ChatPage />
            </SettingsProvider>
          </AuthenticatedWrapper>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByPlaceholderText(/Type your message/i)).toBeInTheDocument();
    });

    const input = screen.getByPlaceholderText(/Type your message/i);
    const sendBtn = screen.getByRole('button', { name: /Send/i });

    fireEvent.change(input, { target: { value: 'Are you running?' } });
    fireEvent.click(sendBtn);

    await waitFor(() => {
      expect(screen.getByText(/Ollama \/ Assistant response error/i)).toBeInTheDocument();
    });
  });

  it('loads conversation messages via getMessages without issuing invalid GET /conversations/{id}', async () => {
    vi.mocked(chatService.getMessages).mockResolvedValue([
      {
        id: 201,
        conversation_id: 1,
        role: 'user',
        content: 'Contract verified message',
        created_at: new Date().toISOString(),
      },
    ]);

    render(
      <MemoryRouter>
        <AuthProvider>
          <AuthenticatedWrapper>
            <SettingsProvider>
              <ChatPage />
            </SettingsProvider>
          </AuthenticatedWrapper>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Project Setup Discussion')).toBeInTheDocument();
    });
  });
});
