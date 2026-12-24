import React from 'react';

interface MetricCardProps {
  title: string;
  value: string | number;
  unit?: string;
  icon: React.ReactNode;
  subtitle?: string;
  percent?: number;
  colorScheme?: 'indigo' | 'emerald' | 'amber' | 'rose' | 'sky';
  className?: string;
}

export const MetricCard: React.FC<MetricCardProps> = ({
  title,
  value,
  unit,
  icon,
  subtitle,
  percent,
  colorScheme = 'indigo',
  className = '',
}) => {
  const schemeStyles = {
    indigo: {
      bar: 'bg-indigo-500',
      iconBg: 'bg-indigo-950/60 text-indigo-400 border-indigo-800/60',
    },
    emerald: {
      bar: 'bg-emerald-500',
      iconBg: 'bg-emerald-950/60 text-emerald-400 border-emerald-800/60',
    },
    amber: {
      bar: 'bg-amber-500',
      iconBg: 'bg-amber-950/60 text-amber-400 border-amber-800/60',
    },
    rose: {
      bar: 'bg-rose-500',
      iconBg: 'bg-rose-950/60 text-rose-400 border-rose-800/60',
    },
    sky: {
      bar: 'bg-sky-500',
      iconBg: 'bg-sky-950/60 text-sky-400 border-sky-800/60',
    },
  }[colorScheme];

  // Dynamic bar coloring based on percentage thresholds if percentage given
  let barColor = schemeStyles.bar;
  if (percent !== undefined) {
    if (percent >= 90) barColor = 'bg-rose-500';
    else if (percent >= 75) barColor = 'bg-amber-500';
    else barColor = 'bg-emerald-500';
  }

  return (
    <div
      className={`p-4 rounded-xl border border-slate-800 bg-slate-900/60 flex flex-col justify-between shadow-sm hover:border-slate-700 transition ${className}`}
    >
      <div className="flex items-start justify-between">
        <div>
          <span className="text-xs font-medium text-slate-400 uppercase tracking-wider">{title}</span>
          <div className="mt-1 flex items-baseline gap-1">
            <span className="text-2xl font-bold text-slate-100">{value}</span>
            {unit && <span className="text-sm font-medium text-slate-400">{unit}</span>}
          </div>
        </div>
        <div className={`p-2.5 rounded-lg border ${schemeStyles.iconBg}`}>
          {icon}
        </div>
      </div>

      {percent !== undefined && (
        <div className="mt-3">
          <div className="w-full bg-slate-800 rounded-full h-1.5 overflow-hidden">
            <div
              className={`h-full ${barColor} transition-all duration-500 rounded-full`}
              style={{ width: `${Math.min(100, Math.max(0, percent))}%` }}
            />
          </div>
        </div>
      )}

      {subtitle && <p className="mt-2 text-xs text-slate-500">{subtitle}</p>}
    </div>
  );
};
