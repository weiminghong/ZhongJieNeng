import { useEffect, useRef } from "react";
import * as echarts from "echarts/core";
import {
  LineChart,
  BarChart,
  ScatterChart,
  HeatmapChart,
  CustomChart,
  GraphChart,
} from "echarts/charts";
import {
  TooltipComponent,
  GridComponent,
  LegendComponent,
  DataZoomComponent,
  MarkLineComponent,
  MarkAreaComponent,
  VisualMapComponent,
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { LabelLayout } from "echarts/features";
import type { EChartsOption } from "echarts";
import type { Theme } from "./types";
echarts.use([
  LineChart,
  BarChart,
  ScatterChart,
  HeatmapChart,
  CustomChart,
  GraphChart,
  TooltipComponent,
  GridComponent,
  LegendComponent,
  DataZoomComponent,
  MarkLineComponent,
  MarkAreaComponent,
  VisualMapComponent,
  CanvasRenderer,
  LabelLayout,
]);
export function color(name: string) {
  return getComputedStyle(document.documentElement)
    .getPropertyValue(`--ce-color-${name}`)
    .trim();
}
export function baseOption(): EChartsOption {
  return {
    animation: false,
    color: [
      color("primary"),
      color("success"),
      color("warning"),
      color("data"),
      color("error"),
    ],
    textStyle: {
      color: color("on-surface-variant"),
      fontFamily: "PingFang SC, Microsoft YaHei UI, Microsoft YaHei, system-ui, sans-serif",
      fontSize: 12,
    },
    tooltip: {
      trigger: "axis",
      confine: true,
      axisPointer: { type: "line", lineStyle: { color: color("primary"), width: 1, type: "dashed" } },
      backgroundColor: color("surface"),
      borderColor: color("outline"),
      borderWidth: 1,
      padding: [10, 12],
      extraCssText: `border-radius:10px;box-shadow:0 8px 24px -6px ${color("scrim")};`,
      textStyle: { color: color("on-surface"), fontSize: 12 },
      valueFormatter: (value) => typeof value === "number"
        ? value.toLocaleString("zh-CN", { maximumFractionDigits: 3 })
        : value == null ? "—" : String(value),
    },
    grid: { left: 56, right: 28, top: 44, bottom: 52 },
    legend: {
      top: 4,
      type: "scroll",
      textStyle: { color: color("on-surface-variant"), fontSize: 12 },
    },
    xAxis: {
      type: "category",
      boundaryGap: false,
      axisLine: { lineStyle: { color: color("outline") } },
      axisTick: { show: false },
      axisLabel: { color: color("on-surface-variant"), fontSize: 11 },
    },
    yAxis: {
      type: "value",
      axisLabel: { color: color("on-surface-variant"), fontSize: 11 },
      splitLine: { lineStyle: { color: color("chart-grid"), type: "dashed" } },
    },
  };
}
export type ChartInstance = ReturnType<typeof echarts.init>;
export default function Chart({
  option,
  theme,
  group,
  linked = false,
  onPoint,
  onNode,
  onDatum,
  compact = false,
  label,
  onLayout,
}: {
  option: () => EChartsOption;
  theme: Theme;
  group?: string;
  linked?: boolean;
  onPoint?: (index: number) => void;
  onNode?: (index: number) => void;
  onDatum?: (index:number,series:number)=>boolean|void;
  compact?: boolean;
  label: string;
  onLayout?: (chart: ChartInstance) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const instance = useRef<ReturnType<typeof echarts.init> | null>(null);
  const selectPoint = useRef(onPoint);
  selectPoint.current = onPoint;
  const selectNode = useRef(onNode);
  selectNode.current = onNode;
  const selectDatum=useRef(onDatum);selectDatum.current=onDatum;
  const latestOption = useRef(option);
  latestOption.current = option;
  const layout = useRef(onLayout);layout.current = onLayout;
  useEffect(() => {
    const chart = echarts.init(ref.current!);
    instance.current = chart;
    const handledClicks = new WeakSet<object>();
    let disposed = false;
    chart.setOption(latestOption.current());
    layout.current?.(chart);
    chart.on("click", (event) => {
      if(typeof event.dataIndex==='number'&&typeof event.seriesIndex==='number'){
        const handled = selectDatum.current?.(event.dataIndex,event.seriesIndex);
        if(handled === true && event.event?.event) handledClicks.add(event.event.event);
      }
      if (event.seriesType === "graph" && event.dataType === "node" && typeof event.dataIndex === "number") selectNode.current?.(event.dataIndex);
    });
    if (group && linked) {
      chart.group = group;
      echarts.connect(group);
    }
    chart.getZr().on("click", (event) => {
        if (!selectPoint.current) return;
        const point = [event.offsetX, event.offsetY];
        if (chart.containPixel("grid", point)) {
          const coordinates = chart.convertFromPixel({ gridIndex: 0 }, point);
          const index = Math.round(coordinates[0]);
          if (Number.isFinite(index) && index >= 0) {
            // A series click and the grid click share one native event. Wait for
            // the series handler before applying the generic grid selection.
            const nativeEvent = event.event;
            queueMicrotask(() => {
              if (disposed) return;
              if (handledClicks.has(nativeEvent)) {
                handledClicks.delete(nativeEvent);
                return;
              }
              selectPoint.current?.(index);
            });
          }
        }
      });
    const observer = new ResizeObserver(() => {if(!disposed){chart.resize();layout.current?.(chart);}});
    observer.observe(ref.current!);
    return () => {
      disposed = true;
      observer.disconnect();
      if (group && linked) echarts.disconnect(group);
      chart.dispose();
      instance.current = null;
    };
  }, [theme, group, linked]);
  useEffect(() => {
    instance.current?.setOption(option(), { replaceMerge: ["series","legend"] });
    if(instance.current)layout.current?.(instance.current);
  }, [option, theme, group, linked]);
  return (
    <div
      role="img"
      aria-label={label}
      data-chart-interaction={linked ? "linked" : "independent"}
      ref={ref}
      className={compact ? "chart compact-chart" : "chart"}
    />
  );
}
