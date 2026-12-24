import React from 'react';
import {
  Settings,
  Globe,
  Sun,
  Moon,
  Clock,
  Shield,
  Lock,
  Server,
  Database,
  Cpu,
} from 'lucide-react';
import { Header } from '../components/layout/Header';
import { useSettings, type Language, type Theme } from '../context/SettingsContext';
import { useAuth } from '../context/AuthContext';

export const SettingsPage: React.FC = () => {
  const { language, setLanguage, theme, setTheme, refreshInterval, setRefreshInterval } = useSettings();
  const { lock } = useAuth();

  return (
    <div className="flex-1 flex flex-col">
      <Header
        title="Settings & System Preferences"
        subtitle="Manage assistant preferences, language, telemetry polling, and security options"
      />

      <div className="p-8 space-y-6 max-w-4xl mx-auto w-full">
        {/* Appearance & Theme */}
        <div className="p-6 rounded-2xl bg-slate-900/60 border border-slate-800 space-y-4">
          <div className="flex items-center gap-3">
            <div className="p-2.5 bg-indigo-950/60 text-indigo-400 rounded-xl border border-indigo-800/60">
              <Sun className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-slate-100">Interface Theme</h3>
              <p className="text-xs text-slate-400">Select display appearance mode</p>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3 pt-2">
            <button
              onClick={() => setTheme('dark')}
              className={`p-4 rounded-xl border flex items-center justify-between transition ${
                theme === 'dark'
                  ? 'bg-indigo-950/60 border-indigo-600 text-slate-100'
                  : 'bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200'
              }`}
            >
              <div className="flex items-center gap-3">
                <Moon className="w-4 h-4 text-indigo-400" />
                <span className="text-xs font-semibold">Dark Mode (Default)</span>
              </div>
              {theme === 'dark' && <span className="w-2 h-2 rounded-full bg-indigo-400" />}
            </button>

            <button
              onClick={() => setTheme('light')}
              className={`p-4 rounded-xl border flex items-center justify-between transition ${
                theme === 'light'
                  ? 'bg-indigo-950/60 border-indigo-600 text-slate-100'
                  : 'bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200'
              }`}
            >
              <div className="flex items-center gap-3">
                <Sun className="w-4 h-4 text-amber-400" />
                <span className="text-xs font-semibold">Light Mode</span>
              </div>
              {theme === 'light' && <span className="w-2 h-2 rounded-full bg-indigo-400" />}
            </button>
          </div>
        </div>

        {/* Multilingual Support */}
        <div className="p-6 rounded-2xl bg-slate-900/60 border border-slate-800 space-y-4">
          <div className="flex items-center gap-3">
            <div className="p-2.5 bg-indigo-950/60 text-indigo-400 rounded-xl border border-indigo-800/60">
              <Globe className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-slate-100">Assistant Language</h3>
              <p className="text-xs text-slate-400">Choose preferred interaction language</p>
            </div>
          </div>

          <div className="grid grid-cols-3 gap-3 pt-2">
            {[
              { id: 'en', label: 'English', sub: 'Standard prompt' },
              { id: 'hi', label: 'हिंदी (Hindi)', sub: 'शुद्ध हिंदी' },
              { id: 'hinglish', label: 'Hinglish', sub: 'Romanized Hindi' },
            ].map((lang) => (
              <button
                key={lang.id}
                onClick={() => setLanguage(lang.id as Language)}
                className={`p-4 rounded-xl border text-left transition ${
                  language === lang.id
                    ? 'bg-indigo-950/60 border-indigo-600 text-slate-100'
                    : 'bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200'
                }`}
              >
                <div className="text-xs font-semibold">{lang.label}</div>
                <div className="text-[10px] text-slate-500 mt-1">{lang.sub}</div>
              </button>
            ))}
          </div>
        </div>

        {/* Telemetry Polling Interval */}
        <div className="p-6 rounded-2xl bg-slate-900/60 border border-slate-800 space-y-4">
          <div className="flex items-center gap-3">
            <div className="p-2.5 bg-indigo-950/60 text-indigo-400 rounded-xl border border-indigo-800/60">
              <Clock className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-slate-100">Telemetry Refresh Rate</h3>
              <p className="text-xs text-slate-400">Controls dashboard and device polling frequency</p>
            </div>
          </div>

          <div className="grid grid-cols-4 gap-3 pt-2">
            {[
              { ms: 5000, label: '5 Seconds', desc: 'High frequency' },
              { ms: 10000, label: '10 Seconds', desc: 'Balanced (Default)' },
              { ms: 30000, label: '30 Seconds', desc: 'Low power' },
              { ms: 60000, label: '60 Seconds', desc: 'Minimal background' },
            ].map((opt) => (
              <button
                key={opt.ms}
                onClick={() => setRefreshInterval(opt.ms)}
                className={`p-3.5 rounded-xl border text-center transition ${
                  refreshInterval === opt.ms
                    ? 'bg-indigo-950/60 border-indigo-600 text-slate-100'
                    : 'bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200'
                }`}
              >
                <div className="text-xs font-semibold">{opt.label}</div>
                <div className="text-[10px] text-slate-500 mt-0.5">{opt.desc}</div>
              </button>
            ))}
          </div>
        </div>

        {/* Local Security & Architecture Boundaries */}
        <div className="p-6 rounded-2xl bg-slate-900/60 border border-slate-800 space-y-4">
          <div className="flex items-center gap-3">
            <div className="p-2.5 bg-emerald-950/60 text-emerald-400 rounded-xl border border-emerald-800/60">
              <Shield className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-slate-100">Local Security Architecture</h3>
              <p className="text-xs text-slate-400">Enforced boundaries and cryptographic guarantees</p>
            </div>
          </div>

          <div className="space-y-2 pt-2 text-xs">
            <div className="p-3 rounded-xl bg-slate-950 border border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-2 text-slate-300">
                <Server className="w-4 h-4 text-slate-400" />
                <span>Backend Gateway</span>
              </div>
              <span className="font-mono text-emerald-400">http://127.0.0.1:8000</span>
            </div>

            <div className="p-3 rounded-xl bg-slate-950 border border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-2 text-slate-300">
                <Cpu className="w-4 h-4 text-slate-400" />
                <span>Local Ollama Server</span>
              </div>
              <span className="font-mono text-emerald-400">http://127.0.0.1:11434</span>
            </div>

            <div className="p-3 rounded-xl bg-slate-950 border border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-2 text-slate-300">
                <Database className="w-4 h-4 text-slate-400" />
                <span>SQLite Database</span>
              </div>
              <span className="font-mono text-emerald-400">PRAGMA foreign_keys = ON</span>
            </div>

            <div className="p-3 rounded-xl bg-slate-950 border border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-2 text-slate-300">
                <Lock className="w-4 h-4 text-slate-400" />
                <span>Action Execution Endpoint</span>
              </div>
              <span className="font-mono text-amber-400">HTTP 501 Not Implemented (Safe)</span>
            </div>
          </div>
        </div>

        {/* Session Management */}
        <div className="p-6 rounded-2xl bg-rose-950/20 border border-rose-900/40 flex items-center justify-between">
          <div>
            <h4 className="text-sm font-semibold text-rose-300">Lock Active Session</h4>
            <p className="text-xs text-rose-400/80 mt-0.5">
              Instantly clears the in-memory bearer token from browser memory.
            </p>
          </div>
          <button
            onClick={lock}
            className="px-4 py-2 bg-rose-600 hover:bg-rose-500 text-white rounded-xl text-xs font-medium transition flex items-center gap-2 shadow-sm"
          >
            <Lock className="w-3.5 h-3.5" />
            <span>Lock Interface</span>
          </button>
        </div>
      </div>
    </div>
  );
};
