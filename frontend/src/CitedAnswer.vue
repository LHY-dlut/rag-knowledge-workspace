<script setup>
import { computed } from 'vue'
import { ArrowDown, Document } from '@element-plus/icons-vue'

const props = defineProps({ content: String, sources: Array })
// References only link to sources returned with this particular answer.
const panels = new Map()
// Highlight only verbatim text. A paraphrase still opens the complete passage.
const passages = computed(() => {
  const quote = (props.content || '').replace(/\[S\d+\]/g, '').trim()
  return (props.sources || []).map(source => {
    const content = source.content || ''
    const start = quote.length >= 4 ? content.indexOf(quote) : -1
    if (start < 0) return { source, before: content }
    return { source, before: content.slice(0, start), match: quote, after: content.slice(start + quote.length) }
  })
})
const parts = computed(() => {
  const content = props.content || '正在查找资料…'
  const sources = new Map(props.sources?.map(source => ['[' + source.source_id + ']', source]))
  if (!sources.size) return [{ text: content }]
  return content.split(/(\[S\d+\])/g).filter(Boolean).map(text => ({ text, source: sources.get(text) }))
})
function showSource(id) {
  const panel = panels.get(id)
  if (!panel) return
  panel.open = true
  panel.querySelector('summary').focus({ preventScroll: true })
  panel.scrollIntoView({ block: 'nearest' })
}
</script>

<template>
  <div class="answer-text">
    <template v-for="({ text, source }, index) in parts" :key="index">
      <button v-if="source" class="source-link" :aria-label="'查看原文 ' + text" :title="source.filename"
        @click="showSource(source.source_id)">{{ text }}</button>
      <template v-else>{{ text }}</template>
    </template>
  </div>
  <details v-for="{ source, before, match, after } in passages" :key="source.source_id"
    :ref="el => el ? panels.set(source.source_id, el) : panels.delete(source.source_id)" class="citation">
    <summary>
      <el-icon><Document/></el-icon>
      <span><b>[{{ source.source_id }}]</b> {{ source.filename }} · {{ source.location }}</span>
      <el-icon><ArrowDown/></el-icon>
    </summary>
    <p>{{ before }}<mark v-if="match">{{ match }}</mark>{{ after }}</p>
  </details>
</template>

<style scoped>
.source-link {
  color: var(--accent);
  background: var(--tint);
  padding: 0 6px;
  border-radius: 6px;
  font-size: 13px;
  font-weight: 600;
  vertical-align: 1px;
}
.source-link:hover { color: #fff; background: var(--accent); }
.citation:focus-within { border-color: #a6b6fa; }
.citation mark { background: #fff0bc; color: #3d3625; border-radius: 3px; padding-block: 2px; }
</style>
