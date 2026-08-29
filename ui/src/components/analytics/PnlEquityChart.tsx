import { useMemo } from 'react';
import ReactECharts from 'echarts-for-react';
import { EChartsOption } from 'echarts';
import { ArrowUpRight, ArrowDownRight, ShieldAlert, Award } from 'lucide-react';
import { ChartWrapper } from '../common/ChartWrapper';
import { useTheme, getChartThemeColors, ThemeMode } from '../../hooks/useTheme';
import { cn } from '../../lib/utils';

export interface PnlDataPoint {
  date: string;
  equity: number; // e.g. cumulative portfolio value or return multiplier
  benchmark?: number;
  drawdown?: number;
}

export interface PnlEquityChartProps {
  portfolio?: any;
  data?: PnlDataPoint[];
  days?: number; // default 252
  title?: string;
  subtitle?: string;
  height?: string | number;
  theme?: ThemeMode;
  loading?: boolean;
  empty?: boolean;
  className?: string;
  showBenchmark?: boolean;
  showSummary?: boolean;
  onPointClick?: (point: PnlDataPoint) => void;
  onRefresh?: () => void;
}

// Generate realistic synthetic 252-day equity curve if no data provided
export function generateSyntheticPnlData(days = 252): PnlDataPoint[] {
  const result: PnlDataPoint[] = [];
  let equity = 100000; // Starting $100k
  let benchmark = 100000;
  let peak = equity;

  const startDate = new Date('2024-01-02');

  for (let i = 0; i < days; i++) {
    const currentDate = new Date(startDate);
    currentDate.setDate(startDate.getDate() + Math.floor(i * 1.4));
    const dateStr = currentDate.toISOString().split('T')[0];

    const dailyReturn = (Math.random() - 0.44) * 0.012; // positive drift ~ 0.07% avg daily
    const benchReturn = (Math.random() - 0.48) * 0.010;

    equity = Math.max(1000, equity * (1 + dailyReturn));
    benchmark = Math.max(1000, benchmark * (1 + benchReturn));

    if (equity > peak) peak = equity;
    const drawdown = ((equity - peak) / peak) * 100;

    result.push({
      date: dateStr,
      equity: Math.round(equity),
      benchmark: Math.round(benchmark),
      drawdown: Number(drawdown.toFixed(2)),
    });
  }

  return result;
}

export function PnlEquityChart({
  data,
  days = 252,
  title = 'Cumulative Equity PnL Curve',
  subtitle = '252 Trading Days Performance & Drawdown Trajectory',
  height = '420px',
  theme: explicitTheme,
  loading = false,
  empty = false,
  className,
  showBenchmark = true,
  showSummary = true,
  onPointClick,
  onRefresh,
}: PnlEquityChartProps) {
  const { theme } = useTheme(explicitTheme);
  const colors = getChartThemeColors(theme);
  const isDark = theme === 'dark';

  // Process or generate data
  const chartData = useMemo(() => {
    if (data && data.length > 0) return data;
    if (empty) return [];
    return generateSyntheticPnlData(days);
  }, [data, days, empty]);

  // Derived metrics for summary banner
  const summaryMetrics = useMemo(() => {
    if (!chartData || chartData.length === 0) return null;
    const startValue = chartData[0].equity;
    const endValue = chartData[chartData.length - 1].equity;
    const totalReturnPct = ((endValue - startValue) / startValue) * 100;

    let maxDrawdown = 0;
    let positiveDays = 0;

    for (let i = 0; i < chartData.length; i++) {
      if (chartData[i].drawdown !== undefined && chartData[i].drawdown! < maxDrawdown) {
        maxDrawdown = chartData[i].drawdown!;
      }
      if (i > 0) {
        const prev = chartData[i - 1].equity;
        const curr = chartData[i].equity;
        if (curr >= prev) positiveDays++;
      }
    }

    const winRatePct = (positiveDays / (chartData.length - 1)) * 100;
    // Estimate annualized Sharpe ratio
    const returns: number[] = [];
    for (let i = 1; i < chartData.length; i++) {
      returns.push((chartData[i].equity - chartData[i - 1].equity) / chartData[i - 1].equity);
    }
    const avgReturn = returns.reduce((a, b) => a + b, 0) / returns.length;
    const stdDev = Math.sqrt(
      returns.reduce((sum, r) => sum + Math.pow(r - avgReturn, 2), 0) / (returns.length - 1)
    );
    const annualizedSharpe = stdDev > 0 ? (avgReturn / stdDev) * Math.sqrt(252) : 0;

    return {
      startValue,
      endValue,
      totalReturnPct: Number(totalReturnPct.toFixed(2)),
      maxDrawdown: Number(Math.abs(maxDrawdown).toFixed(2)),
      winRatePct: Number(winRatePct.toFixed(1)),
      sharpeRatio: Number(annualizedSharpe.toFixed(2)),
    };
  }, [chartData]);

  // Build ECharts option
  const option: EChartsOption = useMemo(() => {
    if (!chartData || chartData.length === 0) return {};

    const dates = chartData.map((d) => d.date);
    const equityValues = chartData.map((d) => d.equity);
    const benchmarkValues = chartData.map((d) => d.benchmark ?? 0);

    const hasBenchmark = showBenchmark && chartData.some((d) => d.benchmark !== undefined);

    return {
      backgroundColor: colors.bg,
      grid: {
        top: '12%',
        left: '2%',
        right: '3%',
        bottom: '8%',
        containLabel: true,
      },
      tooltip: {
        trigger: 'axis',
        axisPointer: {
          type: 'cross',
          crossStyle: { color: colors.textMuted },
        },
        backgroundColor: colors.tooltipBg,
        borderColor: colors.tooltipBorder,
        borderWidth: 1,
        textStyle: { color: colors.textPrimary, fontSize: 12 },
        formatter: (params: any) => {
          if (!Array.isArray(params) || params.length === 0) return '';
          const idx = params[0].dataIndex;
          const point = chartData[idx];
          if (!point) return '';

          const pnlDiff = idx > 0 ? point.equity - chartData[idx - 1].equity : 0;
          const pnlPct = idx > 0 ? ((pnlDiff / chartData[idx - 1].equity) * 100).toFixed(2) : '0.00';
          const isPos = pnlDiff >= 0;

          let html = '<div style="font-weight:600;margin-bottom:6px;color:' + colors.textPrimary + '">' + point.date + '</div>';
          html += '<div style="display:flex;justify-content:space-between;gap:16px;margin-bottom:3px;">' +
            '<span style="color:' + colors.textSecondary + '">Cumulative PnL:</span>' +
            '<strong style="color:' + colors.primary + '">$' + point.equity.toLocaleString() + '</strong>' +
          '</div>';

          html += '<div style="display:flex;justify-content:space-between;gap:16px;margin-bottom:3px;">' +
            '<span style="color:' + colors.textSecondary + '">Daily Return:</span>' +
            '<strong style="color:' + (isPos ? colors.success : colors.danger) + '">' + (isPos ? '+' : '') + pnlPct + '% (' + (pnlDiff >= 0 ? '+' : '') + '$' + pnlDiff.toLocaleString() + ')</strong>' +
          '</div>';

          if (hasBenchmark && point.benchmark !== undefined) {
            html += '<div style="display:flex;justify-content:space-between;gap:16px;margin-bottom:3px;">' +
              '<span style="color:' + colors.textMuted + '">Benchmark (S&P 500):</span>' +
              '<strong style="color:' + colors.textSecondary + '">$' + point.benchmark.toLocaleString() + '</strong>' +
            '</div>';
          }

          if (point.drawdown !== undefined) {
            html += '<div style="display:flex;justify-content:space-between;gap:16px;">' +
              '<span style="color:' + colors.textMuted + '">Peak Drawdown:</span>' +
              '<strong style="color:' + colors.danger + '">' + point.drawdown + '%</strong>' +
            '</div>';
          }

          return html;
        },
      },
      legend: {
        show: hasBenchmark,
        right: '4%',
        top: '2%',
        textStyle: { color: colors.textSecondary, fontSize: 12 },
        icon: 'roundRect',
      },
      xAxis: {
        type: 'category',
        data: dates,
        boundaryGap: false,
        axisLine: { lineStyle: { color: colors.axisLine } },
        axisTick: { show: false },
        axisLabel: {
          color: colors.textSecondary,
          fontSize: 11,
          formatter: (val: string, index: number) => {
            if (index % Math.floor(dates.length / 6) === 0) return val;
            return '';
          },
        },
      },
      yAxis: {
        type: 'value',
        scale: true,
        axisLine: { show: false },
        axisTick: { show: false },
        splitLine: { lineStyle: { color: colors.gridLine, type: 'dashed' } },
        axisLabel: {
          color: colors.textSecondary,
          fontSize: 11,
          formatter: (val: number) => '$' + (val / 1000).toFixed(0) + 'k',
        },
      },
      series: [
        {
          name: 'Cumulative PnL',
          type: 'line' as const,
          smooth: true,
          showSymbol: false,
          symbolSize: 6,
          data: equityValues,
          lineStyle: {
            width: 3,
            color: colors.primary,
          },
          areaStyle: {
            color: {
              type: 'linear',
              x: 0,
              y: 0,
              x2: 0,
              y2: 1,
              colorStops: [
                { offset: 0, color: isDark ? 'rgba(99, 102, 241, 0.45)' : 'rgba(79, 70, 229, 0.35)' },
                { offset: 0.7, color: isDark ? 'rgba(99, 102, 241, 0.10)' : 'rgba(79, 70, 229, 0.05)' },
                { offset: 1, color: isDark ? 'rgba(99, 102, 241, 0.00)' : 'rgba(79, 70, 229, 0.00)' },
              ],
            },
          },
        },
        ...(hasBenchmark
          ? [
              {
                name: 'Benchmark (S&P 500)',
                type: 'line' as const,
                smooth: true,
                showSymbol: false,
                data: benchmarkValues,
                lineStyle: {
                  width: 1.5,
                  type: 'dashed' as const,
                  color: colors.textMuted,
                },
              },
            ]
          : []),
      ],
    };
  }, [chartData, colors, isDark, showBenchmark]);

  const onChartClick = (params: any) => {
    if (onPointClick && params && params.dataIndex !== undefined && chartData[params.dataIndex]) {
      onPointClick(chartData[params.dataIndex]);
    }
  };

  const isDataEmpty = empty || chartData.length === 0;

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
        showSummary && summaryMetrics ? (
          <div className="flex items-center gap-3 text-xs">
            <div
              className={cn(
                'flex items-center gap-1 font-semibold px-2.5 py-1 rounded-lg border',
                summaryMetrics.totalReturnPct >= 0
                  ? isDark
                    ? 'bg-emerald-950/60 text-emerald-400 border-emerald-800/40'
                    : 'bg-emerald-50 text-emerald-700 border-emerald-200'
                  : isDark
                    ? 'bg-rose-950/60 text-rose-400 border-rose-800/40'
                    : 'bg-rose-50 text-rose-700 border-rose-200'
              )}
            >
              {summaryMetrics.totalReturnPct >= 0 ? (
                <ArrowUpRight className="h-3.5 w-3.5" />
              ) : (
                <ArrowDownRight className="h-3.5 w-3.5" />
              )}
              {summaryMetrics.totalReturnPct >= 0 ? '+' : ''}
              {summaryMetrics.totalReturnPct}% PnL
            </div>
          </div>
        ) : undefined
      }
    >
      {/* Top Quick Metrics Header */}
      {showSummary && summaryMetrics && !isDataEmpty && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4">
          <div
            className={cn(
              'p-2.5 rounded-lg border flex flex-col justify-between',
              isDark ? 'bg-slate-950/60 border-slate-800/80' : 'bg-slate-50 border-slate-200'
            )}
          >
            <span className={cn('text-[11px] font-medium', isDark ? 'text-slate-400' : 'text-slate-500')}>
              Ending Equity
            </span>
            <span className={cn('text-base font-bold mt-1', isDark ? 'text-slate-100' : 'text-slate-900')}>
              ${summaryMetrics.endValue.toLocaleString()}
            </span>
          </div>

          <div
            className={cn(
              'p-2.5 rounded-lg border flex flex-col justify-between',
              isDark ? 'bg-slate-950/60 border-slate-800/80' : 'bg-slate-50 border-slate-200'
            )}
          >
            <span className={cn('text-[11px] font-medium flex items-center gap-1', isDark ? 'text-slate-400' : 'text-slate-500')}>
              <Award className="h-3 w-3 text-indigo-400" /> Ann. Sharpe
            </span>
            <span className="text-base font-bold text-indigo-400 mt-1">
              {summaryMetrics.sharpeRatio}
            </span>
          </div>

          <div
            className={cn(
              'p-2.5 rounded-lg border flex flex-col justify-between',
              isDark ? 'bg-slate-950/60 border-slate-800/80' : 'bg-slate-50 border-slate-200'
            )}
          >
            <span className={cn('text-[11px] font-medium flex items-center gap-1', isDark ? 'text-slate-400' : 'text-slate-500')}>
              <ShieldAlert className="h-3 w-3 text-rose-400" /> Max Drawdown
            </span>
            <span className="text-base font-bold text-rose-400 mt-1">
              -{summaryMetrics.maxDrawdown}%
            </span>
          </div>

          <div
            className={cn(
              'p-2.5 rounded-lg border flex flex-col justify-between',
              isDark ? 'bg-slate-950/60 border-slate-800/80' : 'bg-slate-50 border-slate-200'
            )}
          >
            <span className={cn('text-[11px] font-medium', isDark ? 'text-slate-400' : 'text-slate-500')}>
              Win Rate
            </span>
            <span className="text-base font-bold text-emerald-400 mt-1">
              {summaryMetrics.winRatePct}%
            </span>
          </div>
        </div>
      )}

      {/* Main EChart */}
      <div className="w-full flex-1 min-h-[260px]">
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
