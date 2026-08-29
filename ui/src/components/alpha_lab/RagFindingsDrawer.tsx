import { useState, useEffect, useMemo } from 'react';
import {
  X,
  Search,
  BookOpen,
  RotateCw,
  AlertTriangle,
  CheckCircle2,
  Activity,
  GitBranch,
  Sparkles,
  Layers,
  Inbox,
  Filter,
} from 'lucide-react';
import { cn } from '../../lib/utils';
import { ThemeMode } from '../../hooks/useTheme';

export interface ResearchFinding {
  finding_id: string;
  run_id?: string;
  hypothesis_id: string;
  topic?: string;
  observation: string;
  conclusion?: string;
  confidence: number; // e.g. 0.88 (88%) or 88
  evidence_summary?: string;
  recommendation: string;
  created_at?: string;
  trial_count?: number;
  evidence_count?: number;
}

export interface RagFindingsDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  theme?: ThemeMode;
  onSelectFinding?: (finding: ResearchFinding) => void;
}

export const DEFAULT_FINDINGS: ResearchFinding[] = [
  {
    finding_id: 'find-rag-001',
    hypothesis_id: 'hyp-volume-momentum',
    topic: 'Turnover Control',
    observation: 'Toan tu ts_rank ket hop truong volume tren Universe TOP3000 gay Turnover > 85%, vi pham nguong policy 30%.',
    conclusion: 'Raw volume ranking introduces excessive high-frequency noise and extreme portfolio turnover.',
    confidence: 0.88,
    recommendation: 'Tang tham so lookback cua ts_rank tu 5 len >= 20 ngay hoac su dung group_neutralize va ts_decay_linear(expr, 5).',
    created_at: '2024-08-28T10:15:00Z',
    trial_count: 14,
    evidence_count: 14,
    evidence_summary: 'Evaluated across 14 simulation runs on TOP3000 universe between 2020-2024.',
  },
  {
    finding_id: 'find-rag-002',
    hypothesis_id: 'hyp-sector-neutrality',
    topic: 'Market Neutrality',
    observation: 'Price momentum don le without sector neutralization exhibits strong correlation (0.76) with submitted Alpha_842.',
    conclusion: 'Fails deduplication gate due to residual market beta exposure.',
    confidence: 0.94,
    recommendation: 'Ap dung group_neutralize(expr, sector) truoc khi chiet khau subindustry level z-score.',
    created_at: '2024-08-28T11:45:00Z',
    trial_count: 22,
    evidence_count: 22,
    evidence_summary: 'Correlated with 48 live submitted alphas in production registry.',
  },
  {
    finding_id: 'find-rag-003',
    hypothesis_id: 'hyp-vwap-interaction',
    topic: 'Field Interaction',
    observation: 'Nhan z-score loi nhuan ngan han voi rank(vwap) cai thien Sharpe tu 1.45 len 2.58 va giam Drawdown tu 18.5% xuong 8.2%.',
    conclusion: 'Volume-weighted price signals capture institutional execution pressure.',
    confidence: 0.91,
    recommendation: 'Ket hop ts_zscore(returns, 10) voi rank(vwap) de tang ty le Sharpe va giam drawdown.',
    created_at: '2024-08-28T14:20:00Z',
    trial_count: 18,
    evidence_count: 18,
    evidence_summary: 'Validated on 18 backtest configurations across 5 market regimes.',
  },
  {
    finding_id: 'find-rag-004',
    hypothesis_id: 'hyp-volatility-scaling',
    topic: 'Risk Scaling',
    observation: 'Tin hieu unscaled returns chiu drawdown manh (> 22%) trong giai doan thi truong bien dong cao (VIX > 25).',
    conclusion: 'Volatile regimes cause excess unhedged risk exposure.',
    confidence: 0.79,
    recommendation: 'Chia tin hieu cho ts_stddev(returns, 20) de chuan hoa rui ro theo bien dong thi truong.',
    created_at: '2024-08-28T16:00:00Z',
    trial_count: 9,
    evidence_count: 9,
    evidence_summary: 'Tested against market crash benchmarks (2020 Q1, 2022 Q2).',
  },
  {
    finding_id: 'find-rag-005',
    hypothesis_id: 'hyp-decay-smoothing',
    topic: 'Operator Selection',
    observation: 'ts_decay_linear(expr, 5) giam turnover bang 40% nhung chi giam Sharpe 3.2%, toi uu hoa net alpha margin.',
    conclusion: 'Linear decay filter effectively smooths daily execution noise with minimal signal degradation.',
    confidence: 0.85,
    recommendation: 'Su dung ts_decay_linear voi window 5-10 ngay cho tat ca cac tin hieu price-volume impulse.',
    created_at: '2024-08-28T17:30:00Z',
    trial_count: 31,
    evidence_count: 31,
    evidence_summary: 'Observed across 31 automated candidate mutations in AST engine.',
  },
];

export function RagFindingsDrawer({
  isOpen,
  onClose,
  theme = 'dark',
  onSelectFinding,
}: RagFindingsDrawerProps) {
  const isDark = theme === 'dark';

  const [findings, setFindings] = useState<ResearchFinding[]>(DEFAULT_FINDINGS);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [selectedTopic, setSelectedTopic] = useState<string>('All');

  // Fetch research findings from backend GET /api/memory/findings?limit=50
  const fetchFindings = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch('/api/memory/findings?limit=50');
      if (!res.ok) {
        throw new Error(`HTTP error ${res.status}`);
      }
      const data = await res.json();
      const rawFindings = data.findings || [];
      if (Array.isArray(rawFindings) && rawFindings.length > 0) {
        // Map backend schema to UI format
        const mapped: ResearchFinding[] = rawFindings.map((item: any) => ({
          finding_id: item.finding_id || item.id || `find-${Math.random().toString(36).substr(2, 6)}`,
          run_id: item.run_id,
          hypothesis_id: item.hypothesis_id || item.hypothesis || 'hyp-general',
          topic: item.topic || deriveTopic(item.hypothesis_id, item.observation || item.conclusion),
          observation: item.observation || item.conclusion || 'No observation recorded.',
          conclusion: item.conclusion || item.observation,
          confidence: item.confidence !== undefined ? item.confidence : 0.85,
          evidence_summary: item.evidence_summary,
          recommendation: item.recommendation || 'Apply standard AST operators to improve signal.',
          created_at: item.created_at,
          trial_count: item.trial_count ?? item.evidence_count ?? 10,
          evidence_count: item.evidence_count ?? item.trial_count ?? 10,
        }));
        setFindings(mapped);
      } else {
        // Fallback to default mock findings if backend DB is empty
        setFindings(DEFAULT_FINDINGS);
      }
    } catch (err: any) {
      console.warn('Could not fetch research findings from API, using default dataset:', err);
      setError(err.message || 'Failed to fetch findings');
      setFindings(DEFAULT_FINDINGS);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (isOpen) {
      fetchFindings();
    }
  }, [isOpen]);

  // Derived unique topics for filter pill tags
  const topics = useMemo(() => {
    const topicSet = new Set<string>();
    findings.forEach((f) => {
      if (f.topic) topicSet.add(f.topic);
    });
    return ['All', ...Array.from(topicSet)];
  }, [findings]);

  // Filtered findings by search query and topic
  const filteredFindings = useMemo(() => {
    return findings.filter((item) => {
      // Topic match
      if (selectedTopic !== 'All' && item.topic !== selectedTopic) {
        return false;
      }

      // Query match (search by hypothesis, topic, observation, conclusion, recommendation, or finding_id)
      if (!searchQuery.trim()) return true;
      const q = searchQuery.toLowerCase().trim();

      const inHypothesis = item.hypothesis_id?.toLowerCase().includes(q);
      const inTopic = item.topic?.toLowerCase().includes(q);
      const inObs = item.observation?.toLowerCase().includes(q);
      const inConc = item.conclusion?.toLowerCase().includes(q);
      const inRec = item.recommendation?.toLowerCase().includes(q);
      const inId = item.finding_id?.toLowerCase().includes(q);

      return inHypothesis || inTopic || inObs || inConc || inRec || inId;
    });
  }, [findings, searchQuery, selectedTopic]);

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 overflow-hidden">
      {/* Semi-transparent Backdrop Overlay */}
      <div
        className="fixed inset-0 bg-slate-950/70 backdrop-blur-sm transition-opacity"
        onClick={onClose}
      />

      {/* Slide-over Right Drawer Panel */}
      <div className="fixed inset-y-0 right-0 z-50 w-full max-w-xl bg-slate-900 border-l border-slate-800 shadow-2xl flex flex-col transition-transform duration-300 ease-in-out">
        {/* Drawer Header */}
        <div className="p-4 border-b border-slate-800 bg-slate-950/80 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-xl bg-purple-500/10 border border-purple-500/20 text-purple-400">
              <BookOpen className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-base font-bold text-slate-100">OpenViking Research Findings RAG</h2>
                <span className="px-2 py-0.5 text-[10px] font-mono font-semibold rounded-full bg-purple-950 text-purple-300 border border-purple-800">
                  SQLite / RAG
                </span>
              </div>
              <p className="text-xs text-slate-400">
                Explore research lessons, failure patterns & operator interventions
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={fetchFindings}
              disabled={loading}
              className={cn(
                'p-1.5 rounded-lg text-slate-400 hover:text-slate-100 hover:bg-slate-800 transition-colors',
                loading && 'animate-spin text-purple-400'
              )}
              title="Refresh Research Findings"
            >
              <RotateCw className="w-4 h-4" />
            </button>
            <button
              onClick={onClose}
              className="p-1.5 rounded-lg text-slate-400 hover:text-slate-100 hover:bg-slate-800 transition-colors"
              title="Close Drawer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Search & Topic Filter Toolbar */}
        <div className="p-4 border-b border-slate-800/80 bg-slate-950/50 space-y-3">
          {/* Search Input Filter */}
          <div className="relative">
            <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search by hypothesis, topic, observation, or recommendation..."
              className={cn(
                'w-full pl-9 pr-8 py-2 rounded-xl text-xs font-sans transition-all outline-none border',
                isDark
                  ? 'bg-slate-950 border-slate-800 text-slate-200 focus:border-purple-500 focus:ring-1 focus:ring-purple-500/50 placeholder:text-slate-500'
                  : 'bg-white border-slate-300 text-slate-800 focus:border-purple-600 focus:ring-1 focus:ring-purple-600/50 placeholder:text-slate-400'
              )}
            />
            {searchQuery && (
              <button
                onClick={() => setSearchQuery('')}
                className="absolute right-2.5 top-2.5 text-slate-400 hover:text-slate-200"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>

          {/* Topic Pills Filter */}
          <div className="flex items-center gap-1.5 overflow-x-auto pb-1 scrollbar-none text-xs">
            <Filter className="w-3 h-3 text-slate-400 shrink-0 mr-0.5" />
            {topics.map((t) => {
              const active = selectedTopic === t;
              return (
                <button
                  key={t}
                  onClick={() => setSelectedTopic(t)}
                  className={cn(
                    'px-2.5 py-1 rounded-lg font-medium transition-all shrink-0 text-[11px]',
                    active
                      ? 'bg-purple-600/30 text-purple-300 border border-purple-500/50 shadow-sm'
                      : 'bg-slate-800/60 text-slate-400 border border-slate-700/50 hover:bg-slate-800 hover:text-slate-200'
                  )}
                >
                  {t}
                </button>
              );
            })}
          </div>

          {/* Filter Stats Bar */}
          <div className="flex items-center justify-between text-[11px] text-slate-400 pt-1">
            <span>
              Showing <strong className="text-slate-200">{filteredFindings.length}</strong> of{' '}
              <strong className="text-slate-200">{findings.length}</strong> findings
            </span>
            {filteredFindings.length > 0 && (
              <span className="flex items-center gap-1 font-mono text-[10px] text-purple-400">
                <Sparkles className="w-3 h-3" /> Average Confidence:{' '}
                {Math.round(
                  (filteredFindings.reduce(
                    (acc, curr) => acc + (curr.confidence > 1 ? curr.confidence : curr.confidence * 100),
                    0
                  ) /
                    filteredFindings.length) || 0
                )}
                %
              </span>
            )}
          </div>
        </div>

        {/* Scrollable Drawer Body Content */}
        <div className="flex-1 overflow-y-auto p-4 space-y-4">
          {/* Loading State */}
          {loading && (
            <div className="space-y-3">
              {[1, 2, 3].map((idx) => (
                <div
                  key={idx}
                  className="p-4 rounded-xl border border-slate-800/60 bg-slate-950/40 animate-pulse space-y-3"
                >
                  <div className="flex items-center justify-between">
                    <div className="h-4 w-32 bg-slate-800 rounded" />
                    <div className="h-4 w-16 bg-slate-800 rounded" />
                  </div>
                  <div className="h-3 w-full bg-slate-800/80 rounded" />
                  <div className="h-3 w-3/4 bg-slate-800/80 rounded" />
                </div>
              ))}
            </div>
          )}

          {/* Error Banner */}
          {!loading && error && (
            <div className="p-3 rounded-xl border border-rose-800/50 bg-rose-950/30 text-rose-300 text-xs flex items-center justify-between">
              <span>Failed to sync with OpenViking endpoint ({error}). Showing local findings database.</span>
              <button
                onClick={fetchFindings}
                className="px-2 py-1 bg-rose-900/60 hover:bg-rose-800 rounded font-medium text-[11px]"
              >
                Retry
              </button>
            </div>
          )}

          {/* Empty State */}
          {!loading && filteredFindings.length === 0 && (
            <div className="p-8 rounded-xl border border-dashed border-slate-800 text-center flex flex-col items-center justify-center space-y-3 bg-slate-950/40 my-6">
              <div className="p-3 rounded-full bg-slate-800/60 text-slate-500">
                <Inbox className="w-8 h-8" />
              </div>
              <div>
                <h3 className="text-sm font-semibold text-slate-200">No Research Findings Found</h3>
                <p className="text-xs text-slate-400 mt-1 max-w-xs">
                  No RAG memory findings match your active filter query "{searchQuery}".
                </p>
              </div>
              <button
                onClick={() => {
                  setSearchQuery('');
                  setSelectedTopic('All');
                }}
                className="px-3.5 py-1.5 bg-purple-600/20 hover:bg-purple-600/30 text-purple-300 border border-purple-500/40 rounded-lg text-xs font-semibold transition-colors"
              >
                Clear Search Filters
              </button>
            </div>
          )}

          {/* Research Findings List */}
          {!loading &&
            filteredFindings.map((finding) => {
              const confPct =
                finding.confidence > 1
                  ? Math.round(finding.confidence)
                  : Math.round(finding.confidence * 100);

              const trialCount = finding.trial_count ?? finding.evidence_count ?? 1;

              return (
                <div
                  key={finding.finding_id}
                  onClick={() => onSelectFinding?.(finding)}
                  className={cn(
                    'p-4 rounded-xl border transition-all space-y-3 group cursor-pointer',
                    isDark
                      ? 'bg-slate-950/70 border-slate-800/90 hover:border-purple-500/40 hover:bg-slate-950'
                      : 'bg-white border-slate-200 hover:border-purple-300 hover:bg-slate-50'
                  )}
                >
                  {/* Top Bar: Hypothesis ID, Topic, Finding ID & Confidence Badge */}
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 flex-wrap min-w-0">
                      <span className="px-2 py-0.5 rounded font-mono text-[11px] font-bold bg-indigo-950 text-indigo-300 border border-indigo-800/60 truncate">
                        {finding.hypothesis_id}
                      </span>
                      {finding.topic && (
                        <span className="px-2 py-0.5 rounded text-[10px] font-medium bg-slate-800 text-slate-300 border border-slate-700">
                          {finding.topic}
                        </span>
                      )}
                      <span className="text-[10px] font-mono text-slate-500 truncate">
                        #{finding.finding_id}
                      </span>
                    </div>

                    {/* Confidence Percentage Badge */}
                    <div
                      className={cn(
                        'px-2.5 py-0.5 rounded-full border text-[11px] font-mono font-bold flex items-center gap-1 shrink-0',
                        getConfidenceBadgeStyle(confPct, isDark)
                      )}
                    >
                      <Sparkles className="w-3 h-3" />
                      <span>{confPct}% Confidence</span>
                    </div>
                  </div>

                  {/* Observation / Conclusion Block */}
                  <div className="p-3 rounded-lg bg-amber-950/20 border border-amber-800/40 text-amber-200 space-y-1">
                    <div className="flex items-center gap-1.5 text-xs font-semibold text-amber-400">
                      <AlertTriangle className="w-3.5 h-3.5" />
                      <span>Observation & Conclusion</span>
                    </div>
                    <p className="text-xs leading-relaxed text-slate-200">
                      {finding.observation}
                    </p>
                    {finding.conclusion && finding.conclusion !== finding.observation && (
                      <p className="text-[11px] text-amber-300/80 italic font-mono pt-1 border-t border-amber-800/30">
                        Conclusion: {finding.conclusion}
                      </p>
                    )}
                  </div>

                  {/* Recommendation / Intervention Block */}
                  <div className="p-3 rounded-lg bg-emerald-950/20 border border-emerald-800/40 text-emerald-200 space-y-1">
                    <div className="flex items-center gap-1.5 text-xs font-semibold text-emerald-400">
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      <span>RAG Recommendation & Intervention</span>
                    </div>
                    <p className="text-xs leading-relaxed text-emerald-100 font-medium">
                      {finding.recommendation}
                    </p>
                  </div>

                  {/* Evidence Summary if available */}
                  {finding.evidence_summary && (
                    <p className="text-[11px] text-slate-400 italic px-1">
                      Evidence: {finding.evidence_summary}
                    </p>
                  )}

                  {/* Card Footer: Trial counts, Run ID, Timestamp */}
                  <div className="flex items-center justify-between text-[11px] text-slate-400 pt-2 border-t border-slate-800/60">
                    <div className="flex items-center gap-3">
                      <span className="flex items-center gap-1 font-mono text-purple-300">
                        <Activity className="w-3 h-3 text-purple-400" />
                        Trial Counts: <strong>{trialCount}</strong>
                      </span>
                      {finding.run_id && (
                        <span className="flex items-center gap-1 font-mono text-slate-500">
                          <GitBranch className="w-3 h-3" />
                          {finding.run_id}
                        </span>
                      )}
                    </div>

                    {finding.created_at && (
                      <span className="font-mono text-[10px] text-slate-500">
                        {new Date(finding.created_at).toLocaleDateString()}
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
        </div>

        {/* Drawer Footer */}
        <div className="p-3 border-t border-slate-800 bg-slate-950/90 flex items-center justify-between text-[11px] text-slate-400">
          <span className="flex items-center gap-1.5">
            <Layers className="w-3.5 h-3.5 text-purple-400" />
            OpenViking Memory & SQLite Vector Index
          </span>
          <button
            onClick={onClose}
            className="px-3 py-1.5 bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-md font-medium transition-colors"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

// Helper: Confidence Badge Styling
function getConfidenceBadgeStyle(confPct: number, isDark: boolean): string {
  if (confPct >= 85) {
    return isDark
      ? 'bg-emerald-950/80 text-emerald-300 border-emerald-700/60 shadow-sm'
      : 'bg-emerald-100 text-emerald-800 border-emerald-300';
  } else if (confPct >= 70) {
    return isDark
      ? 'bg-indigo-950/80 text-indigo-300 border-indigo-700/60'
      : 'bg-indigo-100 text-indigo-800 border-indigo-300';
  } else if (confPct >= 50) {
    return isDark
      ? 'bg-amber-950/80 text-amber-300 border-amber-700/60'
      : 'bg-amber-100 text-amber-800 border-amber-300';
  } else {
    return isDark
      ? 'bg-rose-950/80 text-rose-300 border-rose-700/60'
      : 'bg-rose-100 text-rose-800 border-rose-300';
  }
}

// Helper to derive topic from hypothesis_id or observation if missing
function deriveTopic(hypothesisId?: string, observation?: string): string {
  const text = `${hypothesisId || ''} ${observation || ''}`.toLowerCase();
  if (text.includes('turnover') || text.includes('decay')) return 'Turnover Control';
  if (text.includes('neutral') || text.includes('sector') || text.includes('beta')) return 'Market Neutrality';
  if (text.includes('vwap') || text.includes('interaction') || text.includes('mul')) return 'Field Interaction';
  if (text.includes('volatility') || text.includes('stddev') || text.includes('scale')) return 'Risk Scaling';
  if (text.includes('rank') || text.includes('operator') || text.includes('zscore')) return 'Operator Selection';
  return 'Research Finding';
}
