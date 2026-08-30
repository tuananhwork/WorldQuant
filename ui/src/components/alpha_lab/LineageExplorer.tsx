import { useState, useMemo, useEffect } from 'react';
import {
  GitBranch,
  AlertOctagon,
  Sparkles,
  TrendingUp,
  Clock,
  UserCheck,
  BookOpen,
  GitCompare,
  ArrowRight,
  PlusCircle,
} from 'lucide-react';
import { ChartWrapper } from '../common/ChartWrapper';
import { ExpressionHighlighter, MutationDiffViewer } from './ExpressionHighlighter';
import { RagFindingsDrawer } from './RagFindingsDrawer';
import { useTheme, ThemeMode } from '../../hooks/useTheme';
import { cn } from '../../lib/utils';

export interface LineageNode {
  id: string; // e.g. 'v1.0'
  name: string; // e.g. "Volume Momentum Genesis"
  version: string;
  parentId?: string | null;
  status: 'APPROVED' | 'SUBMITTED' | 'REJECTED' | 'MUTATED' | 'SIMULATED' | 'DRAFT';
  expression: string;
  metrics: {
    sharpe: number;
    fitness: number;
    turnover: number; // e.g. 0.18 (18%)
    margin?: number;
    drawdown?: number;
    returns?: number;
  };
  mutationType?: string; // e.g. "Field Swap (volume -> vwap)", "Operator Wrap (group_neutralize)"
  rejectionReasons?: string[];
  timestamp: string;
  author?: string;
  notes?: string;
}

export interface LineageExplorerProps {
  runId?: string;
  lineageData?: LineageNode[];
  selectedNodeId?: string;
  onSelectNode?: (node: LineageNode) => void;
  title?: string;
  subtitle?: string;
  height?: string | number;
  theme?: ThemeMode;
  loading?: boolean;
  empty?: boolean;
  className?: string;
  onRefresh?: () => void;
}

export const DEFAULT_LINEAGE_DATA: LineageNode[] = [
  {
    id: 'v1.0',
    version: 'v1.0',
    name: 'Genesis Alpha - Simple Volume Ratio',
    parentId: null,
    status: 'MUTATED',
    expression: 'rank(ts_mean(close, 10)) / rank(volume)',
    metrics: {
      sharpe: 1.45,
      fitness: 1.10,
      turnover: 0.42,
      margin: 0.0012,
      drawdown: 18.5,
      returns: 12.4,
    },
    mutationType: 'Hypothesis Baseline Creation',
    timestamp: '2024-08-28 09:15:00',
    author: 'Alpha Generation Agent #1',
    notes: 'Initial hypothesis linking 10-day price mean to trading volume.',
  },
  {
    id: 'v1.1',
    version: 'v1.1',
    name: 'Sector Neutralized Volume Momentum',
    parentId: 'v1.0',
    status: 'REJECTED',
    expression: 'group_neutralize(rank(ts_mean(close, 10)) / rank(volume), sector)',
    metrics: {
      sharpe: 1.62,
      fitness: 1.25,
      turnover: 0.38,
      margin: 0.0014,
      drawdown: 16.2,
      returns: 14.1,
    },
    mutationType: 'Operator Wrap (group_neutralize)',
    rejectionReasons: [
      'Turnover 38.0% exceeds maximum policy threshold (30.0%)',
      'High correlation (0.76) with existing submitted Alpha_842',
    ],
    timestamp: '2024-08-28 11:30:00',
    author: 'Alpha Refinement Agent #2',
    notes: 'Neutralized across sectors to isolate idiosyncratic returns.',
  },
  {
    id: 'v2.0',
    version: 'v2.0',
    name: 'Decay Weighted & Z-Score Normalized',
    parentId: 'v1.1',
    status: 'SIMULATED',
    expression: 'group_neutralize(ts_decay_linear(ts_zscore(returns, 10), 5), sector)',
    metrics: {
      sharpe: 2.15,
      fitness: 1.85,
      turnover: 0.22,
      margin: 0.0028,
      drawdown: 11.4,
      returns: 19.8,
    },
    mutationType: 'Operator Swap (ts_decay_linear + ts_zscore)',
    timestamp: '2024-08-28 14:45:00',
    author: 'AST Mutation Engine',
    notes: 'Applied linear decay to smooth daily turnover and reduce market noise.',
  },
  {
    id: 'v2.1',
    version: 'v2.1',
    name: 'Volume Weighted Multi-Scale Alpha (Production Ready)',
    parentId: 'v2.0',
    status: 'APPROVED',
    expression: 'group_neutralize(ts_decay_linear(ts_zscore(returns, 10), 5) * rank(vwap), sector)',
    metrics: {
      sharpe: 2.58,
      fitness: 2.32,
      turnover: 0.16,
      margin: 0.0039,
      drawdown: 8.2,
      returns: 24.6,
    },
    mutationType: 'Field Interaction (vwap weighting)',
    timestamp: '2024-08-28 17:10:00',
    author: 'Evaluation Agent #5',
    notes: 'Passed all safety gates, deduplication check, and WorldQuant BRAIN policy requirements.',
  },
];

export function LineageExplorer({
  runId,
  lineageData,
  selectedNodeId: explicitSelectedId,
  onSelectNode,
  title = 'Alpha Derivation Lineage Explorer',
  subtitle = 'Version History, AST Mutations, Metrics Trajectory & Rejection Audit',
  height = '620px',
  theme: explicitTheme,
  loading = false,
  empty = false,
  className,
  onRefresh,
}: LineageExplorerProps) {
  const { theme } = useTheme(explicitTheme);
  const isDark = theme === 'dark';

  // RAG Findings Drawer State
  const [isRagDrawerOpen, setIsRagDrawerOpen] = useState<boolean>(false);
  const [showMutationDiff, setShowMutationDiff] = useState<boolean>(true);
  const [fetchedLineage, setFetchedLineage] = useState<LineageNode[] | null>(null);

  // Fetch live lineage from REST API if runId is provided and no explicit lineageData
  useEffect(() => {
    if (!runId || lineageData) return;
    let isCancelled = false;

    fetch(`/api/runs/${encodeURIComponent(runId)}/lineage`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (isCancelled || !data || !Array.isArray(data.lineages) || data.lineages.length === 0) return;
        const firstCandidateId = data.lineages[0].candidate_id;

        fetch(`/api/runs/${encodeURIComponent(runId)}/lineage/${encodeURIComponent(firstCandidateId)}`)
          .then((res) => (res.ok ? res.json() : null))
          .then((detail) => {
            if (isCancelled || !detail || !Array.isArray(detail.history)) return;
            const mapped: LineageNode[] = detail.history.map((item: any, idx: number) => ({
              id: item.candidate_id,
              version: `v${item.version || idx + 1}.0`,
              name: `Candidate ${item.candidate_id.substring(0, 8)}`,
              parentId: idx > 0 ? detail.history[idx - 1].candidate_id : null,
              status: item.status || 'EVALUATED',
              expression: item.expression || '',
              metrics: {
                sharpe: item.sharpe || 0.0,
                fitness: item.fitness || 0.0,
                turnover: item.turnover || 0.0,
              },
              mutationType: idx === 0 ? 'Hypothesis Baseline' : 'AST Expression Mutation',
              rejectionReasons: item.rejection_reasons || [],
              timestamp: new Date().toISOString().replace('T', ' ').substring(0, 19),
              author: 'Alpha Refinement Engine',
              notes: `Candidate lineage version step in run ${runId}`,
            }));
            setFetchedLineage(mapped);
          })
          .catch(() => {});
      })
      .catch(() => {});

    return () => {
      isCancelled = true;
    };
  }, [runId, lineageData]);

  const nodes = useMemo(() => {
    if (lineageData && lineageData.length > 0) return lineageData;
    if (fetchedLineage && fetchedLineage.length > 0) return fetchedLineage;
    return [];
  }, [lineageData, fetchedLineage]);

  // Selected node state
  const [internalSelectedId, setInternalSelectedId] = useState<string>(() => {
    if (explicitSelectedId) return explicitSelectedId;
    return nodes.length > 0 ? nodes[nodes.length - 1].id : '';
  });

  const activeNodeId = explicitSelectedId !== undefined ? explicitSelectedId : internalSelectedId;

  const selectedNode = useMemo(() => {
    return nodes.find((n) => n.id === activeNodeId) || nodes[nodes.length - 1] || null;
  }, [nodes, activeNodeId]);

  // Find parent node for metrics delta & operator mutation comparison
  const parentNode = useMemo(() => {
    if (!selectedNode || !selectedNode.parentId) return null;
    return nodes.find((n) => n.id === selectedNode.parentId) || null;
  }, [nodes, selectedNode]);

  const handleSelect = (node: LineageNode) => {
    setInternalSelectedId(node.id);
    if (onSelectNode) onSelectNode(node);
  };

  const isDataEmpty = empty || nodes.length === 0;

  return (
    <>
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
          <div className="flex items-center gap-2 text-xs">
            {/* Research Findings RAG Drawer Launcher Button */}
            <button
              onClick={() => setIsRagDrawerOpen(true)}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-purple-600/20 hover:bg-purple-600/30 text-purple-300 border border-purple-500/40 text-xs font-semibold shadow-sm transition-all hover:scale-[1.02] active:scale-[0.98]"
              title="Open Research Findings RAG Drawer"
            >
              <BookOpen className="w-3.5 h-3.5 text-purple-400" />
              <span>Research Findings RAG</span>
            </button>

            {selectedNode && (
              <span className={cn('px-2.5 py-1 rounded-md font-mono font-bold border', getStatusBadgeStyle(selectedNode.status, isDark))}>
                {selectedNode.status}
              </span>
            )}
          </div>
        }
      >
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 h-full flex-1">
          {/* Left Side: Version Tree & Timeline */}
          <div className="lg:col-span-5 flex flex-col gap-3 border-r pr-0 lg:pr-4 border-slate-800/60 overflow-y-auto max-h-[520px]">
            <div className="flex items-center justify-between px-1 pb-1">
              <span className={cn('text-xs font-semibold uppercase tracking-wider', isDark ? 'text-slate-400' : 'text-slate-500')}>
                Derivation Tree ({nodes.length} Versions)
              </span>
              <span className="text-[11px] text-slate-500 font-mono">Root &rarr; Candidate</span>
            </div>

            <div className="space-y-3 relative before:absolute before:left-5 before:top-4 before:bottom-4 before:w-0.5 before:bg-slate-800">
              {nodes.map((node) => {
                const isSelected = node.id === activeNodeId;
                const hasRejection = node.status === 'REJECTED';

                return (
                  <div
                    key={node.id}
                    onClick={() => handleSelect(node)}
                    className={cn(
                      'relative pl-10 pr-4 py-3 rounded-xl border transition-all cursor-pointer group',
                      isSelected
                        ? isDark
                          ? 'bg-indigo-950/40 border-indigo-500/60 shadow-lg shadow-indigo-950/30'
                          : 'bg-indigo-50 border-indigo-300 shadow-sm'
                        : isDark
                          ? 'bg-slate-950/60 border-slate-800 hover:border-slate-700 hover:bg-slate-900/80'
                          : 'bg-white border-slate-200 hover:border-slate-300 hover:bg-slate-50'
                    )}
                  >
                    {/* Timeline Dot Indicator */}
                    <div
                      className={cn(
                        'absolute left-3 top-4 h-4 w-4 rounded-full border-2 flex items-center justify-center transition-all',
                        isSelected
                          ? 'bg-indigo-500 border-white scale-110'
                          : hasRejection
                            ? 'bg-rose-500 border-slate-900'
                            : node.status === 'APPROVED'
                              ? 'bg-emerald-500 border-slate-900'
                              : 'bg-slate-700 border-slate-900'
                      )}
                    >
                      {isSelected && <div className="h-1.5 w-1.5 rounded-full bg-white" />}
                    </div>

                    <div className="flex items-center justify-between mb-1">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-xs font-bold text-indigo-400">{node.version}</span>
                        <h4 className={cn('text-xs font-semibold truncate max-w-[180px]', isDark ? 'text-slate-200' : 'text-slate-800')}>
                          {node.name}
                        </h4>
                      </div>
                      <span className={cn('text-[10px] px-1.5 py-0.5 rounded font-mono', getStatusBadgeStyle(node.status, isDark))}>
                        {node.status}
                      </span>
                    </div>

                    <div className="flex items-center justify-between text-[11px] mt-2">
                      <span className={cn('flex items-center gap-1 font-mono', isDark ? 'text-slate-400' : 'text-slate-600')}>
                        <TrendingUp className="h-3 w-3 text-indigo-400" /> Sharpe: <strong className="text-emerald-400">{node.metrics.sharpe}</strong>
                      </span>
                      <span className={cn('text-[10px]', isDark ? 'text-slate-500' : 'text-slate-400')}>
                        Turnover: {(node.metrics.turnover * 100).toFixed(0)}%
                      </span>
                    </div>

                    {node.mutationType && (
                      <div className="mt-2 text-[10px] text-slate-500 flex items-center gap-1">
                        <Sparkles className="h-3 w-3 text-amber-400" />
                        <span className="truncate">{node.mutationType}</span>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          {/* Right Side: Selected Node Detail Inspection */}
          {selectedNode ? (
            <div className="lg:col-span-7 flex flex-col gap-4 overflow-y-auto max-h-[540px] pr-1">
              {/* Header info */}
              <div
                className={cn(
                  'p-4 rounded-xl border flex flex-col gap-2',
                  isDark ? 'bg-slate-950/70 border-slate-800' : 'bg-slate-50 border-slate-200'
                )}
              >
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-sm font-bold text-indigo-400">{selectedNode.version}</span>
                    <h3 className={cn('text-sm font-bold', isDark ? 'text-slate-100' : 'text-slate-900')}>
                      {selectedNode.name}
                    </h3>
                  </div>
                  <span className={cn('px-2.5 py-1 rounded text-xs font-mono font-semibold border', getStatusBadgeStyle(selectedNode.status, isDark))}>
                    {selectedNode.status}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-4 text-xs text-slate-400 mt-1">
                  {selectedNode.author && (
                    <span className="flex items-center gap-1">
                      <UserCheck className="h-3.5 w-3.5 text-indigo-400" /> {selectedNode.author}
                    </span>
                  )}
                  <span className="flex items-center gap-1 font-mono">
                    <Clock className="h-3.5 w-3.5 text-slate-500" /> {selectedNode.timestamp}
                  </span>
                  {selectedNode.parentId && (
                    <span className="flex items-center gap-1 font-mono text-indigo-400">
                      <GitBranch className="h-3.5 w-3.5" /> Parent: {selectedNode.parentId}
                    </span>
                  )}
                </div>
              </div>

              {/* Candidate Expression & Mutation AST View */}
              <div className="space-y-2">
                <div className="flex items-center justify-between px-1">
                  <span className={cn('text-xs font-semibold uppercase tracking-wider', isDark ? 'text-slate-400' : 'text-slate-500')}>
                    WorldQuant BRAIN Candidate Expression
                  </span>
                  {parentNode && (
                    <button
                      onClick={() => setShowMutationDiff(!showMutationDiff)}
                      className="text-[11px] text-indigo-400 hover:text-indigo-300 flex items-center gap-1 font-semibold"
                    >
                      <GitCompare className="w-3.5 h-3.5" />
                      {showMutationDiff ? 'Hide AST Diff View' : 'Show AST Diff vs Parent'}
                    </button>
                  )}
                </div>

                {/* Main Candidate Expression Highlighter (Highlighting added/modified operator tokens vs parent) */}
                <ExpressionHighlighter
                  expression={selectedNode.expression}
                  parentExpression={parentNode ? parentNode.expression : undefined}
                  theme={theme}
                />
              </div>

              {/* Candidate Mutation Comparison View (highlighting added/modified operators side-by-side vs parent) */}
              {parentNode && showMutationDiff && (
                <MutationDiffViewer
                  parentExpression={parentNode.expression}
                  parentVersion={`Parent (${parentNode.version})`}
                  candidateExpression={selectedNode.expression}
                  candidateVersion={`Candidate (${selectedNode.version})`}
                  theme={theme}
                />
              )}

              {/* Key Metrics Comparison Grid */}
              <div>
                <div className="flex items-center justify-between mb-2 px-1">
                  <span className={cn('text-xs font-semibold uppercase tracking-wider', isDark ? 'text-slate-400' : 'text-slate-500')}>
                    Performance Metrics {parentNode && <span className="normal-case text-slate-500">(vs {parentNode.version})</span>}
                  </span>
                </div>

                <div className="grid grid-cols-3 gap-3">
                  <MetricCard
                    label="Sharpe Ratio"
                    value={selectedNode.metrics.sharpe}
                    prevValue={parentNode?.metrics.sharpe}
                    isDark={isDark}
                  />
                  <MetricCard
                    label="Fitness Score"
                    value={selectedNode.metrics.fitness}
                    prevValue={parentNode?.metrics.fitness}
                    isDark={isDark}
                  />
                  <MetricCard
                    label="Turnover Rate"
                    value={ (selectedNode.metrics.turnover * 100).toFixed(1) + '%' }
                    prevValue={parentNode ? (parentNode.metrics.turnover * 100).toFixed(1) + '%' : undefined}
                    invertDelta={true}
                    isDark={isDark}
                  />
                </div>

                {(selectedNode.metrics.drawdown !== undefined || selectedNode.metrics.margin !== undefined) && (
                  <div className="grid grid-cols-2 gap-3 mt-3">
                    {selectedNode.metrics.drawdown !== undefined && (
                      <div className={cn('p-2.5 rounded-lg border text-xs', isDark ? 'bg-slate-950/60 border-slate-800' : 'bg-slate-50 border-slate-200')}>
                        <span className="text-slate-400 block text-[11px]">Max Drawdown</span>
                        <span className="text-sm font-bold text-rose-400 mt-0.5 block">
                          -{selectedNode.metrics.drawdown}%
                        </span>
                      </div>
                    )}
                    {selectedNode.metrics.margin !== undefined && (
                      <div className={cn('p-2.5 rounded-lg border text-xs', isDark ? 'bg-slate-950/60 border-slate-800' : 'bg-slate-50 border-slate-200')}>
                        <span className="text-slate-400 block text-[11px]">Margin / bps</span>
                        <span className="text-sm font-bold text-emerald-400 mt-0.5 block">
                          {(selectedNode.metrics.margin * 10000).toFixed(1)} bps
                        </span>
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Rejection Reasons & Audit Feedback (If Status === REJECTED or reasons present) */}
              {selectedNode.rejectionReasons && selectedNode.rejectionReasons.length > 0 && (
                <div
                  className={cn(
                    'p-4 rounded-xl border flex flex-col gap-2.5',
                    isDark
                      ? 'bg-rose-950/40 border-rose-800/60 text-rose-200'
                      : 'bg-rose-50 border-rose-200 text-rose-900'
                  )}
                >
                  <div className="flex items-center gap-2 font-semibold text-xs text-rose-400">
                    <AlertOctagon className="h-4 w-4" /> Policy Evaluation Rejection Audit
                  </div>
                  <ul className="space-y-1.5 text-xs list-disc list-inside">
                    {selectedNode.rejectionReasons.map((reason, idx) => (
                      <li key={idx} className="leading-relaxed">
                        {reason}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Mutation & Notes Footer */}
              {selectedNode.notes && (
                <div className={cn('p-3 rounded-lg border text-xs', isDark ? 'bg-slate-950/50 border-slate-800 text-slate-400' : 'bg-slate-50 border-slate-200 text-slate-600')}>
                  <strong className={cn('block mb-1 text-[11px] uppercase tracking-wider', isDark ? 'text-slate-300' : 'text-slate-700')}>
                    Mutation Context:
                  </strong>
                  {selectedNode.notes}
                </div>
              )}
            </div>
          ) : null}
        </div>
      </ChartWrapper>

      {/* Slide-over RAG Research Findings Drawer */}
      <RagFindingsDrawer
        isOpen={isRagDrawerOpen}
        onClose={() => setIsRagDrawerOpen(false)}
        theme={theme}
      />
    </>
  );
}

// Helper: Status Badge Styling
function getStatusBadgeStyle(status: LineageNode['status'], isDark: boolean): string {
  switch (status) {
    case 'APPROVED':
      return isDark ? 'bg-emerald-950 text-emerald-400 border-emerald-800/50' : 'bg-emerald-100 text-emerald-800 border-emerald-300';
    case 'SUBMITTED':
      return isDark ? 'bg-indigo-950 text-indigo-400 border-indigo-800/50' : 'bg-indigo-100 text-indigo-800 border-indigo-300';
    case 'REJECTED':
      return isDark ? 'bg-rose-950 text-rose-400 border-rose-800/50' : 'bg-rose-100 text-rose-800 border-rose-300';
    case 'MUTATED':
      return isDark ? 'bg-purple-950 text-purple-400 border-purple-800/50' : 'bg-purple-100 text-purple-800 border-purple-300';
    case 'SIMULATED':
      return isDark ? 'bg-amber-950 text-amber-400 border-amber-800/50' : 'bg-amber-100 text-amber-800 border-amber-300';
    default:
      return isDark ? 'bg-slate-800 text-slate-300 border-slate-700' : 'bg-slate-200 text-slate-700 border-slate-300';
  }
}

// Helper: Metric Card with Delta
function MetricCard({
  label,
  value,
  prevValue,
  invertDelta = false,
  isDark,
}: {
  label: string;
  value: number | string;
  prevValue?: number | string;
  invertDelta?: boolean;
  isDark: boolean;
}) {
  const delta = useMemo(() => {
    if (typeof value === 'number' && typeof prevValue === 'number') {
      const diff = value - prevValue;
      return { diff: Number(diff.toFixed(2)), isPositive: invertDelta ? diff <= 0 : diff >= 0 };
    }
    return null;
  }, [value, prevValue, invertDelta]);

  return (
    <div className={cn('p-3 rounded-lg border flex flex-col justify-between', isDark ? 'bg-slate-950/60 border-slate-800' : 'bg-slate-50 border-slate-200')}>
      <span className={cn('text-[11px] font-medium', isDark ? 'text-slate-400' : 'text-slate-500')}>
        {label}
      </span>
      <div className="flex items-baseline justify-between mt-1">
        <span className={cn('text-base font-bold', isDark ? 'text-slate-100' : 'text-slate-900')}>
          {value}
        </span>
        {delta && delta.diff !== 0 && (
          <span
            className={cn(
              'text-[10px] font-semibold px-1 rounded',
              delta.isPositive
                ? isDark
                  ? 'text-emerald-400 bg-emerald-950/80'
                  : 'text-emerald-700 bg-emerald-100'
                : isDark
                  ? 'text-rose-400 bg-rose-950/80'
                  : 'text-rose-700 bg-rose-100'
            )}
          >
            {delta.diff > 0 ? '+' : ''}
            {delta.diff}
          </span>
        )}
      </div>
    </div>
  );
}
