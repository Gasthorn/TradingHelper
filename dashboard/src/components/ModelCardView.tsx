/**
 * Model card (spec F09 — R21 ; contrat §5) : identité, périodes, paramètres, métriques OOS
 * financières et ML, calibration ; segments du walk-forward et features repliés.
 */
import { EMPTY, formatCount, formatDate, formatDecimal, formatPercent } from "../lib/format";
import type { ExportModel } from "../types/export_models";
import { CalibrationChart } from "./CalibrationChart";

/** Libellés des statuts de modèle (registre F06). */
export const STATUS_LABELS: Record<ExportModel["status"], string> = {
  champion: "champion",
  candidate: "candidat",
  retired: "retiré",
};

const period = (p: [unknown, unknown]) => `${formatDate(String(p[0]))} → ${formatDate(String(p[1]))}`;

export function ModelCardView({ model }: { model: ExportModel }) {
  const c = model.card;
  const fin = c.metrics_oos.financial;
  const ml = c.metrics_oos.ml;
  const titleId = `card-${c.model_id}`;
  return (
    <article class="model-card" aria-labelledby={titleId} data-status={model.status}>
      <h4 id={titleId} class="model-id">
        {c.model_id}
      </h4>
      <p class="model-card__status">
        <span class="badge">{STATUS_LABELS[model.status]}</span> {c.family} · Séance {formatDate(c.session)}
      </p>
      <dl class="model-card__fields">
        <div>
          <dt>Entraînement</dt>
          <dd>
            {period(c.train_period)} ({formatCount(c.n_iter)} itérations)
          </dd>
        </div>
        <div>
          <dt>Hors échantillon</dt>
          <dd>{period(c.oos_period)}</dd>
        </div>
        <div>
          <dt>Paramètres</dt>
          <dd>
            horizon {String(c.params.h)} séances, achat ≥ {formatDecimal(c.params.buy_threshold)}, vente ≤{" "}
            {formatDecimal(c.params.sell_threshold)}, poids max {formatPercent(c.params.max_weight)}
          </dd>
        </div>
        <div>
          <dt>OOS financier</dt>
          <dd>
            Sharpe {formatDecimal(fin.sharpe ?? null)}, CAGR {formatPercent(fin.cagr ?? null)}, drawdown max{" "}
            {formatPercent(fin.max_drawdown ?? null)}
          </dd>
        </div>
        <div>
          <dt>OOS ML</dt>
          <dd>
            AUC {formatDecimal(ml.auc)}, log loss {formatDecimal(ml.log_loss)}, exactitude {formatPercent(ml.accuracy)},{" "}
            {formatCount(ml.n_predictions)} prédictions
          </dd>
        </div>
        <div>
          <dt>Promotion</dt>
          <dd>
            {model.promotion === null
              ? EMPTY
              : `${formatDate(model.promotion.evaluated_on)} : ${model.promotion.promoted ? "promu" : "non promu"}` +
                (model.promotion.failed.length > 0 ? ` (${model.promotion.failed.join(", ")})` : "")}
          </dd>
        </div>
        <div>
          <dt>Traçabilité</dt>
          <dd class="model-card__hashes">
            seed {String(c.seed)}, features v{String(c.feature_set_version)}, commit {c.git_sha ?? EMPTY}, données{" "}
            {c.data_hash}
          </dd>
        </div>
      </dl>
      <CalibrationChart card={c} />
      <details>
        <summary>Segments walk-forward ({String(c.segments.length)})</summary>
        <div class="scroll-table">
          <table class="data-table">
            <thead>
              <tr>
                <th scope="col">Entraînement</th>
                <th scope="col">Test</th>
                <th scope="col" class="num">
                  Itérations
                </th>
              </tr>
            </thead>
            <tbody>
              {c.segments.map((s) => (
                <tr key={s.test_start}>
                  <td>{`${formatDate(s.train_start)} → ${formatDate(s.train_end)}`}</td>
                  <td>{`${formatDate(s.test_start)} → ${formatDate(s.test_end)}`}</td>
                  <td class="num">{formatCount(s.n_iter)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
      <details>
        <summary>Features ({String(c.features.length)})</summary>
        <ul class="model-card__features">
          {c.features.map((f) => (
            <li key={f}>{f}</li>
          ))}
        </ul>
      </details>
    </article>
  );
}
