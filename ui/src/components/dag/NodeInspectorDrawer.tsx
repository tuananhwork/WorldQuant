import React, { useState } from 'react';
import {
  X,
  Copy,
  Check,
  Clock,
  ShieldCheck,
  Tag,
  Activity,
  Terminal,
  Hash,
  Info,
} from 'lucide-react';
import { LangGraphNodeData, PHASE_CONFIGS } from './types';
import { cn } from '@/lib/utils';

interface NodeInspectorDrawerProps {
  node: LangGraphNodeData | null;
  onClose: () => void;
}

export const NodeInspectorDrawer: React.FC<NodeInspectorDrawerProps> = ({ node, onClose }) => {
  const [copiedHash, setCopiedHash] = useState(false);
  const [copiedPayload, setCopiedPayload] = useState(false);

  if (!node) return null;

  const phaseConfig = PHASE_CONFIGS[node.phase] || PHASE_CONFIGS.phase1;

  const handleCopyHash = () => {
    if (node.auditHash) {
      navigator.clipboard.writeText(node.auditHash);
      setCopiedHash(true);
      setTimeout(() => setCopiedHash(false), 2000);
    }
  };

  const handleCopyPayload = () => {
    if (node.payload) {
      navigator.clipboard.writeText(JSON.stringify(node.payload, null, 2));
      setCopiedPayload(true);
      setTimeout(() => setCopiedPayload(false), 2000);
    }
  };

  return (
    <div className="fixed inset-y-0 right-0 z-50 w-full max-w-md bg-slate-900/95 backdrop-blur-md border-l border-slate-800 shadow-2xl flex flex-col transition-all duration-300 ease-in-out">
      {/* Drawer Header */}
      <div className="p-4 border-b border-slate-800 flex items-center justify-between bg-slate-950/70">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className={cn('w-3.5 h-3.5 rounded-full flex-shrink-0', phaseConfig.headerBg)} />
          <div className="min-w-0">
            <h3 className="text-sm font-bold text-slate-100 truncate">{node.title || node.id}</h3>
            <p className="text-[11px] text-slate-400 font-mono">Node ID: {node.id}</p>
          </div>
        </div>
        <button
          onClick={onClose}
          className="p-1.5 rounded-lg text-slate-400 hover:text-slate-100 hover:bg-slate-800 transition-colors"
          title="Close Inspector"
        >
          <X className="w-4 h-4" />
        </button>
      </div>

      {/* Drawer Content Body */}
      <div className="flex-1 overflow-y-auto p-4 space-y-4 text-xs">
        {/* Phase / Category & Status Overview */}
        <div className="grid grid-cols-2 gap-3">
          {/* Category */}
          <div className="p-3 rounded-lg bg-slate-950/50 border border-slate-800/80 flex flex-col justify-between">
            <div className="flex items-center gap-1.5 text-slate-400 mb-1">
              <Tag className="w-3.5 h-3.5 text-slate-400" />
              <span className="text-[11px] font-medium">Category</span>
            </div>
            <span
              className={cn(
                'px-2 py-0.5 rounded-md border text-[11px] font-medium w-fit truncate',
                phaseConfig.badgeBg,
                phaseConfig.badgeText
              )}
            >
              {node.category || phaseConfig.badge}
            </span>
          </div>

          {/* Status */}
          <div className="p-3 rounded-lg bg-slate-950/50 border border-slate-800/80 flex flex-col justify-between">
            <div className="flex items-center gap-1.5 text-slate-400 mb-1">
              <Activity className="w-3.5 h-3.5 text-slate-400" />
              <span className="text-[11px] font-medium">Status</span>
            </div>
            <div className="flex items-center gap-1.5">
              <span
                className={cn(
                  'w-2.5 h-2.5 rounded-full',
                  node.status === 'RUNNING' && 'bg-blue-400 animate-ping',
                  node.status === 'SUCCEEDED' && 'bg-emerald-500',
                  node.status === 'BLOCKED' && 'bg-rose-500',
                  node.status === 'PENDING' && 'bg-slate-500'
                )}
              />
              <span className="font-semibold text-slate-200 capitalize text-xs">
                {node.status.toLowerCase()}
              </span>
            </div>
          </div>
        </div>

        {/* Phase Detail Banner */}
        <div className="p-3 rounded-lg bg-slate-950/50 border border-slate-800/80 flex items-center justify-between">
          <div className="flex items-center gap-1.5 text-slate-400">
            <Info className="w-3.5 h-3.5 text-indigo-400" />
            <span className="text-[11px] font-medium">Phase</span>
          </div>
          <span className="font-semibold text-indigo-300 text-xs">
            {node.phaseName || phaseConfig.name}
          </span>
        </div>

        {/* Execution Duration */}
        <div className="p-3 rounded-lg bg-slate-950/50 border border-slate-800/80 flex items-center justify-between">
          <div className="flex items-center gap-1.5 text-slate-400">
            <Clock className="w-3.5 h-3.5 text-amber-400" />
            <span className="text-[11px] font-medium">Duration</span>
          </div>
          <span className="font-mono text-slate-200 bg-slate-800 px-2 py-0.5 rounded border border-slate-700 text-[11px]">
            {node.duration || '--'}
          </span>
        </div>

        {/* Audit Event Hash */}
        <div className="p-3 rounded-lg bg-slate-950/50 border border-slate-800/80 space-y-1.5">
          <div className="flex items-center justify-between text-slate-400">
            <div className="flex items-center gap-1.5">
              <Hash className="w-3.5 h-3.5 text-indigo-400" />
              <span className="text-[11px] font-medium">Audit Event Hash</span>
            </div>
            {node.auditHash && (
              <button
                onClick={handleCopyHash}
                className="flex items-center gap-1 text-[10px] text-indigo-400 hover:text-indigo-300 transition-colors"
              >
                {copiedHash ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
                {copiedHash ? 'Copied' : 'Copy Hash'}
              </button>
            )}
          </div>
          <div className="font-mono text-[11px] text-slate-300 bg-slate-950 p-2.5 rounded border border-slate-800 break-all select-all leading-snug">
            {node.auditHash || 'No audit hash recorded'}
          </div>
        </div>

        {/* JSON Payload Inspector */}
        <div className="p-3 rounded-lg bg-slate-950/50 border border-slate-800/80 space-y-2">
          <div className="flex items-center justify-between text-slate-400">
            <div className="flex items-center gap-1.5">
              <Terminal className="w-3.5 h-3.5 text-emerald-400" />
              <span className="text-[11px] font-medium">JSON Payload</span>
            </div>
            {node.payload && (
              <button
                onClick={handleCopyPayload}
                className="flex items-center gap-1 text-[10px] text-emerald-400 hover:text-emerald-300 transition-colors"
              >
                {copiedPayload ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
                {copiedPayload ? 'Copied' : 'Copy JSON'}
              </button>
            )}
          </div>
          <div className="bg-slate-950 p-3 rounded-md border border-slate-800 max-h-72 overflow-y-auto">
            <pre className="font-mono text-[11px] text-slate-300 whitespace-pre-wrap break-all leading-relaxed">
              {node.payload ? JSON.stringify(node.payload, null, 2) : '{}'}
            </pre>
          </div>
        </div>
      </div>

      {/* Drawer Footer */}
      <div className="p-3 border-t border-slate-800 bg-slate-950/90 flex items-center justify-between text-[11px] text-slate-400">
        <span className="flex items-center gap-1">
          <ShieldCheck className="w-3.5 h-3.5 text-indigo-400" />
          LangGraph Node State Inspector
        </span>
        <button
          onClick={onClose}
          className="px-3 py-1.5 bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-md font-medium transition-colors"
        >
          Close
        </button>
      </div>
    </div>
  );
};

export default NodeInspectorDrawer;
