<script setup>
import { computed, ref, watch } from 'vue'
const props = defineProps({ paths: Array })
const index = ref(0)
const routes = computed(() => (props.paths || []).filter(path => path?.length))
const current = computed(() => routes.value[index.value] || routes.value[0])
watch(() => props.paths, () => { index.value = 0 })
</script>

<template>
  <section v-if="current" class="paths" aria-label="文档关系路径">
    <div class="top"><b>文档关系路径</b>
      <button v-if="routes.length > 1" type="button" @click="index = (index + 1) % routes.length">
        切换路径 {{ index + 1 }} / {{ routes.length }}
      </button>
    </div>
    <div class="node">{{ current[0].subject }}</div>
    <template v-for="(edge, i) in current" :key="i">
      <details><summary>{{ edge.relation }} <span>[{{ edge.source_id }}]</span></summary>
        <p>{{ edge.quote }}</p><small>{{ edge.filename }} · 版本 {{ edge.document_revision }}</small>
      </details>
      <div class="node">{{ edge.target }}</div>
    </template>
    <small class="help">点击关系查看检索原文，最终依据以回答引用为准。</small>
  </section>
</template>

<style scoped>
.paths { border: 1px solid #d9e1f7; border-radius: 13px; background: linear-gradient(135deg, #f4f7ff, #f7fbfa); padding: 14px; margin: 14px 0; overflow-wrap: anywhere; font-size: 13px; color: var(--ink); }
.top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 14px; }
button, summary { color: var(--accent); cursor: pointer; font-size: 12px; }
.node { display: flex; align-items: baseline; gap: 8px; font-weight: 600; }
.node::before { content: ''; border: 2px solid #526dcc; background: white; width: 7px; height: 7px; flex: none; border-radius: 50%; }
.node:last-of-type::before { border-color: #16806c; }
details { border-left: 1px dashed #8ea2d5; margin: 4px 0 4px 5px; padding: 4px 0 4px 15px; }
span { font-weight: 600; }
p { margin: 6px 0; }
small { color: var(--muted); }
.help { font-size: 11px; display: block; margin-top: 10px; line-height: 1.6; }
</style>
