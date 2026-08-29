import { useState, useEffect } from 'react';

export type ThemeMode = 'dark' | 'light';

export function useTheme(explicitTheme?: ThemeMode): {
  theme: ThemeMode;
  isDark: boolean;
  setTheme: (theme: ThemeMode) => void;
} {
  const [theme, setTheme] = useState<ThemeMode>(() => {
    if (explicitTheme) return explicitTheme;
    if (typeof window !== 'undefined') {
      if (document.documentElement.classList.contains('dark')) return 'dark';
      if (window.matchMedia('(prefers-color-scheme: dark)').matches) return 'dark';
    }
    return 'dark'; // Default theme for WorldQuant BRAIN UI
  });

  useEffect(() => {
    if (explicitTheme) {
      setTheme(explicitTheme);
    }
  }, [explicitTheme]);

  const isDark = theme === 'dark';

  return { theme, isDark, setTheme };
}

export interface ChartThemeColors {
  bg: string;
  cardBg: string;
  textPrimary: string;
  textSecondary: string;
  textMuted: string;
  border: string;
  gridLine: string;
  axisLine: string;
  tooltipBg: string;
  tooltipBorder: string;
  primary: string;
  secondary: string;
  accent: string;
  success: string;
  danger: string;
  warning: string;
}

export function getChartThemeColors(theme: ThemeMode): ChartThemeColors {
  if (theme === 'light') {
    return {
      bg: '#ffffff',
      cardBg: '#f8fafc',
      textPrimary: '#0f172a',
      textSecondary: '#475569',
      textMuted: '#94a3b8',
      border: '#e2e8f0',
      gridLine: '#f1f5f9',
      axisLine: '#cbd5e1',
      tooltipBg: '#ffffff',
      tooltipBorder: '#cbd5e1',
      primary: '#4f46e5', // indigo-600
      secondary: '#059669', // emerald-600
      accent: '#7c3aed', // violet-600
      success: '#10b981',
      danger: '#ef4444',
      warning: '#f59e0b',
    };
  }
  return {
    bg: 'transparent',
    cardBg: '#0f172a',
    textPrimary: '#f8fafc',
    textSecondary: '#94a3b8',
    textMuted: '#64748b',
    border: '#1e293b',
    gridLine: '#1e293b',
    axisLine: '#334155',
    tooltipBg: '#0f172a',
    tooltipBorder: '#334155',
    primary: '#6366f1', // indigo-500
    secondary: '#10b981', // emerald-500
    accent: '#8b5cf6', // violet-500
    success: '#34d399',
    danger: '#f43f5e',
    warning: '#fbbf24',
  };
}
