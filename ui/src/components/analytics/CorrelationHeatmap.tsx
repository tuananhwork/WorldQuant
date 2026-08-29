import { useMemo } from 'react';
import ReactECharts from 'echarts-for-react';
import { EChartsOption } from 'echarts';
import { ChartWrapper } from '../common/ChartWrapper';
import { useTheme, getChartThemeColors, ThemeMode } from '../../hooks/useTheme';
import { cn } from '../../lib/utils';

export interface CorrelationHeatmapProps {
  alphas?: string[]; // Alpha names / IDs
  matrix?: number[][]; // N x N correlation matrix (-1.0 to 1.0)
  title?: string;
  subtitle?: string;
  height?: string | number;
  theme?: ThemeMode;
  loading?: boolean;
  empty?: boolean;
  className?: string;
  showValues?: boolean;
  onCellClick?: (alphaA: string, alphaB: string, value: number) => void;
  onRefresh?: () => void;
}

export const DEFAULT_ALPHAS = [
  'Alpha_001',
  'Alpha_002',
  'Alpha_003',
  'Alpha_004',
  'Alpha_005',
  'Alpha_006',
];

export const DEFAULT_CORRELATION_MATRIX: number[][] = [
  [1.00, 0.42, -0.15, 0.78, 0.22, 0.05],
  [0.42, 1.00, 0.31, 0.12, 0.64, -0.08],
  [-0.15, 0.31, 1.00, -0.28, 0.18, 0.52],
  [0.78, 0.12, -0.28, 1.00, 0.35, 0.11],
  [0.22, 0.64, 0.18, 0.35, 1.00, 0.29],
  [0.05, -0.08, 0.52, 0.11, 0.29, 1.00],
];

export function CorrelationHeatmap({
  alphas,
  matrix,
  title = 'Alpha Cross-Correlation Matrix',
  subtitle = 'Pairwise Correlation & Overlap Heatmap Across Candidate Pool',
  height = '440px',
  theme: explicitTheme,
  loading = false,
  empty = false,
  className,
  showValues = true,
  onCellClick,
  onRefresh,
}: CorrelationHeatmapProps) {
  const { theme } = useTheme(explicitTheme);
  const colors = getChartThemeColors(theme);
  const isDark = theme === 'dark';

  const alphaLabels = useMemo(() => {
    if (alphas && alphas.length > 0) return alphas;
    if (empty) return [];
    return DEFAULT_ALPHAS;
  }, [alphas, empty]);

  const corrMatrix = useMemo(() => {
    if (matrix && matrix.length > 0) return matrix;
    if (empty) return [];
    return DEFAULT_CORRELATION_MATRIX;
  }, [matrix, empty]);

  // Format matrix data for ECharts Heatmap: [i, j, value]
  const formattedData = useMemo<[number, number, number][]>(() => {
    if (!corrMatrix || corrMatrix.length === 0 || !alphaLabels || alphaLabels.length === 0) {
      return [];
    }

    const points: [number, number, number][] = [];
    const n = Math.min(corrMatrix.length, alphaLabels.length);

    for (let i = 0; i < n; i++) {
      for (let j = 0; j < n; j++) {
        const val = corrMatrix[i][j] !== undefined ? corrMatrix[i][j] : 0;
        points.push([i, j, Number(val.toFixed(2))]);
      }
    }
    return points;
  }, [corrMatrix, alphaLabels]);

  const option: EChartsOption = useMemo(() => {
    if (formattedData.length === 0) return {};

    const count = alphaLabels.length;
    const isLarge = count > 12;

    return {
      backgroundColor: colors.bg,
      tooltip: {
        position: 'top',
        backgroundColor: colors.tooltipBg,
        borderColor: colors.tooltipBorder,
        borderWidth: 1,
        textStyle: { color: colors.textPrimary, fontSize: 12 },
        formatter: (params: any) => {
          if (!params || !params.data) return '';
          const [i, j, val] = params.data;
          const alphaA = alphaLabels[i] || 'Alpha ' + i;
          const alphaB = alphaLabels[j] || 'Alpha ' + j;
          const isSelf = i === j;

          let riskTag = 'Low Overlap';
          let riskColor = colors.success;
          if (Math.abs(val) > 0.7 && !isSelf) {
            riskTag = 'HIGH REDUNDANCY (>0.70)';
            riskColor = colors.danger;
          } else if (Math.abs(val) > 0.4 && !isSelf) {
            riskTag = 'Moderate Overlap';
            riskColor = colors.warning;
          }

          let html = '<div style="font-weight:600;margin-bottom:4px;color:' + colors.textPrimary + '">' + alphaA + ' &harr; ' + alphaB + '</div>';
          html += '<div style="display:flex;justify-content:space-between;gap:16px;margin-bottom:3px;">' +
            '<span style="color:' + colors.textSecondary + '">Correlation:</span>' +
            '<strong style="color:' + colors.primary + '">' + (val >= 0 ? '+' : '') + val + '</strong>' +
          '</div>';

          if (!isSelf) {
            html += '<div style="font-size:11px;font-weight:600;color:' + riskColor + ';margin-top:4px;">' + riskTag + '</div>';
          }
          return html;
        },
      },
      grid: {
        top: '6%',
        left: '12%',
        right: '14%',
        bottom: '12%',
        containLabel: true,
      },
      xAxis: {
        type: 'category',
        data: alphaLabels,
        axisLine: { lineStyle: { color: colors.axisLine } },
        axisLabel: {
          color: colors.textSecondary,
          fontSize: isLarge ? 10 : 11,
          rotate: count > 8 ? 35 : 0,
        },
        splitArea: { show: true },
      },
      yAxis: {
        type: 'category',
        data: alphaLabels,
        axisLine: { lineStyle: { color: colors.axisLine } },
        axisLabel: {
          color: colors.textSecondary,
          fontSize: isLarge ? 10 : 11,
        },
        splitArea: { show: true },
      },
      visualMap: {
        min: -1,
        max: 1,
        calculable: true,
        orient: 'vertical',
        right: '2%',
        top: 'center',
        textStyle: { color: colors.textSecondary, fontSize: 11 },
        inRange: {
          color: isDark
            ? ['#1e1b4b', '#312e81', '#1e293b', '#065f46', '#047857', '#4f46e5', '#e11d48']
            : ['#dbeafe', '#93c5fd', '#f1f5f9', '#a7f3d0', '#34d399', '#6366f1', '#f43f5e'],
        },
      },
      series: [
        {
          name: 'Alpha Correlation',
          type: 'heatmap' as const,
          data: formattedData,
          label: {
            show: showValues && !isLarge,
            color: colors.textPrimary,
            fontSize: 10,
            fontWeight: 500,
            formatter: (p: any) => p.data[2].toFixed(2),
          },
          emphasis: {
            itemStyle: {
              shadowBlur: 10,
              shadowColor: 'rgba(0, 0, 0, 0.5)',
              borderColor: colors.textPrimary,
              borderWidth: 1.5,
            },
          },
        },
      ],
    };
  }, [formattedData, alphaLabels, colors, isDark, showValues]);

  const onChartClick = (params: any) => {
    if (onCellClick && params && params.data) {
      const [i, j, val] = params.data;
      const alphaA = alphaLabels[i];
      const alphaB = alphaLabels[j];
      if (alphaA && alphaB) {
        onCellClick(alphaA, alphaB, val);
      }
    }
  };

  const isDataEmpty = empty || formattedData.length === 0;

  // Highest correlated off-diagonal pair calculation
  const highestPair = useMemo<{ a: string; b: string; val: number } | null>(() => {
    if (formattedData.length === 0) return null;
    let maxCorr = -1;
    let bestPair: { a: string; b: string; val: number } | null = null;

    formattedData.forEach(([i, j, val]) => {
      if (i !== j && Math.abs(val) > maxCorr) {
        maxCorr = Math.abs(val);
        bestPair = { a: alphaLabels[i], b: alphaLabels[j], val };
      }
    });
    return bestPair;
  }, [formattedData, alphaLabels]);

  return (
    <ChartWrapper
      title={title}
      subtitle={subtitle}
      loading={loading}
      empty={isDataEmpty}
      onRefresh={onRefresh}
      height={height}
      theme={theme}
      className={className}
      action={
        highestPair ? (
          <div
            className={cn(
              'flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-lg border font-mono',
              Math.abs(highestPair.val) > 0.7
                ? isDark
                  ? 'bg-rose-950/60 text-rose-400 border-rose-800/40'
                  : 'bg-rose-50 text-rose-700 border-rose-200'
                : isDark
                  ? 'bg-slate-900 text-slate-300 border-slate-800'
                  : 'bg-slate-100 text-slate-700 border-slate-200'
            )}
          >
            <span className="text-[10px] uppercase text-slate-400 font-sans">Max Overlap:</span>
            <span>
              {highestPair.a} / {highestPair.b} ({highestPair.val > 0 ? '+' : ''}
              {highestPair.val.toFixed(2)})
            </span>
          </div>
        ) : undefined
      }
    >
      <div className="w-full flex-1 min-h-[300px]">
        <ReactECharts
          option={option}
          style={{ height: '100%', width: '100%' }}
          onEvents={{ click: onChartClick }}
          notMerge={true}
          lazyUpdate={true}
        />
      </div>
    </ChartWrapper>
  );
}