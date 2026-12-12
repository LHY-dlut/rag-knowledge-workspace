<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import * as echarts from 'echarts/core'
import { BarChart, GraphChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { ElMessage } from 'element-plus'
import { downloadArtifact, graphOption, numericOption } from './artifact_view.js'

echarts.use([BarChart, GraphChart, GridComponent, TooltipComponent, CanvasRenderer])
const props = defineProps({ item: { type: Object, required: true }, token: { type: String, required: true } })
const title = computed(() => ({ chart: '证据图表', report: '引用报告', webpage: '网页预览' })[props.item.type])
const root = ref(null), expanded = ref(false), downloading = ref(false)
let instances = [], observer
async function draw() {
  await nextTick()
  instances.forEach(c => c.dispose()); instances = []
  if (props.item.type !== 'chart' || !root.value) return
  const payload = props.item.payload
  for (const [i, el] of [...root.value.querySelectorAll('.artifact-chart')].entries()) {
    const chart = echarts.init(el)
    chart.setOption(payload.charts.length ? numericOption(payload.charts[i]) : graphOption(payload.graph))
    instances.push(chart)
  }
}
async function download() {
  downloading.value = true
  try { await downloadArtifact(props.item, props.token) } catch (e) { ElMessage.error(e.message) }
  finally { downloading.value = false }
}
onMounted(async () => { await draw(); observer = new ResizeObserver(() => instances.forEach(c => c.resize())); observer.observe(root.value) })
watch(() => props.item, draw)
onUnmounted(() => { observer?.disconnect(); instances.forEach(c => c.dispose()) })
</script>

<template>
  <section ref="root" class="artifact-card" :aria-label="title">
    <div class="artifact-heading">
      <div class="artifact-title">
        <svg aria-hidden="true" viewBox="0 0 24 24">
          <path v-if="item.type === 'chart'" d="M4 4v16h16M9 15v-5m5 5V4m5 11V8"/>
          <path v-else-if="item.type === 'webpage'" d="M3 4h18v16H3zM3 9h18M7 6.5h.2M10 6.5h.2"/>
          <path v-else d="M5 3h9l5 5v13H5zM14 3v5h5m-10 4h6m-6 4h4"/>
        </svg>
        <div>
          <b>{{ title }}</b>
          <p v-if="item.payload.facts && item.payload.citations">
            {{ item.payload.facts.length }} 条事实 · {{ item.payload.citations.length }} 个来源
          </p>
        </div>
      </div>
      <el-button text type="primary" :loading="downloading" @click="download">
        <svg v-if="!downloading" aria-hidden="true" viewBox="0 0 24 24">
          <path d="M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5"/>
        </svg>
        下载{{ item.type === 'chart' ? '数据' : 'HTML' }}
      </el-button>
    </div>
    <p v-if="!item.current_evidence" class="artifact-warning">来源已更新或删除。此处保留生成时的证据快照。</p>
    <p v-if="item.payload.verification === 'demo_exact_extraction_only'" class="artifact-note">
      演示模式仅逐字摘录原文，未使用模型进行语义核验。
    </p>
    <template v-if="item.type === 'chart'">
      <template v-if="item.payload.charts.length">
        <p class="artifact-note">只展示原文直接支持的数值，按单位分图，未做汇总计算。</p>
        <figure v-for="(group, i) in item.payload.charts" :key="i">
          <figcaption>单位 · {{ group.unit }}</figcaption>
          <div class="chart-scroll" role="region" tabindex="0" :aria-label="group.unit + '数值图'">
            <div class="artifact-chart" :style="{ minWidth: (group.points?.length ?? 0) * 112 + 68 + 'px' }"></div>
          </div>
        </figure>
      </template>
      <template v-else>
        <p class="artifact-note">未找到可直接制图的数值。连线表示事实与来源的引用关系。</p>
        <figure>
          <figcaption class="graph-key"><span>来源</span><span>事实</span></figcaption>
          <div class="artifact-chart"></div>
        </figure>
      </template>
    </template>
    <iframe v-else class="artifact-preview" :title="title" :srcdoc="item.preview_html" sandbox="" referrerpolicy="no-referrer"></iframe>
    <button type="button" class="artifact-evidence-toggle" :aria-expanded="expanded" @click="expanded = !expanded">
      {{ expanded ? '收起' : '查看' }}事实与引用依据
      <svg aria-hidden="true" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>
    </button>
    <div v-if="expanded" class="artifact-evidence">
      <div v-for="fact in item.payload.facts" :key="fact.span_id" class="artifact-fact">
        <p>{{ fact.text }}</p>
        <blockquote v-for="(ref, i) in fact.evidence" :key="i">
          <b>[{{ ref.source_id }}]</b> {{ ref.original_quote }}
          <small>原文字符位置 {{ ref.source_start }}–{{ ref.source_end }}</small>
        </blockquote>
      </div>
      <details v-for="source in item.payload.citations" :key="source.source_id" class="citation">
        <summary>[{{ source.source_id }}] {{ source.filename }} · {{ source.location }} · 文档版本 {{ source.document_revision }}</summary>
        <p>{{ source.content }}</p>
      </details>
    </div>
  </section>
</template>

<style scoped>
.artifact-card {
  min-width: 0;
  margin: 16px 0;
  padding: 16px 18px 0;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: #fff;
  color: var(--ink);
  font-size: 14px;
  overflow-wrap: anywhere;
}
.artifact-heading, .artifact-title { display: flex; align-items: center; gap: 10px; }
.artifact-heading { flex-wrap: wrap; justify-content: space-between; margin-bottom: 12px; }
.artifact-heading .el-button { padding-inline: 6px; }
svg {
  width: 16px;
  height: 16px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.artifact-heading svg { margin-right: 5px; }
.artifact-title svg {
  width: 36px;
  height: 36px;
  margin: 0;
  padding: 8px;
  border-radius: 10px;
  background: var(--tint);
  color: var(--accent);
}
.artifact-title p, .artifact-note, .artifact-warning {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.65;
}
.artifact-note + .artifact-note { margin-top: 4px; }
.artifact-warning { margin-bottom: 8px; padding: 8px 10px; border-radius: 8px; color: #8c5007; background: #fff6e6; }
.artifact-preview {
  display: block;
  width: 100%;
  height: clamp(280px, 48vh, 460px);
  margin-top: 12px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: #fff;
}
figure { margin: 12px 0 0; }
figure + figure { border-top: 1px solid var(--line); padding-top: 12px; }
figcaption { color: var(--muted); font-size: 12px; }
.chart-scroll { overflow-x: auto; scrollbar-width: thin; }
.artifact-chart { width: 100%; height: 320px; }
.graph-key { display: flex; gap: 16px; margin-top: 10px; }
.graph-key span::before {
  content: '';
  display: inline-block;
  margin-right: 6px;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--accent);
}
.graph-key span + span::before { background: var(--success); }
.artifact-evidence-toggle {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  margin-top: 12px;
  padding: 13px 0;
  border: 0;
  border-top: 1px solid var(--line);
  background: transparent;
  color: var(--accent);
  font-size: 13px;
  cursor: pointer;
}
.artifact-evidence-toggle[aria-expanded="true"] svg { transform: rotate(180deg); }
.artifact-evidence { padding-bottom: 16px; }
.artifact-fact { margin-bottom: 14px; }
.artifact-fact p { margin: 0; line-height: 1.75; }
blockquote {
  margin: 8px 0 0;
  padding: 9px 12px;
  border-left: 3px solid #b8c4f3;
  border-radius: 0 7px 7px 0;
  background: #f7f9fd;
  color: #42516b;
  font-size: 13px;
  line-height: 1.75;
  white-space: pre-wrap;
}
blockquote b { color: var(--accent); }
small { display: block; margin-top: 4px; color: var(--muted); font-size: 12px; }
.citation { margin-top: 8px; font-size: 13px; }
.citation summary { cursor: pointer; line-height: 1.65; }
.citation p { margin: 8px 0 0; white-space: pre-wrap; }
@media (max-width: 600px) {
  .artifact-card { padding: 12px 12px 0; }
  .artifact-heading { gap: 5px; }
  .artifact-heading .el-button { padding-inline: 0; }
  .artifact-title { gap: 6px; }
  .artifact-title svg { width: 30px; height: 30px; padding: 6px; }
  .artifact-chart { height: 280px; }
}
</style>
