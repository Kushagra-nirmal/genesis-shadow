import React from 'react';
import { NavLink } from 'react-router-dom';
import {
  LayoutDashboard,
  MessageSquare,
  Brain,
  CheckSquare,
  Activity,
  Shield,
  Settings,
  Lock,
} from 'lucide-react';
import { useAuth } from '../../context/AuthContext';

export const Sidebar: React.FC = () => {
  const { lock } = useAuth();

  const navItems = [
    { to: '/', label: 'Dashboard', icon: LayoutDashboard },
    { to: '/chat', label: 'AI Chat', icon: MessageSquare },
    { to: '/memory', label: 'Memory Center', icon: Brain },
    { to: '/tasks', label: 'Task Manager', icon: CheckSquare },
    { to: '/devices', label: 'Devices & Telemetry', icon: Activity },
    { to: '/security', label: 'Security Center', icon: Shield },
    { to: '/settings', label: 'Settings', icon: Settings },
  ];

  return (
    <aside className="w-64 bg-slate-950 border-r border-slate-800 flex flex-col justify-between shrink-0 select-none">
      <div>
        {/* Brand header */}
        <div className="h-16 flex items-center px-6 border-b border-slate-800/80 gap-3">
          <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-indigo-500 to-purple-600 flex items-center justify-center text-white font-bold shadow-md shadow-indigo-950">
            G
          </div>
          <div>
            <h1 className="text-sm font-bold text-slate-100 tracking-wide">GENESIS SHADOW</h1>
            <span className="text-[10px] text-slate-400 font-mono tracking-wider">LOCAL ASSISTANT</span>
          </div>
        </div>

        {/* Navigation list */}
        <nav className="p-3 space-y-1">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === '/'}
                className={({ isActive }) =>
                  `flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm font-medium transition duration-150 ${
                    isActive
                      ? 'bg-indigo-600 text-white shadow-md shadow-indigo-950'
                      : 'text-slate-400 hover:text-slate-200 hover:bg-slate-900'
                  }`
                }
              >
                <Icon className="w-4 h-4 shrink-0" />
                <span>{item.label}</span>
              </NavLink>
            );
          })}
        </nav>
      </div>

      {/* Footer controls & security banner */}
      <div className="p-4 border-t border-slate-800/80 space-y-3">
        <div className="px-3 py-2 bg-slate-900 rounded-xl border border-slate-800 flex items-center justify-between text-xs">
          <div className="flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
            <span className="text-slate-300 font-medium">Loopback Only</span>
          </div>
          <span className="text-[10px] font-mono text-slate-500">127.0.0.1</span>
        </div>

        <button
          onClick={lock}
          className="w-full flex items-center justify-center gap-2 px-3 py-2 text-xs font-medium text-slate-400 hover:text-rose-400 hover:bg-rose-950/20 rounded-xl border border-slate-800 hover:border-rose-900/50 transition"
        >
          <Lock className="w-3.5 h-3.5" />
          Lock Session
        </button>
      </div>
    </aside>
  );
};
