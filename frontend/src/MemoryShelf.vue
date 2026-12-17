<script setup>
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { CollectionTag, EditPen, Delete } from '@element-plus/icons-vue'

const props = defineProps({ kbId: String, request: Function, disabled: Boolean })
const emit = defineEmits(['insert'])
const visible = ref(false), saving = ref(false), topics = ref([]), alias = ref(''), subject = ref('')
const path = '/knowledge-bases/' + props.kbId + '/memories'
const current = computed(() => topics.value.find(row => row.alias === alias.value.trim()))
function clear() { alias.value = ''; subject.value = '' }
function edit(item) { alias.value = item.alias; subject.value = item.subject }
async function change(options, id = '') {
  if (saving.value) return
  saving.value = true
  try {
    if (options) await props.request(path + id, options)
    topics.value = await props.request(path)
    clear()
  } catch (e) {
    if (e.name !== 'AbortError') ElMessage.error(e.message)
  } finally { saving.value = false }
}
function open() { visible.value = true; change() }
function insert(item) { visible.value = false; emit('insert', '@{' + item.alias + '}') }
</script>

<template>
  <button type="button" class="shelf-entry" :disabled="disabled" @click="open"><el-icon><CollectionTag/></el-icon>主题记忆</button>
  <el-drawer v-model="visible" title="主题记忆" size="min(442px, 100%)" append-to-body destroy-on-close>
    <div class="shelf" v-loading="saving">
      <p class="intro">给常用项目或术语保存简称。新对话中插入简称，墨索会用全称提问，只从当前知识库查找依据。</p>
      <form @submit.prevent="change({ method: 'PUT', body: { alias: alias.trim(), subject: subject.trim() } })">
        <label>简称<el-input v-model="alias" placeholder="例如，主线" maxlength="32" show-word-limit/></label>
        <label>完整主题<el-input v-model="subject" placeholder="例如，星河项目" maxlength="100" show-word-limit/></label>
        <div class="actions">
          <el-button v-if="alias || subject" text @click="clear">清空</el-button>
          <el-button type="primary" native-type="submit" :disabled="!alias.trim() || !subject.trim() || saving">{{ current ? '更新主题' : '保存主题' }}</el-button>
        </div>
      </form>
      <h3>本库已保存 <small>{{ topics.length }} / 50</small></h3>
      <p class="muted" v-if="!topics.length">还没有记忆。保存后，点击主题即可插入提问。</p>
      <div class="topic" v-for="item in topics" :key="item.id">
        <button class="insert" :aria-label="'插入主题 ' + item.alias" @click="insert(item)">
          <b>@{{ '{' + item.alias + '}' }}</b><span>{{ item.subject }}</span>
        </button>
        <el-button text :icon="EditPen" :aria-label="'编辑 ' + item.alias" @click="edit(item)"/>
        <el-popconfirm title="从本库删除这个主题？" confirm-button-text="删除" cancel-button-text="取消"
          @confirm="change({ method: 'DELETE' }, '/' + item.id)">
          <template #reference><el-button text :icon="Delete" :aria-label="'删除 ' + item.alias"/></template>
        </el-popconfirm>
      </div>
      <p class="muted foot">只在当前账号和知识库中生效。删除后不再展开简称，已发送的问题与历史记录会保留。</p>
    </div>
  </el-drawer>
</template>

<style scoped>
.shelf-entry { display: inline-flex; gap: 5px; align-items: center; color: var(--accent); font-size: 13px; font-weight: 600; }
.shelf-entry:disabled { color: var(--muted); }
.shelf { color: var(--ink); font-size: 14px; line-height: 1.7; }
.intro { margin: 0 0 18px; color: var(--muted); }
form { padding: 16px; background: var(--tint); border-radius: 14px; }
label { display: block; font-weight: 600; margin-bottom: 12px; }
label .el-input { margin-top: 4px; font-weight: 400; }
.actions { display: flex; justify-content: flex-end; }
h3 { margin: 26px 0 10px; font-size: 15px; }
small { color: var(--muted); font-weight: 400; margin-left: 5px; }
.topic { display: flex; align-items: center; border-top: 1px solid var(--line); padding: 12px 0; }
.topic .el-button { margin: 0; padding: 8px; }
.insert { flex: 1; min-width: 0; text-align: left; overflow-wrap: anywhere; }
.insert b { display: block; color: var(--accent); margin-bottom: 4px; }
.insert:hover span { text-decoration: underline; }
.foot { margin-top: 24px; font-size: 12px; }
</style>
