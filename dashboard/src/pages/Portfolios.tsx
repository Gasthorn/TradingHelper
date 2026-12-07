/**
 * `#/portfolios` (spec F09 — R19 ; P3) : equity de toutes les stratégies du manifest superposées,
 * chacune en base 100 à sa propre date de création, baselines en tirets ; drawdown exporté dans
 * un second panneau. Un fichier par stratégie, chargés en parallèle.
 */
import { useMemo } from "preact/hooks";

import type { LineSeriesInput } from "../charts/lineChart";
import { EmptyState } from "../components/EmptyState";
import { LineChartView } from "../components/LineChartView";
import { Loading } from "../components/Loading";
import { useFiles } from "../data/useData";
import { base100 } from "../lib/base100";
import type { ManifestFile } from "../types/export_manifest";
import type { PortfolioExportFile } from "../types/export_portfolio";

export function Portfolios({ manifest }: { manifest: ManifestFile }) {
  return (
    <section>
      <h1>Portefeuilles</h1>
      {manifest.strategies.length === 0 ? (
        <EmptyState>Aucune stratégie suivie pour l'instant.</EmptyState>
      ) : (
        <PortfoliosContent manifest={manifest} />
      )}
    </section>
  );
}

function PortfoliosContent({ manifest }: { manifest: ManifestFile }) {
  const paths = useMemo(() => manifest.strategies.map((s) => `portfolios/${s.id}.json`), [manifest]);
  const files = useFiles<PortfolioExportFile>(manifest, paths);
  const loaded = useMemo(
    () => (files.status === "ok" ? files.data.flatMap((f) => (f.status === "ok" ? [f.data] : [])) : []),
    [files],
  );
  const { main, lower } = useMemo(() => curves(loaded), [loaded]);
  if (files.status === "loading") return <Loading />;
  return (
    <section aria-labelledby="equity-title">
      <h2 id="equity-title">Equity (base 100) et drawdown</h2>
      {main.length === 0 ? (
        <EmptyState>Aucune séance simulée pour l'instant.</EmptyState>
      ) : (
        <LineChartView
          testId="equity-chart"
          label="Equity des stratégies en base 100 et drawdown"
          valueFormat="base100"
          main={main}
          lower={lower}
        />
      )}
    </section>
  );
}

/** Courbes des portefeuilles ayant au moins une séance (ordre du manifest). */
function curves(portfolios: readonly PortfolioExportFile[]): { main: LineSeriesInput[]; lower: LineSeriesInput[] } {
  const main: LineSeriesInput[] = [];
  const lower: LineSeriesInput[] = [];
  for (const p of portfolios) {
    const values = base100(p.equity.equity);
    if (values === null) continue;
    main.push({ id: p.strategy_id, kind: p.kind, dates: p.equity.date, values });
    lower.push({ id: p.strategy_id, kind: p.kind, dates: p.equity.date, values: p.equity.drawdown });
  }
  return { main, lower };
}
