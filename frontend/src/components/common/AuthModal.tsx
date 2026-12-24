import React, { useState, useEffect } from 'react';
import { Lock, Eye, EyeOff, ShieldCheck, Server, AlertCircle } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { deviceService } from '../../services/deviceService';
import type { HealthStatus } from '../../types';

export const AuthModal: React.FC = () => {
  const { isUnlocked, unlock } = useAuth();
  const [inputToken, setInputToken] = useState('');
  const [showToken, setShowToken] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [isCheckingHealth, setIsCheckingHealth] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const checkHealth = async () => {
    setIsCheckingHealth(true);
    try {
      const res = await deviceService.getSystemHealth();
      setHealth(res);
    } catch {
      setHealth(null);
    } finally {
      setIsCheckingHealth(false);
    }
  };

  useEffect(() => {
    let mounted = true;
    const runCheck = async () => {
      try {
        const res = await deviceService.getSystemHealth();
        if (mounted) setHealth(res);
      } catch {
        if (mounted) setHealth(null);
      }
    };
    runCheck();
    const interval = setInterval(runCheck, 3000);
    return () => {
      mounted = false;
      clearInterval(interval);
    };
  }, []);

  if (isUnlocked) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    const token = inputToken.trim();
    if (!token) {
      setError('Please enter your Genesis Shadow bearer token.');
      return;
    }

    if (token.length < 32) {
      setError('Security boundary requirement: Token must be at least 32 characters long.');
      return;
    }

    setIsSubmitting(true);
    try {
      unlock(token);
    } catch (err: any) {
      setError(err.message || 'Failed to unlock interface');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/90 backdrop-blur-md"
    >
      <div className="w-full max-w-md bg-slate-900 border border-slate-800 rounded-2xl p-8 shadow-2xl">
        <div className="flex flex-col items-center text-center">
          <div className="p-4 bg-indigo-950/60 border border-indigo-800/80 rounded-2xl text-indigo-400 mb-4 shadow-inner">
            <Lock className="w-8 h-8" />
          </div>
          <h2 className="text-xl font-bold text-slate-100">Genesis Shadow Gateway</h2>
          <p className="mt-1 text-sm text-slate-400">
            Enter your local API Bearer Token to access the assistant dashboard.
          </p>
        </div>

        {/* Local Gateway Status Card */}
        <div className="mt-6 p-3 rounded-xl border border-slate-800 bg-slate-950/50 flex items-center justify-between text-xs">
          <div className="flex items-center gap-2 text-slate-400">
            <Server className="w-4 h-4 text-slate-400" />
            <span>Loopback Gateway (127.0.0.1:8000)</span>
          </div>
          <div>
            {isCheckingHealth ? (
              <span className="text-slate-400">Checking...</span>
            ) : health ? (
              <span className="inline-flex items-center gap-1.5 text-emerald-400 font-medium">
                <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
                Online (v{health.version || '4.1'})
              </span>
            ) : (
              <button
                type="button"
                onClick={checkHealth}
                className="inline-flex items-center gap-1.5 text-rose-400 font-medium hover:underline cursor-pointer"
                title="Click to re-check connection"
              >
                <span className="w-2 h-2 rounded-full bg-rose-500" />
                Backend Offline (Retry)
              </button>
            )}
          </div>
        </div>

        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
          <div>
            <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2">
              API Bearer Token
            </label>
            <div className="relative">
              <input
                type={showToken ? 'text' : 'password'}
                value={inputToken}
                onChange={(e) => setInputToken(e.target.value)}
                placeholder="Enter 32+ character bearer token..."
                className="w-full px-4 py-3 bg-slate-950 border border-slate-700 rounded-xl text-slate-200 placeholder-slate-500 focus:outline-none focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500 text-sm font-mono tracking-wide pr-12 transition"
                autoComplete="off"
                autoFocus
              />
              <button
                type="button"
                onClick={() => setShowToken(!showToken)}
                className="absolute inset-y-0 right-0 pr-3 flex items-center text-slate-400 hover:text-slate-200 transition"
              >
                {showToken ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
              </button>
            </div>
          </div>

          {error && (
            <div className="p-3 bg-rose-950/40 border border-rose-900 rounded-xl flex items-start gap-2.5 text-xs text-rose-300">
              <AlertCircle className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          <button
            type="submit"
            disabled={isSubmitting || !inputToken}
            className="w-full py-3 px-4 bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 disabled:hover:bg-indigo-600 text-white font-medium rounded-xl transition duration-150 shadow-lg shadow-indigo-950/50 flex items-center justify-center gap-2 text-sm"
          >
            <ShieldCheck className="w-4 h-4" />
            {isSubmitting ? 'Verifying...' : 'Unlock Dashboard'}
          </button>
        </form>

        {/* In-Memory Notice */}
        <div className="mt-6 text-center">
          <p className="text-xs text-slate-400 leading-relaxed">
            🛡️ <strong>Zero Persistent Token Storage:</strong> Tokens exist strictly in React memory for this session and are never written to disk, local storage, or cookies. Reloading your browser will automatically lock the interface.
          </p>
        </div>
      </div>
    </div>
  );
};
