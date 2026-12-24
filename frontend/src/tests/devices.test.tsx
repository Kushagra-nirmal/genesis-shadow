import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import React from 'react';
import { MemoryRouter } from 'react-router-dom';
import { DevicesPage } from '../pages/DevicesPage';
import { AuthProvider, useAuth } from '../context/AuthContext';
import { SettingsProvider } from '../context/SettingsContext';
import { deviceService } from '../services/deviceService';
import { telemetryService } from '../services/telemetryService';

vi.mock('../services/deviceService');
vi.mock('../services/telemetryService');

const AuthenticatedWrapper: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { unlock } = useAuth();
  React.useEffect(() => {
    unlock('d'.repeat(32));
  }, [unlock]);
  return <>{children}</>;
};

describe('Module E: Devices & System Monitoring Interface', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders device hardware telemetry and capability assessment', async () => {
    vi.mocked(deviceService.listDevices).mockResolvedValue([
      {
        id: 'dev-node-99',
        name: 'Primary Desktop Agent',
        device_type: 'desktop',
        created_at: new Date().toISOString(),
        revoked: false,
      },
    ]);
    vi.mocked(telemetryService.getLatestTelemetry).mockResolvedValue({
      device_id: 'dev-node-99',
      cpu_percent: 18.2,
      memory_percent: 54.1,
      disk_percent: 71.0,
      battery_percent: 95,
      is_charging: true,
      uptime_seconds: 14400,
      recorded_at: new Date().toISOString(),
      network_type: 'Ethernet',
    });
    vi.mocked(deviceService.getDeviceCapability).mockResolvedValue({
      device_id: 'dev-node-99',
      tier: 'NORMAL',
      evaluated_at: new Date().toISOString(),
      reason: 'Sufficient CPU, RAM, and storage available for standard workloads.',
      metrics_used: {
        cpu_percent: 18.2,
        memory_percent: 54.1,
        disk_percent: 71.0,
        battery_percent: 95,
      },
    });
    vi.mocked(telemetryService.explainTelemetry).mockResolvedValue({
      device_id: 'dev-node-99',
      explanation: 'System load is stable with low CPU pressure and healthy memory margins.',
      generated_at: new Date().toISOString(),
      recommendations: ['Maintain regular temp file cleaning'],
    });

    render(
      <MemoryRouter>
        <AuthProvider>
          <AuthenticatedWrapper>
            <SettingsProvider>
              <DevicesPage />
            </SettingsProvider>
          </AuthenticatedWrapper>
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getAllByText('Primary Desktop Agent').length).toBeGreaterThan(0);
      expect(screen.getByText('18.2')).toBeInTheDocument();
      expect(screen.getByText('54.1')).toBeInTheDocument();
      expect(screen.getByText('71.0')).toBeInTheDocument();
      expect(screen.getAllByText('NORMAL').length).toBeGreaterThan(0);
      expect(screen.getByText(/Sufficient CPU, RAM, and storage available/i)).toBeInTheDocument();
      expect(screen.getByText(/AI Diagnostic Telemetry Summary/i)).toBeInTheDocument();
      expect(screen.getByText(/System load is stable with low CPU pressure/i)).toBeInTheDocument();
    });
  });
});
