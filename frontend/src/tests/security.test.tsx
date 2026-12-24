import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import React from 'react';
import { MemoryRouter } from 'react-router-dom';
import { SecurityPage } from '../pages/SecurityPage';
import { AuthProvider, useAuth } from '../context/AuthContext';
import { SettingsProvider } from '../context/SettingsContext';
import { securityService } from '../services/securityService';
import { deviceService } from '../services/deviceService';

vi.mock('../services/securityService');
vi.mock('../services/deviceService');

const AuthenticatedWrapper: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { unlock } = useAuth();
  React.useEffect(() => {
    unlock('s'.repeat(32));
  }, [unlock]);
  return <>{children}</>;
};

describe('Module F: Security & Trust Center Interface', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders loopback gateway status, HTTP 501 execution disabled notice, and zero persistent storage', async () => {
    vi.mocked(securityService.listApprovals).mockResolvedValue([]);
    vi.mocked(securityService.listAuditLogs).mockResolvedValue([]);
    vi.mocked(deviceService.listDevices).mockResolvedValue([
      {
        id: 'dev-sec-1',
        name: 'Local Host',
        device_type: 'desktop',
        created_at: new Date().toISOString(),
        revoked: false,
      },
    ]);

    render(
      <MemoryRouter>
        <AuthProvider>
          <AuthenticatedWrapper>
            <SettingsProvider>
              <SecurityPage />
            </SettingsProvider>
          </AuthenticatedWrapper>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('127.0.0.1:8000')).toBeInTheDocument();
      expect(screen.getByText('Zero Persistent Storage')).toBeInTheDocument();
      expect(screen.getByText(/Autonomous device execution disabled by policy in Phase 4.2/i)).toBeInTheDocument();
      expect(screen.getByText('Local Host')).toBeInTheDocument();
      expect(screen.getByText('TRUSTED')).toBeInTheDocument();
    });
  });

  it('requires confirmation dialog before submitting an approval decision', async () => {
    vi.mocked(securityService.listApprovals).mockResolvedValue([
      {
        approval_id: 'appr-req-77',
        device_id: 'dev-sec-1',
        action_type: 'list_selected_folder',
        parameters: { path: 'C:\\safe' },
        risk_assessment: 'LOW',
        action_binding_hash: 'abcdef1234567890abcdef1234567890',
        status: 'PENDING',
        created_at: new Date().toISOString(),
        expires_at: new Date(Date.now() + 3600000).toISOString(),
      },
    ]);
    vi.mocked(securityService.listAuditLogs).mockResolvedValue([]);
    vi.mocked(deviceService.listDevices).mockResolvedValue([]);
    vi.mocked(securityService.decideApproval).mockResolvedValue({
      approval_id: 'appr-req-77',
      device_id: 'dev-sec-1',
      action_type: 'list_selected_folder',
      parameters: { path: 'C:\\safe' },
      risk_assessment: 'LOW',
      action_binding_hash: 'abcdef1234567890abcdef1234567890',
      status: 'APPROVED',
      created_at: new Date().toISOString(),
      expires_at: new Date(Date.now() + 3600000).toISOString(),
    });

    render(
      <MemoryRouter>
        <AuthProvider>
          <AuthenticatedWrapper>
            <SettingsProvider>
              <SecurityPage />
            </SettingsProvider>
          </AuthenticatedWrapper>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('list_selected_folder')).toBeInTheDocument();
    });

    const approveBtn = screen.getByRole('button', { name: /^Approve$/i });
    fireEvent.click(approveBtn);

    // Confirm dialog must appear
    await waitFor(() => {
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(screen.getByText('Confirm Decision: APPROVED')).toBeInTheDocument();
    });

    // In the dialog, the confirm button has label 'APPROVED'
    const confirmBtn = screen.getByRole('button', { name: /^APPROVED$/i });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(securityService.decideApproval).toHaveBeenCalledWith(
        'appr-req-77',
        expect.objectContaining({ decision: 'APPROVED' })
      );
    });
  });

  it('renders immutable audit log table with actors and event types', async () => {
    vi.mocked(securityService.listApprovals).mockResolvedValue([]);
    vi.mocked(deviceService.listDevices).mockResolvedValue([]);
    vi.mocked(securityService.listAuditLogs).mockResolvedValue([
      {
        audit_id: 'audit-001',
        event_type: 'AUTH_SUCCESS',
        actor: 'LOCAL_OPERATOR',
        details: { method: 'BEARER_TOKEN', loopback: true },
        timestamp: new Date().toISOString(),
      },
      {
        audit_id: 'audit-002',
        event_type: 'MEMORY_APPROVED',
        actor: 'OPERATOR_UI',
        details: { memory_id: 'mem-99' },
        timestamp: new Date().toISOString(),
      },
    ]);

    render(
      <MemoryRouter>
        <AuthProvider>
          <AuthenticatedWrapper>
            <SettingsProvider>
              <SecurityPage />
            </SettingsProvider>
          </AuthenticatedWrapper>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('AUTH_SUCCESS')).toBeInTheDocument();
      expect(screen.getByText('LOCAL_OPERATOR')).toBeInTheDocument();
      expect(screen.getByText('MEMORY_APPROVED')).toBeInTheDocument();
      expect(screen.getByText('OPERATOR_UI')).toBeInTheDocument();
    });
  });
});
