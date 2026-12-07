/** Badge textuel du type de stratégie (spec F09 — R8, P3) : la couleur n'est jamais seule. */
import { kindLabel, type StrategyKind } from "../lib/leaderboard";

export function KindBadge({ kind }: { kind: StrategyKind }) {
  return (
    <span class="badge" data-kind={kind}>
      {kindLabel(kind)}
    </span>
  );
}
