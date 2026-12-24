import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import React from 'react';
import { AuthProvider, useAuth } from '../context/AuthContext';
import { AuthModal } from '../components/common/AuthModal';

const TestAuthConsumer = () => {
  const { isUnlocked, token, lock, unlock } = useAuth();
  return (
    <div>
      <span data-testid="lock-status">{isUnlocked ? 'UNLOCKED' : 'LOCKED'}</span>
      <span data-testid="token-value">{token || 'NONE'}</span>
      <button onClick={() => unlock('a'.repeat(32))}>Manual Unlock</button>
      <button onClick={lock}>Manual Lock</button>
    </div>
  );
};

describe('Module A: Strict In-Memory Authentication Security', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.clearAllMocks();
  });

  it('starts locked by default with null token', () => {
    render(
      <AuthProvider>
        <TestAuthConsumer />
      </AuthProvider>
    );

    expect(screen.getByTestId('lock-status')).toHaveTextContent('LOCKED');
    expect(screen.getByTestId('token-value')).toHaveTextContent('NONE');
  });

  it('strictly NEVER writes token to localStorage, sessionStorage, or document.cookie', async () => {
    const setItemSpy = vi.spyOn(Storage.prototype, 'setItem');

    render(
      <AuthProvider>
        <TestAuthConsumer />
      </AuthProvider>
    );

    fireEvent.click(screen.getByText('Manual Unlock'));

    expect(screen.getByTestId('lock-status')).toHaveTextContent('UNLOCKED');
    expect(screen.getByTestId('token-value')).toHaveTextContent('a'.repeat(32));

    // Zero persistent storage check
    expect(localStorage.getItem('token')).toBeNull();
    expect(localStorage.getItem('GENESIS_API_TOKEN')).toBeNull();
    expect(sessionStorage.getItem('token')).toBeNull();
    expect(document.cookie).not.toContain('a'.repeat(32));
    expect(setItemSpy).not.toHaveBeenCalled();
  });

  it('fails closed and displays error when token is less than 32 characters in AuthModal', async () => {
    render(
      <AuthProvider>
        <AuthModal />
        <TestAuthConsumer />
      </AuthProvider>
    );

    const input = screen.getByPlaceholderText(/Enter 32\+ character bearer token/i);
    const submitBtn = screen.getByRole('button', { name: /Unlock Dashboard/i });

    // Try short token (10 chars)
    fireEvent.change(input, { target: { value: 'shorttoken' } });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(screen.getByText(/Token must be at least 32 characters long/i)).toBeInTheDocument();
    });
    expect(screen.getByTestId('lock-status')).toHaveTextContent('LOCKED');
  });

  it('successfully unlocks with 32+ character token and locks on lock()', async () => {
    render(
      <AuthProvider>
        <AuthModal />
        <TestAuthConsumer />
      </AuthProvider>
    );

    const input = screen.getByPlaceholderText(/Enter 32\+ character bearer token/i);
    const submitBtn = screen.getByRole('button', { name: /Unlock Dashboard/i });

    const validToken = 'c'.repeat(32);
    fireEvent.change(input, { target: { value: validToken } });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(screen.getByTestId('lock-status')).toHaveTextContent('UNLOCKED');
    });

    // Lock session
    fireEvent.click(screen.getByText('Manual Lock'));
    expect(screen.getByTestId('lock-status')).toHaveTextContent('LOCKED');
    expect(screen.getByTestId('token-value')).toHaveTextContent('NONE');
  });
});
