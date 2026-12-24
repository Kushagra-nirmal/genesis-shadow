import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import React from 'react';
import { MemoryRouter } from 'react-router-dom';
import { TasksPage } from '../pages/TasksPage';
import { AuthProvider, useAuth } from '../context/AuthContext';
import { SettingsProvider } from '../context/SettingsContext';
import { taskService } from '../services/taskService';

vi.mock('../services/taskService');

const AuthenticatedWrapper: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { unlock } = useAuth();
  React.useEffect(() => {
    unlock('t'.repeat(32));
  }, [unlock]);
  return <>{children}</>;
};

describe('Module D: Task Manager Interface', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders task plan with subtask dependencies and execution disabled badge', async () => {
    vi.mocked(taskService.listTaskPlans).mockResolvedValue([
      {
        id: 'plan-101',
        goal: 'Inspect disk space and organize temp files',
        intent: 'System maintenance',
        summary: 'Decomposes disk space inspection into safe subtasks.',
        risk_level: 'LOW',
        status: 'PENDING',
        created_at: new Date().toISOString(),
        subtasks: [
          {
            id: 'st-1',
            order_index: 1,
            title: 'Check Free Disk Space',
            description: 'Queries local drive statistics',
            priority: 'HIGH',
            dependencies: [],
            completion_criteria: 'Disk metrics recorded',
            status: 'PENDING',
            action_type: 'inspect_device_state',
            parameters: { drive: 'C:' },
            requires_approval: false,
          },
          {
            id: 'st-2',
            order_index: 2,
            title: 'List Temp Folder Entries',
            description: 'Lists contents of safe temp directory',
            priority: 'MEDIUM',
            dependencies: ['st-1'],
            completion_criteria: 'Directory listing complete',
            status: 'PENDING',
            action_type: 'list_selected_folder',
            parameters: { path: 'C:\\temp' },
            requires_approval: true,
          },
        ],
      },
    ]);

    render(
      <MemoryRouter>
        <AuthProvider>
          <AuthenticatedWrapper>
            <SettingsProvider>
              <TasksPage />
            </SettingsProvider>
          </AuthenticatedWrapper>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getAllByText('Inspect disk space and organize temp files').length).toBeGreaterThan(0);
      expect(screen.getByText('Check Free Disk Space')).toBeInTheDocument();
      expect(screen.getByText('List Temp Folder Entries')).toBeInTheDocument();
      expect(screen.getAllByText(/Dependencies:/i).length).toBe(2);
      expect(screen.getByText('st-1')).toBeInTheDocument();
      expect(screen.getByText(/Requires User Approval/i)).toBeInTheDocument();
      expect(screen.getByText(/Execution Disabled \(HTTP 501\)/i)).toBeInTheDocument();
    });

    // Verify there are NO execute buttons anywhere
    expect(screen.queryByRole('button', { name: /Execute/i })).toBeNull();
  });

  it('requires confirmation dialog before cancelling a task plan', async () => {
    vi.mocked(taskService.listTaskPlans).mockResolvedValue([
      {
        id: 'plan-202',
        goal: 'Long running backup plan',
        intent: 'Backup',
        summary: 'Backup operations',
        risk_level: 'MEDIUM',
        status: 'IN_PROGRESS',
        created_at: new Date().toISOString(),
        subtasks: [],
      },
    ]);
    vi.mocked(taskService.cancelTaskPlan).mockResolvedValue({
      id: 'plan-202',
      goal: 'Long running backup plan',
      intent: 'Backup',
      summary: 'Backup operations',
      risk_level: 'MEDIUM',
      status: 'CANCELLED',
      created_at: new Date().toISOString(),
      subtasks: [],
    });

    render(
      <MemoryRouter>
        <AuthProvider>
          <AuthenticatedWrapper>
            <SettingsProvider>
              <TasksPage />
            </SettingsProvider>
          </AuthenticatedWrapper>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getAllByText('Long running backup plan').length).toBeGreaterThan(0);
    });

    const cancelBtn = screen.getByRole('button', { name: /Cancel Plan/i });
    fireEvent.click(cancelBtn);

    // Confirm dialog must appear
    await waitFor(() => {
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(screen.getByText('Confirm Plan Cancellation')).toBeInTheDocument();
    });

    // Confirm inside dialog
    const confirmCancelBtn = screen.getAllByRole('button', { name: /Cancel Plan/i })[1];
    fireEvent.click(confirmCancelBtn);

    await waitFor(() => {
      expect(taskService.cancelTaskPlan).toHaveBeenCalledWith('plan-202');
    });
  });
});
