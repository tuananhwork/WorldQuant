import { useEffect, useState, useCallback, useRef } from 'react';

export interface SystemTelemetry {
  status: 'RUNNING' | 'PAUSED' | 'EMERGENCY_STOPPED' | 'IDLE' | string;
  emergency_stop: boolean;
  paused: boolean;
  policy_approval: boolean;
  autonomous_submit_enabled: boolean;
  daily_simulations_used: number;
  daily_simulations_limit: number;
  duration_budget_seconds_left: number;
  pass_yield_pct: number;
  total_runs: number;
  active_runs: number;
  total_candidates: number;
  total_simulations: number;
  total_evaluations: number;
  database_connected: boolean;
}

export interface UseTelemetryOptions {
  pollingIntervalMs?: number;
  enabled?: boolean;
}

export interface UseTelemetryReturn {
  stats: SystemTelemetry | null;
  telemetry: SystemTelemetry | null;
  loading: boolean;
  error: Error | null;
  refetch: () => Promise<void>;
  toggleEmergencyStop: (currentlyActive?: boolean) => Promise<boolean>;
  togglePause: (currentlyPaused?: boolean) => Promise<boolean>;
}

const DEFAULT_POLLING_INTERVAL = 4000; // Poll every 4 seconds as specified

export function useTelemetry(options: UseTelemetryOptions = {}): UseTelemetryReturn {
  const { pollingIntervalMs = DEFAULT_POLLING_INTERVAL, enabled = true } = options;

  const [stats, setStats] = useState<SystemTelemetry | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<Error | null>(null);

  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const fetchStats = useCallback(async () => {
    try {
      const res = await fetch('/api/stats');
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}: Failed to fetch system telemetry stats`);
      }
      const data: SystemTelemetry = await res.json();
      if (mountedRef.current) {
        setStats(data);
        setError(null);
      }
    } catch (err) {
      if (mountedRef.current) {
        setError(err as Error);
      }
    } finally {
      if (mountedRef.current) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    if (!enabled) return;

    fetchStats();
    const interval = setInterval(fetchStats, pollingIntervalMs);
    return () => clearInterval(interval);
  }, [fetchStats, pollingIntervalMs, enabled]);

  const toggleEmergencyStop = useCallback(
    async (currentlyActive?: boolean): Promise<boolean> => {
      const isStop = currentlyActive ?? stats?.emergency_stop ?? false;
      const method = isStop ? 'DELETE' : 'POST';
      try {
        const res = await fetch('/api/control/emergency-stop', { method });
        if (!res.ok) {
          throw new Error(`Failed to ${isStop ? 'clear' : 'set'} emergency stop`);
        }
        if (isStop) {
          // Also clear pause when clearing emergency stop to resume operational status
          await fetch('/api/control/pause', { method: 'DELETE' }).catch(() => {});
        }
        await fetchStats();
        return !isStop;
      } catch (err) {
        console.error('Emergency stop toggle failed:', err);
        throw err;
      }
    },
    [stats?.emergency_stop, fetchStats]
  );

  const togglePause = useCallback(
    async (currentlyPaused?: boolean): Promise<boolean> => {
      const isPaused = currentlyPaused ?? stats?.paused ?? false;
      const method = isPaused ? 'DELETE' : 'POST';
      try {
        const res = await fetch('/api/control/pause', { method });
        if (!res.ok) {
          throw new Error(`Failed to ${isPaused ? 'resume' : 'pause'} system execution`);
        }
        await fetchStats();
        return !isPaused;
      } catch (err) {
        console.error('Pause toggle failed:', err);
        throw err;
      }
    },
    [stats?.paused, fetchStats]
  );

  return {
    stats,
    telemetry: stats,
    loading,
    error,
    refetch: fetchStats,
    toggleEmergencyStop,
    togglePause,
  };
}
