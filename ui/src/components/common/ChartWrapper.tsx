import React from 'react';
import { Loader2, RefreshCw, BarChart2 } from 'lucide-react';
import { cn } from '../../lib/utils';
import { ThemeMode } from '../../hooks/useTheme';

export interface ChartWrapperProps {
  title?: string;
  subtitle?: string;
  action?: React.ReactNode;
  children: React.ReactNode;
  loading?: boolean;
  empty?: boolean;
  emptyTitle?: string;
  emptyMessage?: string;
  onRefresh?: () => void;
  height?: string | number;
  theme?: ThemeMode;
  className?: string;
}

export function ChartWrapper({
  title,
  subtitle,
  action,
  children,
  loading = false,
  empty = false,
  emptyTitle = 'No Data Available',
  emptyMessage = 'There is currently no metric or simulation data to display.',
  onRefresh,
  height,
  theme = 'dark',
  className,
}: ChartWrapperProps) {
  const isDark = theme === 'dark';

  return (
    <div
      className={cn(
        'relative flex flex-col rounded-xl border p-5 transition-colors duration-200',
        isDark
          ? 'border-slate-800 bg-slate-900/60 text-slate-100 backdrop-blur-md'
          : 'border-slate-200 bg-white text-slate-900 shadow-sm',
        className
      )}
      style={height ? { height } : undefined}
    >
      {(title || subtitle || action) && (
        <div className="mb-4 flex items-center justify-between gap-4">
          <div>
            {title && (
              <h3 className={cn('text-base font-semibold tracking-tight', isDark ? 'text-slate-100' : 'text-slate-900')}>
                {title}
              </h3>
            )}
            {subtitle && (
              <p className={cn('text-xs mt-0.5', isDark ? 'text-slate-400' : 'text-slate-500')}>
                {subtitle}
              </p>
            )}
          </div>
          {action && <div className="flex items-center gap-2">{action}</div>}
        </div>
      )}

      <div className="relative flex-1 w-full min-h-[220px] flex flex-col justify-center">
        {loading ? (
          <div className="absolute inset-0 z-10 flex flex-col items-center justify-center rounded-lg bg-inherit/80 backdrop-blur-xs">
            <Loader2 className={cn('h-8 w-8 animate-spin mb-2', isDark ? 'text-indigo-400' : 'text-indigo-600')} />
            <span className={cn('text-xs font-medium', isDark ? 'text-slate-400' : 'text-slate-600')}>
              Loading chart metrics...
            </span>
          </div>
        ) : empty ? (
          <div
            className={cn(
              'flex flex-col items-center justify-center p-8 text-center rounded-lg border border-dashed my-auto',
              isDark ? 'border-slate-800 bg-slate-950/40' : 'border-slate-200 bg-slate-50'
            )}
          >
            <div
              className={cn(
                'mb-3 rounded-full p-3',
                isDark ? 'bg-slate-800/80 text-slate-400' : 'bg-slate-100 text-slate-500'
              )}
            >
              <BarChart2 className="h-6 w-6" />
            </div>
            <h4 className={cn('text-sm font-semibold mb-1', isDark ? 'text-slate-200' : 'text-slate-800')}>
              {emptyTitle}
            </h4>
            <p className={cn('text-xs max-w-sm mb-4', isDark ? 'text-slate-400' : 'text-slate-500')}>
              {emptyMessage}
            </p>
            {onRefresh && (
              <button
                onClick={onRefresh}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-all',
                  isDark
                    ? 'bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700'
                    : 'bg-slate-200 hover:bg-slate-300 text-slate-800'
                )}
              >
                <RefreshCw className="h-3.5 w-3.5" /> Reload Data
              </button>
            )}
          </div>
        ) : (
          children
        )}
      </div>
    </div>
  );
}
