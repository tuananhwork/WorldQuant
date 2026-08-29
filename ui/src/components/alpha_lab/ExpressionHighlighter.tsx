import { useMemo } from 'react';
import { cn } from '../../lib/utils';
import { ThemeMode } from '../../hooks/useTheme';

export interface ExpressionHighlighterProps {
  expression: string;
  className?: string;
  theme?: ThemeMode;
}

interface Token {
  text: string;
  type: 'function' | 'field' | 'operator' | 'number' | 'punctuation' | 'plain';
}

const KNOWN_FUNCTIONS = new Set([
  'rank',
  'ts_mean',
  'ts_stddev',
  'ts_decay_linear',
  'ts_zscore',
  'group_neutralize',
  'correlation',
  'stddev',
  'ts_min',
  'ts_max',
  'abs',
  'log',
  'ts_delta',
  'ts_sum',
  'ts_product',
  'ts_arg_max',
  'ts_arg_min',
  'signed_power',
  'scale',
  'truncate',
  'ts_rank',
  'group_zscore',
]);

const KNOWN_FIELDS = new Set([
  'returns',
  'close',
  'open',
  'volume',
  'high',
  'low',
  'vwap',
  'sector',
  'cap',
  'subindustry',
  'industry',
  'market',
  'shares',
]);

export function tokenizeExpression(expr: string): Token[] {
  const tokens: Token[] = [];
  // Escaped hyphen in character class to avoid invalid range error
  const regex = /([a-zA-Z_][a-zA-Z0-9_]*)|(\d+(?:\.\d+)?)|([-+*/><!=?:]+)|([(),])|(\s+)|(.)/g;

  let match: RegExpExecArray | null;
  while ((match = regex.exec(expr)) !== null) {
    const [raw, ident, num, op, punc, space] = match;

    if (ident) {
      if (KNOWN_FUNCTIONS.has(ident)) {
        tokens.push({ text: ident, type: 'function' });
      } else if (KNOWN_FIELDS.has(ident)) {
        tokens.push({ text: ident, type: 'field' });
      } else {
        tokens.push({ text: ident, type: 'plain' });
      }
    } else if (num) {
      tokens.push({ text: num, type: 'number' });
    } else if (op) {
      tokens.push({ text: op, type: 'operator' });
    } else if (punc) {
      tokens.push({ text: punc, type: 'punctuation' });
    } else if (space) {
      tokens.push({ text: space, type: 'plain' });
    } else {
      tokens.push({ text: raw, type: 'plain' });
    }
  }

  return tokens;
}

export function ExpressionHighlighter({
  expression,
  className,
  theme = 'dark',
}: ExpressionHighlighterProps) {
  const isDark = theme === 'dark';
  const tokens = useMemo(() => tokenizeExpression(expression), [expression]);

  return (
    <code
      className={cn(
        'font-mono text-xs sm:text-sm p-3 rounded-lg block overflow-x-auto whitespace-pre border transition-colors',
        isDark
          ? 'bg-slate-950 text-slate-200 border-slate-800'
          : 'bg-slate-50 text-slate-800 border-slate-200',
        className
      )}
    >
      {tokens.map((token, index) => {
        let colorClass = isDark ? 'text-slate-300' : 'text-slate-700';

        switch (token.type) {
          case 'function':
            colorClass = isDark ? 'text-indigo-400 font-semibold' : 'text-indigo-600 font-semibold';
            break;
          case 'field':
            colorClass = isDark ? 'text-emerald-400 font-medium' : 'text-emerald-600 font-medium';
            break;
          case 'operator':
            colorClass = isDark ? 'text-amber-400 font-bold' : 'text-amber-600 font-bold';
            break;
          case 'number':
            colorClass = isDark ? 'text-rose-400 font-mono' : 'text-rose-600 font-mono';
            break;
          case 'punctuation':
            colorClass = isDark ? 'text-slate-400' : 'text-slate-500';
            break;
        }

        return (
          <span key={index} className={colorClass}>
            {token.text}
          </span>
        );
      })}
    </code>
  );
}