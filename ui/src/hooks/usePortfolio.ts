import { useEffect, useState, useCallback, useRef } from 'react';

export interface PortfolioAlpha {
  alpha_id: string;
  name: string;
  expression: string;
  sharpe: number;
  fitness: number;
  turnover: number;
  weight: number;
}

export interface CorrelationMatrix {
  labels: string[];
  matrix: number[][];
}

export interface PortfolioSummary {
  total_alphas: number;
  portfolio_sharpe: number;
  portfolio_fitness: number;
  portfolio_turnover: number;
  max_drawdown: number;
  annualized_return: number;
  average_margin_bps: number;
  alphas: PortfolioAlpha[];
  correlation_matrix: CorrelationMatrix;
}

export interface UsePortfolioOptions {
  pollingIntervalMs?: number;
  autoFetch?: boolean;
}

export interface UsePortfolioReturn {
  portfolio: PortfolioSummary | null;
  data: PortfolioSummary | null;
  loading: boolean;
  error: Error | null;
  refetch: () => Promise<void>;
}

export function usePortfolio(options: UsePortfolioOptions = {}): UsePortfolioReturn {
  const { pollingIntervalMs, autoFetch = true } = options;

  const [portfolio, setPortfolio] = useState<PortfolioSummary | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<Error | null>(null);

  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const fetchPortfolio = useCallback(async () => {
    try {
      const res = await fetch('/api/portfolio/summary');
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}: Failed to fetch portfolio summary`);
      }
      const data: PortfolioSummary = await res.json();
      if (mountedRef.current) {
        setPortfolio(data);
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
    if (!autoFetch) return;

    fetchPortfolio();

    if (pollingIntervalMs && pollingIntervalMs > 0) {
      const interval = setInterval(fetchPortfolio, pollingIntervalMs);
      return () => clearInterval(interval);
    }
  }, [fetchPortfolio, autoFetch, pollingIntervalMs]);

  return {
    portfolio,
    data: portfolio,
    loading,
    error,
    refetch: fetchPortfolio,
  };
}
