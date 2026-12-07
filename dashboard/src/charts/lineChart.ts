/**
 * Courbes d'equity et de drawdown (spec F09 — R19, R20, R7, R8 ; ADR 0006). Enveloppe de
 * `lightweight-charts`, comme `priceChart.ts` ; chargé par `import()` dynamique depuis les pages
 * Portfolios et Portfolio (hors du bundle initial, R2).
 *
 * - panneau 0 : une ligne par stratégie (baselines en tirets, modèles en trait plein, P3) ;
 * - panneau 1 (facultatif) : drawdown exporté de chaque stratégie ;
 * - marqueurs des changements de modèle sur la première courbe (R20).
 *
 * Valeurs tracées telles quelles (P2). Le graphique suit le thème (R7) en observant `data-theme`
 * sur <html>, sans être recréé. État tracé exposé en attributs `data-*` du conteneur pour les
 * tests e2e (le canvas n'est pas lisible).
 */
import {
  ColorType,
  createChart,
  createSeriesMarkers,
  type IChartApi,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  LineSeries,
  LineStyle,
  type Time,
} from "lightweight-charts";

import type { CivilDate } from "../lib/dates";
import { formatAmount, formatDecimal, formatPercent } from "../lib/format";
import type { StrategyKind } from "../lib/leaderboard";

export interface LineSeriesInput {
  id: string;
  kind: StrategyKind;
  dates: readonly CivilDate[];
  values: readonly number[];
}

export interface SwitchMarker {
  date: CivilDate;
  label: string;
}

export interface LineChart {
  /** Remplace toutes les courbes ; `lower` : panneau de drawdown (absent : un seul panneau). */
  setSeries(main: readonly LineSeriesInput[], lower?: readonly LineSeriesInput[]): void;
  /** Marqueurs des changements de modèle, sur la première courbe principale. */
  setSwitches(switches: readonly SwitchMarker[]): void;
  destroy(): void;
}

export type ValueFormat = "base100" | "amount";

/** Nombre de couleurs de séries définies par le thème (`--series-1` … `--series-6`). */
const SERIES_COLORS = 6;

interface Palette {
  bg: string;
  fg: string;
  grid: string;
  series: string[];
}

function readPalette(): Palette {
  const css = getComputedStyle(document.documentElement);
  const v = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback;
  return {
    bg: v("--bg", "#ffffff"),
    fg: v("--fg", "#1a1a1a"),
    grid: v("--grid", "#e5e7eb"),
    series: Array.from({ length: SERIES_COLORS }, (_, i) => v(`--series-${String(i + 1)}`, "#1d4ed8")),
  };
}

let nextChartId = 1;

export function createLineChart(container: HTMLElement, opts: { valueFormat: ValueFormat }): LineChart {
  let palette = readPalette();
  const mainFormatter = opts.valueFormat === "amount" ? formatAmount : formatDecimal;
  const chart: IChartApi = createChart(container, {
    autoSize: true,
    layout: {
      background: { type: ColorType.Solid, color: palette.bg },
      textColor: palette.fg,
      attributionLogo: true, // attribution TradingView (licence Apache-2.0, NOTICE)
    },
    grid: { vertLines: { color: palette.grid }, horzLines: { color: palette.grid } },
    timeScale: { borderVisible: false },
    rightPriceScale: { borderVisible: false },
  });

  let main: { input: LineSeriesInput; api: ISeriesApi<"Line"> }[] = [];
  let lower: { input: LineSeriesInput; api: ISeriesApi<"Line"> }[] = [];
  let markers: ISeriesMarkersPluginApi<Time> | null = null;
  let switches: readonly SwitchMarker[] = [];

  const colorOf = (index: number) => palette.series[index % SERIES_COLORS] ?? palette.fg;
  const styleOf = (kind: StrategyKind) => (kind === "baseline" ? LineStyle.Dashed : LineStyle.Solid);

  function add(input: LineSeriesInput, index: number, pane: number, formatter: (x: number) => string) {
    const api = chart.addSeries(
      LineSeries,
      {
        color: colorOf(index),
        lineWidth: 2,
        lineStyle: styleOf(input.kind),
        title: input.id,
        lastValueVisible: false,
        priceLineVisible: false,
        priceFormat: { type: "custom", formatter, minMove: 0.0001 },
      },
      pane,
    );
    const data = [];
    for (let i = 0; i < input.dates.length; i++) {
      const time = input.dates[i];
      const value = input.values[i];
      if (time !== undefined && value !== undefined) data.push({ time, value });
    }
    api.setData(data);
    return { input, api };
  }

  function renderSwitches(): void {
    markers?.detach();
    markers = null;
    const first = main[0];
    if (first === undefined) {
      container.dataset.switches = "0";
      return;
    }
    const dates = new Set(first.input.dates);
    const visible = switches.filter((s) => dates.has(s.date));
    markers = createSeriesMarkers(
      first.api,
      visible.map((s) => ({ time: s.date, position: "aboveBar", shape: "circle", color: palette.fg, text: s.label })),
    );
    container.dataset.switches = String(visible.length);
  }

  function applyTheme(): void {
    palette = readPalette();
    chart.applyOptions({
      layout: { background: { type: ColorType.Solid, color: palette.bg }, textColor: palette.fg },
      grid: { vertLines: { color: palette.grid }, horzLines: { color: palette.grid } },
    });
    main.forEach((s, i) => {
      s.api.applyOptions({ color: colorOf(i) });
    });
    lower.forEach((s, i) => {
      s.api.applyOptions({ color: colorOf(i) });
    });
    renderSwitches();
    container.dataset.theme = document.documentElement.dataset.theme ?? "light";
  }

  const themeObserver = new MutationObserver(applyTheme);
  themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  container.dataset.theme = document.documentElement.dataset.theme ?? "light";
  container.dataset.chartId = String(nextChartId++);

  return {
    setSeries(nextMain, nextLower = []) {
      markers?.detach();
      markers = null;
      for (const s of [...main, ...lower]) chart.removeSeries(s.api);
      main = nextMain.map((input, i) => add(input, i, 0, mainFormatter));
      lower = nextLower.map((input, i) => add(input, i, 1, (x) => formatPercent(x)));
      if (lower.length > 0) chart.panes()[1]?.setStretchFactor(0.35);
      chart.timeScale().fitContent();
      renderSwitches();

      container.dataset.series = main.map((s) => s.input.id).join(",");
      container.dataset.firstValues = main.map((s) => String(s.input.values[0] ?? "")).join(",");
      container.dataset.styles = main.map((s) => (s.input.kind === "baseline" ? "dashed" : "solid")).join(",");
      container.dataset.lowerSeries = lower.map((s) => s.input.id).join(",");
      container.dataset.panes = String(chart.panes().length);
    },

    setSwitches(next) {
      switches = next;
      renderSwitches();
    },

    destroy() {
      themeObserver.disconnect();
      chart.remove();
    },
  };
}
