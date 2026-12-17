<script setup>
import { computed } from 'vue'
import EvidencePaths from './EvidencePaths.vue'
import { retrievalSummary, stepStatusText, traceRows } from './run_state.js'

const props = defineProps({ steps: { type: Array, required: true }, compact: Boolean })
const rows = computed(() => traceRows(props.steps))
const retrieval = computed(() => retrievalSummary(props.steps))
const paths = computed(() => {
  const last = props.steps.findLast(step => step.node === 'retrieve' && step.status === 'completed')
  return (last?.output ?? last?.output_summary)?.retrieval?.graph_paths
})

// The drawer keeps the original identifiers for matching a step to its JSON.
const shortNotes = new Map([
  ['路由 · knowledge', '知识库检索'],
  ['路由 · calculator', '计算器'],
  ['路由 · current_time', '当前时间'],
  ['交给 retrieval_worker', '检索资料'],
  ['交给 tool_worker', '调用工具'],
  ['交给 generate', '生成草稿'],
  ['交给 fallback', '拒答'],
  ['判断策略 · 原文直判 · direct', '原文直判'],
  ['判断策略 · 模型判断 · model', '模型判断'],
  ['判断策略 · 无可用证据 · empty', '无可用证据'],
])
</script>

<template>
  <EvidencePaths :paths="paths"/>
  <div v-if="retrieval" class="retrieval-summary">
    <dl aria-label="已完成的检索">
      <div><dt>检索轮次</dt><dd>{{ retrieval.rounds }} 轮</dd></div>
      <div><dt>检索器调用</dt><dd>{{ retrieval.calls === null ? '—' : retrieval.calls + ' 次' }}</dd></div>
      <div><dt>结果复用</dt><dd>{{ retrieval.hits === null ? '—' : retrieval.hits + ' 次' }}</dd></div>
    </dl>
    <p v-if="retrieval.unknown">其中 {{ retrieval.unknown }} 轮未记录调用与复用情况</p>
  </div>
  <ol class="trace-list" :class="{ compact }" aria-label="执行步骤">
    <li v-for="{ step, label, notes, percent } in rows" :key="step.ordinal" :data-status="step.status">
      <div class="step">
        <i :class="step.status" aria-hidden="true">
          <svg v-if="step.status === 'completed'" viewBox="0 0 16 16">
            <path d="M3.8 8.4 6.6 11 12.2 5"/>
          </svg>
        </i>
        <b><template v-if="!compact">{{ step.ordinal }} · </template>{{ label }}</b>
        <small v-if="!compact && label !== step.node">{{ step.node }}</small>
        <div class="timing">
          <div v-if="percent !== null" class="duration" aria-hidden="true">
            <div :style="{ width: percent + '%' }"></div>
          </div>
          <span v-if="compact && step.status === 'completed' && percent !== null" :title="stepStatusText(step)">
            <span class="visually-hidden">已完成，</span>{{ step.elapsed_ms }} ms
          </span>
          <span v-else>{{ stepStatusText(step) }}</span>
        </div>
      </div>
      <div v-if="notes.length" class="notes">
        <p v-for="note in notes" :key="note">{{ compact ? shortNotes.get(note) ?? note : note }}</p>
      </div>
      <details v-if="!compact">
        <summary>原始 JSON</summary>
        <pre>{{ JSON.stringify(step, null, 2) }}</pre>
      </details>
    </li>
  </ol>
</template>

<style scoped>
.retrieval-summary {
  margin: 12px 0 16px;
  padding: 12px 0;
  border-radius: 10px;
  background: var(--tint);
  color: #515f7b;
  font-size: 12px;
  text-align: center;
}
dl { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); margin: 0; }
dl div + div { border-left: 1px solid #d9e0f8; }
dd { margin: 4px 0 0; font-size: 16px; font-weight: 600; color: var(--ink); font-variant-numeric: tabular-nums; }
dl div:last-child dd { color: var(--accent); }
.retrieval-summary p { margin: 8px 8px 0; }

.trace-list {
  margin: 18px 0 0;
  padding: 0;
  list-style: none;
  overflow-wrap: anywhere;
  color: var(--ink);
  font-size: 14px;
}
li { position: relative; padding-left: 26px; }
li:not(:last-child) { padding-bottom: 22px; }
li:not(:last-child)::before {
  content: '';
  position: absolute;
  left: 7px;
  top: 21px;
  bottom: 0;
  width: 1px;
  background: var(--line);
}
.step { display: flex; align-items: center; flex-wrap: wrap; gap: 3px 8px; margin: 0; line-height: 21px; }
.step b { font-weight: 600; }
.step small { font: 12px/1.6 ui-monospace, monospace; color: var(--muted); }
.step i {
  position: absolute;
  left: 0;
  top: 3px;
  width: 15px;
  height: 15px;
  border: 2px solid currentColor;
  border-radius: 50%;
  color: var(--muted);
}
.step i.completed { border: 0; color: var(--success); background: #e3f5ef; }
.step svg {
  display: block;
  width: 100%;
  height: 100%;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.step i.running { color: var(--accent); border-right-color: var(--tint); }
@media (prefers-reduced-motion: no-preference) {
  .step i.running { animation: trace-spin 1s linear infinite; }
}
@keyframes trace-spin { to { transform: rotate(360deg); } }
.timing {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
  color: var(--muted);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
[data-status="running"] .timing { color: var(--accent); }
.step i.failed, [data-status="failed"] .timing { color: #b33c47; }
.step i.interrupted, .step i.unavailable,
[data-status="interrupted"] .timing, [data-status="unavailable"] .timing { color: #985608; }
.duration { width: 72px; height: 4px; border-radius: 4px; background: #e9edfa; }
.duration div { height: 100%; border-radius: inherit; background: #778be3; }
.visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
.notes { margin-top: 4px; color: var(--muted); font-size: 13px; }
.notes p { margin: 0; line-height: 1.65; }
summary { width: fit-content; margin-top: 6px; color: var(--accent); cursor: pointer; font-size: 12px; }
pre {
  margin: 8px 0 0;
  padding: 12px;
  max-height: 45vh;
  border: 1px solid var(--line);
  border-radius: 8px;
  overflow: auto;
  background: #f7f9fd;
  color: var(--ink);
  font: 12px/1.65 ui-monospace, monospace;
  white-space: pre-wrap;
}
.compact { margin-top: 12px; max-height: 440px; overflow-y: auto; scrollbar-width: thin; font-size: 13px; }
.compact li:not(:last-child) { padding-bottom: 13px; }
.compact .timing { min-width: 94px; }
.compact .timing > span { margin-left: auto; }
.compact .duration { width: 42px; }
.compact .notes { margin-top: 2px; font-size: 12px; }
.compact .notes p { display: inline; }
.compact .notes p + p::before { content: ' · '; }
</style>
