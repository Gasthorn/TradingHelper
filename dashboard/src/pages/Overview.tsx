/**
 * Page d'accueil (spec F09 — R4, R12, R13). Ne charge que `manifest.json` et `overview.json`
 * (R2). Sections M3 (indicateurs, classement, derniers signaux) : vides tant qu'aucune stratégie
 * n'est suivie (R4) ; baselines et modèles distingués par un badge et l'ordre (P3).
 */
import type { ComponentChildren } from "preact";

import { KindBadge } from "../components/Badge";
import { Change } from "../components/Change";
import { EmptyState } from "../components/EmptyState";
import { ErrorPanel } from "../components/ErrorPanel";
import { Loading } from "../components/Loading";
import { ScrollTable } from "../components/ScrollTable";
import { SignalsTable } from "../components/SignalsTable";
import { Sparkline } from "../components/Sparkline";
import { useFile } from "../data/useData";
import { formatAmount, formatConfidence, formatDecimal, formatPrice } from "../lib/format";
import { orderRows } from "../lib/leaderboard";
import { portfolioHash, tickerHash } from "../lib/routes";
import type { ManifestFile } from "../types/export_manifest";
import type { LeaderboardRow, OverviewFile } from "../types/export_overview";

export function Overview({ manifest }: { manifest: ManifestFile }) {
  if (manifest.data_as_of === null) {
    return (
      <section>
        <h1>Vue d'ensemble</h1>
        <EmptyState>Aucune donnée disponible.</EmptyState>
      </section>
    );
  }
  return <OverviewContent manifest={manifest} />;
}

function OverviewContent({ manifest }: { manifest: ManifestFile }) {
  const overview = useFile<OverviewFile>(manifest, "overview.json");
  return (
    <>
      <h1>Vue d'ensemble</h1>
      {overview.status === "loading" && <Loading />}
      {overview.status === "error" && <ErrorPanel error={overview.error} />}
      {overview.status === "ok" && (
        <>
          <TickersTable manifest={manifest} overview={overview.data} />
          <StrategySections manifest={manifest} overview={overview.data} />
        </>
      )}
    </>
  );
}

function TickersTable({ manifest, overview }: { manifest: ManifestFile; overview: OverviewFile }) {
  const bySymbol = new Map(overview.tickers.map((t) => [t.symbol, t]));
  const rows = manifest.tickers.flatMap((ticker) => {
    const data = bySymbol.get(ticker.symbol);
    return data === undefined ? [] : [{ ticker, data }];
  });
  return (
    <section aria-labelledby="tickers-title">
      <h2 id="tickers-title">Cours</h2>
      <ScrollTable label="Tableau des cours">
        <table class="data-table" aria-labelledby="tickers-title">
          <thead>
            <tr>
              <th scope="col">Symbole</th>
              <th scope="col">Nom</th>
              <th scope="col" class="num">
                Clôture
              </th>
              <th scope="col" class="num">
                Variation 1 j
              </th>
              <th scope="col">60 séances</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ ticker, data }) => (
              <tr key={ticker.symbol}>
                <th scope="row">
                  <a href={tickerHash(ticker.symbol)}>{ticker.symbol}</a>
                </th>
                <td>
                  {ticker.name}
                  {ticker.benchmark && <span class="tag">indice de référence</span>}
                </td>
                <td class="num">{formatPrice(data.last_close)}</td>
                <td class="num">
                  <Change value={data.change_1d} />
                </td>
                <td>
                  <Sparkline values={data.spark} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </ScrollTable>
    </section>
  );
}

/** Sections dépendant des stratégies (R13) : état vide tant qu'aucune stratégie n'est suivie. */
function StrategySections({ manifest, overview }: { manifest: ManifestFile; overview: OverviewFile }) {
  const rows = orderRows(overview.leaderboard);
  return (
    <>
      <Section id="kpis" title="Indicateurs clés">
        {rows.length === 0 ? (
          <EmptyState>Aucune stratégie suivie pour l'instant.</EmptyState>
        ) : (
          <Kpis best={overview.kpis.best_strategy_30d} rows={rows} />
        )}
      </Section>
      <Section id="leaderboard" title="Classement des stratégies">
        {rows.length === 0 ? (
          <EmptyState>Aucune stratégie suivie pour l'instant.</EmptyState>
        ) : (
          <LeaderboardTable rows={rows} />
        )}
      </Section>
      <Section id="signals" title="Derniers signaux">
        {overview.latest_signals.length === 0 ? (
          <EmptyState>Aucun signal pour l'instant.</EmptyState>
        ) : (
          <SignalsTable signals={overview.latest_signals} manifest={manifest} titleId="signals-title" />
        )}
      </Section>
    </>
  );
}

function Kpis({ best, rows }: { best: string | null; rows: readonly LeaderboardRow[] }) {
  const bestRow = rows.find((r) => r.strategy_id === best);
  return (
    <dl class="kpis">
      <div class="kpi">
        <dt>Meilleure stratégie sur 30 jours</dt>
        <dd>
          {best === null ? (
            "—"
          ) : (
            <>
              <a href={portfolioHash(best)}>{best}</a>
              {bestRow !== undefined && <Change value={bestRow.return_30d} />}
            </>
          )}
        </dd>
      </div>
      {rows.map((r) => (
        <div class="kpi" key={r.strategy_id}>
          <dt>
            Equity {r.strategy_id} <KindBadge kind={r.kind} />
          </dt>
          <dd data-testid={`kpi-equity-${r.strategy_id}`}>{formatAmount(r.equity)}</dd>
        </div>
      ))}
    </dl>
  );
}

function LeaderboardTable({ rows }: { rows: readonly LeaderboardRow[] }) {
  return (
    <ScrollTable label="Tableau du classement des stratégies">
      <table class="data-table" aria-labelledby="leaderboard-title">
        <thead>
          <tr>
            <th scope="col">Stratégie</th>
            <th scope="col">Type</th>
            <th scope="col" class="num">
              Equity
            </th>
            <th scope="col" class="num">
              Rendement 30 j
            </th>
            <th scope="col" class="num">
              Sharpe OOS
            </th>
            <th scope="col" class="num">
              Percentile random
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.strategy_id} data-kind={r.kind}>
              <th scope="row">
                <a href={portfolioHash(r.strategy_id)}>{r.strategy_id}</a>
              </th>
              <td>
                <KindBadge kind={r.kind} />
              </td>
              <td class="num">{formatAmount(r.equity)}</td>
              <td class="num">
                <Change value={r.return_30d} />
              </td>
              <td class="num">{formatDecimal(r.sharpe_oos)}</td>
              <td class="num">{formatConfidence(r.random_percentile)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </ScrollTable>
  );
}

function Section({ id, title, children }: { id: string; title: string; children: ComponentChildren }) {
  return (
    <section aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`}>{title}</h2>
      {children}
    </section>
  );
}
