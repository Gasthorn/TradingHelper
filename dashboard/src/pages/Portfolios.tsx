/**
 * `#/portfolios` (spec F09 — R19 ; P3, P7) : equity de toutes les stratégies du manifest
 * superposées, chacune en base 100 à sa propre date de création, baselines en tirets ; drawdown
 * exporté dans un second panneau ; tableau des métriques live du fichier (aucun recalcul, P2).
 * Un fichier par stratégie, chargés en parallèle : un fichier en erreur n'empêche pas le reste.
 */
import { useMemo } from "preact/hooks";

import type { LineSeriesInput } from "../charts/lineChart";
import { KindBadge } from "../components/Badge";
import { EmptyState } from "../components/EmptyState";
import { ErrorPanel } from "../components/ErrorPanel";
import { LineChartView } from "../components/LineChartView";
import { Loading } from "../components/Loading";
import { ScrollTable } from "../components/ScrollTable";
import { useFiles } from "../data/useData";
import { base100 } from "../lib/base100";
import { formatDate, formatMetric, METRIC_LABELS, METRIC_NAMES } from "../lib/format";
import { portfolioHash } from "../lib/routes";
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
  if (files.status !== "ok") return <Loading />;
  const errors = files.data.flatMap((f) => (f.status === "error" ? [f.error] : []));
  return (
    <>
      {errors.map((error) => (
        <ErrorPanel key={error.message} error={error} title="Portefeuille indisponible." />
      ))}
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
        <Legend portfolios={loaded} main={main} />
      </section>
      <MetricsTable portfolios={loaded} />
    </>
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

/** Légende textuelle (R8, P3) : couleur, style de trait, ou absence de séance. */
function Legend({ portfolios, main }: { portfolios: readonly PortfolioExportFile[]; main: readonly LineSeriesInput[] }) {
  const index = new Map(main.map((s, i) => [s.id, i]));
  return (
    <ul class="chart-legend" aria-label="Légende des courbes">
      {portfolios.map((p) => {
        const i = index.get(p.strategy_id);
        if (i === undefined) {
          return (
            <li key={p.strategy_id} class="chart-legend__item chart-legend__item--empty">
              {p.strategy_id} : pas encore de séance
            </li>
          );
        }
        return (
          <li key={p.strategy_id} class="chart-legend__item" data-kind={p.kind}>
            <span
              class="chart-legend__swatch"
              style={{ borderTopColor: `var(--series-${String((i % 6) + 1)})` }}
              aria-hidden="true"
            />
            {p.strategy_id} — {p.kind === "baseline" ? "tirets" : "trait plein"}
          </li>
        );
      })}
    </ul>
  );
}

function MetricsTable({ portfolios }: { portfolios: readonly PortfolioExportFile[] }) {
  return (
    <section aria-labelledby="metrics-title">
      <h2 id="metrics-title">Métriques live</h2>
      <ScrollTable label="Tableau des métriques live">
        <table class="data-table" aria-labelledby="metrics-title">
          <thead>
            <tr>
              <th scope="col">Stratégie</th>
              <th scope="col">Type</th>
              <th scope="col">Au</th>
              {METRIC_NAMES.map((name) => (
                <th key={name} scope="col" class="num">
                  {METRIC_LABELS[name]}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {portfolios.map((p) => (
              <tr key={p.strategy_id} data-kind={p.kind}>
                <th scope="row">
                  <a href={portfolioHash(p.strategy_id)}>{p.strategy_id}</a>
                </th>
                <td>
                  <KindBadge kind={p.kind} />
                </td>
                <td>{p.as_of === null ? "Pas encore de séance" : formatDate(p.as_of)}</td>
                {METRIC_NAMES.map((name) => (
                  <td key={name} class="num" data-metric={name}>
                    {formatMetric(name, p.metrics[name])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </ScrollTable>
    </section>
  );
}
