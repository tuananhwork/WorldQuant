import { useMemo } from 'react';
import { cn } from '../../lib/utils';
import { ThemeMode } from '../../hooks/useTheme';
import { Sparkles, Plus, ArrowRight, CheckCircle2 } from 'lucide-react';

export interface ExpressionHighlighterProps {
  expression: string;
  parentExpression?: string;
  className?: string;
  theme?: ThemeMode;
  showDiffSummary?: boolean;
}

export interface Token {
  text: string;
  type: 'function' | 'field' | 'operator' | 'number' | 'punctuation' | 'plain';
}

export interface DiffToken extends Token {
  diffStatus: 'added' | 'modified' | 'unchanged';
}

export interface MutationDiffResult {
  parentTokens: Token[];
  candidateTokens: DiffToken[];
  addedOperators: string[];
  addedFunctions: string[];
  addedFields: string[];
  modifiedTokensCount: number;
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

export function computeTokenDiff(parentExpr: string, candidateExpr: string): MutationDiffResult {
  const pTokens = tokenizeExpression(parentExpr);
  const cTokens = tokenizeExpression(candidateExpr);

  // Filter non-whitespace tokens for LCS alignment
  const pNonSpace = pTokens.filter((t) => t.text.trim().length > 0);
  const cNonSpace = cTokens.filter((t) => t.text.trim().length > 0);

  const m = pNonSpace.length;
  const n = cNonSpace.length;
  const dp: number[][] = Array.from({ length: m + 1 }, () => Array(n + 1).fill(0));

  for (let i = 1; i <= m; i++) {
    for (let j = 1; j <= n; j++) {
      if (pNonSpace[i - 1].text === cNonSpace[j - 1].text) {
        dp[i][j] = dp[i - 1][j - 1] + 1;
      } else {
        dp[i][j] = Math.max(dp[i - 1][j], dp[i][j - 1]);
      }
    }
  }

  // Backtrack to find LCS matched indices in cNonSpace
  const matchedCandidateIndices = new Set<number>();
  let i = m,
    j = n;
  while (i > 0 && j > 0) {
    if (pNonSpace[i - 1].text === cNonSpace[j - 1].text) {
      matchedCandidateIndices.add(j - 1);
      i--;
      j--;
    } else if (dp[i - 1][j] >= dp[i][j - 1]) {
      i--;
    } else {
      j--;
    }
  }

  let nonSpaceIdx = 0;
  const addedOperators: string[] = [];
  const addedFunctions: string[] = [];
  const addedFields: string[] = [];

  const candidateTokens: DiffToken[] = cTokens.map((tok) => {
    if (tok.text.trim().length === 0) {
      return { ...tok, diffStatus: 'unchanged' as const };
    }

    const isMatch = matchedCandidateIndices.has(nonSpaceIdx);
    nonSpaceIdx++;

    if (isMatch) {
      return { ...tok, diffStatus: 'unchanged' as const };
    } else {
      if (tok.type === 'operator') {
        if (!addedOperators.includes(tok.text)) addedOperators.push(tok.text);
      } else if (tok.type === 'function') {
        if (!addedFunctions.includes(tok.text)) addedFunctions.push(tok.text);
      } else if (tok.type === 'field') {
        if (!addedFields.includes(tok.text)) addedFields.push(tok.text);
      }
      return { ...tok, diffStatus: 'added' as const };
    }
  });

  return {
    parentTokens: pTokens,
    candidateTokens,
    addedOperators,
    addedFunctions,
    addedFields,
    modifiedTokensCount: addedOperators.length + addedFunctions.length + addedFields.length,
  };
}

export function ExpressionHighlighter({
  expression,
  parentExpression,
  className,
  theme = 'dark',
  showDiffSummary = true,
}: ExpressionHighlighterProps) {
  const isDark = theme === 'dark';

  const diffResult = useMemo(() => {
    if (!parentExpression) return null;
    return computeTokenDiff(parentExpression, expression);
  }, [parentExpression, expression]);

  const defaultTokens = useMemo(() => tokenizeExpression(expression), [expression]);

  return (
    <div className="space-y-2">
      {/* Diff Summary Header Pill Bar */}
      {diffResult && showDiffSummary && (
        <div
          className={cn(
            'p-2.5 rounded-lg border text-xs flex flex-wrap items-center justify-between gap-2',
            isDark ? 'bg-indigo-950/40 border-indigo-800/50 text-indigo-200' : 'bg-indigo-50 border-indigo-200 text-indigo-900'
          )}
        >
          <div className="flex items-center gap-2 flex-wrap font-mono text-[11px]">
            <span className="flex items-center gap-1 font-bold text-amber-400">
              <Sparkles className="w-3.5 h-3.5" /> AST Operator Mutation Diff:
            </span>
            {diffResult.addedOperators.length > 0 && (
              <span className="px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-500/40 font-bold flex items-center gap-1">
                <Plus className="w-3 h-3" />
                {diffResult.addedOperators.length} Op ({diffResult.addedOperators.join(', ')})
              </span>
            )}
            {diffResult.addedFunctions.length > 0 && (
              <span className="px-2 py-0.5 rounded bg-purple-500/20 text-purple-300 border border-purple-500/40 font-semibold flex items-center gap-1">
                <Plus className="w-3 h-3" />
                {diffResult.addedFunctions.length} Func ({diffResult.addedFunctions.join(', ')})
              </span>
            )}
            {diffResult.addedFields.length > 0 && (
              <span className="px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 font-medium flex items-center gap-1">
                <Plus className="w-3 h-3" />
                {diffResult.addedFields.length} Field ({diffResult.addedFields.join(', ')})
              </span>
            )}
            {diffResult.modifiedTokensCount === 0 && (
              <span className="text-slate-400 italic">No structural operator changes</span>
            )}
          </div>
        </div>
      )}

      {/* Code Block Container */}
      <code
        className={cn(
          'font-mono text-xs sm:text-sm p-3.5 rounded-xl block overflow-x-auto whitespace-pre border transition-colors leading-relaxed',
          isDark
            ? 'bg-slate-950 text-slate-200 border-slate-800'
            : 'bg-slate-50 text-slate-800 border-slate-200',
          className
        )}
      >
        {diffResult
          ? diffResult.candidateTokens.map((token, index) => renderToken(token, index, isDark, true))
          : defaultTokens.map((token, index) => renderToken(token, index, isDark, false))}
      </code>
    </div>
  );
}

// Helper to render individual colored or diff-highlighted token
function renderToken(
  token: Token | DiffToken,
  index: number,
  isDark: boolean,
  isDiffMode: boolean
) {
  const isAdded = isDiffMode && (token as DiffToken).diffStatus === 'added';

  if (isAdded) {
    // Distinct styling for added operator, function, field tokens
    let addedStyle = 'bg-amber-500/25 text-amber-300 border-amber-500/60 font-bold shadow-sm';

    if (token.type === 'function') {
      addedStyle = 'bg-purple-500/30 text-purple-200 border-purple-500/60 font-bold shadow-sm';
    } else if (token.type === 'field') {
      addedStyle = 'bg-emerald-500/30 text-emerald-200 border-emerald-500/60 font-bold shadow-sm';
    } else if (token.type === 'operator') {
      addedStyle = 'bg-amber-500/30 text-amber-200 border-amber-500/70 font-black shadow-sm ring-1 ring-amber-400/40';
    }

    return (
      <span
        key={index}
        className={cn(
          'inline-block px-1 py-0.5 mx-0.5 rounded border transition-all animate-pulse',
          addedStyle
        )}
        title={`Added ${token.type}: ${token.text}`}
      >
        {token.text}
      </span>
    );
  }

  // Normal syntax color matching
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
}

// Side-by-side Candidate Mutation Comparison View Component
export interface MutationDiffViewerProps {
  parentExpression: string;
  parentVersion?: string;
  candidateExpression: string;
  candidateVersion?: string;
  theme?: ThemeMode;
}

export function MutationDiffViewer({
  parentExpression,
  parentVersion = 'Parent AST',
  candidateExpression,
  candidateVersion = 'Candidate AST',
  theme = 'dark',
}: MutationDiffViewerProps) {
  const isDark = theme === 'dark';

  return (
    <div
      className={cn(
        'p-4 rounded-xl border space-y-3',
        isDark ? 'bg-slate-950/80 border-slate-800' : 'bg-slate-50 border-slate-200'
      )}
    >
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Sparkles className="w-4 h-4 text-purple-400" />
          <h4 className={cn('text-xs font-bold uppercase tracking-wider', isDark ? 'text-slate-200' : 'text-slate-800')}>
            AST Operator Mutation Comparison View
          </h4>
        </div>
        <span className="text-[11px] font-mono text-purple-400 flex items-center gap-1">
          <CheckCircle2 className="w-3 h-3 text-emerald-400" /> Highlighting Added & Modified Tokens
        </span>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {/* Parent Expression */}
        <div className="space-y-1.5">
          <div className="flex items-center justify-between text-[11px] text-slate-400 px-1 font-mono">
            <span>{parentVersion} (Base)</span>
          </div>
          <code className="font-mono text-xs p-3 rounded-lg block overflow-x-auto bg-slate-900 border border-slate-800 text-slate-400">
            {tokenizeExpression(parentExpression).map((t, idx) => renderToken(t, idx, isDark, false))}
          </code>
        </div>

        {/* Candidate Expression with Diff Highlighting */}
        <div className="space-y-1.5">
          <div className="flex items-center justify-between text-[11px] text-slate-400 px-1 font-mono">
            <span className="text-purple-300 font-semibold">{candidateVersion} (Mutated)</span>
            <span className="text-[10px] text-amber-400 font-bold bg-amber-950/60 px-1.5 py-0.5 rounded border border-amber-800">
              Diff Mode Active
            </span>
          </div>
          <ExpressionHighlighter
            expression={candidateExpression}
            parentExpression={parentExpression}
            theme={theme}
            showDiffSummary={false}
          />
        </div>
      </div>
    </div>
  );
}
