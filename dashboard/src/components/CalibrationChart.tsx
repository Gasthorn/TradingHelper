/**
 * Courbe de calibration d'un modèle (spec F09 — R21, R8) : probabilité moyenne prédite (abscisse)
 * contre fréquence observée (ordonnée) par classe, avec la diagonale de référence y = x. SVG
 * inline, couleurs du thème ; chaque point porte un `<title>` lisible.
 */
import { formatCount, formatDecimal } from "../lib/format";
import { calibrationPoints } from "../lib/models";
import type { ModelCard } from "../types/export_models";

const SIZE = 240;
const PAD = 28;
const INNER = SIZE - 2 * PAD;

const px = (v: number) => PAD + v * INNER;
const py = (v: number) => SIZE - PAD - v * INNER;

export function CalibrationChart({ card }: { card: ModelCard }) {
  const points = calibrationPoints(card);
  const path = points.map((p, i) => `${i === 0 ? "M" : "L"}${String(px(p.x))},${String(py(p.y))}`).join(" ");
  const label = `Calibration de ${card.model_id} : ${String(points.length)} classes, diagonale de référence`;
  return (
    <figure class="calibration">
      <figcaption>Calibration (fréquence observée selon la probabilité prédite)</figcaption>
      <svg viewBox={`0 0 ${String(SIZE)} ${String(SIZE)}`} role="img" aria-label={label}>
        <title>{label}</title>
        <rect class="calibration__frame" x={PAD} y={PAD} width={INNER} height={INNER} />
        <line class="calibration__diagonal" data-role="diagonal" x1={px(0)} y1={py(0)} x2={px(1)} y2={py(1)} />
        {[0, 0.5, 1].map((t) => (
          <g key={t} class="calibration__tick">
            <text x={px(t)} y={SIZE - PAD + 16} text-anchor="middle">
              {formatDecimal(t)}
            </text>
            <text x={PAD - 6} y={py(t) + 4} text-anchor="end">
              {formatDecimal(t)}
            </text>
          </g>
        ))}
        <path class="calibration__curve" d={path} />
        {points.map((p, i) => (
          <circle key={i} class="calibration__point" data-bin={i} cx={px(p.x)} cy={py(p.y)} r={3.5}>
            <title>{`p moyenne ${formatDecimal(p.x)}, observé ${formatDecimal(p.y)}, ${formatCount(p.n)} prédictions`}</title>
          </circle>
        ))}
      </svg>
    </figure>
  );
}
