/**
 * Derniers signaux filtrables (spec F09 — R13, R4, R8 ; P8) : chaque ligne porte action,
 * confiance, stratégie, libellé du modèle (Définitions, Q17) et Sharpe OOS. Un sélecteur sans option
 * est masqué.
 */
import { useState } from "preact/hooks";

import { EMPTY, formatConfidence, formatDecimal } from "../lib/format";
import { tickerHash } from "../lib/routes";
import {
  type Action,
  filterSignals,
  modelLabel,
  NO_FILTERS,
  signalOptions,
  type SignalFilters,
  strategyKind,
} from "../lib/signals";
import type { ManifestFile } from "../types/export_manifest";
import type { ExportSignal } from "../types/export_overview";
import { EmptyState } from "./EmptyState";
import { ScrollTable } from "./ScrollTable";

function Filter({
  id,
  label,
  all,
  options,
  value,
  onChange,
}: {
  id: string;
  label: string;
  all: string;
  options: readonly string[];
  value: string | null;
  onChange: (value: string | null) => void;
}) {
  if (options.length === 0) return null;
  return (
    <div class="filter">
      <label for={id}>{label}</label>
      <select
        id={id}
        value={value ?? ""}
        onChange={(e) => {
          const v = e.currentTarget.value;
          onChange(v === "" ? null : v);
        }}
      >
        <option value="">{all}</option>
        {options.map((o) => (
          <option key={o} value={o}>
            {o}
          </option>
        ))}
      </select>
    </div>
  );
}

export function SignalsTable({
  signals,
  manifest,
  titleId,
}: {
  signals: readonly ExportSignal[];
  manifest: ManifestFile;
  titleId: string;
}) {
  const [filters, setFilters] = useState<SignalFilters>(NO_FILTERS);
  const options = signalOptions(signals);
  const shown = filterSignals(signals, filters);
  const set = (patch: Partial<SignalFilters>) => {
    setFilters((f) => ({ ...f, ...patch }));
  };
  return (
    <>
      <div class="filters">
        <Filter
          id="signals-strategy"
          label="Stratégie"
          all="Toutes"
          options={options.strategies}
          value={filters.strategy}
          onChange={(v) => {
            set({ strategy: v });
          }}
        />
        <Filter
          id="signals-action"
          label="Action"
          all="Toutes"
          options={options.actions}
          value={filters.action}
          onChange={(v) => {
            set({ action: v as Action | null });
          }}
        />
        <Filter
          id="signals-symbol"
          label="Symbole"
          all="Tous"
          options={options.symbols}
          value={filters.symbol}
          onChange={(v) => {
            set({ symbol: v });
          }}
        />
      </div>
      <ScrollTable label="Tableau des derniers signaux">
        <table class="data-table" aria-labelledby={titleId}>
          <thead>
            <tr>
              <th scope="col">Symbole</th>
              <th scope="col">Action</th>
              <th scope="col" class="num">
                Confiance
              </th>
              <th scope="col">Stratégie</th>
              <th scope="col">Modèle</th>
              <th scope="col" class="num">
                Sharpe OOS
              </th>
            </tr>
          </thead>
          <tbody>
            {shown.map((s) => (
              <tr key={`${s.strategy_id}/${s.symbol}`}>
                <th scope="row">
                  <a href={tickerHash(s.symbol)}>{s.symbol}</a>
                </th>
                <td>
                  <span class="action" data-action={s.action}>
                    {s.action}
                  </span>
                </td>
                <td class="num">{formatConfidence(s.confidence)}</td>
                <td>{s.strategy_id}</td>
                <td class="model-id">{modelLabel(s.model_id, strategyKind(manifest, s.strategy_id))}</td>
                <td class="num">{s.sharpe_oos === null ? EMPTY : formatDecimal(s.sharpe_oos)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </ScrollTable>
      {shown.length === 0 && <EmptyState>Aucun signal pour ces filtres.</EmptyState>}
    </>
  );
}
