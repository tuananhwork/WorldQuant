import { useState } from 'react';
import { Cpu, LineChart, Database, Sparkles, X } from 'lucide-react';
import { HeaderControlBar } from './components/header/HeaderControlBar';
import { LangGraphCanvas } from './components/dag/LangGraphCanvas';
import { ExecutionLogTerminal } from './components/console/ExecutionLogTerminal';
import { LineageExplorer } from './components/alpha_lab/LineageExplorer';
import { PnlEquityChart } from './components/analytics/PnlEquityChart';
import { RadarMetricsChart } from './components/analytics/RadarMetricsChart';
import { CorrelationHeatmap } from './components/analytics/CorrelationHeatmap';
import { useTelemetry } from './hooks/useTelemetry';
import { useSSEStream } from './hooks/useSSEStream';
import { usePortfolio } from './hooks/usePortfolio';

export default function App() {
  const [activeTab, setActiveTab] = useState<'pipeline' | 'alphalab' | 'analytics'>('pipeline');
  const [activeRunId, setActiveRunId] = useState<string>('run-live');
  const [isNewRunModalOpen, setIsNewRunModalOpen] = useState(false);
  const [runMode, setRunMode] = useState<'single' | 'loop'>('single');
  const [maxIterations, setMaxIterations] = useState(10);
  const [sourcesText, setSourcesText] = useState('');
  const [hypothesisText, setHypothesisText] = useState('');
  const [selectedNodeFilter, setSelectedNodeFilter] = useState<string | null>(null);

  const { stats, refetch, toggleEmergencyStop, togglePause } = useTelemetry();
  const { nodeStates, logs, isConnected } = useSSEStream(activeRunId);
  const { portfolio } = usePortfolio();

  const handleLaunchRunWithConfig = async (payload: {
    hypothesis?: string;
    loop: boolean;
    max_iterations?: number;
    source_uris: string[];
  }) => {
    try {
      const res = await fetch('/api/runs/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });

      if (res.ok) {
        const data = await res.json();
        setActiveRunId(data.run_id || 'run-live');
        setIsNewRunModalOpen(false);
        setActiveTab('pipeline');
        refetch();
      }
    } catch (err) {
      console.error('Failed to launch run:', err);
    }
  };

  const handleLaunchRun = async () => {
    const sources = sourcesText ? sourcesText.split('\n').map(s => s.trim()).filter(Boolean) : [];
    await handleLaunchRunWithConfig({
      hypothesis: hypothesisText || undefined,
      loop: runMode === 'loop',
      max_iterations: runMode === 'loop' ? maxIterations : 1,
      source_uris: sources
    });
  };

  const handleApplyPreset = (preset: 'quick' | 'sec' | 'robustness', autoLaunch: boolean = false) => {
    let newMode: 'single' | 'loop' = 'single';
    let newIterations = 1;
    let newSources = '';
    let newHypothesis = '';

    if (preset === 'quick') {
      newMode = 'single';
      newIterations = 1;
      newSources = '';
      newHypothesis = 'Quick discovery single pass alpha hypothesis generation';
    } else if (preset === 'sec') {
      newMode = 'loop';
      newIterations = 10;
      newSources = 'https://www.sec.gov/edgar/searchedgar/companysearch\nhttps://www.sec.gov/files/company_tickers.json';
      newHypothesis = 'Deep SEC EDGAR financial filings extraction & multi-factor alpha loop';
    } else if (preset === 'robustness') {
      newMode = 'loop';
      newIterations = 5;
      newSources = '';
      newHypothesis = 'Multi-universe robustness and decay stability verification';
    }

    setRunMode(newMode);
    setMaxIterations(newIterations);
    setSourcesText(newSources);
    setHypothesisText(newHypothesis);

    if (autoLaunch) {
      handleLaunchRunWithConfig({
        hypothesis: newHypothesis,
        loop: newMode === 'loop',
        max_iterations: newMode === 'loop' ? newIterations : 1,
        source_uris: newSources ? newSources.split('\n').map(s => s.trim()).filter(Boolean) : []
      });
    }
  };

  return (
    <div className="flex flex-col h-screen w-screen overflow-hidden bg-[#090a0f] text-slate-100 font-sans">
      {/* Top Header & Control Bar with RUN / STOP / PAUSE / QUOTA Controls */}
      <HeaderControlBar
        stats={stats}
        onToggleEmergency={() => { toggleEmergencyStop(); }}
        onTogglePause={() => { togglePause(); }}
        onOpenNewRun={() => setIsNewRunModalOpen(true)}
      />

      {/* Sub Navigation Bar with 3 Full Dashboard Pages/Tabs */}
      <nav className="h-11 bg-[#12141c] border-b border-[#232736] px-5 flex items-center justify-between shrink-0">
        <div className="flex items-center gap-1">
          <button
            onClick={() => setActiveTab('pipeline')}
            className={`flex items-center gap-2 px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-all ${
              activeTab === 'pipeline'
                ? 'bg-blue-600/20 text-blue-400 border border-blue-500/30'
                : 'text-slate-400 hover:text-slate-200 hover:bg-slate-900'
            }`}
          >
            <Cpu className="w-4 h-4" />
            <span>1. LangGraph Pipeline Visualizer</span>
          </button>

          <button
            onClick={() => setActiveTab('alphalab')}
            className={`flex items-center gap-2 px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-all ${
              activeTab === 'alphalab'
                ? 'bg-purple-600/20 text-purple-400 border border-purple-500/30'
                : 'text-slate-400 hover:text-slate-200 hover:bg-slate-900'
            }`}
          >
            <Database className="w-4 h-4" />
            <span>2. Alpha Lab & Lineage Tree</span>
          </button>

          <button
            onClick={() => setActiveTab('analytics')}
            className={`flex items-center gap-2 px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-all ${
              activeTab === 'analytics'
                ? 'bg-emerald-600/20 text-emerald-400 border border-emerald-500/30'
                : 'text-slate-400 hover:text-slate-200 hover:bg-slate-900'
            }`}
          >
            <LineChart className="w-4 h-4" />
            <span>3. Portfolio Analytics & Charts</span>
          </button>
        </div>

        <div className="flex items-center gap-2 text-xs font-mono text-slate-400">
          <span>Active Run:</span>
          <span className="font-bold text-blue-400 bg-blue-500/10 px-2 py-0.5 rounded border border-blue-500/20">
            {activeRunId}
          </span>
        </div>
      </nav>

      {/* Main Tab Viewports */}
      <main className="flex-1 relative overflow-hidden flex flex-col">
        {/* PAGE 1: LangGraph DAG Visualizer + Execution Log Terminal */}
        {activeTab === 'pipeline' && (
          <div className="flex-1 flex flex-col relative overflow-hidden">
            <div className="flex-1 relative">
              <LangGraphCanvas
                nodeStates={nodeStates}
                onNodeSelect={(nodeData) => setSelectedNodeFilter(nodeData ? nodeData.id : null)}
              />
            </div>
            <ExecutionLogTerminal
              logs={logs}
              isConnected={isConnected}
              filterText={selectedNodeFilter}
            />
          </div>
        )}

        {/* PAGE 2: Alpha Mutation Lineage Tree */}
        {activeTab === 'alphalab' && (
          <div className="flex-1 overflow-y-auto">
            <LineageExplorer runId={activeRunId} />
          </div>
        )}

        {/* PAGE 3: Portfolio Analytics, Sharpe, PnL & Correlation Matrix */}
        {activeTab === 'analytics' && (
          <div className="flex-1 overflow-y-auto p-6 space-y-6 bg-[#090a0f]">
            {/* Metric Summary Cards */}
            <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4">
              <div className="bg-[#12141c] p-4 rounded-xl border border-[#232736]">
                <div className="text-[10px] text-slate-400 uppercase font-semibold">Portfolio Sharpe</div>
                <div className="text-2xl font-bold font-mono text-emerald-400 mt-1">
                  {portfolio?.portfolio_sharpe !== undefined ? portfolio.portfolio_sharpe.toFixed(2) : '0.00'}
                </div>
              </div>

              <div className="bg-[#12141c] p-4 rounded-xl border border-[#232736]">
                <div className="text-[10px] text-slate-400 uppercase font-semibold">Fitness Score</div>
                <div className="text-2xl font-bold font-mono text-emerald-400 mt-1">
                  {portfolio?.portfolio_fitness !== undefined ? portfolio.portfolio_fitness.toFixed(2) : '0.00'}
                </div>
              </div>

              <div className="bg-[#12141c] p-4 rounded-xl border border-[#232736]">
                <div className="text-[10px] text-slate-400 uppercase font-semibold">Ann. Return</div>
                <div className="text-2xl font-bold font-mono text-blue-400 mt-1">
                  +{((portfolio?.annualized_return || 0.0) * 100).toFixed(1)}%
                </div>
              </div>

              <div className="bg-[#12141c] p-4 rounded-xl border border-[#232736]">
                <div className="text-[10px] text-slate-400 uppercase font-semibold">Daily Turnover</div>
                <div className="text-2xl font-bold font-mono text-emerald-400 mt-1">
                  {((portfolio?.portfolio_turnover || 0.0) * 100).toFixed(1)}%
                </div>
              </div>

              <div className="bg-[#12141c] p-4 rounded-xl border border-[#232736]">
                <div className="text-[10px] text-slate-400 uppercase font-semibold">Max Drawdown</div>
                <div className="text-2xl font-bold font-mono text-amber-400 mt-1">
                  {((portfolio?.max_drawdown || 0.0) * 100).toFixed(1)}%
                </div>
              </div>

              <div className="bg-[#12141c] p-4 rounded-xl border border-[#232736]">
                <div className="text-[10px] text-slate-400 uppercase font-semibold">Avg Margin</div>
                <div className="text-2xl font-bold font-mono text-emerald-400 mt-1">
                  {portfolio?.average_margin_bps !== undefined ? portfolio.average_margin_bps : 0.0} bps
                </div>
              </div>
            </div>

            {/* Charts Grid */}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
              <div className="lg:col-span-2 bg-[#12141c] border border-[#232736] rounded-xl p-5 h-80 flex flex-col">
                <h3 className="text-xs font-bold text-slate-400 uppercase tracking-wider mb-2">
                  Cumulative PnL Equity Curve
                </h3>
                <div className="flex-1">
                  <PnlEquityChart portfolio={portfolio} />
                </div>
              </div>

              <div className="bg-[#12141c] border border-[#232736] rounded-xl p-5 h-80 flex flex-col">
                <h3 className="text-xs font-bold text-slate-400 uppercase tracking-wider mb-2">
                  5-Axis Radar Assessment
                </h3>
                <div className="flex-1">
                  <RadarMetricsChart />
                </div>
              </div>
            </div>

            <div className="bg-[#12141c] border border-[#232736] rounded-xl p-5">
              <CorrelationHeatmap
                alphas={portfolio?.correlation_matrix?.labels}
                matrix={portfolio?.correlation_matrix?.matrix}
              />
            </div>
          </div>
        )}
      </main>

      {/* New Run Modal */}
      {isNewRunModalOpen && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4 z-50">
          <div className="bg-[#12141c] border border-[#232736] rounded-xl w-full max-w-lg shadow-2xl p-6 space-y-5">
            <div className="flex justify-between items-center pb-3 border-b border-[#232736]">
              <div className="flex items-center gap-2 text-blue-400 font-bold text-base">
                <Sparkles className="w-5 h-5" />
                <span>Launch New Autonomous Research Run</span>
              </div>
              <button onClick={() => setIsNewRunModalOpen(false)} className="text-slate-400 hover:text-white">
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="space-y-4 text-xs">
              {/* Quick Launch Presets */}
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <label className="block font-semibold text-slate-300">⚡ Quick Launch Presets</label>
                  <span className="text-[10px] text-slate-500">Click to populate or 1-click launch</span>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                  {/* Preset A: Quick Discovery */}
                  <div className="p-3 bg-slate-900/80 hover:bg-blue-950/40 border border-slate-800 hover:border-blue-500/50 rounded-xl transition-all flex flex-col justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-1.5 font-bold text-slate-200 text-xs">
                        <span>⚡</span>
                        <span>Quick Discovery</span>
                      </div>
                      <div className="text-[10px] text-slate-400 mt-1">Single pass • 1 iteration</div>
                    </div>
                    <div className="flex items-center gap-1.5 pt-1">
                      <button
                        type="button"
                        onClick={() => handleApplyPreset('quick')}
                        className="flex-1 px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 text-[10px] font-semibold transition-colors text-center"
                      >
                        Populate
                      </button>
                      <button
                        type="button"
                        onClick={() => handleApplyPreset('quick', true)}
                        className="px-2 py-1 rounded bg-blue-600 hover:bg-blue-500 text-white text-[10px] font-bold transition-colors shadow-sm"
                        title="1-Click Launch"
                      >
                        ⚡ Launch
                      </button>
                    </div>
                  </div>

                  {/* Preset B: Deep SEC RAG Loop */}
                  <div className="p-3 bg-slate-900/80 hover:bg-purple-950/40 border border-slate-800 hover:border-purple-500/50 rounded-xl transition-all flex flex-col justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-1.5 font-bold text-slate-200 text-xs">
                        <span>🔬</span>
                        <span>Deep SEC RAG Loop</span>
                      </div>
                      <div className="text-[10px] text-slate-400 mt-1">Loop • 10 iterations • SEC URIs</div>
                    </div>
                    <div className="flex items-center gap-1.5 pt-1">
                      <button
                        type="button"
                        onClick={() => handleApplyPreset('sec')}
                        className="flex-1 px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 text-[10px] font-semibold transition-colors text-center"
                      >
                        Populate
                      </button>
                      <button
                        type="button"
                        onClick={() => handleApplyPreset('sec', true)}
                        className="px-2 py-1 rounded bg-purple-600 hover:bg-purple-500 text-white text-[10px] font-bold transition-colors shadow-sm"
                        title="1-Click Launch"
                      >
                        🔬 Launch
                      </button>
                    </div>
                  </div>

                  {/* Preset C: Robustness Check */}
                  <div className="p-3 bg-slate-900/80 hover:bg-emerald-950/40 border border-slate-800 hover:border-emerald-500/50 rounded-xl transition-all flex flex-col justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-1.5 font-bold text-slate-200 text-xs">
                        <span>🛡️</span>
                        <span>Robustness Check</span>
                      </div>
                      <div className="text-[10px] text-slate-400 mt-1">Loop mode • 5 iterations</div>
                    </div>
                    <div className="flex items-center gap-1.5 pt-1">
                      <button
                        type="button"
                        onClick={() => handleApplyPreset('robustness')}
                        className="flex-1 px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 text-[10px] font-semibold transition-colors text-center"
                      >
                        Populate
                      </button>
                      <button
                        type="button"
                        onClick={() => handleApplyPreset('robustness', true)}
                        className="px-2 py-1 rounded bg-emerald-600 hover:bg-emerald-500 text-white text-[10px] font-bold transition-colors shadow-sm"
                        title="1-Click Launch"
                      >
                        🛡️ Launch
                      </button>
                    </div>
                  </div>
                </div>
              </div>

              <div>
                <label className="block font-semibold text-slate-300 mb-1">Research Hypothesis (Optional)</label>
                <textarea
                  rows={2}
                  placeholder="e.g. Volume weighted momentum reversion on TOP3000 universe..."
                  value={hypothesisText}
                  onChange={e => setHypothesisText(e.target.value)}
                  className="w-full bg-slate-900 border border-slate-800 rounded-lg p-2 font-mono text-slate-200 focus:outline-none focus:border-blue-500"
                />
              </div>

              <div>
                <label className="block font-semibold text-slate-300 mb-1.5">Execution Mode</label>
                <div className="grid grid-cols-2 gap-3">
                  <button
                    type="button"
                    onClick={() => setRunMode('single')}
                    className={`p-3 rounded-lg border text-left flex flex-col gap-1 ${
                      runMode === 'single' ? 'bg-blue-600/20 border-blue-500 text-blue-400' : 'bg-slate-900 border-slate-800 text-slate-400'
                    }`}
                  >
                    <span className="font-bold">Single Pass Run</span>
                    <span className="text-[10px] text-slate-500">Execute 1 iteration through all 19 nodes</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setRunMode('loop')}
                    className={`p-3 rounded-lg border text-left flex flex-col gap-1 ${
                      runMode === 'loop' ? 'bg-purple-600/20 border-purple-500 text-purple-400' : 'bg-slate-900 border-slate-800 text-slate-400'
                    }`}
                  >
                    <span className="font-bold">Autonomous Loop</span>
                    <span className="text-[10px] text-slate-500">Continuous research & mutation loop</span>
                  </button>
                </div>
              </div>

              {runMode === 'loop' && (
                <div>
                  <label className="block font-semibold text-slate-300 mb-1">Max Iterations</label>
                  <input
                    type="number"
                    value={maxIterations}
                    onChange={e => setMaxIterations(parseInt(e.target.value) || 10)}
                    className="w-full bg-slate-900 border border-slate-800 rounded-lg p-2 font-mono text-slate-200 focus:outline-none focus:border-blue-500"
                  />
                </div>
              )}

              <div>
                <label className="block font-semibold text-slate-300 mb-1">Source URIs (Optional)</label>
                <textarea
                  rows={3}
                  placeholder="https://sec.gov/edgar/...\nhttps://financial-data/..."
                  value={sourcesText}
                  onChange={e => setSourcesText(e.target.value)}
                  className="w-full bg-slate-900 border border-slate-800 rounded-lg p-2 font-mono text-slate-200 focus:outline-none focus:border-blue-500"
                />
              </div>
            </div>

            <div className="flex justify-end gap-3 pt-3 border-t border-[#232736]">
              <button
                type="button"
                onClick={() => setIsNewRunModalOpen(false)}
                className="px-4 py-2 rounded-lg bg-slate-900 text-slate-300 font-semibold hover:bg-slate-800 text-xs"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleLaunchRun}
                className="px-5 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-bold text-xs shadow-lg shadow-blue-600/30"
              >
                Launch Pipeline
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
