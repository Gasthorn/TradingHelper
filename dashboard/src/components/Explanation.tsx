/**
 * Contributions d'une explication de signal (spec F09 — R18, R8) : barres horizontales de part et
 * d'autre d'un axe central ; le signe est écrit et porté par `data-sign`, pas seulement la couleur.
 */
import { formatSigned } from "../lib/format";
import type { FeatureContribution } from "../types/export_overview";

export function Explanation({ contributions }: { contributions: readonly FeatureContribution[] }) {
  const scale = Math.max(...contributions.map((c) => Math.abs(c.contribution)), Number.MIN_VALUE);
  return (
    <ul class="explanation" aria-label="Contributions à la prédiction">
      {contributions.map((c) => {
        const positive = c.contribution >= 0;
        const width = `${String((Math.abs(c.contribution) / scale) * 50)}%`;
        return (
          <li key={c.feature} class="explanation__row" data-sign={positive ? "positive" : "negative"}>
            <span class="explanation__feature">{c.feature}</span>
            <span class="explanation__track" aria-hidden="true">
              <span class="explanation__bar" style={{ width, [positive ? "left" : "right"]: "50%" }} />
            </span>
            <span class="explanation__value">{formatSigned(c.contribution)}</span>
          </li>
        );
      })}
    </ul>
  );
}
