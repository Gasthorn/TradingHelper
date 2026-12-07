/**
 * `#/models` (spec F09 — R21 ; P3, Q12, Q13) : classement hors échantillon (baselines de la
 * référence et modèles non supprimés), distribution des random traders en boîtes à moustaches
 * avec la position de chaque stratégie, model cards et calibration par famille. Tout vient de
 * `models.json` (P2).
 */
import { KindBadge } from "../components/Badge";
import { BoxPlot } from "../components/BoxPlot";
import { EmptyState } from "../components/EmptyState";
import { ErrorPanel } from "../components/ErrorPanel";
import { Loading } from "../components/Loading";
import { ModelCardView, STATUS_LABELS } from "../components/ModelCardView";
import { ScrollTable } from "../components/ScrollTable";
import { useFile } from "../data/useData";
import { formatConfidence, formatCount, formatDate, formatDecimal, formatPercent } from "../lib/format";
import { boxMetrics, boxOf, boxPoints, type OosRow, oosRows } from "../lib/models";
import type { ManifestFile } from "../types/export_manifest";
import type { ExportFamily, ModelsFile } from "../types/export_models";

export function Models({ manifest }: { manifest: ManifestFile }) {
  const file = useFile<ModelsFile>(manifest, "models.json");
  return (
    <section>
      <h1>Modèles</h1>
      {file.status === "loading" && <Loading />}
      {file.status === "error" && <ErrorPanel error={file.error} />}
      {file.status === "ok" && <ModelsContent models={file.data} />}
    </section>
  );
}

function ModelsContent({ models }: { models: ModelsFile }) {
  if (models.reference === null && models.families.length === 0) {
    return <EmptyState>Aucun modèle ni backtest de référence pour l'instant.</EmptyState>;
  }
  return (
    <>
      <OosTable rows={oosRows(models)} />
      <Distributions models={models} />
      <section aria-labelledby="cards-title">
        <h2 id="cards-title">Model cards</h2>
        {models.families.length === 0 ? (
          <EmptyState>Aucun modèle entraîné pour l'instant.</EmptyState>
        ) : (
          models.families.map((f) => <FamilySection key={f.family} family={f} />)
        )}
      </section>
    </>
  );
}

function OosTable({ rows }: { rows: readonly OosRow[] }) {
  return (
    <section aria-labelledby="oos-title">
      <h2 id="oos-title">Classement hors échantillon</h2>
      <p class="note">
        Les baselines sont évaluées sur la période du backtest de référence, chaque modèle sur sa propre période hors
        échantillon : les métriques ne portent pas sur la même période.
      </p>
      <ScrollTable label="Tableau du classement hors échantillon">
        <table class="data-table" aria-labelledby="oos-title">
          <thead>
            <tr>
              <th scope="col">Stratégie ou modèle</th>
              <th scope="col">Type</th>
              <th scope="col">Statut</th>
              <th scope="col" class="num">
                Sharpe
              </th>
              <th scope="col" class="num">
                CAGR
              </th>
              <th scope="col" class="num">
                Drawdown max
              </th>
              <th scope="col" class="num">
                Percentile random
              </th>
              <th scope="col">Période</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} data-kind={r.kind}>
                <th scope="row" class={r.kind === "model" ? "model-id" : undefined}>
                  {r.id}
                </th>
                <td>
                  <KindBadge kind={r.kind} />
                </td>
                <td>{r.status === null ? "—" : STATUS_LABELS[r.status]}</td>
                <td class="num" data-col="sharpe">
                  {formatDecimal(r.sharpe)}
                </td>
                <td class="num" data-col="cagr">
                  {formatPercent(r.cagr)}
                </td>
                <td class="num" data-col="max_drawdown">
                  {formatPercent(r.maxDrawdown)}
                </td>
                <td class="num" data-col="random_percentile">
                  {formatConfidence(r.randomPercentile)}
                </td>
                <td>{`${formatDate(r.period[0])} → ${formatDate(r.period[1])}`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </ScrollTable>
    </section>
  );
}

function Distributions({ models }: { models: ModelsFile }) {
  const random = models.reference?.random;
  const metrics = boxMetrics(models);
  return (
    <section aria-labelledby="distribution-title">
      <h2 id="distribution-title">Distribution des random traders</h2>
      {random === undefined || metrics.length === 0 ? (
        <EmptyState>Pas de distribution de référence pour l'instant.</EmptyState>
      ) : (
        <>
          <p class="note">
            {formatCount(random.n_seeds)} random traders (probabilité de trade {formatPercent(random.p_trade)}) : boîte
            P25–P75, médiane, moustaches P5–P95. Disques : modèles ; carrés : baselines.
          </p>
          {metrics.map((metric) => {
            const box = boxOf(models, metric);
            return box === null ? null : <BoxPlot key={metric} metric={metric} box={box} points={boxPoints(models, metric)} />;
          })}
        </>
      )}
    </section>
  );
}

function FamilySection({ family }: { family: ExportFamily }) {
  const titleId = `family-${family.family}`;
  return (
    <section aria-labelledby={titleId} class="family">
      <h3 id={titleId}>Famille {family.family}</h3>
      <p>
        {family.champion === null ? (
          "Pas de champion : aucun modèle n'a encore passé la promotion."
        ) : (
          <>
            Champion : <span class="model-id">{family.champion}</span>
          </>
        )}
      </p>
      {family.models.length === 0 ? (
        <EmptyState>Aucun modèle conservé.</EmptyState>
      ) : (
        <div class="model-cards">
          {family.models.map((m) => (
            <ModelCardView key={m.card.model_id} model={m} />
          ))}
        </div>
      )}
    </section>
  );
}
