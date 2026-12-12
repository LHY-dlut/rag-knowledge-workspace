<script setup>
import { computed } from 'vue'
import { retrievalSummary, stepStatusText, traceRows } from './run_state.js'

const props = defineProps({ steps: { type: Array, required: true }, compact: Boolean })
const rows = computed(() => traceRows(props.steps))
const retrieval = computed(() => retrievalSummary(props.steps))
</script>

<template>
  <div v-if="retrieval" class="retrieval-summary">
    <dl aria-label="已完成的检索">
      <div><dt>检索轮次</dt><dd>{{ retrieval.rounds }} 轮</dd></div>
      <div><dt>检索器调用</dt><dd>{{ retrieval.calls === null ? '—' : retrieval.calls + ' 次' }}</dd></div>
      <div><dt>结果复用</dt><dd>{{ retrieval.hits === null ? '—' : retrieval.hits + ' 次' }}</dd></div>
    </dl>
    <p v-if="retrieval.unknown">其中 {{ retrieval.unknown }} 轮未记录调用与复用情况</p>
  </div>
  <ol class="trace-list" :class="{ compact }">
    <li v-for="{ step, label, notes, percent } in rows" :key="step.ordinal">
      <div class="step">
        <i :class="step.status"></i>
        <b>{{ step.ordinal }} · {{ label }}</b>
        <small v-if="!compact && label !== step.node">{{ step.node }}</small>
        <span>{{ stepStatusText(step) }}</span>
      </div>
      <div v-if="percent !== null" class="duration" aria-hidden="true">
        <div :style="{ width: percent + '%' }"></div>
      </div>
      <p v-for="note in notes" :key="note">{{ note }}</p>
      <details v-if="!compact">
        <summary>原始 JSON</summary>
        <pre>{{ JSON.stringify(step, null, 2) }}</pre>
      </details>
    </li>
  </ol>
</template>

<style scoped>
.retrieval-summary{margin:8px 0;padding:10px 0;background:#f3f8f5;border-radius:8px;text-align:center;color:#516a60;font-size:12px}
dl{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));margin:0}
dl div+div{border-left:1px solid #d3e6dc}
dd{margin:4px 0 0;font-weight:600;color:#315d50;font-size:15px}
.retrieval-summary p{margin:6px 8px 0}
.trace-list{list-style:none;margin:0;padding:0;font-size:13px;overflow-wrap:anywhere}
li{padding:14px 0;border-bottom:1px solid #e7ece3}
.step{flex-wrap:wrap;gap:5px;margin:0 0 6px;color:#315d50;font-size:inherit}
.step b{font-weight:600}
.step span,small{color:#677b71;font-size:12px}
.step i.failed,.step i.interrupted{background:#bc713b}
.duration{height:4px;background:#eff3ee;border-radius:4px;margin-bottom:6px}
.duration div{height:100%;background:#68a18b;border-radius:inherit}
p{color:#516a60}
summary{cursor:pointer;color:#36725e;margin-top:8px}
pre{max-height:45vh;overflow:auto;background:#f7faf6;color:#425d51;padding:10px;border-radius:6px}
.compact{font-size:12px;max-height:440px;overflow-y:auto}
.compact li{padding:9px 0}
.compact span{font-size:11px}
.compact p{display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
</style>
