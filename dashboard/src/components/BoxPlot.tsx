/**
 * Boîte à moustaches d'une métrique (spec F09 — R21, R8 ; Q3, Q13) : distribution des random
 * traders (P5–P95, P25–P75, médiane) et position de chaque stratégie. SVG inline : lisible dans
 * le DOM (`<title>`), couleurs des variables CSS ; modèles en disques, baselines en carrés (P3).
 */
import { formatMetric, METRIC_LABELS, type MetricName } from "../lib/format";
import { type Box, type BoxPoint, boxScale, toX } from "../lib/models";

const WIDTH = 600;
const PAD = 12;
const BOX_TOP = 10;
const BOX_HEIGHT = 22;
const ROW_HEIGHT = 12;

export function BoxPlot({ metric, box, points }: { metric: MetricName; box: Box; points: readonly BoxPoint[] }) {
  const scale = boxScale(
    box,
    points.map((p) => p.value),
  );
  const x = (v: number) => PAD + toX(v, scale, WIDTH - 2 * PAD);
  const mid = BOX_TOP + BOX_HEIGHT / 2;
  const rows = Math.min(points.length, 3);
  const height = BOX_TOP + BOX_HEIGHT + 10 + rows * ROW_HEIGHT + 6;
  const label = METRIC_LABELS[metric];
  const fmt = (v: number) => formatMetric(metric, v);
  const summary =
    `P5 ${fmt(box.p5)}, P25 ${fmt(box.p25)}, médiane ${fmt(box.p50)}, ` + `P75 ${fmt(box.p75)}, P95 ${fmt(box.p95)}`;
  return (
    <figure class="boxplot" data-metric={metric}>
      <figcaption>
        <strong>{label}</strong> <span class="boxplot__summary">{summary}</span>
      </figcaption>
      <svg viewBox={`0 0 ${String(WIDTH)} ${String(height)}`} role="img" aria-label={`${label} : ${summary}`}>
        <title>{`${label} des random traders`}</title>
        <line class="boxplot__whisker" data-mark="p5" x1={x(box.p5)} x2={x(box.p5)} y1={BOX_TOP + 4} y2={BOX_TOP + BOX_HEIGHT - 4} />
        <line class="boxplot__whisker" x1={x(box.p5)} x2={x(box.p25)} y1={mid} y2={mid} />
        <rect
          class="boxplot__box"
          data-mark="p25"
          x={x(box.p25)}
          y={BOX_TOP}
          width={Math.max(1, x(box.p75) - x(box.p25))}
          height={BOX_HEIGHT}
        />
        <line class="boxplot__median" data-mark="p50" x1={x(box.p50)} x2={x(box.p50)} y1={BOX_TOP} y2={BOX_TOP + BOX_HEIGHT} />
        <line class="boxplot__whisker" data-mark="p75" x1={x(box.p75)} x2={x(box.p95)} y1={mid} y2={mid} />
        <line class="boxplot__whisker" data-mark="p95" x1={x(box.p95)} x2={x(box.p95)} y1={BOX_TOP + 4} y2={BOX_TOP + BOX_HEIGHT - 4} />
        {points.map((p, i) => {
          const cx = x(p.value);
          const cy = BOX_TOP + BOX_HEIGHT + 10 + (i % 3) * ROW_HEIGHT + ROW_HEIGHT / 2;
          return (
            <g key={p.id} class="boxplot__point" data-strategy={p.id} data-kind={p.kind}>
              <title>{`${p.id} : ${fmt(p.value)}`}</title>
              {p.kind === "model" ? <circle cx={cx} cy={cy} r={5} /> : <rect x={cx - 4.5} y={cy - 4.5} width={9} height={9} />}
            </g>
          );
        })}
      </svg>
    </figure>
  );
}
