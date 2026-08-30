import { useEffect, useState, useRef, useCallback } from 'react';

export interface NodeStartEvent {
  event: 'node_start';
  run_id: string;
  iteration_id?: string;
  node: string;
  timestamp: string;
  input_summary?: Record<string, unknown>;
  payload?: Record<string, unknown>;
}

export interface NodeCompleteEvent {
  event: 'node_complete';
  run_id: string;
  iteration_id?: string;
  node: string;
  duration_ms: number;
  status: 'SUCCEEDED' | string;
  audit_event?: {
    stage?: string;
    event?: string;
    event_hash?: string;
  };
  metrics?: {
    sharpe?: number;
    fitness?: number;
    turnover?: number;
    margin?: number;
    drawdown?: number;
    returns?: number;
    [key: string]: unknown;
  };
  payload?: Record<string, unknown>;
}

export interface NodeBlockedEvent {
  event: 'node_blocked';
  run_id: string;
  iteration_id?: string;
  node: string;
  reason: string;
  details?: string;
  status: 'BLOCKED' | string;
  payload?: Record<string, unknown>;
}

export interface QuotaUpdateEvent {
  event: 'quota_update';
  daily_simulations_used?: number;
  daily_simulations_limit?: number;
  duration_budget_seconds_left?: number;
  [key: string]: unknown;
}

export interface PingEvent {
  event: 'ping';
  timestamp?: string;
}

export interface ConnectedEvent {
  event: 'connected';
  run_id?: string;
  timestamp?: string;
  status?: string;
}

export type SSEEventData =
  | NodeStartEvent
  | NodeCompleteEvent
  | NodeBlockedEvent
  | QuotaUpdateEvent
  | PingEvent
  | ConnectedEvent;

export interface SSELogEvent {
  id: string;
  timestamp: string;
  node: string;
  event: string;
  status: string;
  duration_ms?: number;
  payload?: Record<string, unknown>;
  rawEvent?: SSEEventData;
}

export type SSEConnectionStatus = 'idle' | 'connecting' | 'connected' | 'error' | 'closed';

export interface UseSSEStreamOptions {
  maxEvents?: number;
  onEvent?: (event: SSEEventData) => void;
}

export interface UseSSEStreamReturn {
  events: SSEEventData[];
  logs: SSELogEvent[];
  lastEvent: SSEEventData | null;
  activeNode: string | null;
  currentNode: string | null;
  nodeStates: Record<string, { status: string; duration_ms?: number; payload?: unknown }>;
  isConnected: boolean;
  status: SSEConnectionStatus;
  error: Error | null;
  latestQuota: QuotaUpdateEvent | null;
  clearEvents: () => void;
  reconnect: () => void;
}

const DEFAULT_MAX_EVENTS = 500;

export function useSSEStream(
  runId: string | null,
  options: UseSSEStreamOptions = {}
): UseSSEStreamReturn {
  const { maxEvents = DEFAULT_MAX_EVENTS, onEvent } = options;

  const [events, setEvents] = useState<SSEEventData[]>([]);
  const [logs, setLogs] = useState<SSELogEvent[]>([]);
  const [lastEvent, setLastEvent] = useState<SSEEventData | null>(null);
  const [activeNode, setActiveNode] = useState<string | null>(null);
  const [nodeStates, setNodeStates] = useState<
    Record<string, { status: string; duration_ms?: number; payload?: unknown }>
  >({});
  const [status, setStatus] = useState<SSEConnectionStatus>('idle');
  const [error, setError] = useState<Error | null>(null);
  const [latestQuota, setLatestQuota] = useState<QuotaUpdateEvent | null>(null);
  const [reconnectNonce, setReconnectNonce] = useState(0);

  const eventSourceRef = useRef<EventSource | null>(null);
  const reconnectTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const retryDelayRef = useRef<number>(1000);
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;

  const clearEvents = useCallback(() => {
    setEvents([]);
    setLogs([]);
    setLastEvent(null);
    setNodeStates({});
    setActiveNode(null);
  }, []);

  const reconnect = useCallback(() => {
    retryDelayRef.current = 1000;
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current);
      reconnectTimeoutRef.current = null;
    }
    setReconnectNonce((prev) => prev + 1);
  }, []);

  useEffect(() => {
    if (!runId) {
      setStatus('idle');
      setError(null);
      retryDelayRef.current = 1000;
      return;
    }

    setStatus('connecting');
    setError(null);

    // Initial hydration of past audit events from REST API
    fetch(`/api/events?run_id=${encodeURIComponent(runId)}`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data && Array.isArray(data.events)) {
          const initialStates: Record<string, { status: string; payload?: unknown }> = {};
          const initialLogs: SSELogEvent[] = [];

          data.events.forEach((evt: { event_id?: string; node?: string; event_type?: string; occurred_at?: string; payload?: Record<string, unknown> }) => {
            const nodeName = evt.node || 'system';
            const evtType = evt.event_type || 'audit';
            const evtStatus = evtType.includes('BLOCKED')
              ? 'BLOCKED'
              : evtType.includes('START')
              ? 'RUNNING'
              : 'SUCCEEDED';

            initialStates[nodeName] = { status: evtStatus, payload: evt.payload };

            initialLogs.push({
              id: evt.event_id || `rest-${Math.random()}`,
              timestamp: evt.occurred_at || new Date().toISOString(),
              node: nodeName,
              event: evtType,
              status: evtStatus,
              payload: evt.payload,
            });
          });

          setNodeStates((prev) => ({ ...initialStates, ...prev }));
          setLogs((prev) => (prev.length === 0 ? initialLogs : prev));
        }
      })
      .catch((err) => {
        console.warn('Failed to hydrate historical audit events:', err);
      });

    // Setup SSE connection
    const streamUrl = `/api/runs/${encodeURIComponent(runId)}/stream`;
    const es = new EventSource(streamUrl);
    eventSourceRef.current = es;

    const handleIncomingEvent = (parsedData: SSEEventData) => {
      setLastEvent(parsedData);
      setEvents((prev) => [...prev.slice(-(maxEvents - 1)), parsedData]);

      const timestamp = (parsedData as { timestamp?: string }).timestamp || new Date().toISOString();
      const nodeName = (parsedData as { node?: string }).node || 'system';
      const eventType = parsedData.event;
      let eventStatus = 'INFO';
      let durationMs: number | undefined;

      if (eventType === 'node_start') {
        const startEvt = parsedData as NodeStartEvent;
        setActiveNode(startEvt.node);
        eventStatus = 'RUNNING';
        setNodeStates((prev) => ({
          ...prev,
          [startEvt.node]: { status: 'RUNNING', payload: startEvt.input_summary || startEvt.payload },
        }));
      } else if (eventType === 'node_complete') {
        const compEvt = parsedData as NodeCompleteEvent;
        setActiveNode(null);
        eventStatus = 'SUCCEEDED';
        durationMs = compEvt.duration_ms;
        setNodeStates((prev) => ({
          ...prev,
          [compEvt.node]: {
            status: 'SUCCEEDED',
            duration_ms: compEvt.duration_ms,
            payload: compEvt.metrics || compEvt.payload,
          },
        }));
      } else if (eventType === 'node_blocked') {
        const blockEvt = parsedData as NodeBlockedEvent;
        setActiveNode(null);
        eventStatus = 'BLOCKED';
        setNodeStates((prev) => ({
          ...prev,
          [blockEvt.node]: {
            status: 'BLOCKED',
            payload: { reason: blockEvt.reason, details: blockEvt.details },
          },
        }));
      } else if (eventType === 'quota_update') {
        const quotaEvt = parsedData as QuotaUpdateEvent;
        setLatestQuota(quotaEvt);
        eventStatus = 'QUOTA';
      } else if (eventType === 'ping') {
        eventStatus = 'PING';
      }

      const logItem: SSELogEvent = {
        id: `sse-${Date.now()}-${Math.random().toString(36).substring(2, 7)}`,
        timestamp,
        node: nodeName,
        event: eventType,
        status: eventStatus,
        duration_ms: durationMs,
        payload: (parsedData as Record<string, unknown>),
        rawEvent: parsedData,
      };

      setLogs((prev) => [logItem, ...prev.slice(0, maxEvents - 1)]);
      onEventRef.current?.(parsedData);
    };

    es.onopen = () => {
      retryDelayRef.current = 1000;
      setStatus('connected');
      setError(null);
    };

    es.onerror = (e) => {
      console.warn('SSE stream error:', e);
      setStatus('error');
      setError(new Error(`SSE stream disconnected for run ${runId}`));
      try {
        es.close();
      } catch (_) {}
      eventSourceRef.current = null;

      const currentDelay = retryDelayRef.current;
      retryDelayRef.current = Math.min(16000, currentDelay * 2);

      if (!reconnectTimeoutRef.current) {
        reconnectTimeoutRef.current = setTimeout(() => {
          reconnectTimeoutRef.current = null;
          setReconnectNonce((prev) => prev + 1);
        }, currentDelay);
      }
    };

    const eventNames = ['node_start', 'node_complete', 'node_blocked', 'quota_update', 'ping', 'connected'];
    const listeners: Array<[string, (e: MessageEvent) => void]> = eventNames.map((name) => [
      name,
      (e: MessageEvent) => {
        try {
          const parsed = JSON.parse(e.data);
          const evtData: SSEEventData = { event: name as SSEEventData['event'], ...parsed };
          handleIncomingEvent(evtData);
        } catch (err) {
          console.error(`Error parsing SSE event ${name}:`, err);
        }
      },
    ]);

    listeners.forEach(([name, listener]) => {
      es.addEventListener(name, listener as EventListener);
    });

    const genericHandler = (e: MessageEvent) => {
      try {
        const parsed = JSON.parse(e.data);
        if (parsed && typeof parsed === 'object' && 'event' in parsed) {
          handleIncomingEvent(parsed as SSEEventData);
        }
      } catch {
        // ignore non-json messages
      }
    };
    es.addEventListener('message', genericHandler);

    return () => {
      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current);
        reconnectTimeoutRef.current = null;
      }
      listeners.forEach(([name, listener]) => {
        es.removeEventListener(name, listener as EventListener);
      });
      es.removeEventListener('message', genericHandler);
      es.close();
      eventSourceRef.current = null;
      setStatus('closed');
    };
  }, [runId, reconnectNonce, maxEvents]);

  return {
    events,
    logs,
    lastEvent,
    activeNode,
    currentNode: activeNode,
    nodeStates,
    isConnected: status === 'connected',
    status,
    error,
    latestQuota,
    clearEvents,
    reconnect,
  };
}