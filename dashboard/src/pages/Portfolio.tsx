/**
 * `#/portfolio/:id` (spec F09 — R20, R1, R3, R4 ; Q16) : courbe d'equity avec les changements de
 * modèle annotés, répartition actuelle (positions puis cash, en % de l'equity), journal des
 * trades par date décroissante, ordres en attente. Un `id` absent de `manifest.strategies`
 * (comparaison exacte) affiche « Page introuvable » sans charger de fichier.
 */
import { useMemo } from "preact/hooks";

import type { LineSeriesInput, SwitchMarker } from "../charts/lineChart";
import { KindBadge } from "../components/Badge";
import { EmptyState } from "../components/EmptyState";
import { ErrorPanel } from "../components/ErrorPanel";
import { LineChartView } from "../components/LineChartView";
import { Loading } from "../components/Loading";
import { ScrollTable } from "../components/ScrollTable";
import { useFile } from "../data/useData";
import { EMPTY, formatAmount, formatCount, formatDate, formatPercent, formatPrice } from "../lib/format";
import { allocation, type AllocationRow, modelSwitches, tradesNewestFirst, truncationNote } from "../lib/portfolio";
import { modelLabel } from "../lib/signals";
import type { ManifestFile, ManifestStrategy } from "../types/export_manifest";
import type { PortfolioExportFile } from "../types/export_portfolio";
import { NotFound } from "./NotFound";

export function Portfolio({ manifest, id }: { manifest: ManifestFile; id: string }) {
  const strategy = manifest.strategies.find((s) => s.id === id);
  if (strategy === undefined) return <NotFound />;
  return <PortfolioContent manifest={manifest} strategy={strategy} />;
}

function PortfolioContent({ manifest, strategy }: { manifest: ManifestFile; strategy: ManifestStrategy }) {
  const file = useFile<PortfolioExportFile>(manifest, `portfolios/${strategy.id}.json`);
  return (
    <section>
      <h1>Portefeuille {strategy.id}</h1>
      {file.status === "loading" && <Loading />}
      {file.status === "error" && <ErrorPanel error={file.error} title="Portefeuille indisponible." />}
      {file.status === "ok" && <PortfolioView portfolio={file.data} />}
    </section>
  );
}

function PortfolioView({ portfolio: p }: { portfolio: PortfolioExportFile }) {
  const switches = useMemo(() => modelSwitches(p.events), [p]);
  const main = useMemo<LineSeriesInput[]>(
    () => [{ id: p.strategy_id, kind: p.kind, dates: p.equity.date, values: p.equity.equity }],
    [p],
  );
  const markers = useMemo<SwitchMarker[]>(() => switches.map((s) => ({ date: s.date, label: "Modèle" })), [switches]);
  return (
    <>
      <dl class="facts">
        <div>
          <dt>Type</dt>
          <dd>
            <KindBadge kind={p.kind} />
          </dd>
        </div>
        <div>
          <dt>Modèle</dt>
          <dd class="model-id">{modelLabel(p.model_id, p.kind)}</dd>
        </div>
        <div>
          <dt>Création</dt>
          <dd>{formatDate(p.inception)}</dd>
        </div>
        <div>
          <dt>Données au</dt>
          <dd>{p.as_of === null ? EMPTY : formatDate(p.as_of)}</dd>
        </div>
        <div>
          <dt>Capital initial</dt>
          <dd>{formatAmount(p.initial_capital)}</dd>
        </div>
      </dl>
      {p.equity.date.length === 0 ? (
        <EmptyState>Pas encore de séance simulée.</EmptyState>
      ) : (
        <>
          <section aria-labelledby="portfolio-equity-title">
            <h2 id="portfolio-equity-title">Equity</h2>
            <LineChartView
              testId="portfolio-chart"
              label={`Equity du portefeuille ${p.strategy_id}`}
              valueFormat="amount"
              main={main}
              switches={markers}
            />
            {switches.length > 0 && (
              <SimpleTable
                id="switches"
                title="Changements de modèle"
                headers={["Date", "Modèle"]}
                rows={switches.map((s) => [
                  formatDate(s.date),
                  <span class="model-id">{`${s.from ?? EMPTY} → ${s.to}`}</span>,
                ])}
              />
            )}
          </section>
          <Allocation rows={allocation(p)} />
          <Trades portfolio={p} />
          {p.pending_orders.length > 0 && (
            <SimpleTable
              id="pending"
              title="Ordres en attente"
              headers={["Décidé le", "Symbole", "Sens", "Quantité", "Motif"]}
              rows={p.pending_orders.map((o) => [formatDate(o.decided_on), o.symbol, o.side, formatCount(o.qty), o.reason])}
            />
          )}
        </>
      )}
    </>
  );
}

function Allocation({ rows }: { rows: readonly AllocationRow[] }) {
  let total = 0;
  for (const r of rows) total += r.weight;
  return (
    <section aria-labelledby="allocation-title">
      <h2 id="allocation-title">Répartition actuelle</h2>
      <div class="allocation-bar" data-testid="allocation-bar" aria-hidden="true">
        {rows.map((r, i) => (
          <span
            key={r.label}
            data-weight={r.weight}
            data-cash={r.symbol === null ? "true" : undefined}
            style={{
              width: `${String(Math.max(0, r.weight) * 100)}%`,
              background: r.symbol === null ? "var(--surface)" : `var(--series-${String((i % 6) + 1)})`,
            }}
          />
        ))}
      </div>
      <ScrollTable label="Tableau de la répartition actuelle">
        <table class="data-table" aria-labelledby="allocation-title">
          <thead>
            <tr>
              <th scope="col">Ligne</th>
              <th scope="col" class="num">
                Valeur
              </th>
              <th scope="col" class="num">
                Poids
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.label}>
                <th scope="row">{r.label}</th>
                <td class="num">{formatAmount(r.value)}</td>
                <td class="num">{formatPercent(r.weight)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row">Total</th>
              <td />
              <td class="num">{formatPercent(total)}</td>
            </tr>
          </tfoot>
        </table>
      </ScrollTable>
    </section>
  );
}

function Trades({ portfolio: p }: { portfolio: PortfolioExportFile }) {
  const trades = tradesNewestFirst(p.trades);
  const note = truncationNote(p.trades.length, p.trades_total);
  return (
    <section aria-labelledby="trades-title">
      <h2 id="trades-title">Journal des trades</h2>
      {note !== null && <p class="note">{note}</p>}
      {trades.length === 0 ? (
        <EmptyState>Aucun trade pour l'instant.</EmptyState>
      ) : (
        <ScrollTable label="Tableau du journal des trades">
          <table class="data-table" aria-labelledby="trades-title">
            <thead>
              <tr>
                <th scope="col">Date</th>
                <th scope="col">Symbole</th>
                <th scope="col">Sens</th>
                <th scope="col" class="num">
                  Quantité
                </th>
                <th scope="col" class="num">
                  Prix
                </th>
                <th scope="col" class="num">
                  Frais
                </th>
                <th scope="col" class="num">
                  P&L réalisé
                </th>
                <th scope="col">Motif</th>
              </tr>
            </thead>
            <tbody>
              {trades.map((t, i) => (
                <tr key={`${t.date}-${t.symbol}-${String(i)}`}>
                  <td data-date={t.date}>{formatDate(t.date)}</td>
                  <td>{t.symbol}</td>
                  <td>
                    <span class="action" data-action={t.side}>
                      {t.side}
                    </span>
                  </td>
                  <td class="num">{formatCount(t.qty)}</td>
                  <td class="num">{formatPrice(t.price)}</td>
                  <td class="num">{formatAmount(t.fees)}</td>
                  <td class="num">{formatAmount(t.realized_pnl)}</td>
                  <td>{t.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </ScrollTable>
      )}
    </section>
  );
}

/** Petit tableau titré (le titre `h3` nomme le tableau). */
function SimpleTable({
  id,
  title,
  headers,
  rows,
}: {
  id: string;
  title: string;
  headers: readonly string[];
  rows: readonly (readonly preact.ComponentChildren[])[];
}) {
  return (
    <section aria-labelledby={`${id}-title`}>
      <h3 id={`${id}-title`}>{title}</h3>
      <ScrollTable label={`Tableau : ${title.toLowerCase()}`}>
        <table class="data-table" aria-labelledby={`${id}-title`}>
          <thead>
            <tr>
              {headers.map((h) => (
                <th key={h} scope="col">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((cells, i) => (
              <tr key={i}>
                {cells.map((c, j) => (
                  <td key={j}>{c}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </ScrollTable>
    </section>
  );
}
