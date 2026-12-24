import React, { createContext, useContext, useState, useCallback, useMemo } from 'react';
import { setAuthToken, setAuthTokenProvider } from '../services/apiClient';

interface AuthContextType {
  token: string | null;
  isUnlocked: boolean;
  unlock: (token: string) => void;
  lock: () => void;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  // CRITICAL SECURITY CONTROL (Phase 4.2):
  // Bearer tokens MUST exist strictly in React memory state.
  // NEVER write tokens to localStorage, sessionStorage, IndexedDB, URLs, or cookies.
  const [token, setToken] = useState<string | null>(null);

  const lock = useCallback(() => {
    setAuthToken(null);
    setToken(null);
  }, []);

  const unlock = useCallback((newToken: string) => {
    const trimmed = (newToken || '').trim();
    if (!trimmed) {
      throw new Error('Token cannot be empty');
    }
    setAuthToken(trimmed);
    setToken(trimmed);
  }, []);

  // Register token getter with apiClient so every fetch uses active in-memory token
  React.useEffect(() => {
    setAuthTokenProvider(
      () => token,
      () => lock() // Auto-lock callback when 401 Unauthorized occurs
    );
  }, [token, lock]);

  const value = useMemo(
    () => ({
      token,
      isUnlocked: !!token,
      unlock,
      lock,
    }),
    [token, unlock, lock]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export const useAuth = (): AuthContextType => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};
