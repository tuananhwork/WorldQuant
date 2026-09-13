# Autonomous loop run `run-829c3906-f12e-4420-96eb-68ff1defd999`

## Scope

This real CLI run was started before commit `002b109` and was used to verify
the theme-forwarding failure observed in the trace. It is not submission
evidence.

## SQLite evidence

- `RESEARCH_ALLOCATED.selected_theme=QUALITY_PROFITABILITY` even though the
  CLI requested `price_volume_reversion`.
- `CANDIDATES_GENERATED.required_intents=["earnings","profitability"]` and
  generated fields were fundamental/earnings fields, not `volume`/`returns`.
- 12 simulations were attempted; observed maximum Sharpe was `0.01` and
  maximum Fitness was `0.00`.
- No `ALPHA_OPTIMIZED`, `ROBUSTNESS_EVALUATED`, or submission operation was
  created for this run.
- The run was intentionally interrupted after the routing defect was confirmed;
  SQLite persisted `FAILED` with terminal reason
  `RUN_BOUNDARY_INTERRUPTED`.

The routing defect is fixed in `002b109` by normalizing the investment-theme
alias to the opportunity engine's legacy `FactorTheme` key. A clean run after
that commit is required for validation.
