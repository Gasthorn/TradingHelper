/**
 * Conteneur des courbes (spec F09 — R19, R20 ; ADR 0006) : charge `charts/lineChart.ts` par
 * `import()` dynamique (hors du bundle initial, R2), puis lui transmet séries et marqueurs.
 */
import { useEffect, useRef, useState } from "preact/hooks";

import type { LineChart, LineSeriesInput, SwitchMarker, ValueFormat } from "../charts/lineChart";

export function LineChartView({
  testId,
  label,
  valueFormat,
  main,
  lower,
  switches = [],
}: {
  testId: string;
  label: string;
  valueFormat: ValueFormat;
  main: readonly LineSeriesInput[];
  lower?: readonly LineSeriesInput[];
  switches?: readonly SwitchMarker[];
}) {
  const host = useRef<HTMLDivElement>(null);
  const [chart, setChart] = useState<LineChart | null>(null);
  const format = useRef(valueFormat);

  useEffect(() => {
    let disposed = false;
    let created: LineChart | null = null;
    void import("../charts/lineChart").then(({ createLineChart }) => {
      if (disposed || host.current === null) return;
      created = createLineChart(host.current, { valueFormat: format.current });
      setChart(created);
    });
    return () => {
      disposed = true;
      created?.destroy();
    };
  }, []);

  useEffect(() => {
    chart?.setSeries(main, lower);
  }, [chart, main, lower]);

  useEffect(() => {
    chart?.setSwitches(switches);
  }, [chart, switches]);

  return <div ref={host} class="line-chart" role="img" aria-label={label} data-testid={testId} />;
}
