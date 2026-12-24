import React, { useState, useEffect } from 'react';
import { Cpu, Globe, Lock, ShieldCheck } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { useSettings, type Language } from '../../context/SettingsContext';
import { chatService } from '../../services/chatService';
import type { LLMStatus } from '../../types';

interface HeaderProps {
  title?: string;
  subtitle?: string;
}

export const Header: React.FC<HeaderProps> = ({ title = 'Dashboard', subtitle }) => {
  const { isUnlocked, lock } = useAuth();
  const { language, setLanguage } = useSettings();
  const [llmStatus, setLlmStatus] = useState<LLMStatus | null>(null);

  useEffect(() => {
    if (!isUnlocked) {
      setLlmStatus(null);
      return;
    }
    let mounted = true;
    const fetchStatus = async () => {
      try {
        const res = await chatService.getLlmStatus();
        if (mounted) setLlmStatus(res);
      } catch {
        if (mounted) setLlmStatus(null);
      }
    };
    fetchStatus();
    const interval = setInterval(fetchStatus, 30000);
    return () => {
      mounted = false;
      clearInterval(interval);
    };
  }, [isUnlocked]);

  return (
    <header className="h-16 border-b border-slate-800 bg-slate-950/80 backdrop-blur-md px-8 flex items-center justify-between shrink-0 select-none">
      <div>
        <h2 className="text-base font-semibold text-slate-100">{title}</h2>
        {subtitle && <p className="text-xs text-slate-400">{subtitle}</p>}
      </div>

      <div className="flex items-center gap-4">
        {/* Local Ollama Model Badge */}
        <div className="hidden sm:flex items-center gap-2 px-3 py-1.5 rounded-lg border border-slate-800 bg-slate-900 text-xs">
          <Cpu className="w-3.5 h-3.5 text-indigo-400" />
          <span className="text-slate-400">Model:</span>
          {llmStatus?.connected ? (
            <span className="text-emerald-400 font-mono font-medium">
              {llmStatus.model || 'qwen2.5:7b'}
            </span>
          ) : (
            <span className="text-amber-400 font-mono">Offline / Mock</span>
          )}
        </div>

        {/* Language selector */}
        <div className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-slate-800 bg-slate-900 text-xs">
          <Globe className="w-3.5 h-3.5 text-slate-400" />
          <select
            value={language}
            onChange={(e) => setLanguage(e.target.value as Language)}
            className="bg-transparent text-slate-200 text-xs focus:outline-none cursor-pointer"
          >
            <option value="en" className="bg-slate-900 text-slate-200">English</option>
            <option value="hi" className="bg-slate-900 text-slate-200">हिंदी (Hindi)</option>
            <option value="hinglish" className="bg-slate-900 text-slate-200">Hinglish</option>
          </select>
        </div>

        {/* Security badge & Quick Lock */}
        <button
          onClick={lock}
          title="Session unlocked in memory. Click to lock."
          className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-indigo-900/60 bg-indigo-950/40 text-xs text-indigo-300 hover:bg-indigo-900/60 transition"
        >
          <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
          <span>Secured</span>
          <Lock className="w-3 h-3 ml-1 text-indigo-400" />
        </button>
      </div>
    </header>
  );
};
