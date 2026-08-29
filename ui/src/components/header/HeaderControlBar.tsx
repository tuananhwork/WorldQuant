import React, { useState } from 'react';
import {
  Play,
  Pause,
  Octagon,
  ShieldAlert,
  Sparkles,
  Activity,
  X,
  Zap,
} from 'lucide-react';
import { SystemTelemetry } from '../../hooks/useTelemetry';

export interface HeaderControlBarProps {
  stats: SystemTelemetry | null;
  onToggleEmergency: () => void | Promise<void>;
  onTogglePause: () => void | Promise<void>;
  onOpenNewRun: () => void;
  onStartRun?: (config: { hypothesis?: string; maxIterations?: number }) => Promise<void>;
}

export const HeaderControlBar: React.FC<HeaderControlBarProps> = ({
  stats,
  onToggleEmergency,
  onTogglePause,
  onOpenNewRun,
  onStartRun,
}) => {
  const isEmergency = stats?.emergency_stop ?? false;
  const isPaused = stats?.paused ?? false;
  const status = stats?.status || 'IDLE';

  const used = stats?.daily_simulations_used || 0;
  const limit = stats?.daily_simulations_limit || 100;
  const pct = Math.min(100, Math.round((used / Math.max(1, limit)) * 100));

  // Modal State for Emergency Stop Confirmation
  const [showEmergencyModal, setShowEmergencyModal] = useState<boolean>(false);
  const [isExecutingStop, setIsExecutingStop] = useState<boolean>(false);

  // Modal State for New Run Quick Launch
  const [showNewRunModal, setShowNewRunModal] = useState<boolean>(false);
  const [newRunHypothesis, setNewRunHypothesis] = useState<string>('');
  const [isSubmittingRun, setIsSubmittingRun] = useState<boolean>(false);

  const handleConfirmEmergency = async () => {
    setIsExecutingStop(true);
    try {
      await onToggleEmergency();
    } catch (err) {
      console.error('Emergency stop error:', err);
    } finally {
      setIsExecutingStop(false);
      setShowEmergencyModal(false);
    }
  };

  const handleCreateRun = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSubmittingRun(true);
    try {
      if (onStartRun) {
        await onStartRun({ hypothesis: newRunHypothesis });
      } else {
        onOpenNewRun();
      }
      setShowNewRunModal(false);
      setNewRunHypothesis('');
    } catch (err) {
      console.error('Start run error:', err);
    } finally {
      setIsSubmittingRun(false);
    }
  };

  const applyPresetInHeader = (preset: 'quick' | 'sec' | 'robustness') => {
    if (preset === 'quick') {
      setNewRunHypothesis('Quick discovery single pass alpha hypothesis generation');
    } else if (preset === 'sec') {
      setNewRunHypothesis('Deep SEC EDGAR financial filings extraction & multi-factor alpha loop');
    } else if (preset === 'robustness') {
      setNewRunHypothesis('Multi-universe robustness and decay stability verification');
    }
  };

  return (
    <>
      <header className="h-16 bg-[#12141c] border-b border-[#232736] px-5 flex items-center justify-between z-30 shrink-0 shadow-md select-none">
        {/* Left: Brand & System Status */}
        <div className="flex items-center gap-4">
          <div className="flex items-center gap-2.5">
            <div className="relative flex items-center justify-center">
              <svg className="w-9 h-9 shadow-lg rounded-xl shadow-blue-500/20" viewBox="0 0 64 64" fill="none">
                <defs>
                  <linearGradient id="header-wq-grad" x1="0" y1="0" x2="64" y2="64" gradientUnits="userSpaceOnUse">
                    <stop offset="0%" stopColor="#2563eb" />
                    <stop offset="50%" stopColor="#4f46e5" />
                    <stop offset="100%" stopColor="#7c3aed" />
                  </linearGradient>
                  <linearGradient id="header-node-glow" x1="0" y1="0" x2="64" y2="0" gradientUnits="userSpaceOnUse">
                    <stop offset="0%" stopColor="#60a5fa" />
                    <stop offset="100%" stopColor="#34d399" />
                  </linearGradient>
                </defs>
                <rect width="64" height="64" rx="16" fill="url(#header-wq-grad)" />
                <path d="M16 22L32 14L48 22L48 42L32 50L16 42Z" stroke="#ffffff" strokeWidth="2.5" strokeOpacity="0.3" fill="none" strokeLinejoin="round"/>
                <path d="M18 40L28 30L36 36L46 20" stroke="url(#header-node-glow)" strokeWidth="3.5" strokeLinecap="round" strokeLinejoin="round"/>
                <circle cx="18" cy="40" r="3.5" fill="#60a5fa"/>
                <circle cx="28" cy="30" r="3.5" fill="#818cf8"/>
                <circle cx="36" cy="36" r="3.5" fill="#a78bfa"/>
                <circle cx="46" cy="20" r="4.5" fill="#34d399"/>
                <circle cx="46" cy="20" r="8" stroke="#34d399" strokeWidth="1.5" strokeOpacity="0.6" fill="none"/>
              </svg>
            </div>
            <div>
              <h1 className="font-bold text-sm text-slate-100 tracking-tight flex items-center gap-2">
                WorldQuant BRAIN
                <span className="text-[10px] font-mono font-medium px-2 py-0.5 rounded bg-blue-500/20 text-blue-400 border border-blue-500/30">
                  v2.2 Autonomous
                </span>
              </h1>
              <p className="text-[11px] text-slate-400 flex items-center gap-1">
                Closed-Loop LangGraph Pipeline Visualizer
              </p>
            </div>
          </div>

          <div className="h-5 w-px bg-slate-800" />

          {/* Compact System Status Badge */}
          <div className="flex items-center gap-2">
            <div
              className={`flex items-center gap-2 px-3 py-1 rounded-full text-xs font-bold border transition-all ${
                isEmergency
                  ? 'bg-rose-500/20 border-rose-500 text-rose-400 animate-pulse'
                  : isPaused
                  ? 'bg-amber-500/20 border-amber-500 text-amber-400'
                  : status === 'RUNNING'
                  ? 'bg-blue-500/20 border-blue-500 text-blue-400'
                  : 'bg-slate-800 border-slate-700 text-slate-400'
              }`}
            >
              <span
                className={`w-2 h-2 rounded-full ${
                  isEmergency
                    ? 'bg-rose-500'
                    : isPaused
                    ? 'bg-amber-500'
                    : status === 'RUNNING'
                    ? 'bg-blue-500 animate-ping'
                    : 'bg-emerald-500'
                }`}
              />
              SYSTEM: {status}
            </div>

            <div className="hidden md:flex items-center gap-1.5 text-[11px] text-slate-400 px-2.5 py-1 rounded bg-slate-900 border border-slate-800 font-mono">
              <Activity className="w-3.5 h-3.5 text-emerald-400" />
              <span>SSE Stream</span>
            </div>
          </div>
        </div>

        {/* Right: Telemetry Gauges & Controls */}
        <div className="flex items-center gap-5">
          {/* Quota Bar */}
          <div className="hidden lg:block w-44 bg-slate-900 border border-slate-800 rounded-lg p-1.5 space-y-1">
            <div className="flex justify-between items-center text-[10px]">
              <span className="text-slate-400 font-medium uppercase">Daily Quota</span>
              <span className="font-mono font-bold text-slate-200">
                {used} / {limit}
              </span>
            </div>
            <div className="w-full bg-slate-800 h-1.5 rounded-full overflow-hidden">
              <div
                className="bg-gradient-to-r from-blue-500 to-emerald-400 h-full rounded-full transition-all duration-500"
                style={{ width: `${pct}%` }}
              />
            </div>
          </div>

          {/* Pass Yield */}
          <div className="hidden sm:block text-center font-mono">
            <div className="text-[10px] text-slate-400 font-medium uppercase">Pass Yield</div>
            <div className="text-xs font-bold text-emerald-400">
              {stats?.pass_yield_pct ?? 18.5}%
            </div>
          </div>

          {/* Budget Left */}
          <div className="hidden sm:block text-center font-mono">
            <div className="text-[10px] text-slate-400 font-medium uppercase">Budget Left</div>
            <div className="text-xs font-bold text-blue-400">
              {stats?.duration_budget_seconds_left ?? 14200}s
            </div>
          </div>

          <div className="h-5 w-px bg-slate-800" />

          {/* Action Control Buttons */}
          <div className="flex items-center gap-2">
            {/* Emergency Stop Toggle Button */}
            <button
              onClick={() => setShowEmergencyModal(true)}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-bold transition-all shadow-md ${
                isEmergency
                  ? 'bg-emerald-600 hover:bg-emerald-500 text-white shadow-emerald-600/30'
                  : 'bg-rose-600/90 hover:bg-rose-500 text-white shadow-rose-600/20'
              }`}
              title="Khẩn cấp dừng hoặc phục hồi toàn bộ tiến trình hệ thống"
            >
              <Octagon className="w-3.5 h-3.5" />
              <span>{isEmergency ? 'Xóa Stop Khẩn Cấp' : 'STOP Khẩn Cấp'}</span>
            </button>

            {/* Pause / Resume Button */}
            <button
              onClick={onTogglePause}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-900 text-slate-200 border border-slate-800 hover:bg-slate-800 transition-colors"
              title={isPaused ? 'Tiếp tục thực thi workflow' : 'Tạm dừng thực thi workflow'}
            >
              {isPaused ? (
                <Play className="w-3.5 h-3.5 text-emerald-400" />
              ) : (
                <Pause className="w-3.5 h-3.5 text-amber-400" />
              )}
              <span>{isPaused ? 'Tiếp Tục' : 'Tạm Dừng'}</span>
            </button>

            {/* New Run Modal Launch Button */}
            <button
              onClick={() => {
                if (onOpenNewRun) {
                  onOpenNewRun();
                } else {
                  setShowNewRunModal(true);
                }
              }}
              className="flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-xs font-bold bg-blue-600 hover:bg-blue-500 text-white shadow-lg shadow-blue-600/30 transition-all"
            >
              <Sparkles className="w-3.5 h-3.5" />
              <span>Tạo Run Mới</span>
            </button>
          </div>
        </div>
      </header>

      {/* Emergency Stop Confirmation Modal */}
      {showEmergencyModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
          <div className="bg-[#12141c] border border-slate-800 rounded-xl max-w-md w-full p-6 shadow-2xl space-y-4">
            <div className="flex items-center gap-3 text-rose-400">
              <div className="p-3 bg-rose-500/10 rounded-full border border-rose-500/20">
                <ShieldAlert className="w-6 h-6 text-rose-500" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-100">
                  {isEmergency ? 'Xác nhận Xóa Stop Khẩn Cấp' : 'Xác nhận STOP Khẩn Cấp'}
                </h3>
                <p className="text-xs text-slate-400">Tác động kiểm soát rủi ro tức thì</p>
              </div>
            </div>

            <p className="text-xs text-slate-300 leading-relaxed bg-slate-900/60 p-3 rounded-lg border border-slate-800">
              {isEmergency
                ? 'Hệ thống sẽ gỡ bỏ trạng thái dừng khẩn cấp và phục hồi quyền thực thi các tiến trình tự động.'
                : 'CẢNH BÁO: Kích hoạt STOP Khẩn Cấp sẽ ngắt toàn bộ tiến trình simulation, API request và LangGraph node transitions ngay lập tức.'}
            </p>

            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                type="button"
                onClick={() => setShowEmergencyModal(false)}
                className="px-4 py-2 text-xs font-medium text-slate-300 hover:text-white bg-slate-900 border border-slate-800 hover:bg-slate-800 rounded-lg transition-colors"
                disabled={isExecutingStop}
              >
                Hủy bỏ
              </button>
              <button
                type="button"
                onClick={handleConfirmEmergency}
                className={`px-4 py-2 text-xs font-bold text-white rounded-lg transition-all flex items-center gap-2 ${
                  isEmergency
                    ? 'bg-emerald-600 hover:bg-emerald-500'
                    : 'bg-rose-600 hover:bg-rose-500'
                }`}
                disabled={isExecutingStop}
              >
                {isExecutingStop && <Zap className="w-3.5 h-3.5 animate-spin" />}
                <span>{isEmergency ? 'Đồng ý Xóa Stop' : 'Đồng ý STOP Khẩn Cấp'}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* New Run Modal */}
      {showNewRunModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
          <div className="bg-[#12141c] border border-slate-800 rounded-xl max-w-lg w-full p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between pb-2 border-b border-slate-800">
              <div className="flex items-center gap-2 text-blue-400">
                <Sparkles className="w-5 h-5" />
                <h3 className="text-base font-bold text-slate-100">Khởi tạo Autonomous Run Mới</h3>
              </div>
              <button
                onClick={() => setShowNewRunModal(false)}
                className="text-slate-400 hover:text-slate-200 p-1"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleCreateRun} className="space-y-4">
              {/* Quick Launch Presets */}
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-300">⚡ Quick Launch Presets</label>
                <div className="grid grid-cols-3 gap-2 text-xs">
                  <button
                    type="button"
                    onClick={() => applyPresetInHeader('quick')}
                    className="p-2 bg-slate-900 hover:bg-blue-950/40 border border-slate-800 hover:border-blue-500/50 rounded-lg text-left transition-all"
                  >
                    <div className="font-bold text-slate-200 text-[11px]">⚡ Quick Discovery</div>
                    <div className="text-[9.5px] text-slate-400 mt-0.5">Single pass • 1 it</div>
                  </button>
                  <button
                    type="button"
                    onClick={() => applyPresetInHeader('sec')}
                    className="p-2 bg-slate-900 hover:bg-purple-950/40 border border-slate-800 hover:border-purple-500/50 rounded-lg text-left transition-all"
                  >
                    <div className="font-bold text-slate-200 text-[11px]">🔬 Deep SEC RAG</div>
                    <div className="text-[9.5px] text-slate-400 mt-0.5">Loop • 10 it • SEC</div>
                  </button>
                  <button
                    type="button"
                    onClick={() => applyPresetInHeader('robustness')}
                    className="p-2 bg-slate-900 hover:bg-emerald-950/40 border border-slate-800 hover:border-emerald-500/50 rounded-lg text-left transition-all"
                  >
                    <div className="font-bold text-slate-200 text-[11px]">🛡️ Robustness</div>
                    <div className="text-[9.5px] text-slate-400 mt-0.5">Loop • 5 it</div>
                  </button>
                </div>
              </div>

              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-slate-300">
                  Nhiệm vụ / Giả thuyết Nghiên cứu (Research Hypothesis)
                </label>
                <textarea
                  value={newRunHypothesis}
                  onChange={(e) => setNewRunHypothesis(e.target.value)}
                  placeholder="Ví dụ: Short-term mean reversion using volume rank anomalies on USA TOP3000 universe..."
                  className="w-full h-24 p-3 text-xs bg-slate-900 border border-slate-800 rounded-lg text-slate-200 placeholder-slate-500 focus:outline-none focus:border-blue-500 font-mono resize-none"
                />
              </div>

              <div className="grid grid-cols-2 gap-3 text-xs">
                <div className="p-3 bg-slate-900/60 border border-slate-800 rounded-lg">
                  <span className="text-slate-400 block text-[10px] uppercase font-bold">Policy Gate</span>
                  <span className="text-slate-200 font-mono">AUTONOMOUS_V2</span>
                </div>
                <div className="p-3 bg-slate-900/60 border border-slate-800 rounded-lg">
                  <span className="text-slate-400 block text-[10px] uppercase font-bold">Simulation Mode</span>
                  <span className="text-emerald-400 font-mono">DIRECT_API_MOCK</span>
                </div>
              </div>

              <div className="flex items-center justify-end gap-3 pt-3 border-t border-slate-800">
                <button
                  type="button"
                  onClick={() => setShowNewRunModal(false)}
                  className="px-4 py-2 text-xs font-medium text-slate-300 hover:text-white bg-slate-900 border border-slate-800 hover:bg-slate-800 rounded-lg transition-colors"
                >
                  Đóng
                </button>
                <button
                  type="submit"
                  disabled={isSubmittingRun}
                  className="px-5 py-2 text-xs font-bold text-white bg-blue-600 hover:bg-blue-500 rounded-lg shadow-lg shadow-blue-600/30 transition-all flex items-center gap-2"
                >
                  {isSubmittingRun && <Zap className="w-3.5 h-3.5 animate-spin" />}
                  <span>Bắt đầu Run</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </>
  );
};
