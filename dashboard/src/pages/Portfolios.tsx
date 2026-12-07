/** `#/portfolios` (spec F09 — R19) : equity superposées en base 100, drawdown, métriques live. */
import { EmptyState } from "../components/EmptyState";
import type { ManifestFile } from "../types/export_manifest";

export function Portfolios({ manifest }: { manifest: ManifestFile }) {
  return (
    <section>
      <h1>Portefeuilles</h1>
      {manifest.strategies.length === 0 && <EmptyState>Aucune stratégie suivie pour l'instant.</EmptyState>}
    </section>
  );
}
