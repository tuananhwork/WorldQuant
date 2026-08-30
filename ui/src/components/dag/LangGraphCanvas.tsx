import React, { useState, useCallback, useMemo } from 'react';
import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
  Panel,
  useNodesState,
  useEdgesState,
  Node,
  Edge,
  NodeMouseHandler,
  BackgroundVariant,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';

import {
  Play,
  Pause,
  RotateCcw,
  ShieldAlert,
  CheckCircle,
  Activity,
  Layers,
} from 'lucide-react';

import { CustomNodeCard } from './CustomNodeCard';
import { NodeInspectorDrawer } from './NodeInspectorDrawer';
import {
  INITIAL_NODES,
  INITIAL_EDGES,
  LangGraphNodeData,
  NodeStatus,
  PhaseId,
  PHASE_CONFIGS,
} from './types';
import { cn } from '@/lib/utils';

// Register custom node types for React Flow
const nodeTypes = {
  customNode: CustomNodeCard as any,
};

// Step order for sequence simulation
const SIMULATION_SEQUENCE = [
  'load_policy',
  'load_catalog',
  'research_agent',
  'research_manager',
  'hypothesis_agent',
  'planner_agent',
  'expression_agent',
  'static_validate',
  'dedupe',
  'browser_simulate',
  'evaluate',
  'analyze',
  'research_decision',
  ['robustness_agent', 'promotion_agent'],
  'submit_preflight',
  'browser_submit',
  'reconcile',
  'persist_memory',
];

export interface LangGraphCanvasProps {
  className?: string;
  nodeStates?: Record<string, { status: string; duration_ms?: number; payload?: any }>;
  onNodeSelect?: (nodeData: LangGraphNodeData | null) => void;
}

export const LangGraphCanvas: React.FC<LangGraphCanvasProps> = ({
  className,
  nodeStates,
  onNodeSelect,
}) => {
  const [nodes, setNodes, onNodesChange] = useNodesState<Node<LangGraphNodeData>>(
    INITIAL_NODES as unknown as Node<LangGraphNodeData>[]
  );
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>(INITIAL_EDGES);

  const [selectedNode, setSelectedNode] = useState<LangGraphNodeData | null>(null);
  const [isSimulating, setIsSimulating] = useState(false);
  const [selectedPhase, setSelectedPhase] = useState<PhaseId | 'ALL'>('ALL');
  const [simIndex, setSimIndex] = useState<number>(0);

  // Node selection handler
  const handleNodeClick: NodeMouseHandler = useCallback(
    (_, node) => {
      const nodeData = node.data as LangGraphNodeData;
      setSelectedNode(nodeData);
      if (onNodeSelect) {
        onNodeSelect(nodeData);
      }
    },
    [onNodeSelect]
  );

  // Close drawer
  const handleCloseDrawer = useCallback(() => {
    setSelectedNode(null);
    if (onNodeSelect) {
      onNodeSelect(null);
    }
  }, [onNodeSelect]);

  // Update status of specific node
  const updateNodeStatus = useCallback(
    (nodeId: string, newStatus: NodeStatus, duration?: string) => {
      setNodes((nds) =>
        nds.map((n) => {
          if (n.id === nodeId) {
            const updatedData: LangGraphNodeData = {
              ...n.data,
              status: newStatus,
              duration: duration ?? n.data.duration,
            };
            return { ...n, data: updatedData };
          }
          return n;
        })
      );

      // Update connected edges animation status
      setEdges((eds) =>
        eds.map((e) => {
          if (e.source === nodeId || e.target === nodeId) {
            return {
              ...e,
              animated: newStatus === 'RUNNING',
            };
          }
          return e;
        })
      );
    },
    [setNodes, setEdges]
  );

  // Set all node statuses
  const setAllStatus = useCallback(
    (status: NodeStatus) => {
      setNodes((nds) =>
        nds.map((n) => ({
          ...n,
          data: {
            ...n.data,
            status,
            duration: status === 'PENDING' ? '--' : n.data.duration,
          },
        }))
      );
      setEdges((eds) =>
        eds.map((e) => ({
          ...e,
          animated: status === 'RUNNING',
        }))
      );
    },
    [setNodes, setEdges]
  );

  // Simulation runner step-by-step
  const stepSimulation = useCallback(() => {
    if (simIndex >= SIMULATION_SEQUENCE.length) {
      setIsSimulating(false);
      return;
    }

    const currentItem = SIMULATION_SEQUENCE[simIndex];
    const nodeIdsToRun = Array.isArray(currentItem) ? currentItem : [currentItem];

    // Mark current item RUNNING
    nodeIdsToRun.forEach((id) => {
      updateNodeStatus(id, 'RUNNING');
    });

    // Mark previous step items SUCCEEDED
    if (simIndex > 0) {
      const prevItem = SIMULATION_SEQUENCE[simIndex - 1];
      const prevIds = Array.isArray(prevItem) ? prevItem : [prevItem];
      prevIds.forEach((id) => {
        updateNodeStatus(id, 'SUCCEEDED', '1.24s');
      });
    }

    setSimIndex((prev) => prev + 1);
  }, [simIndex, updateNodeStatus]);

  // Handle simulation play/pause toggle
  const toggleSimulation = useCallback(() => {
    if (!isSimulating) {
      setIsSimulating(true);
    } else {
      setIsSimulating(false);
    }
  }, [isSimulating]);

  // Sync real-time SSE stream nodeStates to React Flow canvas nodes & edges
  React.useEffect(() => {
    if (!nodeStates || Object.keys(nodeStates).length === 0) return;

    setNodes((nds) =>
      nds.map((n) => {
        const state = nodeStates[n.id];
        if (state) {
          const formattedDuration = state.duration_ms
            ? `${(state.duration_ms / 1000).toFixed(2)}s`
            : n.data.duration;
          return {
            ...n,
            data: {
              ...n.data,
              status: (state.status as NodeStatus) || n.data.status,
              duration: formattedDuration,
              payload: state.payload ?? n.data.payload,
            },
          };
        }
        return n;
      })
    );

    setEdges((eds) =>
      eds.map((e) => {
        const sourceState = nodeStates[e.source];
        const targetState = nodeStates[e.target];
        const isRunning =
          sourceState?.status === 'RUNNING' || targetState?.status === 'RUNNING';
        return {
          ...e,
          animated: isRunning,
        };
      })
    );
  }, [nodeStates, setNodes, setEdges]);

  // Effect for automatic simulation stepping when active
  React.useEffect(() => {
    let timer: NodeJS.Timeout;
    if (isSimulating) {
      timer = setTimeout(() => {
        stepSimulation();
      }, 1500);
    }
    return () => clearTimeout(timer);
  }, [isSimulating, stepSimulation]);

  // Filter nodes display dimming based on selected phase
  const styledNodes = useMemo(() => {
    if (selectedPhase === 'ALL') return nodes;
    return nodes.map((node) => {
      const isMatch = node.data.phase === selectedPhase;
      return {
        ...node,
        style: {
          ...node.style,
          opacity: isMatch ? 1 : 0.25,
          filter: isMatch ? 'none' : 'grayscale(80%)',
          transition: 'all 0.3s ease',
        },
      };
    });
  }, [nodes, selectedPhase]);

  // Sync selected node state if node list changes
  const activeSelectedNodeData = useMemo(() => {
    if (!selectedNode) return null;
    const current = nodes.find((n) => n.id === selectedNode.id);
    return current ? (current.data as LangGraphNodeData) : selectedNode;
  }, [selectedNode, nodes]);

  return (
    <div
      className={cn(
        'relative w-full h-[620px] rounded-xl border border-slate-800 bg-slate-950 overflow-hidden shadow-2xl flex flex-col',
        className
      )}
    >
      {/* Top Header / Control Toolbar */}
      <div className="p-3 border-b border-slate-800 bg-slate-900/80 backdrop-blur-md flex flex-wrap items-center justify-between gap-3 z-10">
        {/* Title & Phase Legend Filters */}
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2">
            <Layers className="w-5 h-5 text-indigo-400" />
            <h2 className="text-sm font-bold text-slate-100 tracking-tight">
              LangGraph State Machine
            </h2>
            <span className="px-2 py-0.5 rounded-full bg-slate-800 text-slate-400 text-[10px] font-mono border border-slate-700">
              19 Nodes • 5 Phases
            </span>
          </div>

          {/* Phase Filter Tabs */}
          <div className="hidden lg:flex items-center gap-1 bg-slate-950/80 p-1 rounded-lg border border-slate-800 text-[11px]">
            <button
              onClick={() => setSelectedPhase('ALL')}
              className={cn(
                'px-2 py-0.5 rounded font-medium transition-colors',
                selectedPhase === 'ALL'
                  ? 'bg-indigo-600 text-white shadow'
                  : 'text-slate-400 hover:text-slate-200'
              )}
            >
              All Phases
            </button>
            {(Object.keys(PHASE_CONFIGS) as PhaseId[]).map((pKey) => {
              const cfg = PHASE_CONFIGS[pKey];
              return (
                <button
                  key={pKey}
                  onClick={() => setSelectedPhase(pKey)}
                  className={cn(
                    'px-2 py-0.5 rounded font-medium transition-colors truncate max-w-[120px]',
                    selectedPhase === pKey
                      ? 'bg-slate-800 text-slate-100 border border-slate-700'
                      : 'text-slate-400 hover:text-slate-200'
                  )}
                  title={cfg.name}
                >
                  {cfg.badge}
                </button>
              );
            })}
          </div>
        </div>

        {/* Simulation & State Controls */}
        <div className="flex items-center gap-2">
          {/* Simulation Toggle Button */}
          <button
            onClick={toggleSimulation}
            className={cn(
              'flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold shadow transition-all',
              isSimulating
                ? 'bg-amber-600 hover:bg-amber-500 text-white ring-2 ring-amber-400/50 animate-pulse'
                : 'bg-indigo-600 hover:bg-indigo-500 text-white'
            )}
          >
            {isSimulating ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
            {isSimulating ? 'Pause Loop' : 'Simulate Run'}
          </button>

          {/* Preset State Buttons */}
          <div className="flex items-center gap-1 bg-slate-950/80 p-1 rounded-lg border border-slate-800 text-[11px]">
            <button
              onClick={() => setAllStatus('SUCCEEDED')}
              className="px-2 py-1 rounded text-emerald-400 hover:bg-emerald-950/50 transition-colors flex items-center gap-1"
              title="Set All Nodes to SUCCEEDED"
            >
              <CheckCircle className="w-3 h-3" /> All Passed
            </button>
            <button
              onClick={() => {
                updateNodeStatus('browser_simulate', 'RUNNING');
                updateNodeStatus('evaluate', 'PENDING');
              }}
              className="px-2 py-1 rounded text-blue-400 hover:bg-blue-950/50 transition-colors flex items-center gap-1"
              title="Set Active Node to RUNNING"
            >
              <Activity className="w-3 h-3" /> Pulse Running
            </button>
            <button
              onClick={() => updateNodeStatus('submit_preflight', 'BLOCKED', '0.05s')}
              className="px-2 py-1 rounded text-rose-400 hover:bg-rose-950/50 transition-colors flex items-center gap-1"
              title="Set Safety Node to BLOCKED"
            >
              <ShieldAlert className="w-3 h-3" /> Block Safety
            </button>
            <button
              onClick={() => {
                setSimIndex(0);
                setIsSimulating(false);
                setAllStatus('PENDING');
                updateNodeStatus('load_policy', 'SUCCEEDED', '0.15s');
                updateNodeStatus('load_catalog', 'SUCCEEDED', '0.32s');
              }}
              className="px-2 py-1 rounded text-slate-400 hover:bg-slate-800 transition-colors flex items-center gap-1"
              title="Reset All States"
            >
              <RotateCcw className="w-3 h-3" /> Reset
            </button>
          </div>
        </div>
      </div>

      {/* Main React Flow Canvas Area */}
      <div className="flex-1 w-full h-full relative">
        <ReactFlow
          nodes={styledNodes}
          edges={edges}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onNodeClick={handleNodeClick}
          nodeTypes={nodeTypes as any}
          fitView
          fitViewOptions={{ padding: 0.2 }}
          minZoom={0.2}
          maxZoom={1.5}
          defaultViewport={{ x: 0, y: 0, zoom: 0.7 }}
          proOptions={{ hideAttribution: true }}
          className="bg-slate-950"
        >
          {/* Subtle Dark Dot Grid Background */}
          <Background
            variant={BackgroundVariant.Dots}
            color="#334155"
            gap={20}
            size={1.5}
          />

          {/* Styled Canvas Navigation Controls */}
          <Controls className="bg-slate-900 border-slate-800 text-slate-200 fill-slate-200 shadow-xl rounded-lg overflow-hidden" />

          {/* Canvas MiniMap */}
          <MiniMap
            nodeColor={(node) => {
              const data = node.data as LangGraphNodeData;
              if (data?.status === 'RUNNING') return '#3b82f6';
              if (data?.status === 'SUCCEEDED') return '#10b981';
              if (data?.status === 'BLOCKED') return '#f43f5e';
              return '#475569';
            }}
            maskColor="rgba(15, 23, 42, 0.75)"
            className="bg-slate-900 border border-slate-800 rounded-lg overflow-hidden"
          />

          {/* Bottom Phase Legend Panel */}
          <Panel position="bottom-center" className="mb-3">
            <div className="flex flex-wrap items-center gap-3 px-4 py-2 rounded-full bg-slate-900/90 border border-slate-800 backdrop-blur-md text-[11px] shadow-xl">
              {(Object.keys(PHASE_CONFIGS) as PhaseId[]).map((pKey) => {
                const cfg = PHASE_CONFIGS[pKey];
                return (
                  <div key={pKey} className="flex items-center gap-1.5">
                    <span className={cn('w-2.5 h-2.5 rounded-full', cfg.headerBg)} />
                    <span className="text-slate-300 font-medium">{cfg.badge}</span>
                  </div>
                );
              })}
            </div>
          </Panel>
        </ReactFlow>

        {/* Slide-Over Node Inspector Drawer */}
        <NodeInspectorDrawer
          node={activeSelectedNodeData}
          onClose={handleCloseDrawer}
        />
      </div>
    </div>
  );
};

export default LangGraphCanvas;