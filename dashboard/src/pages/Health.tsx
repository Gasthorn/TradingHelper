/**
 * `#/health` (spec F09 — R22, R6, R4) : fraîcheur par ticker recalculée dans le navigateur à la
 * date du jour à New York (valeurs exportées ignorées, Q2), statut de chaque étape des derniers
 * runs, avertissements qualité avec la mention des avertissements tronqués.
 */
import { EmptyState } from "../components/EmptyState";
import { ErrorPanel } from "../components/ErrorPanel";
import { Loading } from "../components/Loading";
import { ScrollTable } from "../components/ScrollTable";
import { useFile } from "../data/useData";
import { todayInNewYork } from "../lib/dates";
import { EMPTY, formatCount, formatDate } from "../lib/format";
import { freshnessRows, type Step, stepStatus, warningRow, warningsNote } from "../lib/health";
import type { ManifestFile } from "../types/export_manifest";
import type { HealthFile, HealthRun } from "../types/export_health";

const STEPS: readonly { step: Step; label: string }[] = [
  { step: "ingest", label: "Ingestion" },
  { step: "validate", label: "Validation" },
  { step: "paper", label: "Paper trading" },
];

export function Health({ manifest }: { manifest: ManifestFile }) {
  const file = useFile<HealthFile>(manifest, "health.json");
  return (
    <section>
      <h1>Santé</h1>
      {file.status === "loading" && <Loading />}
      {file.status === "error" && <ErrorPanel error={file.error} />}
      {file.status === "ok" && (
        <>
          <Freshness health={file.data} />
          <Runs runs={file.data.runs} />
          <Warnings health={file.data} />
        </>
      )}
    </section>
  );
}

function Freshness({ health }: { health: HealthFile }) {
  const rows = freshnessRows(health.tickers, todayInNewYork(new Date()));
  return (
    <section aria-labelledby="freshness-title">
      <h2 id="freshness-title">Fraîcheur par ticker</h2>
      {rows.length === 0 ? (
        <EmptyState>Aucun ticker suivi.</EmptyState>
      ) : (
        <ScrollTable label="Tableau de fraîcheur par ticker">
          <table class="data-table" aria-labelledby="freshness-title">
            <thead>
              <tr>
                <th scope="col">Ticker</th>
                <th scope="col">Dernière séance</th>
                <th scope="col" class="num">
                  Retard
                </th>
                <th scope="col">État</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.symbol}>
                  <th scope="row">{r.symbol}</th>
                  <td>{formatDate(r.lastDate)}</td>
                  <td class="num">
                    {r.behind === null ? EMPTY : `${formatCount(r.behind)} ${r.behind > 1 ? "séances" : "séance"}`}
                  </td>
                  <td>{r.stale ? <span class="stale-badge">Périmé</span> : "À jour"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </ScrollTable>
      )}
    </section>
  );
}

function StepCell({ run, step }: { run: HealthRun; step: Step }) {
  const s = stepStatus(run, step);
  if (s.kind === "absent") return <td>{EMPTY}</td>;
  return (
    <td class="step" data-status={s.kind}>
      <strong>{s.kind === "ok" ? `Réussi (code ${String(s.exitCode)})` : `Échec (code ${String(s.exitCode)})`}</strong>
      <br />
      {s.summary}
    </td>
  );
}

function Runs({ runs }: { runs: readonly HealthRun[] }) {
  return (
    <section aria-labelledby="runs-title">
      <h2 id="runs-title">Derniers runs</h2>
      {runs.length === 0 ? (
        <EmptyState>Aucun run enregistré pour l'instant.</EmptyState>
      ) : (
        <ScrollTable label="Tableau des derniers runs">
          <table class="data-table" aria-labelledby="runs-title">
            <thead>
              <tr>
                <th scope="col">Séance</th>
                {STEPS.map(({ step, label }) => (
                  <th scope="col" key={step}>
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.session_date}>
                  <th scope="row">{formatDate(run.session_date)}</th>
                  {STEPS.map(({ step }) => (
                    <StepCell key={step} run={run} step={step} />
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </ScrollTable>
      )}
    </section>
  );
}

function Warnings({ health }: { health: HealthFile }) {
  const note = warningsNote(health.quality_warnings_truncated);
  return (
    <section aria-labelledby="warnings-title">
      <h2 id="warnings-title">Avertissements qualité</h2>
      {health.quality_warnings.length === 0 ? (
        <EmptyState>Aucun avertissement qualité.</EmptyState>
      ) : (
        <ScrollTable label="Tableau des avertissements qualité">
          <table class="data-table" aria-labelledby="warnings-title">
            <thead>
              <tr>
                <th scope="col">Ticker</th>
                <th scope="col">Règle</th>
                <th scope="col">Période</th>
                <th scope="col" class="num">
                  Valeur
                </th>
              </tr>
            </thead>
            <tbody>
              {health.quality_warnings.map((w, i) => {
                const row = warningRow(w);
                return (
                  <tr key={i}>
                    <th scope="row">{row.symbol}</th>
                    <td>{row.rule}</td>
                    <td>{row.period}</td>
                    <td class="num">{row.detail}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </ScrollTable>
      )}
      {note !== null && <p class="note">{note}</p>}
    </section>
  );
}
