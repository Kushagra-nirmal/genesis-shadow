import React from 'react';

interface StatusBadgeProps {
  status: string;
  type?: 'memory' | 'plan' | 'capability' | 'risk' | 'approval' | 'generic';
  className?: string;
}

export const StatusBadge: React.FC<StatusBadgeProps> = ({
  status,
  type = 'generic',
  className = '',
}) => {
  const norm = (status || '').toUpperCase();

  let colorClasses = 'bg-slate-800 text-slate-300 border-slate-700';

  if (type === 'memory' || type === 'approval') {
    switch (norm) {
      case 'APPROVED':
        colorClasses = 'bg-emerald-950/60 text-emerald-300 border-emerald-800/80';
        break;
      case 'STAGED_FOR_APPROVAL':
      case 'PENDING':
        colorClasses = 'bg-amber-950/60 text-amber-300 border-amber-800/80';
        break;
      case 'REJECTED':
      case 'EXPIRED':
        colorClasses = 'bg-rose-950/60 text-rose-300 border-rose-800/80';
        break;
      case 'ARCHIVED':
        colorClasses = 'bg-slate-800 text-slate-400 border-slate-700';
        break;
      case 'SUPERSEDED':
        colorClasses = 'bg-purple-950/60 text-purple-300 border-purple-800/80';
        break;
    }
  } else if (type === 'plan') {
    switch (norm) {
      case 'COMPLETED':
        colorClasses = 'bg-emerald-950/60 text-emerald-300 border-emerald-800/80';
        break;
      case 'IN_PROGRESS':
      case 'RUNNING':
        colorClasses = 'bg-blue-950/60 text-blue-300 border-blue-800/80';
        break;
      case 'PENDING':
        colorClasses = 'bg-sky-950/60 text-sky-300 border-sky-800/80';
        break;
      case 'CANCELLED':
        colorClasses = 'bg-slate-800 text-slate-400 border-slate-700';
        break;
      case 'FAILED':
        colorClasses = 'bg-rose-950/60 text-rose-300 border-rose-800/80';
        break;
    }
  } else if (type === 'capability') {
    switch (norm) {
      case 'NORMAL':
        colorClasses = 'bg-emerald-950/60 text-emerald-300 border-emerald-800/80';
        break;
      case 'LIGHTWEIGHT':
        colorClasses = 'bg-amber-950/60 text-amber-300 border-amber-800/80';
        break;
      case 'DEFERRED':
        colorClasses = 'bg-orange-950/60 text-orange-300 border-orange-800/80';
        break;
      case 'INSUFFICIENT_DATA':
        colorClasses = 'bg-slate-800 text-slate-400 border-slate-700';
        break;
    }
  } else if (type === 'risk') {
    switch (norm) {
      case 'LOW':
        colorClasses = 'bg-emerald-950/60 text-emerald-300 border-emerald-800/80';
        break;
      case 'MEDIUM':
        colorClasses = 'bg-amber-950/60 text-amber-300 border-amber-800/80';
        break;
      case 'HIGH':
        colorClasses = 'bg-orange-950/60 text-orange-300 border-orange-800/80';
        break;
      case 'CRITICAL':
        colorClasses = 'bg-rose-950/60 text-rose-300 border-rose-800/80';
        break;
    }
  }

  return (
    <span
      className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium border ${colorClasses} ${className}`}
    >
      {status}
    </span>
  );
};
