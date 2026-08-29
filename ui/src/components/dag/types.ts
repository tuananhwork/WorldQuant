import { Node, Edge } from '@xyflow/react';

export type NodeStatus = 'PENDING' | 'RUNNING' | 'SUCCEEDED' | 'BLOCKED';

export type PhaseId = 'phase1' | 'phase2' | 'phase3' | 'phase4' | 'phase5';

export interface PhaseConfig {
  id: PhaseId;
  name: string;
  badge: string;
  color: string;
  headerBg: string;
  badgeBg: string;
  badgeText: string;
  glowColor: string;
}

export interface LangGraphNodePayload {
  input_schema?: Record<string, unknown>;
  output_schema?: Record<string, unknown>;
  state_diff?: Record<string, unknown>;
  config?: Record<string, unknown>;
  error?: string | null;
  metrics?: Record<string, unknown> | string[];
  [key: string]: unknown;
}

export interface LangGraphNodeData extends Record<string, unknown> {
  id: string;
  title: string;
  phase: PhaseId;
  phaseName: string;
  category: string;
  status: NodeStatus;
  duration?: string;
  auditHash?: string;
  payload?: LangGraphNodePayload;
  iconName?: string;
}

export type CustomNode = Node<LangGraphNodeData, 'customNode'>;

export const PHASE_CONFIGS: Record<PhaseId, PhaseConfig> = {
  phase1: {
    id: 'phase1',
    name: 'Phase 1: Setup',
    badge: 'Setup',
    color: 'border-cyan-500',
    headerBg: 'bg-gradient-to-r from-cyan-500 to-blue-500',
    badgeBg: 'bg-cyan-500/10 border-cyan-500/30',
    badgeText: 'text-cyan-400',
    glowColor: 'rgba(6, 182, 212, 0.4)',
  },
  phase2: {
    id: 'phase2',
    name: 'Phase 2: AI Discovery',
    badge: 'AI Discovery',
    color: 'border-purple-500',
    headerBg: 'bg-gradient-to-r from-purple-500 to-indigo-500',
    badgeBg: 'bg-purple-500/10 border-purple-500/30',
    badgeText: 'text-purple-400',
    glowColor: 'rgba(168, 85, 247, 0.4)',
  },
  phase3: {
    id: 'phase3',
    name: 'Phase 3: AST Validation',
    badge: 'AST Validation',
    color: 'border-amber-500',
    headerBg: 'bg-gradient-to-r from-amber-500 to-yellow-500',
    badgeBg: 'bg-amber-500/10 border-amber-500/30',
    badgeText: 'text-amber-400',
    glowColor: 'rgba(245, 158, 11, 0.4)',
  },
  phase4: {
    id: 'phase4',
    name: 'Phase 4: Simulation & Evaluation',
    badge: 'Sim & Eval',
    color: 'border-emerald-500',
    headerBg: 'bg-gradient-to-r from-emerald-500 to-teal-500',
    badgeBg: 'bg-emerald-500/10 border-emerald-500/30',
    badgeText: 'text-emerald-400',
    glowColor: 'rgba(16, 185, 129, 0.4)',
  },
  phase5: {
    id: 'phase5',
    name: 'Phase 5: Safety & Submit',
    badge: 'Safety & Submit',
    color: 'border-rose-500',
    headerBg: 'bg-gradient-to-r from-rose-500 to-red-500',
    badgeBg: 'bg-rose-500/10 border-rose-500/30',
    badgeText: 'text-rose-400',
    glowColor: 'rgba(244, 63, 94, 0.4)',
  },
};

export const INITIAL_NODES: CustomNode[] = [
  // --- Phase 1: Setup (Row 1, Y=60) ---
  {
    id: 'load_policy',
    type: 'customNode',
    position: { x: 50, y: 60 },
    data: {
      id: 'load_policy',
      title: 'load_policy',
      phase: 'phase1',
      phaseName: 'Phase 1: Setup',
      category: 'Setup',
      status: 'SUCCEEDED',
      duration: '0.15s',
      auditHash: '0xa1b2c3d4e5f67890123456789abcdef0123456789abcdef0123456789abcdef0',
      iconName: 'load_policy',
      payload: {
        policy_name: 'WorldQuant BRAIN V1',
        max_turn_count: 10,
        target_sharpe: 1.55,
        decay_days: 5,
        allow_browser_submit: false,
      },
    },
  },
  {
    id: 'load_catalog',
    type: 'customNode',
    position: { x: 250, y: 60 },
    data: {
      id: 'load_catalog',
      title: 'load_catalog',
      phase: 'phase1',
      phaseName: 'Phase 1: Setup',
      category: 'Setup',
      status: 'SUCCEEDED',
      duration: '0.32s',
      auditHash: '0xb2c3d4e5f67890123456789abcdef0123456789abcdef0123456789abcdef01',
      iconName: 'load_catalog',
      payload: {
        fields_loaded: 1420,
        operators_loaded: 85,
        region: 'USA',
        universe: 'TOP3000',
        decay_modes: ['linear', 'exponential'],
      },
    },
  },

  // --- Phase 2: AI Discovery (Row 1, Y=60) ---
  {
    id: 'research_agent',
    type: 'customNode',
    position: { x: 450, y: 60 },
    data: {
      id: 'research_agent',
      title: 'research_agent',
      phase: 'phase2',
      phaseName: 'Phase 2: AI Discovery',
      category: 'AI Discovery',
      status: 'SUCCEEDED',
      duration: '3.42s',
      auditHash: '0xc3d4e5f67890123456789abcdef0123456789abcdef0123456789abcdef012',
      iconName: 'research_agent',
      payload: {
        sources: ['allowlist/arxiv_quant.pdf', 'snapshot_042.json'],
        signals_extracted: 14,
        lookahead_clean: true,
        citation_count: 5,
      },
    },
  },
  {
    id: 'research_manager',
    type: 'customNode',
    position: { x: 650, y: 60 },
    data: {
      id: 'research_manager',
      title: 'research_manager',
      phase: 'phase2',
      phaseName: 'Phase 2: AI Discovery',
      category: 'AI Discovery',
      status: 'SUCCEEDED',
      duration: '1.18s',
      auditHash: '0xd4e5f67890123456789abcdef0123456789abcdef0123456789abcdef0123',
      iconName: 'research_manager',
      payload: {
        directive: 'Focus on momentum decay & volume interaction',
        priority_rank: 'HIGH',
        theme: 'Price Volume Interactions',
        max_depth: 3,
      },
    },
  },
  {
    id: 'hypothesis_agent',
    type: 'customNode',
    position: { x: 850, y: 60 },
    data: {
      id: 'hypothesis_agent',
      title: 'hypothesis_agent',
      phase: 'phase2',
      phaseName: 'Phase 2: AI Discovery',
      category: 'AI Discovery',
      status: 'SUCCEEDED',
      duration: '2.05s',
      auditHash: '0xe5f67890123456789abcdef0123456789abcdef0123456789abcdef01234',
      iconName: 'hypothesis_agent',
      payload: {
        hypothesis: 'Volume weighted momentum reversion over 10-day lookback',
        confidence_score: 0.88,
        rationale: 'Volume surges predict short term reversal in mega-cap equities',
      },
    },
  },
  {
    id: 'planner_agent',
    type: 'customNode',
    position: { x: 1050, y: 60 },
    data: {
      id: 'planner_agent',
      title: 'planner_agent',
      phase: 'phase2',
      phaseName: 'Phase 2: AI Discovery',
      category: 'AI Discovery',
      status: 'SUCCEEDED',
      duration: '0.94s',
      auditHash: '0xf67890123456789abcdef0123456789abcdef0123456789abcdef012345',
      iconName: 'planner_agent',
      payload: {
        strategy: 'Rank-based normalization',
        operators: ['rank', 'ts_arg_max', 'stddev', 'correlation'],
        target_field: 'volume',
      },
    },
  },
  {
    id: 'expression_agent',
    type: 'customNode',
    position: { x: 1250, y: 60 },
    data: {
      id: 'expression_agent',
      title: 'expression_agent',
      phase: 'phase2',
      phaseName: 'Phase 2: AI Discovery',
      category: 'AI Discovery',
      status: 'SUCCEEDED',
      duration: '1.84s',
      auditHash: '0x7890123456789abcdef0123456789abcdef0123456789abcdef0123456',
      iconName: 'expression_agent',
      payload: {
        expression: 'rank(ts_arg_max(volume, 10)) / rank(close - open)',
        ast_depth: 3,
        tokens: ['rank', 'ts_arg_max', 'volume', 'close', 'open'],
      },
    },
  },

  // --- Phase 3: AST Validation (Row 1, Y=60) ---
  {
    id: 'static_validate',
    type: 'customNode',
    position: { x: 1450, y: 60 },
    data: {
      id: 'static_validate',
      title: 'static_validate',
      phase: 'phase3',
      phaseName: 'Phase 3: AST Validation',
      category: 'AST Validation',
      status: 'SUCCEEDED',
      duration: '0.08s',
      auditHash: '0x890123456789abcdef0123456789abcdef0123456789abcdef01234567',
      iconName: 'static_validate',
      payload: {
        syntax_valid: true,
        fields_valid: true,
        max_lookback_ok: true,
        errors: [],
      },
    },
  },
  {
    id: 'dedupe',
    type: 'customNode',
    position: { x: 1650, y: 60 },
    data: {
      id: 'dedupe',
      title: 'dedupe',
      phase: 'phase3',
      phaseName: 'Phase 3: AST Validation',
      category: 'AST Validation',
      status: 'SUCCEEDED',
      duration: '0.12s',
      auditHash: '0x90123456789abcdef0123456789abcdef0123456789abcdef012345678',
      iconName: 'dedupe',
      payload: {
        fingerprint: 'fp_8a92f01c',
        is_duplicate: false,
        similarity_score: 0.12,
        history_matches: 0,
      },
    },
  },

  // --- Phase 4: Simulation & Evaluation (Row 2, Y=320) ---
  {
    id: 'browser_simulate',
    type: 'customNode',
    position: { x: 50, y: 320 },
    data: {
      id: 'browser_simulate',
      title: 'browser_simulate',
      phase: 'phase4',
      phaseName: 'Phase 4: Simulation & Evaluation',
      category: 'Sim & Eval',
      status: 'RUNNING',
      duration: '4.65s',
      auditHash: '0x0123456789abcdef0123456789abcdef0123456789abcdef0123456789',
      iconName: 'browser_simulate',
      payload: {
        session_id: 'sim_98124',
        status: 'SIMULATING',
        cdp_port: 9222,
        current_step: 'Running backtest simulation on WorldQuant BRAIN',
        progress: 68,
      },
    },
  },
  {
    id: 'evaluate',
    type: 'customNode',
    position: { x: 250, y: 320 },
    data: {
      id: 'evaluate',
      title: 'evaluate',
      phase: 'phase4',
      phaseName: 'Phase 4: Simulation & Evaluation',
      category: 'Sim & Eval',
      status: 'PENDING',
      duration: '--',
      auditHash: '0x123456789abcdef0123456789abcdef0123456789abcdef0123456789a',
      iconName: 'evaluate',
      payload: {
        target_sharpe: 1.55,
        max_turnover: 0.30,
        max_drawdown: 0.15,
        metrics_pending: true,
      },
    },
  },
  {
    id: 'analyze',
    type: 'customNode',
    position: { x: 450, y: 320 },
    data: {
      id: 'analyze',
      title: 'analyze',
      phase: 'phase4',
      phaseName: 'Phase 4: Simulation & Evaluation',
      category: 'Sim & Eval',
      status: 'PENDING',
      duration: '--',
      auditHash: '0x23456789abcdef0123456789abcdef0123456789abcdef0123456789ab',
      iconName: 'analyze',
      payload: {
        metrics: { sharpe: 1.88, returns: 0.15, fitness: 1.65, turnover: 0.28, margin: 0.0015 },
        decomposition: 'factor_exposure',
      },
    },
  },
  {
    id: 'research_decision',
    type: 'customNode',
    position: { x: 650, y: 320 },
    data: {
      id: 'research_decision',
      title: 'research_decision',
      phase: 'phase4',
      phaseName: 'Phase 4: Simulation & Evaluation',
      category: 'Sim & Eval',
      status: 'PENDING',
      duration: '--',
      auditHash: '0x3456789abcdef0123456789abcdef0123456789abcdef0123456789abc',
      iconName: 'research_decision',
      payload: {
        decision_threshold: 0.75,
        auto_promote: true,
        review_required: false,
      },
    },
  },

  // --- Phase 5: Safety & Submit (Row 2, Y=240 & Y=400 split) ---
  {
    id: 'robustness_agent',
    type: 'customNode',
    position: { x: 850, y: 240 },
    data: {
      id: 'robustness_agent',
      title: 'robustness_agent',
      phase: 'phase5',
      phaseName: 'Phase 5: Safety & Submit',
      category: 'Safety & Submit',
      status: 'PENDING',
      duration: '--',
      auditHash: '0x456789abcdef0123456789abcdef0123456789abcdef0123456789abcd',
      iconName: 'robustness_agent',
      payload: {
        decay_test: 'PENDING',
        subuniverse_test: 'PENDING',
        out_of_sample: 'PENDING',
      },
    },
  },
  {
    id: 'promotion_agent',
    type: 'customNode',
    position: { x: 850, y: 400 },
    data: {
      id: 'promotion_agent',
      title: 'promotion_agent',
      phase: 'phase5',
      phaseName: 'Phase 5: Safety & Submit',
      category: 'Safety & Submit',
      status: 'PENDING',
      duration: '--',
      auditHash: '0x56789abcdef0123456789abcdef0123456789abcdef0123456789abcde',
      iconName: 'promotion_agent',
      payload: {
        target_stage: 'SUBMIT_READY',
        approval_gate: 'AUTONOMOUS',
      },
    },
  },
  {
    id: 'submit_preflight',
    type: 'customNode',
    position: { x: 1050, y: 320 },
    data: {
      id: 'submit_preflight',
      title: 'submit_preflight',
      phase: 'phase5',
      phaseName: 'Phase 5: Safety & Submit',
      category: 'Safety & Submit',
      status: 'PENDING',
      duration: '--',
      auditHash: '0x6789abcdef0123456789abcdef0123456789abcdef0123456789abcdef',
      iconName: 'submit_preflight',
      payload: {
        auth_verified: true,
        autonomous_submit_enabled: false,
        write_gate: 'LOCKED',
      },
    },
  },
  {
    id: 'browser_submit',
    type: 'customNode',
    position: { x: 1250, y: 320 },
    data: {
      id: 'browser_submit',
      title: 'browser_submit',
      phase: 'phase5',
      phaseName: 'Phase 5: Safety & Submit',
      category: 'Safety & Submit',
      status: 'PENDING',
      duration: '--',
      auditHash: '0x789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0',
      iconName: 'browser_submit',
      payload: {
        submission_id: null,
        state: 'GATED_SAFETY_HOLD',
      },
    },
  },
  {
    id: 'reconcile',
    type: 'customNode',
    position: { x: 1450, y: 320 },
    data: {
      id: 'reconcile',
      title: 'reconcile',
      phase: 'phase5',
      phaseName: 'Phase 5: Safety & Submit',
      category: 'Safety & Submit',
      status: 'PENDING',
      duration: '--',
      auditHash: '0x89abcdef0123456789abcdef0123456789abcdef0123456789abcdef01',
      iconName: 'reconcile',
      payload: {
        verified_external_state: false,
        reconciliation_notes: 'Awaiting submission result',
      },
    },
  },
  {
    id: 'persist_memory',
    type: 'customNode',
    position: { x: 1650, y: 320 },
    data: {
      id: 'persist_memory',
      title: 'persist_memory',
      phase: 'phase5',
      phaseName: 'Phase 5: Safety & Submit',
      category: 'Safety & Submit',
      status: 'PENDING',
      duration: '--',
      auditHash: '0x9abcdef0123456789abcdef0123456789abcdef0123456789abcdef012',
      iconName: 'persist_memory',
      payload: {
        openviking_uri: 'viking://resources/experiments/exp_091',
        postgres_recorded: true,
        checkpoint_saved: true,
      },
    },
  },
];

export const INITIAL_EDGES: Edge[] = [
  // --- Phase 1 & Phase 2 Row 1 connections ---
  { id: 'e-load_policy-research_agent', source: 'load_policy', target: 'research_agent', sourceHandle: 'right-source', targetHandle: 'left-target', animated: false, style: { stroke: '#06b6d4', strokeWidth: 2 } },
  { id: 'e-load_catalog-hypothesis_agent', source: 'load_catalog', target: 'hypothesis_agent', sourceHandle: 'right-source', targetHandle: 'left-target', animated: false, style: { stroke: '#06b6d4', strokeWidth: 2 } },
  { id: 'e-research_agent-research_manager', source: 'research_agent', target: 'research_manager', sourceHandle: 'right-source', targetHandle: 'left-target', animated: false, style: { stroke: '#a855f7', strokeWidth: 2 } },
  { id: 'e-research_manager-hypothesis_agent', source: 'research_manager', target: 'hypothesis_agent', sourceHandle: 'right-source', targetHandle: 'left-target', animated: false, style: { stroke: '#a855f7', strokeWidth: 2 } },
  { id: 'e-hypothesis_agent-planner_agent', source: 'hypothesis_agent', target: 'planner_agent', sourceHandle: 'right-source', targetHandle: 'left-target', animated: false, style: { stroke: '#a855f7', strokeWidth: 2 } },
  { id: 'e-planner_agent-expression_agent', source: 'planner_agent', target: 'expression_agent', sourceHandle: 'right-source', targetHandle: 'left-target', animated: false, style: { stroke: '#a855f7', strokeWidth: 2 } },

  // --- Phase 2 to Phase 3 Row 1 connections ---
  { id: 'e-expression_agent-static_validate', source: 'expression_agent', target: 'static_validate', sourceHandle: 'right-source', targetHandle: 'left-target', animated: false, style: { stroke: '#f59e0b', strokeWidth: 2 } },
  { id: 'e-static_validate-dedupe', source: 'static_validate', target: 'dedupe', sourceHandle: 'right-source', targetHandle: 'left-target', animated: false, style: { stroke: '#f59e0b', strokeWidth: 2 } },

  // --- Transition Edge: Row 1 (dedupe) -> Row 2 (browser_simulate) ---
  { id: 'e-dedupe-browser_simulate', source: 'dedupe', target: 'browser_simulate', sourceHandle: 'bottom-source', targetHandle: 'top-target', animated: true, style: { stroke: '#10b981', strokeWidth: 2.5, strokeDasharray: '5,5' } },

  // --- Phase 4 Row 2 connections ---
  { id: 'e-browser_simulate-evaluate', source: 'browser_simulate', target: 'evaluate', sourceHandle: 'right-source', targetHandle: 'left-target', animated: true, style: { stroke: '#10b981', strokeWidth: 2 } },
  { id: 'e-evaluate-analyze', source: 'evaluate', target: 'analyze', sourceHandle: 'right-source', targetHandle: 'left-target', animated: false, style: { stroke: '#10b981', strokeWidth: 2 } },
  { id: 'e-analyze-research_decision', source: 'analyze', target: 'research_decision', sourceHandle: 'right-source', targetHandle: 'left-target', animated: false, style: { stroke: '#10b981', strokeWidth: 2 } },

  // --- Phase 4 to Phase 5 parallel branch connections ---
  { id: 'e-research_decision-robustness_agent', source: 'research_decision', target: 'robustness_agent', sourceHandle: 'right-source', targetHandle: 'left-target', animated: false, style: { stroke: '#f43f5e', strokeWidth: 2 } },
  { id: 'e-research_decision-promotion_agent', source: 'research_decision', target: 'promotion_agent', sourceHandle: 'right-source', targetHandle: 'left-target', animated: false, style: { stroke: '#f43f5e', strokeWidth: 2 } },

  // --- Phase 5 branch merge to submit_preflight ---
  { id: 'e-robustness_agent-submit_preflight', source: 'robustness_agent', target: 'submit_preflight', sourceHandle: 'right-source', targetHandle: 'left-target', animated: false, style: { stroke: '#f43f5e', strokeWidth: 2 } },
  { id: 'e-promotion_agent-submit_preflight', source: 'promotion_agent', target: 'submit_preflight', sourceHandle: 'right-source', targetHandle: 'left-target', animated: false, style: { stroke: '#f43f5e', strokeWidth: 2 } },

  // --- Phase 5 final sequential connections ---
  { id: 'e-submit_preflight-browser_submit', source: 'submit_preflight', target: 'browser_submit', sourceHandle: 'right-source', targetHandle: 'left-target', animated: false, style: { stroke: '#f43f5e', strokeWidth: 2 } },
  { id: 'e-browser_submit-reconcile', source: 'browser_submit', target: 'reconcile', sourceHandle: 'right-source', targetHandle: 'left-target', animated: false, style: { stroke: '#f43f5e', strokeWidth: 2 } },
  { id: 'e-reconcile-persist_memory', source: 'reconcile', target: 'persist_memory', sourceHandle: 'right-source', targetHandle: 'left-target', animated: false, style: { stroke: '#f43f5e', strokeWidth: 2 } },
];