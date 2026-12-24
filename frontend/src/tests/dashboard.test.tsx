import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import React from 'react';
import { MemoryRouter } from 'react-router-dom';
import { DashboardPage } from '../pages/DashboardPage';
import { AuthProvider, useAuth } from '../context/AuthContext';
import { SettingsProvider } from '../context/SettingsContext';
import { deviceService } from '../services/deviceService';
import { telemetryService } from '../services/telemetryService';
import { memoryService } from '../services/memoryService';
import { taskService } from '../services/taskService';
import { securityService } from '../services/securityService';

vi.mock('../services/deviceService');
vi.mock('../services/telemetryService');
vi.mock('../services/memoryService');
vi.mock('../services/taskService');
vi.mock('../services/securityService');

const AuthenticatedWrapper: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { unlock } = useAuth();
  React.useEffect(() => {
    unlock('k'.repeat(32));
  }, [unlock]);
  return <>{children}</>;
};

describe('Module A: Dashboard Page', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders hardware metrics when valid device telemetry exists', async () => {
    vi.mocked(deviceService.listDevices).mockResolvedValue([
      {
        id: 'dev-win-101',
        name: 'Workstation Alpha',
        device_type: 'desktop',
        created_at: new Date().toISOString(),
        revoked: false,
      },
    ]);
    vi.mocked(telemetryService.getLatestTelemetry).mockResolvedValue({
      device_id: 'dev-win-101',
      cpu_percent: 24.5,
      memory_percent: 48.2,
      disk_percent: 62.0,
      uptime_seconds: 7200,
      recorded_at: new Date().toISOString(),
    });
    vi.mocked(memoryService.listMemories).mockResolvedValue([]);
    vi.mocked(taskService.listTaskPlans).mockResolvedValue([]);
    vi.mocked(securityService.listApprovals).mockResolvedValue([]);
    vi.mocked(securityService.listAuditLogs).mockResolvedValue([]);

    render(
      <MemoryRouter>
        <AuthProvider>
          <AuthenticatedWrapper>
            <SettingsProvider>
              <DashboardPage />
            </SettingsProvider>
          </AuthenticatedWrapper>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('CPU Utilization')).toBeInTheDocument();
      expect(screen.getByText('24.5')).toBeInTheDocument();
      expect(screen.getByText('48.2')).toBeInTheDocument();
      expect(screen.getByText('62.0')).toBeInTheDocument();
    });

    // Verify prominent execution safety notice
    expect(screen.getByText(/Execution Safety Guarantee/i)).toBeInTheDocument();
    expect(screen.getByText(/Action execution remains strictly disabled \(HTTP 501 Not Implemented\)/i)).toBeInTheDocument();
  });

  it('renders graceful fallback when telemetry is unavailable', async () => {
    vi.mocked(deviceService.listDevices).mockResolvedValue([]);
    vi.mocked(telemetryService.getLatestTelemetry).mockResolvedValue(null);
    vi.mocked(memoryService.listMemories).mockResolvedValue([]);
    vi.mocked(taskService.listTaskPlans).mockResolvedValue([]);
    vi.mocked(securityService.listApprovals).mockResolvedValue([]);
    vi.mocked(securityService.listAuditLogs).mockResolvedValue([]);

    render(
      <MemoryRouter>
        <AuthProvider>
          <AuthenticatedWrapper>
            <SettingsProvider>
              <DashboardPage />
            </SettingsProvider>
          </AuthenticatedWrapper>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText(/Telemetry unavailable/i)).toBeInTheDocument();
      expect(screen.getByText(/Waiting for Windows agent to report metrics/i)).toBeInTheDocument();
    });
  });
});
