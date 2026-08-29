import React, { useState, useEffect, useRef, useMemo } from 'react';
import {
  Terminal,
  Trash2,
  Copy,
  Download,
  ArrowDown,
  Search,
  Check,
  AlertCircle,
  CheckCircle2,
  XCircle,
  Clock,
  ChevronRight,
  ChevronDown,
  ChevronUp,
  Maximize2,
  Minimize2,
  FileJson,
  Wifi,
  WifiOff,
  RefreshCw,
  Activity,
  Filter,
} from 'lucide-react';
import { SSELogEvent } from '../../hooks/useSSEStream';

export interface ExecutionLogTerminalProps {
  logs: SSELogEvent[];
  activeNode?: string | null;
  isConnected?: boolean;
  onClear?: () => void;
  onReconnect?: () => void;
  className?: string;
  defaultExpanded?: boolean;
  filterText?: string | null;
}

type FilterTab = 'all' | 'nodes' | 'metrics' | 'blocked' | 'json';

export const ExecutionLogTerminal: React.FC<ExecutionLogTerminalProps> = ({
  logs,
  activeNode,
  isConnected = true,
  onClear,
  onReconnect,
  className = '',
  defaultExpanded = true,
  filterText,
}) => {
  const [activeTab, setActiveTab] = useState<FilterTab>('all');
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [autoScroll, setAutoScroll] = useState<boolean>(true);
  const [isExpanded, setIsExpanded] = useState<boolean>(defaultExpanded);
  const [copied, setCopied] = useState<boolean>(false);
  const [expandedPayloads, setExpandedPayloads] = useState<Record<string, boolean>>({});

  const terminalEndRef = useRef<HTMLDivElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  // Auto-scroll to bottom on new logs if autoScroll is enabled
  useEffect(() => {
    if (autoScroll && isExpanded && terminalEndRef.current) {
      terminalEndRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [logs, autoScroll, isExpanded]);

  const togglePayload = (id: string) => {
    setExpandedPayloads((prev) => ({
      ...prev,
      [id]: !prev[id],
    }));
  };

  // Filter logs based on search query, active node filter, and active tab
  const filteredLogs = useMemo(() => {
    return logs.filter((log) => {
      // Tab filter
      if (activeTab === 'nodes') {
        if (!['node_start', 'node_complete', 'node_blocked'].includes(log.event)) return false;
      } else if (activeTab === 'metrics') {
        if (log.event !== 'quota_update' && !log.payload?.metrics) return false;
      } else if (activeTab === 'blocked') {
        if (log.status !== 'BLOCKED' && log.event !== 'node_blocked') return false;
      } else if (activeTab === 'json') {
        if (!log.payload || Object.keys(log.payload).length === 0) return false;
      }

      // Filter by canvas selected node filterText
      if (filterText && filterText.trim()) {
        const ft = filterText.trim().toLowerCase();
        const nodeMatch = log.node ? log.node.toLowerCase().includes(ft) : false;
        const eventMatch = log.event ? log.event.toLowerCase().includes(ft) : false;
        const statusMatch = log.status ? log.status.toLowerCase().includes(ft) : false;
        const payloadMatch = log.payload
          ? JSON.stringify(log.payload).toLowerCase().includes(ft)
          : false;

        if (!nodeMatch && !eventMatch && !statusMatch && !payloadMatch) return false;
      }

      // Search query filter
      if (!searchQuery.trim()) return true;
      const q = searchQuery.toLowerCase();
      const nodeMatch = log.node ? log.node.toLowerCase().includes(q) : false;
      const eventMatch = log.event ? log.event.toLowerCase().includes(q) : false;
      const statusMatch = log.status ? log.status.toLowerCase().includes(q) : false;
      const payloadMatch = log.payload
        ? JSON.stringify(log.payload).toLowerCase().includes(q)
        : false;

      return nodeMatch || eventMatch || statusMatch || payloadMatch;
    });
  }, [logs, activeTab, searchQuery, filterText]);

  const handleCopyLogs = () => {
    const logText = filteredLogs
      .map(
        (l) =>
          `[${l.timestamp}] [${l.node}] [${l.event}] Status: ${l.status} ${
            l.duration_ms ? `(${l.duration_ms}ms)` : ''
          } ${l.payload ? JSON.stringify(l.payload) : ''}`
      )
      .join('\n');

    navigator.clipboard.writeText(logText).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    });
  };

  const handleDownloadLogs = () => {
    const logText = filteredLogs
      .map(
        (l) =>
          `[${l.timestamp}] [${l.node}] [${l.event}] Status: ${l.status} ${
            l.duration_ms ? `(${l.duration_ms}ms)` : ''
          } ${l.payload ? JSON.stringify(l.payload) : ''}`
      )
      .join('\n');

    const blob = new Blob([logText], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `execution-log-${new Date().toISOString().substring(0, 19)}.log`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const formatTimestamp = (ts: string) => {
    try {
      const d = new Date(ts);
      if (isNaN(d.getTime())) return ts;
      return d.toTimeString().split(' ')[0] + '.' + String(d.getMilliseconds()).padStart(3, '0');
    } catch {
      return ts;
    }
  };

  return (
    <div
      className={`flex flex-col bg-[#0b0c10] border border-slate-800 rounded-lg overflow-hidden font-mono shadow-2xl transition-all duration-300 ${className}`}
    >
      {/* Terminal Header */}
      <div className="flex items-center justify-between px-4 py-2 bg-[#12141c] border-b border-slate-800 select-none">
        {/* Left: Terminal Title & Live Stream Status */}
        <div className="flex items-center gap-3">
          <button
            onClick={() => setIsExpanded(!isExpanded)}
            className="flex items-center gap-2 text-xs font-bold text-slate-200 hover:text-blue-400 transition-colors"
          >
            <Terminal className="w-4 h-4 text-blue-400" />
            <span className="tracking-wider">EXECUTION TERMINAL STREAM ({logs.length})</span>
            {isExpanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronUp className="w-3.5 h-3.5" />}
          </button>

          <div className="h-4 w-px bg-slate-800" />

          {/* Connection Badge */}
          <div className="flex items-center gap-1.5 text-[11px]">
            {isConnected ? (
              <span className="flex items-center gap-1 text-emerald-400 bg-emerald-500/10 px-2 py-0.5 rounded border border-emerald-500/20">
                <Wifi className="w-3 h-3" />
                <span>LIVE</span>
              </span>
            ) : (
              <button
                onClick={onReconnect}
                className="flex items-center gap-1 text-rose-400 bg-rose-500/10 px-2 py-0.5 rounded border border-rose-500/20 hover:bg-rose-500/20 transition-colors"
                title="Click to reconnect"
              >
                <WifiOff className="w-3 h-3" />
                <span>OFFLINE</span>
                {onReconnect && <RefreshCw className="w-2.5 h-2.5 ml-1 animate-spin" />}
              </button>
            )}
          </div>

          {/* Active Node Indicator */}
          {activeNode && (
            <div className="flex items-center gap-1.5 text-[11px] text-blue-300 bg-blue-500/15 px-2 py-0.5 rounded-full border border-blue-500/30 animate-pulse">
              <Activity className="w-3 h-3 text-blue-400 animate-spin" />
              <span>Running: <strong>{activeNode}</strong></span>
            </div>
          )}

          {/* Canvas Selected Node Filter Indicator */}
          {filterText && (
            <div className="flex items-center gap-1.5 text-[11px] text-indigo-300 bg-indigo-500/15 px-2.5 py-0.5 rounded-full border border-indigo-500/30">
              <Filter className="w-3 h-3 text-indigo-400" />
              <span>Node Filter: <strong className="text-white font-bold">{filterText}</strong></span>
            </div>
          )}
        </div>

        {/* Right: Controls & Actions */}
        <div className="flex items-center gap-2">
          {/* Search Box */}
          <div className="relative flex items-center">
            <Search className="w-3.5 h-3.5 absolute left-2 text-slate-500" />
            <input
              type="text"
              placeholder="Search logs..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="pl-7 pr-2 py-0.5 text-[11px] bg-slate-900 border border-slate-800 rounded text-slate-200 placeholder-slate-500 focus:outline-none focus:border-blue-500 w-32 transition-all"
            />
          </div>

          {/* Auto-scroll toggle */}
          <button
            onClick={() => setAutoScroll(!autoScroll)}
            className={`flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-medium border transition-colors ${
              autoScroll
                ? 'bg-blue-600/20 text-blue-300 border-blue-500/40'
                : 'bg-slate-900 text-slate-400 border-slate-800 hover:text-slate-200'
            }`}
            title="Auto-scroll on new logs"
          >
            <ArrowDown className={`w-3 h-3 ${autoScroll ? 'text-blue-400 animate-bounce' : ''}`} />
            <span className="hidden sm:inline">Scroll</span>
          </button>

          {/* Copy Logs */}
          <button
            onClick={handleCopyLogs}
            className="p-1 text-slate-400 hover:text-slate-200 bg-slate-900 hover:bg-slate-800 border border-slate-800 rounded transition-colors"
            title="Copy logs to clipboard"
          >
            {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
          </button>

          {/* Download Logs */}
          <button
            onClick={handleDownloadLogs}
            className="p-1 text-slate-400 hover:text-slate-200 bg-slate-900 hover:bg-slate-800 border border-slate-800 rounded transition-colors"
            title="Download log file"
          >
            <Download className="w-3.5 h-3.5" />
          </button>

          {/* Clear Logs */}
          {onClear && (
            <button
              onClick={onClear}
              className="p-1 text-slate-400 hover:text-rose-400 bg-slate-900 hover:bg-slate-800 border border-slate-800 rounded transition-colors"
              title="Clear terminal logs"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          )}

          {/* Toggle Expand / Collapse */}
          <button
            onClick={() => setIsExpanded(!isExpanded)}
            className="p-1 text-slate-400 hover:text-slate-200 bg-slate-900 hover:bg-slate-800 border border-slate-800 rounded transition-colors"
            title={isExpanded ? 'Collapse terminal' : 'Expand terminal'}
          >
            {isExpanded ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
          </button>
        </div>
      </div>

      {/* Filter Tabs Bar */}
      {isExpanded && (
        <div className="flex items-center justify-between px-4 py-1 bg-[#0e1017] border-b border-slate-800/80 text-[11px]">
          <div className="flex items-center gap-1.5">
            <button
              onClick={() => setActiveTab('all')}
              className={`px-2 py-0.5 rounded font-medium transition-colors ${
                activeTab === 'all'
                  ? 'bg-blue-600 text-white font-bold'
                  : 'text-slate-400 hover:text-slate-200 hover:bg-slate-900'
              }`}
            >
              All ({logs.length})
            </button>
            <button
              onClick={() => setActiveTab('nodes')}
              className={`px-2 py-0.5 rounded font-medium transition-colors ${
                activeTab === 'nodes'
                  ? 'bg-blue-600 text-white font-bold'
                  : 'text-slate-400 hover:text-slate-200 hover:bg-slate-900'
              }`}
            >
              Transitions
            </button>
            <button
              onClick={() => setActiveTab('metrics')}
              className={`px-2 py-0.5 rounded font-medium transition-colors ${
                activeTab === 'metrics'
                  ? 'bg-blue-600 text-white font-bold'
                  : 'text-slate-400 hover:text-slate-200 hover:bg-slate-900'
              }`}
            >
              Metrics & Quota
            </button>
            <button
              onClick={() => setActiveTab('blocked')}
              className={`px-2 py-0.5 rounded font-medium transition-colors ${
                activeTab === 'blocked'
                  ? 'bg-rose-600 text-white font-bold'
                  : 'text-slate-400 hover:text-slate-200 hover:bg-slate-900'
              }`}
            >
              Blocked / Errors
            </button>
            <button
              onClick={() => setActiveTab('json')}
              className={`px-2 py-0.5 rounded font-medium transition-colors ${
                activeTab === 'json'
                  ? 'bg-indigo-600 text-white font-bold'
                  : 'text-slate-400 hover:text-slate-200 hover:bg-slate-900'
              }`}
            >
              JSON Payloads
            </button>
          </div>

          <div className="text-slate-500 text-[10px]">
            Showing {filteredLogs.length} of {logs.length} entries
            {filterText && <span className="text-indigo-400 font-semibold ml-1">(Node: {filterText})</span>}
          </div>
        </div>
      )}

      {/* Log Entries Viewport */}
      {isExpanded && (
        <div
          ref={containerRef}
          className="h-56 overflow-y-auto p-3 space-y-1.5 bg-[#0b0c10] text-xs font-mono select-text"
        >
          {filteredLogs.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-full text-slate-500 py-6 space-y-2">
              <Terminal className="w-8 h-8 opacity-30 text-slate-400" />
              <p className="text-xs">No execution logs captured yet.</p>
              <span className="text-[10px] text-slate-600">
                Waiting for live stream events from SSE connection...
              </span>
            </div>
          ) : (
            filteredLogs.map((log) => {
              const isBlocked = log.status === 'BLOCKED' || log.event === 'node_blocked';
              const isRunning = log.status === 'RUNNING' || log.event === 'node_start';
              const isComplete = log.status === 'SUCCEEDED' || log.event === 'node_complete';
              const isQuota = log.event === 'quota_update';
              const isExpandedJson = expandedPayloads[log.id];

              const rawPayload = log.payload || (log.rawEvent as Record<string, unknown>);

              return (
                <div
                  key={log.id}
                  className={`group p-2 rounded border transition-all text-xs flex flex-col gap-1 ${
                    isBlocked
                      ? 'bg-rose-950/20 border-rose-900/40 text-rose-300'
                      : isRunning
                      ? 'bg-blue-950/20 border-blue-900/40 text-blue-300'
                      : isComplete
                      ? 'bg-emerald-950/20 border-emerald-900/40 text-emerald-300'
                      : isQuota
                      ? 'bg-amber-950/20 border-amber-900/40 text-amber-300'
                      : 'bg-slate-900/40 border-slate-800/80 text-slate-300'
                  }`}
                >
                  {/* Log Header Row */}
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 flex-wrap min-w-0">
                      {/* Timestamp */}
                      <span className="text-[10px] text-slate-500 font-mono shrink-0">
                        [${formatTimestamp(log.timestamp)}]
                      </span>

                      {/* Status Icon */}
                      <span className="shrink-0">
                        {isBlocked ? (
                          <XCircle className="w-3.5 h-3.5 text-rose-400" />
                        ) : isRunning ? (
                          <Activity className="w-3.5 h-3.5 text-blue-400 animate-spin" />
                        ) : isComplete ? (
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                        ) : isQuota ? (
                          <Clock className="w-3.5 h-3.5 text-amber-400" />
                        ) : (
                          <AlertCircle className="w-3.5 h-3.5 text-slate-400" />
                        )}
                      </span>

                      {/* Node Name */}
                      <span className="font-bold text-slate-100 bg-slate-800/80 px-1.5 py-0.2 rounded text-[11px] border border-slate-700/50">
                        {`[${String(log.node || '')}]`}
                      </span>

                      {/* Event Type Badge */}
                      <span
                        className={`text-[9.5px] px-1.5 py-0.2 rounded uppercase font-semibold border ${
                          isBlocked
                            ? 'bg-rose-500/20 border-rose-500/30 text-rose-300'
                            : isRunning
                            ? 'bg-blue-500/20 border-blue-500/30 text-blue-300'
                            : isComplete
                            ? 'bg-emerald-500/20 border-emerald-500/30 text-emerald-300'
                            : isQuota
                            ? 'bg-amber-500/20 border-amber-500/30 text-amber-300'
                            : 'bg-slate-800 border-slate-700 text-slate-400'
                        }`}
                      >
                        {(log.event as string) || ''}
                      </span>

                      {/* Duration */}
                      {log.duration_ms !== undefined && (
                        <span className="text-[10px] text-slate-400 bg-slate-900 px-1.5 py-0.2 rounded border border-slate-800">
                          {log.duration_ms}ms
                        </span>
                      )}

                      {/* Key Metrics Pills */}
                      {(() => {
                        const metrics = (log.payload as any)?.metrics as Record<string, unknown> | undefined;
                        if (!metrics) return null;
                        return (
                          <div className="flex items-center gap-1.5 text-[10px]">
                            {typeof metrics.sharpe === 'number' && (
                              <span className="bg-emerald-950/60 border border-emerald-800/50 text-emerald-300 px-1.5 py-0.2 rounded font-mono">
                                Sharpe: {metrics.sharpe.toFixed(2)}
                              </span>
                            )}
                            {typeof metrics.fitness === 'number' && (
                              <span className="bg-blue-950/60 border border-blue-800/50 text-blue-300 px-1.5 py-0.2 rounded font-mono">
                                Fitness: {metrics.fitness.toFixed(2)}
                              </span>
                            )}
                          </div>
                        );
                      })()}

                      {/* Reason / Details if Blocked */}
                      {isBlocked && Boolean(log.payload?.reason || log.payload?.details) && (
                        <span className="text-[11px] text-rose-300 font-semibold italic truncate">
                          {String(log.payload?.reason ?? log.payload?.details ?? '')}
                        </span>
                      )}
                    </div>

                    {/* Right: Expand JSON Payload Button */}
                    {rawPayload && Object.keys(rawPayload).length > 0 && (
                      <button
                        onClick={() => togglePayload(log.id)}
                        className="flex items-center gap-1 text-[10px] text-slate-400 hover:text-slate-200 bg-slate-900 hover:bg-slate-800 px-2 py-0.5 rounded border border-slate-800 transition-colors shrink-0"
                      >
                        <FileJson className="w-3 h-3 text-indigo-400" />
                        <span>{isExpandedJson ? 'Hide' : 'JSON'}</span>
                        {isExpandedJson ? (
                          <ChevronDown className="w-3 h-3" />
                        ) : (
                          <ChevronRight className="w-3 h-3" />
                        )}
                      </button>
                    )}
                  </div>

                  {/* Expandable Formatted JSON Payload Box */}
                  {isExpandedJson && rawPayload && (
                    <div className="mt-1.5 p-2 bg-[#06070a] border border-slate-800 rounded text-[11px] font-mono text-slate-300 overflow-x-auto">
                      <pre className="whitespace-pre-wrap break-all">
                        {JSON.stringify(rawPayload, null, 2)}
                      </pre>
                    </div>
                  )}
                </div>
              );
            })
          )}
          <div ref={terminalEndRef} />
        </div>
      )}
    </div>
  );
};
