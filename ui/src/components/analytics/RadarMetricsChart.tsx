import { useMemo } from 'react';
import ReactECharts from 'echarts-for-react';
import { EChartsOption } from 'echarts';
import { ChartWrapper } from '../common/ChartWrapper';
import { useTheme, getChartThemeColors, ThemeMode } from '../../hooks/useTheme';
import { cn } from '../../lib/utils';

export interface RadarMetrics {
  sharpeFitness: number; // 0 to 100 score (or normalized value)
  liquidity: number; // 0 to 100
  stability: number; // 0 to 100
  executability: number; // 0 to 100
  independence: number; // 0 to 100
  name?: string;
}

export interface RadarMetricsChartProps {
  candidate?: RadarMetrics;
  baseline?: RadarMetrics;
  title?: string;
  subtitle?: string;
  height?: string | number;
  theme?: ThemeMode;
  loading?: boolean;
  empty?: boolean;
  className?: string;
  onRefresh?: () => void;
}

export const DEFAULT_CANDIDATE_METRICS: RadarMetrics = {
  sharpeFitness: 88,
  liquidity: 78,
  stability: 84,
  executability: 92,
  independence: 86,
  name: 'Candidate Alpha (v2.1)',
};

export const DEFAULT_BASELINE_METRICS: RadarMetrics = {
  sharpeFitness: 62,
  liquidity: 70,
  stability: 60,
  executability: 75,
  independence: 55,
  name: 'Portfolio Baseline',
};

export function RadarMetricsChart({
  candidate,
  baseline,
  title = 'Alpha Quality Evaluation Radar',
  subtitle = '5-Axis Risk & Performance Assessment vs Portfolio Baseline',
  height = '420px',
  theme: explicitTheme,
  loading = false,
  empty = false,
  className,
  onRefresh,
}: RadarMetricsChartProps) {
  const { theme } = useTheme(explicitTheme);
  const colors = getChartThemeColors(theme);
  const isDark = theme === 'dark';

  const candidateData = useMemo(() => {
    if (candidate) return candidate;
    if (empty) return null;
    return DEFAULT_CANDIDATE_METRICS;
  }, [candidate, empty]);

  const baselineData = useMemo(() => {
    if (baseline) return baseline;
    if (empty) return null;
    return DEFAULT_BASELINE_METRICS;
  }, [baseline, empty]);

  const indicators = useMemo(
    () => [
      { name: 'Sharpe / Fitness', max: 100 },
      { name: 'Liquidity', max: 100 },
      { name: 'Stability', max: 100 },
      { name: 'Executability', max: 100 },
      { name: 'Independence', max: 100 },
    ],
    []
  );

  const option: EChartsOption = useMemo(() => {
    if (!candidateData) return {};

    const candValues = [
      candidateData.sharpeFitness,
      candidateData.liquidity,
      candidateData.stability,
      candidateData.executability,
      candidateData.independence,
    ];

    const baseValues = baselineData
      ? [
          baselineData.sharpeFitness,
          baselineData.liquidity,
          baselineData.stability,
          baselineData.executability,
          baselineData.independence,
        ]
      : null;

    return {
      backgroundColor: colors.bg,
      tooltip: {
        trigger: 'item',
        backgroundColor: colors.tooltipBg,
        borderColor: colors.tooltipBorder,
        borderWidth: 1,
        textStyle: { color: colors.textPrimary, fontSize: 12 },
        formatter: (params: any) => {
          const seriesName = params.name || 'Metrics';
          const values = params.value as number[];

          let html = '<div style="font-weight:600;margin-bottom:6px;color:' + colors.textPrimary + '">' + seriesName + '</div>';
          indicators.forEach((ind, i) => {
            html += '<div style="display:flex;justify-content:space-between;gap:20px;margin-bottom:3px;">' +
              '<span style="color:' + colors.textSecondary + '">' + ind.name + ':</span>' +
              '<strong style="color:' + colors.primary + '">' + values[i] + '/100</strong>' +
            '</div>';
          });
          return html;
        },
      },
      legend: {
        show: true,
        bottom: '2%',
        left: 'center',
        textStyle: { color: colors.textSecondary, fontSize: 12 },
        icon: 'circle',
      },
      radar: {
        indicator: indicators,
        shape: 'polygon',
        radius: '62%',
        center: ['50%', '48%'],
        splitNumber: 4,
        axisName: {
          color: colors.textPrimary,
          fontSize: 12,
          fontWeight: 600,
          padding: [3, 5],
        },
        splitLine: {
          lineStyle: {
            color: colors.gridLine,
            width: 1,
          },
        },
        splitArea: {
          show: true,
          areaStyle: {
            color: isDark
              ? ['rgba(15, 23, 42, 0.4)', 'rgba(30, 41, 59, 0.3)', 'rgba(15, 23, 42, 0.4)', 'rgba(30, 41, 59, 0.5)']
              : ['rgba(248, 250, 252, 0.8)', 'rgba(241, 245, 249, 0.5)', 'rgba(248, 250, 252, 0.8)', 'rgba(226, 232, 240, 0.5)'],
          },
        },
        axisLine: {
          lineStyle: {
            color: colors.axisLine,
          },
        },
      },
      series: [
        {
          name: 'Metrics Assessment',
          type: 'radar' as const,
          symbol: 'circle',
          symbolSize: 6,
          data: [
            {
              value: candValues,
              name: candidateData.name || 'Candidate Alpha',
              itemStyle: { color: colors.primary },
              lineStyle: { width: 2.5, color: colors.primary },
              areaStyle: {
                color: isDark ? 'rgba(99, 102, 241, 0.35)' : 'rgba(79, 70, 229, 0.25)',
              },
            },
            ...(baseValues
              ? [
                  {
                    value: baseValues,
                    name: baselineData?.name || 'Baseline',
                    itemStyle: { color: colors.secondary },
                    lineStyle: { width: 2, type: 'dashed' as const, color: colors.secondary },
                    areaStyle: {
                      color: isDark ? 'rgba(16, 185, 129, 0.15)' : 'rgba(5, 150, 105, 0.12)',
                    },
                  },
                ]
              : []),
          ],
        },
      ],
    };
  }, [candidateData, baselineData, indicators, colors, isDark]);

  const isDataEmpty = empty || !candidateData;

  // Metric breakdown details list
  const metricsList = useMemo(() => {
    if (!candidateData) return [];
    return [
      { label: 'Sharpe / Fitness', cand: candidateData.sharpeFitness, base: baselineData?.sharpeFitness },
      { label: 'Liquidity', cand: candidateData.liquidity, base: baselineData?.liquidity },
      { label: 'Stability', cand: candidateData.stability, base: baselineData?.stability },
      { label: 'Executability', cand: candidateData.executability, base: baselineData?.executability },
      { label: 'Independence', cand: candidateData.independence, base: baselineData?.independence },
    ];
  }, [candidateData, baselineData]);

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
    >
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 h-full items-center">
        {/* Radar Chart */}
        <div className="md:col-span-2 w-full h-[300px]">
          <ReactECharts
            option={option}
            style={{ height: '100%', width: '100%' }}
            notMerge={true}
            lazyUpdate={true}
          />
        </div>

        {/* Side Metrics Comparison Table */}
        {!isDataEmpty && (
          <div className="flex flex-col gap-2.5 justify-center">
            <h4 className={cn('text-xs font-semibold uppercase tracking-wider mb-1', isDark ? 'text-slate-400' : 'text-slate-500')}>
              Axis Breakdown
            </h4>
            {metricsList.map((m) => {
              const diff = m.base !== undefined ? m.cand - m.base : 0;
              const isPos = diff >= 0;
              return (
                <div
                  key={m.label}
                  className={cn(
                    'p-2.5 rounded-lg border flex items-center justify-between text-xs transition-all',
                    isDark ? 'bg-slate-950/60 border-slate-800/80' : 'bg-slate-50 border-slate-200'
                  )}
                >
                  <span className={cn('font-medium', isDark ? 'text-slate-300' : 'text-slate-700')}>
                    {m.label}
                  </span>
                  <div className="flex items-center gap-2">
                    <span className="font-bold text-indigo-400">{m.cand}</span>
                    {m.base !== undefined && (
                      <span
                        className={cn(
                          'text-[10px] px-1.5 py-0.5 rounded font-mono',
                          isPos
                            ? isDark
                              ? 'bg-emerald-950/80 text-emerald-400'
                              : 'bg-emerald-100 text-emerald-700'
                            : isDark
                              ? 'bg-rose-950/80 text-rose-400'
                              : 'bg-rose-100 text-rose-700'
                        )}
                      >
                        {isPos ? '+' : ''}
                        {diff}
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </ChartWrapper>
  );
}
