<script setup lang="ts">
/**
 * P3-07：用量趨勢圖（Chart.js，D-039 / Q43）。
 * - tokens：實際 Token 與「預估」Token 分開堆疊，預估以斜線、淡色標示（#8）。
 * - cost：估算費用（一律為依單價計算的估算值）。
 * - calls：成功／失敗／中斷次數。
 */
import { ref, watch, onMounted, onBeforeUnmount } from 'vue';
import { Chart, registerables, type ChartConfiguration } from 'chart.js';
import type { UsageSeriesPoint } from './usageTypes';
import { useTheme } from '../../composables/useTheme';

Chart.register(...registerables);

const props = defineProps<{
  series: UsageSeriesPoint[];
  metric: 'tokens' | 'cost' | 'calls';
}>();

const canvasRef = ref<HTMLCanvasElement | null>(null);
let chart: Chart | null = null;

const COLORS = {
  actual: '#3b82f6',
  estimated: 'rgba(59, 130, 246, 0.35)',
  cost: '#10b981',
  success: '#3b82f6',
  failed: '#ef4444',
  aborted: '#f59e0b',
  grid: 'rgba(148, 163, 184, 0.15)',
  tick: '#94a3b8',
};

// D-076：座標軸文字與格線顏色跟著淺色／深色主題（讀 theme.css 的 --t-chart-*，讀不到用預設）
const { theme } = useTheme();

function axisColors(): { tick: string; grid: string } {
  let tick = '';
  let grid = '';
  try {
    if (canvasRef.value) {
      const css = getComputedStyle(canvasRef.value);
      tick = css.getPropertyValue('--t-chart-tick').trim();
      grid = css.getPropertyValue('--t-chart-grid').trim();
    }
  } catch {
    // 讀不到 CSS 變數時用預設色
  }
  return { tick: tick || COLORS.tick, grid: grid || COLORS.grid };
}

function makeStripePattern(): CanvasPattern | string {
  // 預估值用斜線紋理（無法建立時退回淡色）
  try {
    const c = document.createElement('canvas');
    c.width = 8;
    c.height = 8;
    const ctx = c.getContext('2d');
    if (!ctx) return COLORS.estimated;
    ctx.fillStyle = COLORS.estimated;
    ctx.fillRect(0, 0, 8, 8);
    ctx.strokeStyle = COLORS.actual;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(0, 8);
    ctx.lineTo(8, 0);
    ctx.stroke();
    return ctx.createPattern(c, 'repeat') || COLORS.estimated;
  } catch {
    return COLORS.estimated;
  }
}

function buildConfig(): ChartConfiguration {
  const labels = props.series.map(p => p.period);
  let datasets: any[] = [];
  let stacked = true;
  if (props.metric === 'tokens') {
    datasets = [
      { label: '實際 Token', data: props.series.map(p => p.actual_tokens), backgroundColor: COLORS.actual, stack: 't' },
      { label: '預估 Token (~)', data: props.series.map(p => p.estimated_tokens), backgroundColor: makeStripePattern(), stack: 't' },
    ];
  } else if (props.metric === 'cost') {
    stacked = false;
    datasets = [
      { label: '估算費用 (USD)', data: props.series.map(p => p.cost_usd), backgroundColor: COLORS.cost },
    ];
  } else {
    datasets = [
      { label: '成功', data: props.series.map(p => p.success), backgroundColor: COLORS.success, stack: 'c' },
      { label: '失敗', data: props.series.map(p => p.failed), backgroundColor: COLORS.failed, stack: 'c' },
      { label: '中斷', data: props.series.map(p => p.aborted), backgroundColor: COLORS.aborted, stack: 'c' },
    ];
  }
  const axis = axisColors();
  return {
    type: 'bar',
    data: { labels, datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      plugins: {
        legend: { labels: { color: axis.tick } },
        tooltip: {
          callbacks: {
            label: (ctx: any) => {
              const v = Number(ctx.raw ?? 0);
              if (props.metric === 'cost') return `${ctx.dataset.label}: ~$${v.toFixed(4)}`;
              return `${ctx.dataset.label}: ${v.toLocaleString('en-US')}`;
            },
          },
        },
      },
      scales: {
        x: { stacked, ticks: { color: axis.tick }, grid: { color: axis.grid } },
        y: { stacked, beginAtZero: true, ticks: { color: axis.tick }, grid: { color: axis.grid } },
      },
    },
  } as ChartConfiguration;
}

function render() {
  if (!canvasRef.value) return;
  if (chart) {
    chart.destroy();
    chart = null;
  }
  try {
    chart = new Chart(canvasRef.value, buildConfig());
  } catch (err) {
    console.error('繪製用量趨勢圖失敗:', err);
  }
}

onMounted(render);
watch(() => [props.series, props.metric], render, { deep: true });
// D-076：切換主題後重畫，讓座標軸顏色跟著變（flush post：等畫面的 data-theme 更新後再讀顏色）
watch(theme, render, { flush: 'post' });
onBeforeUnmount(() => {
  if (chart) chart.destroy();
  chart = null;
});
</script>

<template>
  <div class="trend-chart">
    <canvas ref="canvasRef" aria-label="用量趨勢圖" role="img"></canvas>
  </div>
</template>

<style scoped>
.trend-chart {
  position: relative;
  height: 280px;
  width: 100%;
}
</style>
