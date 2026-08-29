import React, { memo } from 'react';
import { Handle, Position, NodeProps } from '@xyflow/react';
import {
  FileText,
  Database,
  Search,
  UserCheck,
  Lightbulb,
  Kanban,
  Code,
  CheckCircle2,
  Filter,
  Globe,
  BarChart3,
  LineChart,
  GitFork,
  Shield,
  Award,
  CheckSquare,
  Send,
  RefreshCw,
  HardDrive,
  LucideIcon,
} from 'lucide-react';
import { LangGraphNodeData, PHASE_CONFIGS } from './types';
import { cn } from '@/lib/utils';

const ICON_MAP: Record<string, LucideIcon> = {
  load_policy: FileText,
  load_catalog: Database,
  research_agent: Search,
  research_manager: UserCheck,
  hypothesis_agent: Lightbulb,
  planner_agent: Kanban,
  expression_agent: Code,
  static_validate: CheckCircle2,
  dedupe: Filter,
  browser_simulate: Globe,
  evaluate: BarChart3,
  analyze: LineChart,
  research_decision: GitFork,
  robustness_agent: Shield,
  promotion_agent: Award,
  submit_preflight: CheckSquare,
  browser_submit: Send,
  reconcile: RefreshCw,
  persist_memory: HardDrive,
};

export const CustomNodeCard = memo(({ data, selected }: NodeProps<any>) => {
  const { id, title, phase, category, status, duration, iconName } = data;
  const phaseConfig = PHASE_CONFIGS[phase] || PHASE_CONFIGS.phase1;

  const Icon = ICON_MAP[id] || ICON_MAP[iconName || ''] || Code;
  const isRunning = status === 'RUNNING';
  const isSucceeded = status === 'SUCCEEDED';
  const isBlocked = status === 'BLOCKED';

  return (
    <div
      className={cn(
        'w-[160px] h-[95px] box-border relative rounded-lg border bg-slate-900 shadow-md flex flex-col justify-between overflow-hidden transition-all duration-200 select-none cursor-pointer group',
        phaseConfig.color,
        selected
          ? 'ring-2 ring-indigo-400 ring-offset-2 ring-offset-slate-950 shadow-lg'
          : 'hover:border-slate-400 hover:shadow-lg',
        isRunning && 'ring-2 ring-blue-500 shadow-[0_0_15px_rgba(59,130,246,0.6)] animate-pulse'
      )}
    >
      {/* Top Colored Header Bar Matching Phase */}
      <div className={cn('h-1.5 w-full flex-shrink-0', phaseConfig.headerBg)} />

      {/* Main Card Content */}
      <div className="p-2 flex-1 flex flex-col justify-between text-xs">
        {/* Header Row: Icon + Node Title + Status Dot */}
        <div className="flex items-center justify-between gap-1">
          <div className="flex items-center gap-1.5 min-w-0">
            <div className="p-1 rounded bg-slate-800 text-slate-200 flex-shrink-0 group-hover:bg-slate-700 transition-colors">
              <Icon className="w-3.5 h-3.5 text-slate-300" />
            </div>
            <span
              className="font-semibold text-slate-100 truncate text-[11px] leading-tight"
              title={title || id}
            >
              {title || id}
            </span>
          </div>

          {/* Status Indicator Dot */}
          <div className="relative flex items-center justify-center flex-shrink-0 w-3 h-3">
            {isRunning && (
              <>
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-blue-400 opacity-75" />
                <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-blue-500 shadow-[0_0_8px_#3b82f6]" />
              </>
            )}
            {isSucceeded && (
              <span className="inline-flex rounded-full h-2.5 w-2.5 bg-emerald-500 shadow-[0_0_6px_#10b981]" />
            )}
            {isBlocked && (
              <span className="inline-flex rounded-full h-2.5 w-2.5 bg-rose-500 shadow-[0_0_6px_#f43f5e]" />
            )}
            {!isRunning && !isSucceeded && !isBlocked && (
              <span className="inline-flex rounded-full h-2 w-2 bg-slate-600" />
            )}
          </div>
        </div>

        {/* Footer Row: Category Badge + Duration Badge */}
        <div className="flex items-center justify-between mt-1 pt-1 border-t border-slate-800/80 text-[10px]">
          <span
            className={cn(
              'px-1.5 py-0.5 rounded-full border font-medium truncate max-w-[88px]',
              phaseConfig.badgeBg,
              phaseConfig.badgeText
            )}
          >
            {category || phaseConfig.badge}
          </span>
          <span className="text-slate-400 font-mono text-[9px] flex-shrink-0 ml-1">
            {duration || '--'}
          </span>
        </div>
      </div>

      {/* Handles for Bezier Cables */}
      <Handle
        type="target"
        position={Position.Left}
        id="left-target"
        className="!w-2.5 !h-2.5 !bg-slate-400 !border-2 !border-slate-900 hover:!bg-white hover:!scale-125 transition-transform"
      />
      <Handle
        type="source"
        position={Position.Right}
        id="right-source"
        className="!w-2.5 !h-2.5 !bg-slate-400 !border-2 !border-slate-900 hover:!bg-white hover:!scale-125 transition-transform"
      />
      <Handle
        type="target"
        position={Position.Top}
        id="top-target"
        className="!w-2.5 !h-2.5 !bg-slate-400 !border-2 !border-slate-900 hover:!bg-white hover:!scale-125 transition-transform"
      />
      <Handle
        type="source"
        position={Position.Bottom}
        id="bottom-source"
        className="!w-2.5 !h-2.5 !bg-slate-400 !border-2 !border-slate-900 hover:!bg-white hover:!scale-125 transition-transform"
      />
    </div>
  );
});

CustomNodeCard.displayName = 'CustomNodeCard';
export default CustomNodeCard;
