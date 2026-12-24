import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import React from 'react';
import { MemoryRouter } from 'react-router-dom';
import { MemoryPage } from '../pages/MemoryPage';
import { AuthProvider, useAuth } from '../context/AuthContext';
import { SettingsProvider } from '../context/SettingsContext';
import { memoryService } from '../services/memoryService';

vi.mock('../services/memoryService');

const AuthenticatedWrapper: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { unlock } = useAuth();
  React.useEffect(() => {
    unlock('m'.repeat(32));
  }, [unlock]);
  return <>{children}</>;
};

describe('Module C: Memory Center Interface', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders approved memories and switches between tabs', async () => {
    vi.mocked(memoryService.listMemories).mockResolvedValue([
      {
        id: 'mem-app-001',
        content: 'User prefers dark theme and Python scripts.',
        category: 'PREFERENCE',
        status: 'APPROVED',
        key_entity: 'theme_pref',
        created_at: new Date().toISOString(),
      },
    ]);

    render(
      <MemoryRouter>
        <AuthProvider>
          <AuthenticatedWrapper>
            <SettingsProvider>
              <MemoryPage />
            </SettingsProvider>
          </AuthenticatedWrapper>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('User prefers dark theme and Python scripts.')).toBeInTheDocument();
      expect(screen.getAllByText('PREFERENCE').length).toBeGreaterThan(0);
      expect(screen.getByText('entity: theme_pref')).toBeInTheDocument();
    });
  });

  it('requires explicit confirmation dialog before approving a staged proposal', async () => {
    vi.mocked(memoryService.listMemories).mockResolvedValue([
      {
        id: 'mem-staged-002',
        content: 'User works on Genesis Shadow project daily.',
        category: 'FACT',
        status: 'STAGED_FOR_APPROVAL',
        key_entity: 'project_habit',
        created_at: new Date().toISOString(),
      },
    ]);
    vi.mocked(memoryService.approveMemory).mockResolvedValue({
      id: 'mem-staged-002',
      content: 'User works on Genesis Shadow project daily.',
      category: 'FACT',
      status: 'APPROVED',
      created_at: new Date().toISOString(),
    });

    render(
      <MemoryRouter>
        <AuthProvider>
          <AuthenticatedWrapper>
            <SettingsProvider>
              <MemoryPage />
            </SettingsProvider>
          </AuthenticatedWrapper>
        </AuthProvider>
      </MemoryRouter>
    );

    // Switch to Staged Proposals tab
    const stagedTab = screen.getByRole('button', { name: /Staged Proposals/i });
    fireEvent.click(stagedTab);

    await waitFor(() => {
      expect(screen.getByText('User works on Genesis Shadow project daily.')).toBeInTheDocument();
    });

    // Click Approve button (exact match on Approve, avoiding Approved Memories tab)
    const approveBtn = screen.getByRole('button', { name: /^Approve$/i });
    fireEvent.click(approveBtn);

    // Must show ConfirmDialog
    await waitFor(() => {
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(screen.getByText('Approve Memory')).toBeInTheDocument();
      expect(screen.getByText(/Are you sure you want to approve this memory into active LLM context\?/i)).toBeInTheDocument();
    });

    // Click Confirm button inside dialog
    const confirmBtn = screen.getByRole('button', { name: /^Confirm$/i });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(memoryService.approveMemory).toHaveBeenCalledWith('mem-staged-002');
    });
  });

  it('requires confirmation before deleting a memory', async () => {
    vi.mocked(memoryService.listMemories).mockResolvedValue([
      {
        id: 'mem-to-del-003',
        content: 'Old temporary note.',
        category: 'NOTE',
        status: 'APPROVED',
        key_entity: 'old_note',
        created_at: new Date().toISOString(),
      },
    ]);
    vi.mocked(memoryService.deleteMemory).mockResolvedValue();

    render(
      <MemoryRouter>
        <AuthProvider>
          <AuthenticatedWrapper>
            <SettingsProvider>
              <MemoryPage />
            </SettingsProvider>
          </AuthenticatedWrapper>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Old temporary note.')).toBeInTheDocument();
    });

    const deleteBtn = screen.getByTitle('Permanently delete');
    fireEvent.click(deleteBtn);

    // Confirm dialog must appear
    await waitFor(() => {
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(screen.getByText('Permanently Delete Memory')).toBeInTheDocument();
    });

    const confirmBtn = screen.getByRole('button', { name: /^Confirm$/i });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(memoryService.deleteMemory).toHaveBeenCalledWith('mem-to-del-003');
    });
  });
});
