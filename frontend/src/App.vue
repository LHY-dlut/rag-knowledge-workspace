<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  ArrowRight, ChatDotRound, ChatLineRound, Clock, Close, Collection,
  CopyDocument, Cpu, DataAnalysis, Document, EditPen, Expand, Files, FolderOpened,
  Grid, Link, Lock, Operation, Plus, Position, Search, SetUp, SwitchButton, User,
} from '@element-plus/icons-vue'
import CitedAnswer from './CitedAnswer.vue'
import InkLandscape from './InkLandscape.vue'
import * as echarts from 'echarts/core'
import { BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { api, scopedApi, streamChat } from './api.js'
import { readWorkspace, saveWorkspace, clearWorkspace, restoredConversation } from './workspace.js'
import { markInterruptedSteps } from './run_state.js'
import TraceSteps from './TraceSteps.vue'
import MemoryShelf from './MemoryShelf.vue'
import EvidencePaths from './EvidencePaths.vue'
import { readConversation, streamThenRefresh } from './chat_completion.js'
import ArtifactCard from './ArtifactCard.vue'
import { applyArtifactEvent, applyRunArtifacts, artifactNames, conversionTypes, convertArtifact, reviewArtifact } from './artifact_view.js'
import { decisionText, qualityMetrics, qualityText, qualitySummary, summaryText, graphP95Text } from './evaluation_metrics.js'
import { feedbackCase, feedbackEvaluation } from './feedback.js'
import { documentTags, manualFilters } from './metadata_filters.js'

echarts.use([BarChart, GridComponent, TooltipComponent, CanvasRenderer])
// Tab-scoped session restores login after refresh; passwords are never persisted.
const token = ref(sessionStorage.getItem('rag-token') || ''), username = ref(sessionStorage.getItem('rag-user') || ''), password = ref(''), authBusy = ref(false)
const page = ref('chat'), kbs = ref([]), selectedId = ref(''), docs = ref([]), busy = ref(false)
const newKbName = ref(''), kbDialog = ref(false), health = ref({})
const kb = computed(() => kbs.value.find(item => item.id === selectedId.value))
const config = ref({}), chunkDialog = ref(false), chunks = ref([]), editChunk = ref(null)
const query = ref(''), chatMessages = ref([]), conversationId = ref(null), conversations = ref([])
const applications = ref([]), selectedApplication = ref(''), appDialog = ref(false), appForm = ref({})
const activeApplication = computed(() => applications.value.find(a => a.id === selectedApplication.value))
const feedbackItems = ref([]), feedbackDialog = ref(false), feedbackForm = ref({}), savingFeedback = ref(false)
const datasets = ref([]), datasetName = ref('手工测评集'), comparison = ref(null)
const feedbackDatasets = computed(() => datasets.value.filter(item => item.origin === 'feedback_corrected'))
const regression = ref(null), evaluationPanel = ref(null)
const presets = ref({}), preset = ref('custom'), debugStrategy = ref('custom')
const modelStatus = ref(null), modelTest = ref(null), modelBusy = ref(false)
const chatMode = ref('agent'), sending = ref(false), draft = ref(''), steps = ref([]), lastRunId = ref('')
const outputType = ref('answer'), artifactBusy = ref('')
const debugQuery = ref(''), debugResult = ref(null), debugBusy = ref(false)
const selectedDocs = ref([]), tagsFilter = ref(''), fileTypes = ref([]), filenameFilter = ref('')
const tools = ref([]), prompt = ref(''), evaluationCases = ref(JSON.stringify([{
  question: '出差报销申请需要几天内提交？', reference_answer: '7天内提交',
  reference_facts: ['7天内提交报销申请'], relevant_document_ids: [],
}], null, 2)), evaluation = ref(null), evaluationHistory = ref([]), evalBusy = ref(false)
const replacementDocument = ref(null), replacementInput = ref(null), uploadTags = ref('')
const chartEl = ref(null), traceDialog = ref(false), trace = ref(null), uploadInput = ref(null)
let controller = null, chart = null, poll = null, restoringSelection = false
const filters = computed(() => manualFilters(selectedDocs.value, fileTypes.value, tagsFilter.value, filenameFilter.value))
const hasFilters = computed(() => Object.values(filters.value).some(value => value.length))
const filterExample = '标签:售后 类型:md 文件:X10 星河项目的代号是什么？'
function clearFilters() {
  selectedDocs.value = []; fileTypes.value = []; tagsFilter.value = ''; filenameFilter.value = ''
}
const nav = [
  { id: 'chat', label: '知识问答', icon: ChatLineRound, group: '工作空间', note: '在当前知识库中提问，展开引用核对原文。' },
  { id: 'documents', label: '文档与片段', icon: Files, note: '管理资料、查看原文片段，或更新已有文档。' },
  { id: 'retrieval', label: '检索调试', icon: Search, note: '对比检索结果，查看哪些内容进入了回答上下文。' },
  { id: 'strategy', label: '检索策略', icon: Operation, group: '配置', note: '调整查询、召回、重排与分块方式。' },
  { id: 'applications', label: '应用管理', icon: Grid, note: '为不同场景设置独立的问答方式和提示词。' },
  { id: 'tools', label: '工具与提示词', icon: SetUp, note: '选择可用工具，定义回答的语气和格式。' },
  { id: 'models', label: '模型配置', icon: Cpu, note: '查看模型参数，检查各项服务是否可用。' },
  { id: 'evaluation', label: '质量评测', icon: DataAnalysis, group: '分析', note: '比较检索策略，核对回答质量与耗时。' },
  { id: 'feedback', label: '对话反馈', icon: ChatDotRound, note: '从反馈中整理问题，留给下一次回归。' },
]
const currentPage = computed(() => nav.find(item => item.id === page.value))
const readyDocs = computed(() => docs.value.filter(doc => doc.status === 'ready'))
const suggestions = computed(() => {
  const names = readyDocs.value.map(doc => doc.filename).join(' ')
  if (names.includes('差旅')) return ['出差报销申请需要几天内提交？', '住宿费每晚最多能报销多少？', '报销需要准备哪些材料？']
  if (names.includes('星河')) return ['星河项目的代号是什么？']
  if (names.includes('售后')) return ['申请换货需要哪些材料？', '维修中心多久能完成初检？']
  if (names.includes('技术手册')) return ['X10 的保修期有多长？', 'X10 无法开机时该如何处理？']
  return ['这份资料主要讲了什么？', '文档中有哪些重要的时间节点？']
})
const compactQuery = window.matchMedia('(max-width: 960px)')
const narrow = ref(compactQuery.matches), menuOpen = ref(false)
const menuTrigger = ref(null), menuClose = ref(null), messageBox = ref(null), questionInput = ref(null)
const followAnswer = ref(true)
function closeMenu() {
  if (!menuOpen.value) return
  menuOpen.value = false
  nextTick(() => menuTrigger.value?.focus({ preventScroll: true }))
}
function openMenu() {
  menuOpen.value = true
  nextTick(() => menuClose.value?.focus({ preventScroll: true }))
}
function navigate(id) {
  page.value = id
  closeMenu()
  window.scrollTo(0, 0)
}
function resizeWorkspace() {
  narrow.value = compactQuery.matches
  if (!narrow.value) menuOpen.value = false
  if (chartEl.value) nextTick(() => chart?.resize())
}
function newKnowledgeBase() {
  closeMenu()
  kbDialog.value = true
}
function useQuestion(text) {
  query.value = text
  questionInput.value?.focus()
}
async function copyAnswer(text) {
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('已复制回答')
  } catch { ElMessage.warning('无法访问剪贴板，请选中文字复制') }
}
function trackScroll({ target }) {
  followAnswer.value = target.scrollHeight - target.scrollTop - target.clientHeight < 65
}
function scrollMessages() {
  const el = messageBox.value
  if (el && followAnswer.value) el.scrollTop = el.scrollHeight
}
watch([conversationId, () => chatMessages.value.at(-1)?.content, () => chatMessages.value.length, draft, sending], scrollMessages, { flush: 'post' })
watch([page, token], () => { document.title = token.value ? currentPage.value.label + ' · 墨索 InkSeek' : '墨索 InkSeek · 文档问答工作台' }, { immediate: true })
const switches = [
  ['query_rewrite', '指代消解', '结合历史补全当前问题'], ['multi_query', '多查询扩展', '使用不同问法扩大召回'],
  ['hyde', 'HyDE', '生成假设文本辅助向量召回'], ['hybrid', '混合检索', '向量与 BM25 双路融合'],
  ['rerank', '语义重排', '对子块候选重新判断相关性'], ['parent_retrieval', '父块回溯', '以完整父块作为回答证据'],
  ['structured_filters', '问题前缀筛选', '识别问题开头的标签、类型和文件名条件'],
  ['multi_agent', '多智能体协作', '规划子问题并独立查证。Agent 模式最多额外两次模型判断，补查占用已有重试额度。'],
  ['graph_retrieval', '关系图检索', '沿原文中的实体关系查找最多两跳，在检索调试中展开每条边。'],
  ['adaptive_grade', '自适应证据判断', '证据明确时简化判断，在运行记录中查看选择原因'],
]
const numeric = [
  ['top_k', '每路召回数', 1, 100], ['candidate_k', '重排候选数', 1, 100], ['context_k', '证据块上限', 1, 20],
  ['rerank_k', '精排保留子块数', 1, 20], ['recursive_size', '递归块字符数', 100, 5000],
  ['recursive_overlap', '递归块重叠', 0, 200], ['short_size', '短片段字符数', 50, 1000], ['short_overlap', '短片段重叠', 0, 200],
  ['rrf_k', 'RRF 常数', 1, 1000], ['context_chars', '上下文字符预算', 500, 30000],
  ['parent_size', '父块字符数', 200, 5000], ['child_size', '子块字符数', 50, 1000],
  ['child_overlap', '子块重叠字符', 0, 200], ['grade_retry_limit', '重新检索次数', 0, 3],
  ['check_retry_limit', '答案重写次数', 0, 2],
]
async function request(path, options = {}) {
  const selection = libraryRevision
  const result = await scopedApi(path, { ...options, getToken: () => token.value })
  if (selection !== libraryRevision) throw new DOMException('已切换知识库', 'AbortError')
  return result
}
function error(e) { if (e.name !== 'AbortError') ElMessage.error(e.message || String(e)) }
async function auth(register = false) {
  if (authBusy.value) return
  if (!username.value.trim() || !password.value) return ElMessage.warning('请输入用户名和密码')
  authBusy.value = true
  try {
    const result = await api(`/auth/${register ? 'register' : 'login'}`, {
      method: 'POST', body: { username: username.value, password: password.value },
    })
    token.value = result.access_token; password.value = ''
    sessionStorage.setItem('rag-token', token.value); sessionStorage.setItem('rag-user', username.value)
    await loadKbs()
  } catch (e) { error(e) } finally { authBusy.value = false }
}
async function loadKbs() {
  kbs.value = await request('/knowledge-bases')
  if (!selectedId.value && kbs.value.length) {
    const saved = readWorkspace(sessionStorage, username.value)
    selectedId.value = kbs.value.some(item => item.id === saved?.kb_id) ? saved.kb_id : kbs.value[0].id
  }
}
async function createKb() {
  try {
    const result = await request('/knowledge-bases', { method: 'POST', body: { name: newKbName.value } })
    await loadKbs(); selectedId.value = result.id; kbDialog.value = false; newKbName.value = ''
  } catch (e) { error(e) }
}
// A slow response must not repopulate lists after switching libraries or applications.
const listRequests = new Map()
async function loadList(target, path) {
  if (!selectedId.value || !token.value) return
  const stamp = Symbol()
  listRequests.set(target, stamp)
  const items = await request(path)
  if (listRequests.get(target) === stamp) target.value = items
}
function loadDocs() { return loadList(docs, `/knowledge-bases/${selectedId.value}/documents`) }
function loadConversations() { return loadList(conversations, `/conversations?kb_id=${selectedId.value}&application_id=${selectedApplication.value}`) }
function loadApplications() { return loadList(applications, `/applications?kb_id=${selectedId.value}`) }
function loadFeedback() { return loadList(feedbackItems, `/feedback?kb_id=${selectedId.value}`) }
function loadDatasets() { return loadList(datasets, `/datasets?kb_id=${selectedId.value}`) }
async function loadModelStatus() { modelStatus.value = await request('/models') }
function applicationDialog(item = null) {
  appForm.value = item ? { ...item } : { kb_id: selectedId.value, name: '', description: '', strategy: 'hybrid', mode: 'rag',
    welcome: '你好，请提出与资料库有关的问题。', fallback: '资料库中暂无足够依据回答这个问题。', prompt: '用中文回答，先给结论，再列依据。', enabled: true }
  appDialog.value = true
}
async function saveApplication() {
  try {
    const { id, ...body } = appForm.value
    await request(id ? `/applications/${id}` : '/applications', { method: id ? 'PUT' : 'POST', body })
    await loadApplications(); appDialog.value = false; ElMessage.success('应用已保存')
  } catch (e) { error(e) }
}
async function feedback(message, helpful) {
  try {
    await request(`/runs/${message.run_id}/feedback`, { method: 'PUT', body: { helpful } })
    message.helpful = helpful; await loadFeedback(); ElMessage.success('反馈已记录')
  } catch (e) { error(e) }
}
function correctFeedback(item) {
  feedbackForm.value = { run_id: item.run_id, question: item.question, name: '反馈人工订正测评集',
    answerable: true, reference_answer: '', factsText: '[]' }
  feedbackDialog.value = true
}
async function saveFeedbackCase() {
  if (savingFeedback.value) return
  const id = selectedId.value
  savingFeedback.value = true
  try {
    const item = await request('/datasets/from-feedback', { method: 'POST', body: feedbackCase(feedbackForm.value) })
    if (id !== selectedId.value) return
    datasets.value.unshift(item)
    feedbackDialog.value = false; ElMessage.success('人工标准答案已保存为测评样本')
  } catch (e) { error(e) } finally { savingFeedback.value = false }
}
function applyPreset(name) { if (presets.value[name]) config.value = { ...config.value, ...presets.value[name] } }
async function testModels() {
  modelBusy.value = true
  try { modelTest.value = await request('/models/test', { method: 'POST' }) } catch (e) { error(e) }
  finally { modelBusy.value = false }
}
async function upload(file, replacement = null) {
  if (!file || !selectedId.value) return
  busy.value = true
  try {
    const body = new FormData(); body.append('file', file)
    if (!replacement) {
      const tags = documentTags(uploadTags.value)
      if (tags.length > 20 || tags.some(tag => tag.length > 100)) throw new Error('最多 20 个标签，每个标签最多 100 个字符')
      if (tags.length) body.append('tags', tags.join(','))
    }
    const result = await request(replacement ? `/documents/${replacement.id}/file` : `/knowledge-bases/${selectedId.value}/documents`, { method: replacement ? 'PUT' : 'POST', body })
    if (!replacement) uploadTags.value = ''
    ElMessage.success(result.duplicate ? '文档已存在，保留原有标签' : '上传完成，正在解析与索引')
    await loadDocs()
  } catch (e) { error(e) } finally { busy.value = false; if (uploadInput.value) uploadInput.value.value = ''; if (replacementInput.value) replacementInput.value.value = '' }
}
async function loadSample() {
  const text = '# 公司差旅政策\n\n公司差旅政策规定，员工出差后必须在7天内提交报销申请。\n\n报销需要发票和审批单。住宿报销上限为每晚500元。\n\n# 年假政策\n\n工作满一年的员工享有5天带薪年假。'
  await upload(new File([text], '差旅与休假制度.md', { type: 'text/markdown' }))
}
async function reindex(doc) {
  try { await request(`/documents/${doc.id}/reindex`, { method: 'POST' }); await loadDocs() } catch (e) { error(e) }
}
async function deleteDocument(doc) {
  try { await request(`/documents/${doc.id}`, { method: 'DELETE' }); await loadDocs() } catch (e) { error(e) }
}
async function openChunks(doc) {
  try { chunks.value = await request(`/documents/${doc.id}/chunks`); editChunk.value = null; chunkDialog.value = true }
  catch (e) { error(e) }
}
async function saveChunk() {
  try {
    await request(`/chunks/${editChunk.value.id}`, { method: 'PUT', body: { content: editChunk.value.content } })
    ElMessage.success('修正已提交，正在重新索引'); chunkDialog.value = false; await loadDocs()
  } catch (e) { error(e) }
}
function rememberConversation() { saveWorkspace(sessionStorage, username.value, selectedId.value, selectedApplication.value, conversationId.value) }
let conversationLoad = 0
function resetConversation() {
  conversationLoad++
  conversationId.value = null; chatMessages.value = []; steps.value = []; draft.value = ''; lastRunId.value = ''
}
function freshConversation() { resetConversation(); rememberConversation() }
async function openConversation(id) {
  if (sending.value) return
  followAnswer.value = true
  if (narrow.value) window.scrollTo(0, 0)
  const load = ++conversationLoad
  try {
    const item = conversations.value.find(c => c.id === id)
    const { messages, resume } = await readConversation(id, item?.active_run_id, request)
    if (load !== conversationLoad) return
    chatMessages.value = messages; conversationId.value = id; steps.value = []; lastRunId.value = ''
    rememberConversation()
    if (resume) return await send(resume)
    const last = chatMessages.value.findLast(message => message.role === 'assistant' && message.run_id)
    if (last) {
      const completed = await request(`/runs/${last.run_id}`)
      if (load !== conversationLoad) return
      lastRunId.value = completed.id; steps.value = completed.steps; last.rejected = completed.rejected
      applyRunArtifacts(last, completed)
    }
  }
  catch (e) { error(e) }
}
async function send(resume = null) {
  if (!resume?.run_id) resume = null
  if ((!resume && !query.value.trim()) || sending.value || !selectedId.value) return
  followAnswer.value = true
  conversationLoad++
  const text = resume?.query || query.value.trim(); query.value = ''; sending.value = true; draft.value = ''; steps.value = []
  chatMessages.value.push({ role: 'user', content: text })
  const answer = { role: 'assistant', content: '', citations: [], artifacts: [], provisional: true }
  chatMessages.value.push(answer)
  const chatSessionToken = token.value
  controller = new AbortController()
  try {
    const refreshError = await streamThenRefresh(() => streamChat(resume || { kb_id: selectedId.value, query: text, conversation_id: conversationId.value,
      mode: chatMode.value, output_type: outputType.value, application_id: selectedApplication.value || null, filters: filters.value }, token.value, (name, value) => {
      const message = chatMessages.value[chatMessages.value.length - 1]
      if (token.value !== chatSessionToken || !message) return
      if (name === 'meta') { conversationId.value = value.conversation_id; lastRunId.value = value.run_id; message.run_id = value.run_id; rememberConversation() }
      if (name === 'agent_step') {
        const index = steps.value.findIndex(step => step.ordinal === value.ordinal)
        if (index >= 0) steps.value[index] = { ...steps.value[index], ...value }
        else steps.value.push(value)
      }
      if (name === 'draft_start' || name === 'draft_reset') draft.value = ''
      if (name === 'draft_token') draft.value += value.text
      if (name === 'token') message.content += value.text
      if (name === 'citations') message.citations = value.sources
      applyArtifactEvent(message, name, value)
      if (name === 'done') {
        message.content = value.answer; message.provisional = false; message.rejected = value.rejected
        if (Array.isArray(value.steps)) steps.value = value.steps
      }
    }, controller.signal), loadConversations)
    if (refreshError && refreshError.name !== 'AbortError' && token.value === chatSessionToken) {
      ElMessage.warning('回答已完成，历史列表暂未更新；恢复连接后可刷新。')
    }
  } catch (e) {
    if (token.value !== chatSessionToken) return
    const message = chatMessages.value[chatMessages.value.length - 1]
    steps.value = markInterruptedSteps(steps.value, e.name === 'AbortError' ? 'cancelled' : 'interrupted')
    if (message) {
      message.content = e.name === 'AbortError' ? '已停止生成。' : `生成中断：${e.message}`
      message.provisional = false
    }
    if (e.name !== 'AbortError') error(e)
  } finally { sending.value = false; draft.value = ''; controller = null }
}
async function changeArtifact(message, action) {
  if (sending.value || artifactBusy.value) return
  artifactBusy.value = `${message.run_id}:${action}`
  try {
    if (typeof action === 'boolean') await reviewArtifact(message, action, request)
    else await convertArtifact(message, action, request, ElMessageBox.confirm)
  } catch (e) {
    error(e)
    if (e.status === 409 && message.artifact_review?.status === 'pending') {
      try { applyRunArtifacts(message, await request(`/runs/${message.run_id}`)) } catch (refreshError) { error(refreshError) }
    }
  } finally { artifactBusy.value = '' }
}
async function cancelChat() {
  if (!lastRunId.value) return
  try { await request(`/runs/${lastRunId.value}/cancel`, { method: 'POST' }); controller?.abort() }
  catch (e) { error(e) }
}
function logout() {
  controller?.abort()
  clearWorkspace(sessionStorage, username.value)
  sessionStorage.removeItem('rag-token'); sessionStorage.removeItem('rag-user')
  token.value = ''
  // Discard unsent drafts, open editors and cached results before the next login.
  window.location.reload()
}
async function debug() {
  const id = selectedId.value
  debugBusy.value = true
  try {
    const result = await request('/retrieval/debug', { method: 'POST',
      body: { kb_id: id, query: debugQuery.value, strategy: debugStrategy.value, filters: filters.value } })
    if (selectedId.value === id) debugResult.value = result
  }
  catch (e) { error(e) } finally { debugBusy.value = false }
}
async function saveStrategy() {
  try {
    await request(`/knowledge-bases/${selectedId.value}/config`, { method: 'PUT', body: config.value })
    await loadKbs(); ElMessage.success('策略已保存')
  } catch (e) { error(e) }
}
async function loadTools() {
  tools.value = await request('/tools'); prompt.value = (await request('/prompts/generation')).content
}
async function toggleTool(tool) {
  try { await request(`/tools/${tool.name}?enabled=${tool.enabled}`, { method: 'PUT' }) }
  catch (e) { tool.enabled = !tool.enabled; error(e) }
}
async function savePrompt() {
  try { await request('/prompts/generation', { method: 'PUT', body: { content: prompt.value } }); ElMessage.success('提示词已保存') }
  catch (e) { error(e) }
}
async function evaluate(dataset = null) {
  if (evalBusy.value) return
  const kb_id = selectedId.value
  evalBusy.value = true; comparison.value = null; evaluation.value = null
  regression.value = dataset
  try {
    const body = dataset ? feedbackEvaluation(kb_id, dataset.cases) : { kb_id, cases: JSON.parse(evaluationCases.value) }
    const result = await request('/evaluations', { method: 'POST', body })
    if (selectedId.value !== kb_id) return
    evaluation.value = result
    if (dataset && page.value !== 'evaluation') {
      page.value = 'evaluation'
      await nextTick()
    } else await drawChart()
    if (dataset) evaluationPanel.value?.scrollIntoView({ block: 'start' })
    await loadEvaluations()
  } catch (e) { error(e) } finally { evalBusy.value = false }
}
async function compareStrategies() {
  evalBusy.value = true; evaluation.value = null
  try {
    comparison.value = await request('/evaluations/compare', { method: 'POST', body: { kb_id: selectedId.value, cases: JSON.parse(evaluationCases.value) } })
    await loadEvaluations()
  } catch (e) { error(e) } finally { evalBusy.value = false }
}
async function saveDataset() {
  try { await request('/datasets', { method: 'POST', body: { kb_id: selectedId.value, name: datasetName.value, cases: JSON.parse(evaluationCases.value) } }); await loadDatasets(); ElMessage.success('测评集已保存') }
  catch (e) { error(e) }
}
async function generateDataset() {
  evalBusy.value = true
  try {
    const result = await request('/datasets/generate', { method: 'POST', body: { kb_id: selectedId.value, count: 5, document_ids: selectedDocs.value } })
    evaluationCases.value = JSON.stringify(result.cases, null, 2); await loadDatasets()
    ElMessage.success('已生成 5 条带原文出处的样本，请人工复核标准答案')
  } catch (e) { error(e) } finally { evalBusy.value = false }
}
function loadEvaluations() { return loadList(evaluationHistory, `/evaluations?kb_id=${selectedId.value}`) }
async function showEvaluation(id) {
  try {
    const result = await request(`/evaluations/${id}`)
    regression.value = null; evaluation.value = result; await drawChart()
  } catch (e) { error(e) }
}
async function drawChart() {
  await nextTick(); if (!chartEl.value || !evaluation.value?.metrics) return
  chart?.dispose(); chart = echarts.init(chartEl.value)
  const scores = qualityMetrics.map(([key, label]) => ({ label, ...qualitySummary(evaluation.value, key) }))
  const labels = scores.map(score => `${score.label}（n=${score.n ?? '未记录'}）`)
  chart.setOption({ grid: { top: 12, right: 16, bottom: 30, left: 12 }, tooltip: {},
    xAxis: { type: 'value', min: 0, max: 1 }, yAxis: { type: 'category', data: labels, inverse: true },
    series: [{ type: 'bar', data: scores.map(score => score.value),
      barWidth: 16, itemStyle: { color: '#4962d8', borderRadius: [0, 5, 5, 0] } }],
  })
}
async function showTrace(id) {
  const kbId = selectedId.value
  try {
    const run = await request(`/runs/${id}`)
    if (kbId !== selectedId.value) return
    trace.value = run; traceDialog.value = true
  } catch (e) { error(e) }
}
// Keep unfinished edits in memory and only restore them in their original library.
const draftsByLibrary = new Map()
const defaultCases = evaluationCases.value
const defaultDatasetName = datasetName.value
let libraryRevision = 0
watch(selectedId, async (id, previous) => {
  const revision = ++libraryRevision
  if (previous) draftsByLibrary.set(previous, {
    query: query.value, debugQuery: debugQuery.value, cases: evaluationCases.value, name: datasetName.value,
  })
  const edits = draftsByLibrary.get(id)
  query.value = edits?.query ?? ''
  debugQuery.value = edits?.debugQuery ?? ''
  evaluationCases.value = edits?.cases ?? defaultCases
  datasetName.value = edits?.name ?? defaultDatasetName
  const saved = readWorkspace(sessionStorage, username.value)
  restoringSelection = true
  listRequests.clear()
  docs.value = []; conversations.value = []; applications.value = []; evaluationHistory.value = []
  controller?.abort(); resetConversation(); debugResult.value = null; evaluation.value = null
  const load = conversationLoad
  chart?.dispose(); chart = null
  clearFilters(); uploadTags.value = ''; selectedApplication.value = ''; comparison.value = null; preset.value = 'custom'
  traceDialog.value = false; trace.value = null; feedbackDialog.value = false
  chunkDialog.value = false; editChunk.value = null; chunks.value = []
  datasets.value = []; feedbackItems.value = []; regression.value = null
  config.value = { graph_retrieval: false, multi_agent: false, adaptive_grade: false, structured_filters: false, ...JSON.parse(JSON.stringify(kb.value?.config || {})) }
  await nextTick()
  if (revision !== libraryRevision) return
  restoringSelection = false
  if (!id || !token.value) return
  try {
    await Promise.all([loadDocs(), loadConversations(), loadTools(), loadEvaluations(), loadApplications(), loadFeedback(), loadDatasets(), loadModelStatus(), request('/strategies').then(value => presets.value = value)])
    if (revision !== libraryRevision || load !== conversationLoad) return
    if (saved?.kb_id === id && applications.value.some(item => item.enabled && item.id === saved.application_id)) {
      restoringSelection = true
      selectedApplication.value = saved.application_id
      chatMode.value = activeApplication.value.mode
      conversations.value = []
      await nextTick()
      if (revision !== libraryRevision) return
      restoringSelection = false
      await loadConversations()
      if (revision !== libraryRevision || load !== conversationLoad) return
    }
    const previous = restoredConversation(saved, selectedId.value, selectedApplication.value, conversations.value)
    if (previous) await openConversation(previous)
    else rememberConversation()
  } catch (e) { error(e) }
})
watch(selectedApplication, async () => {
  if (restoringSelection) return
  conversations.value = []
  freshConversation(); if (activeApplication.value) chatMode.value = activeApplication.value.mode
  if (selectedId.value && token.value) { try { await loadConversations() } catch (e) { error(e) } }
})
watch(page, async () => {
  if (page.value === 'evaluation') await drawChart()
  else { chart?.dispose(); chart = null }
  if (page.value === 'chat') await nextTick(scrollMessages)
})
onMounted(async () => {
  window.addEventListener('resize', resizeWorkspace)
  if (token.value) { try { await loadKbs() } catch (e) { if (e.status === 401) logout(); else error(e) } }
  try { health.value = await api('/health') } catch (_) { /* Login shows connection error when used. */ }
  poll = setInterval(() => {
    if (docs.value.some(d => ['queued', 'processing'].includes(d.status))) loadDocs().catch(error)
  }, 1500)
})
onUnmounted(() => {
  window.removeEventListener('resize', resizeWorkspace)
  clearInterval(poll); controller?.abort(); chart?.dispose()
})
</script>

<template>
  <div v-if="!token" class="login-layout">
    <section class="login-story">
      <InkLandscape/>
      <div class="brand"><img src="/inkseek.svg" alt="">墨索<span>InkSeek</span></div>
      <h1>找到答案，<br>也找到出处。</h1>
    </section>
    <section class="login-card">
      <h2>登录墨索</h2>
      <p class="muted">进入你的文档问答工作台</p>
      <el-form label-position="top" size="large" @submit.prevent="auth(false)">
        <el-form-item label="用户名">
          <el-input v-model="username" :prefix-icon="User" autocomplete="username" placeholder="至少 3 位字母、数字或下划线"/>
        </el-form-item>
        <el-form-item label="密码">
          <el-input v-model="password" :prefix-icon="Lock" type="password" autocomplete="current-password"
            show-password placeholder="至少 8 位"/>
        </el-form-item>
        <el-button type="primary" native-type="submit" :loading="authBusy">登录</el-button>
        <div class="register-row">第一次使用？<button type="button" class="text-link" :disabled="authBusy" @click="auth(true)">创建账号</button></div>
      </el-form>
      <div v-if="health.provider" class="login-note"><i class="status-dot"/>
        {{ health.provider === 'demo' ? '本地演示模式，无需 API Key' : '使用百炼模型' }}
      </div>
    </section>
  </div>

  <div v-else class="workspace" @keydown.esc="closeMenu">
    <div v-if="narrow && menuOpen" class="menu-shade" @click="closeMenu"/>
    <aside v-if="!narrow || menuOpen" id="navigation" class="sidebar" aria-label="工作台导航">
      <div class="brand">
        <img src="/inkseek.svg" alt="">墨索<span>InkSeek</span>
        <button v-if="narrow" ref="menuClose" class="icon-button" aria-label="关闭导航" @click="closeMenu"><el-icon><Close/></el-icon></button>
      </div>
      <div class="kb-picker">
        <el-select v-model="selectedId" placeholder="选择知识库" aria-label="当前知识库" :disabled="sending || !!artifactBusy">
          <template #prefix><el-icon><Collection/></el-icon></template>
          <el-option v-for="item in kbs" :key="item.id" :label="item.name" :value="item.id"/>
        </el-select>
        <button class="icon-button" aria-label="＋ 创建知识库" title="创建知识库" :disabled="sending || !!artifactBusy" @click="newKnowledgeBase">
          <el-icon><Plus/></el-icon>
        </button>
      </div>
      <nav>
        <template v-for="item in nav" :key="item.id">
          <div v-if="item.group" class="nav-group">{{ item.group }}</div>
          <button :aria-current="page === item.id ? 'page' : undefined" @click="navigate(item.id)">
            <el-icon><component :is="item.icon"/></el-icon>{{ item.label }}
          </button>
        </template>
      </nav>
      <div class="sidebar-footer">
        <div class="avatar" aria-hidden="true">{{ username.slice(0, 1).toUpperCase() }}</div>
        <div>
          <strong :title="username">{{ username }}</strong>
          <span v-if="health.provider"><i class="status-dot"/>{{ health.provider === 'demo' ? '演示模式' : '百炼模型' }}</span>
        </div>
        <button class="icon-button" title="退出登录" aria-label="退出登录" @click="logout"><el-icon><SwitchButton/></el-icon></button>
      </div>
    </aside>

    <main :inert="menuOpen">
      <header class="page-heading">
        <button v-if="narrow" ref="menuTrigger" class="icon-button" aria-controls="navigation" :aria-expanded="menuOpen"
          aria-label="打开导航" @click="openMenu"><el-icon><Expand/></el-icon></button>
        <div>
          <h1>{{ currentPage.label }}</h1>
          <p>{{ narrow ? kb?.name || '墨索 · InkSeek' : currentPage.note }}</p>
        </div>
        <button v-if="kb" class="doc-count" title="查看文档" @click="navigate('documents')">
          <el-icon><Files/></el-icon>{{ readyDocs.length }} 份文档就绪<el-icon><ArrowRight/></el-icon>
        </button>
      </header>
      <div v-if="!selectedId" class="panel empty-card">
        <InkLandscape/>
        <h2>创建第一个知识库</h2>
        <p>上传自己的文档，或载入一份示例，试着对照原文核对回答。</p>
        <el-button type="primary" :icon="Plus" @click="newKnowledgeBase">创建知识库</el-button>
      </div>
      <template v-else>
        <div v-if="page === 'chat'" class="chat-layout">
          <section class="panel chat-panel" aria-label="问答">
            <div class="chat-toolbar">
              <el-select v-model="selectedApplication" aria-label="选择应用" placeholder="直接使用知识库" :disabled="sending || !!artifactBusy">
                <el-option label="直接使用知识库" value=""/>
                <el-option v-for="item in applications.filter(a => a.enabled)" :key="item.id" :label="item.name" :value="item.id"/>
              </el-select>
              <el-select v-model="chatMode" aria-label="问答模式" :disabled="sending || !!selectedApplication">
                <el-option label="Agent 循环" value="agent"/><el-option label="单轮 RAG" value="rag"/>
              </el-select>
              <el-select v-model="outputType" aria-label="输出格式" :disabled="sending">
                <el-option label="引用回答" value="answer"/><el-option label="证据图表" value="chart"/>
                <el-option label="引用报告" value="report"/><el-option label="网页预览" value="webpage"/>
              </el-select>
              <el-button :icon="EditPen" :disabled="sending || !!artifactBusy" @click="freshConversation">新对话</el-button>
            </div>
            <div ref="messageBox" class="messages" @scroll="trackScroll">
              <div v-if="!chatMessages.length" class="chat-empty">
                <div class="illustration"><InkLandscape/></div>
                <h2>{{ readyDocs.length ? '想从资料里找到什么？' : '先放入一份资料' }}</h2>
                <p>{{ activeApplication?.welcome || (readyDocs.length ? '试试下面的问题，点击引用就能查看原文。' : '上传文档或载入示例，处理完成后就可以提问。') }}</p>
                <div v-if="readyDocs.length" class="prompt-list">
                  <button v-for="text in suggestions" :key="text" :aria-label="text + ' ↗'" @click="useQuestion(text)">
                    {{ text }}<el-icon><Position/></el-icon>
                  </button>
                </div>
                <el-button v-else type="primary" :icon="FolderOpened" @click="navigate('documents')">打开文档管理</el-button>
              </div>
              <article v-for="(message, i) in chatMessages" :key="i" :class="['message', message.role]">
                <div v-if="message.role === 'assistant'" class="message-label">
                  <img src="/inkseek.svg" alt="">墨索<span v-if="message.rejected">依据不足</span>
                </div>
                <CitedAnswer v-if="message.role === 'assistant'" :content="message.content" :sources="message.citations"/>
                <div v-else class="answer-text">{{ message.content }}</div>
                <ArtifactCard v-for="item in message.artifacts || []" :key="item.id" :item="item" :token="token"/>
                <p v-if="message.artifactWarning" class="muted">{{ message.artifactWarning }}</p>
                <template v-if="message.role === 'assistant' && message.run_id && !message.provisional">
                  <div v-if="message.artifact_review?.status === 'pending'" class="artifact-review">
                    <b>{{ artifactNames[message.artifact_review.type] }}待确认</b>
                    <p>请核对回答和引用。确认后才会保存成果，放弃会保留这条回答。</p>
                    <div class="artifact-actions">
                      <el-button type="primary" size="small" :disabled="sending || !!artifactBusy"
                        :loading="artifactBusy === message.run_id + ':true'" @click="changeArtifact(message, true)">确认保存</el-button>
                      <el-button size="small" :disabled="sending || !!artifactBusy"
                        :loading="artifactBusy === message.run_id + ':false'" @click="changeArtifact(message, false)">放弃</el-button>
                    </div>
                  </div>
                  <p v-if="message.artifact_review?.status === 'declined'" class="muted">
                    已放弃本次{{ artifactNames[message.artifact_review.type] }}，回答已保留。
                  </p>
                  <div v-if="message.artifact_review?.status !== 'pending'" class="artifact-actions">
                    <el-button v-for="kind in conversionTypes(message)" :key="kind" size="small"
                      :disabled="sending || !!artifactBusy" :loading="artifactBusy === message.run_id + ':' + kind"
                      @click="changeArtifact(message, kind)">生成{{ artifactNames[kind] }}</el-button>
                  </div>
                  <div class="feedback-actions">
                    <el-button text aria-label="复制回答" title="复制回答" :icon="CopyDocument" @click="copyAnswer(message.content)"/>
                    <el-button text :type="message.helpful === true ? 'primary' : 'default'" @click="feedback(message, true)">有帮助</el-button>
                    <el-button text :type="message.helpful === false ? 'warning' : 'default'" @click="feedback(message, false)">没有帮助</el-button>
                    <el-button text @click="showTrace(message.run_id)">运行记录</el-button>
                  </div>
                </template>
              </article>
              <div v-if="draft" class="draft-box"><span>正在生成草稿 · 核验中</span><p>{{ draft }}</p></div>
            </div>
            <div class="composer">
              <div v-if="hasFilters" class="inline">
                <el-button text size="small" type="primary" @click="navigate('retrieval')">已应用检索筛选 · 查看</el-button>
                <el-button text size="small" @click="clearFilters">清除筛选</el-button>
              </div>
              <p v-if="kb?.config?.structured_filters" class="muted">筛选示例「{{ filterExample }}」</p>
              <el-input ref="questionInput" v-model="query" type="textarea" :autosize="{ minRows: 2, maxRows: 5 }"
                resize="none" aria-label="输入问题" placeholder="输入问题，Ctrl / ⌘ + Enter 发送"
                @keydown.ctrl.enter.prevent="send" @keydown.meta.enter.prevent="send"/>
              <div class="composer-footer">
                <MemoryShelf :key="selectedId" :kb-id="selectedId" :request="request" :disabled="sending" @insert="text => useQuestion(query + text)"/>
                <span class="source-tip"><el-icon><Link/></el-icon>{{ outputType === 'answer' ? '回答附原文引用' : '确认后保存成果' }}</span>
                <el-button v-if="sending" @click="cancelChat">停止生成</el-button>
                <el-button v-else type="primary" aria-label="发送 ↗" :disabled="!query.trim()" @click="send">
                  发送<el-icon class="el-icon--right"><Position/></el-icon>
                </el-button>
              </div>
            </div>
          </section>
          <aside class="chat-inspector">
            <section class="panel execution">
              <h3><el-icon><Operation/></el-icon>执行过程</h3>
              <p v-if="!steps.length" class="muted">{{ sending ? '正在处理问题…' : '提问后，在这里查看检索过程与每一步的耗时。' }}</p>
              <TraceSteps v-else :steps="steps" compact/>
              <button v-if="lastRunId" class="text-link trace-button" @click="showTrace(lastRunId)">
                查看完整记录<el-icon><ArrowRight/></el-icon>
              </button>
            </section>
            <section class="panel history">
              <h3><el-icon><Clock/></el-icon>历史对话</h3>
              <div v-if="conversations.length" class="history-list">
                <button v-for="item in conversations" :key="item.id" class="history-item"
                  :aria-current="item.id === conversationId ? 'true' : undefined" :title="item.title"
                  :disabled="sending || !!artifactBusy" @click="openConversation(item.id)">
                  <el-icon><ChatLineRound/></el-icon><span>{{ item.title }}</span>
                </button>
              </div>
              <p v-else class="muted">还没有历史对话。</p>
            </section>
          </aside>
        </div>
        <section v-if="page === 'documents'" class="panel"><div class="panel-title"><div><h3>文档管理</h3><p class="muted">PDF、DOCX、XLSX、Markdown、TXT</p></div>
          <div class="inline">
            <el-input v-model="uploadTags" style="width: min(240px, 100%)" clearable :disabled="busy" placeholder="新文档标签，可选，逗号分隔"/>
            <input ref="replacementInput" hidden type="file" accept=".pdf,.docx,.xlsx,.md,.txt" @change="upload($event.target.files[0], replacementDocument)"><input ref="uploadInput" hidden type="file" accept=".pdf,.docx,.xlsx,.md,.txt" @change="upload($event.target.files[0])"><el-button :loading="busy" @click="loadSample">载入示例</el-button><el-button type="primary" :loading="busy" @click="uploadInput.click()">＋ 上传文档</el-button></div></div>
          <div v-if="docs.length" class="document-list">
            <article v-for="row in docs" :key="row.id" class="document-row">
              <div class="document-info">
                <span class="file-name"><el-icon><Document/></el-icon>{{ row.filename }}</span>
                <p v-if="row.tags?.length" class="muted">{{ row.tags.join(' · ') }}</p>
              </div>
              <el-tag :type="row.status === 'ready' ? 'success' : row.status === 'failed' ? 'danger' : 'warning'">{{ row.status }}</el-tag>
              <div class="chunk-count">父块 <b>{{ row.parent_count }}</b> · 子块 <b>{{ row.child_count }}</b></div>
              <div class="doc-actions">
                <el-button type="primary" text @click="openChunks(row)">片段</el-button>
                <el-button text :disabled="!['ready','failed'].includes(row.status)" @click="replacementDocument = row; replacementInput.click()">覆盖文件</el-button>
                <el-button text :disabled="!['ready','failed'].includes(row.status)" @click="reindex(row)">重建索引</el-button>
                <el-popconfirm title="删除这份文档及其索引？" @confirm="deleteDocument(row)">
                  <template #reference><el-button text type="danger">删除</el-button></template>
                </el-popconfirm>
              </div>
              <p v-if="row.error" class="decision-miss">{{ row.error }}</p>
            </article>
          </div>
          <div v-else class="library-empty">
            <el-icon><FolderOpened/></el-icon>
            <h3>这里还没有文档</h3>
            <p class="muted">上传第一份资料，或点「载入示例」试试差旅制度问答。</p>
          </div>
        </section>
        <template v-if="page === 'retrieval'"><section class="panel"><h3>检索实验</h3><div class="search-row"><el-select v-model="debugStrategy" style="width: 170px"><el-option label="当前自定义策略" value="custom"/><el-option label="纯向量" value="dense"/><el-option label="混合检索" value="hybrid"/><el-option label="完整链路" value="full"/></el-select><el-input v-model="debugQuery" placeholder="输入查询，查看召回结果" @keyup.enter="debug"/><el-button type="primary" :loading="debugBusy" :disabled="!debugQuery.trim()" @click="debug">运行检索</el-button></div>
          <div class="filter-row">
            <el-select v-model="selectedDocs" multiple collapse-tags clearable placeholder="全部文档">
              <el-option v-for="doc in docs" :key="doc.id" :value="doc.id" :label="doc.filename"/>
            </el-select>
            <el-select v-model="fileTypes" multiple collapse-tags clearable placeholder="全部类型">
              <el-option v-for="type in ['pdf','docx','xlsx','md','txt']" :key="type" :value="type" :label="type"/>
            </el-select>
            <el-input v-model="tagsFilter" clearable placeholder="标签，逗号分隔"/>
            <el-input v-model="filenameFilter" clearable :maxlength="255" placeholder="文件名包含"/>
          </div>
          <p class="muted">手动筛选对检索调试和知识问答始终生效，多个标签需同时满足。
            <el-button v-if="hasFilters" text size="small" @click="clearFilters">清除筛选</el-button>
          </p>
          <p v-if="kb?.config?.structured_filters" class="muted">问题前缀与手动条件同时生效，例如「{{ filterExample }}」</p>
        </section>
          <section v-if="debugResult" class="panel result-panel"><div class="panel-title"><h3>候选子块与分数</h3><span class="muted">{{ debugResult.diagnostics.elapsed_ms || 0 }} ms</span></div><el-table :data="debugResult.candidates"><el-table-column prop="content" label="子块文本" min-width="280" show-overflow-tooltip/><el-table-column prop="cosine_score" label="Cosine" width="100"/><el-table-column prop="bm25_score" label="BM25" width="100"/><el-table-column prop="rrf_score" label="RRF" width="120"/><el-table-column prop="rerank_score" label="Rerank" width="100"/></el-table><EvidencePaths :paths="debugResult.diagnostics.graph_paths"/><h3>最终证据上下文</h3><details v-for="source in debugResult.sources" :key="source.source_id" class="citation" open><summary>[{{ source.source_id }}] {{ source.filename }} · {{ source.location }}</summary><p>{{ source.content }}</p></details><p v-if="!debugResult.sources.length" class="muted">没有满足当前条件的证据。</p><details><summary>诊断详情</summary><pre>{{ JSON.stringify(debugResult.diagnostics, null, 2) }}</pre></details></section>
        </template>
        <section v-if="page === 'strategy'" class="panel"><div class="panel-title"><h3>检索与证据判断</h3><el-select v-model="preset" style="width: 200px" @change="applyPreset"><el-option label="当前自定义策略" value="custom"/><el-option label="基线 · 纯向量" value="dense"/><el-option label="进阶 · 混合检索" value="hybrid"/><el-option label="完整链路" value="full"/></el-select><el-button type="primary" @click="saveStrategy">保存策略</el-button></div><div class="switch-grid"><div v-for="[key, label, description] in switches" :key="key" class="switch-item"><div><h4>{{ label }}</h4><p>{{ description }}</p></div><el-switch v-model="config[key]" :aria-label="label"/></div></div>
          <p v-if="config.graph_retrieval" class="filter-help">可上传两份资料，分别写入“星河项目的负责团队是青松小组。”和“青松小组的负责人是林岚。”，再问“星河项目的负责团队是谁？该团队的负责人是谁？”</p>
          <p v-if="config.structured_filters" class="filter-help">
            在问题开头写筛选条件，用空格分隔。可重复写标签，文档需包含全部标签。例如「{{ filterExample }}」
          </p>
          <h3>检索与分块参数</h3><el-select v-model="config.chunk_strategy" style="width: 220px"><el-option label="递归分块 · 默认500字" value="recursive"/><el-option label="递归短片段 · 默认250字" value="recursive_short"/><el-option label="父子分块 · 默认1200/300字" value="parent_child"/></el-select><el-alert title="分块参数以字符计数；修改后需重建已有文档索引。直接重建将恢复原始文档内容，覆盖人工片段修正。" type="info" :closable="false"/><div class="config-grid"><label v-for="[key, label, min, max] in numeric" :key="key">{{ label }}<el-input-number v-model="config[key]" :min="min" :max="max"/></label><label>重排相关性阈值<el-input-number v-model="config.rerank_threshold" :min="0" :max="1" :step="0.05" :precision="2"/></label><label>余弦阈值（纯向量档）<el-input-number v-model="config.cosine_threshold" :min="-1" :max="1" :step="0.05" :precision="2"/></label></div></section>
        <template v-if="page === 'tools'"><section class="panel"><h3>工具中心</h3><div v-for="tool in tools" :key="tool.name" class="switch-item"><div><h4>{{ tool.name }}</h4><p>{{ tool.description }}</p></div><el-switch v-model="tool.enabled" :disabled="tool.name === 'search_knowledge'" @change="toggleTool(tool)"/></div><p class="muted">工具只在当前用户授权范围内执行；新增外部工具需在后端注册实现。</p></section><section class="panel result-panel"><div class="panel-title"><h3>回答提示词</h3><el-button type="primary" @click="savePrompt">保存</el-button></div><el-input v-model="prompt" type="textarea" :rows="8"/></section></template>
        <template v-if="page === 'evaluation'"><section class="panel"><div class="panel-title"><div><h3>评测样本</h3><p class="muted">填写问题、参考答案和原子事实。参考事实用于判断检索覆盖率。</p></div><div class="inline"><el-button :loading="evalBusy" @click="generateDataset">从文档生成 5 条</el-button><el-button :loading="evalBusy" @click="compareStrategies">三档策略对比</el-button><el-button type="primary" :loading="evalBusy" @click="evaluate()">运行评测</el-button></div></div><el-input v-model="evaluationCases" type="textarea" :rows="10" class="code-input"/><el-alert v-if="health.provider === 'demo'" title="演示模式只使用词法匹配，不代表 Qwen 或真实 RAG 质量。" type="warning" :closable="false"/></section><section class="panel result-panel"><div class="panel-title"><h3>可复用测评集</h3><div class="inline"><el-input v-model="datasetName" placeholder="测评集名称"/><el-button @click="saveDataset">保存当前样本</el-button></div></div>
          <div v-for="item in datasets" :key="item.id" class="dataset-row">
            <button class="history-item" @click="evaluationCases = JSON.stringify(item.cases, null, 2)">
              {{ item.name }} · {{ item.origin }} · {{ item.cases.length }} 条（点击载入）
            </button>
            <el-button v-if="item.origin === 'feedback_corrected'" size="small" :disabled="evalBusy"
              :loading="evalBusy && regression?.id === item.id" @click="evaluate(item)">运行回归</el-button>
          </div>
        </section>
<section v-if="comparison" class="panel result-panel">
  <h3>三档策略对比</h3><p class="muted">同一批问题、相同资料、单轮 RAG；n 为各指标有效题数。Faithfulness 和 Answer Relevancy 排除拒答。</p>
  <el-table :data="comparison.comparisons">
    <el-table-column prop="strategy" label="策略"/>
    <el-table-column v-for="[key, label] in qualityMetrics" :key="key" :label="label" min-width="175"><template #default="{ row }">{{ summaryText(row, key) }}</template></el-table-column>
    <el-table-column label="拒答率" min-width="100"><template #default="{ row }">{{ row.metrics.refusal_rate != null ? `${(row.metrics.refusal_rate * 100).toFixed(1)}%` : '缺失' }}</template></el-table-column>
    <el-table-column label="回答耗时 P95（不含评分）" min-width="195"><template #default="{ row }">{{ graphP95Text(row) }}</template></el-table-column>
  </el-table>
  <details v-for="item in comparison.comparisons" :key="item.id"><summary>{{ item.strategy }} · 逐题回答与引用</summary><pre>{{ JSON.stringify(item.results, null, 2) }}</pre></details>
</section>
<section v-if="evaluation" ref="evaluationPanel" class="panel result-panel">
  <h3>质量指标</h3>
  <p v-if="regression" class="filter-help">反馈回归 · {{ regression.name }} · {{ regression.cases.length }} 条</p>
  <p v-if="evaluation.decision_counts" class="filter-help">
    作答判断 · 符合 {{ evaluation.decision_counts.matched }} 题 · 不符 {{ evaluation.decision_counts.mismatched }} 题
    · 技术拒答 {{ evaluation.decision_counts.protocol_errors }} 题 · 其他未判定 {{ evaluation.decision_counts.unscored }} 题
  </p>
  <p class="muted">作答判断仅检查是否按预期作答或拒答。答案内容请结合引用和质量指标核对。</p>
  <p class="muted">Faithfulness 和 Answer Relevancy 只评分发布答案，拒答单列。上下文指标独立评分；缺失不作为零分。</p>
  <p v-if="evaluation.status === 'partial_missing'" class="muted">部分评测或 Judge 失败，缺失指标不计入均值。</p>
  <p class="muted">回答耗时 P95（不含评分）：{{ graphP95Text(evaluation) }} · 单题费用：{{ evaluation.cost?.per_unit_yuan != null ? `${evaluation.cost.per_unit_yuan.toFixed(4)} 元` : '缺少逐次用量，未统计' }}</p>
  <div ref="chartEl" class="metric-chart"></div>
  <el-table :data="evaluation.results">
    <el-table-column prop="question" label="问题" min-width="220"/>
    <el-table-column prop="answer" label="回答" min-width="260" show-overflow-tooltip/>
    <el-table-column label="预期 / 实际作答" min-width="215">
      <template #default="{ row }"><span :class="{ 'decision-miss': row.decision_correct === false || row.decision_error }">{{ decisionText(row) }}</span></template>
    </el-table-column>
    <el-table-column v-for="[key, label] in qualityMetrics" :key="key" :label="label" min-width="150"><template #default="{ row }">{{ qualityText(row, key) }}</template></el-table-column>
  </el-table>
</section>
<section class="panel result-panel"><h3>历史评测</h3><button v-for="item in evaluationHistory" :key="item.id" class="history-item" @click="showEvaluation(item.id)">{{ item.id.slice(0, 8) }} · {{ item.provider }} · {{ item.status }}</button></section></template>

        <section v-if="page === 'applications'" class="panel"><div class="panel-title"><div><h3>应用管理</h3><p class="muted">为同一知识库配置多个客服应用，再到知识问答中选择。</p></div><el-button type="primary" @click="applicationDialog()">创建应用</el-button></div><el-table :data="applications"><el-table-column prop="name" label="应用"/><el-table-column prop="strategy" label="检索策略"/><el-table-column prop="mode" label="运行模式"/><el-table-column prop="welcome" label="欢迎语" min-width="220" show-overflow-tooltip/><el-table-column label="操作"><template #default="{ row }"><el-button text @click="applicationDialog(row)">编辑</el-button></template></el-table-column></el-table></section>
        <template v-if="page === 'feedback'">
          <section v-if="feedbackDatasets.length" class="panel">
            <h3>反馈测评集</h3>
            <p class="muted">回归沿用原问答模式和筛选范围，使用当前知识库策略及默认提示词。结果在质量评测中打开，手工编辑的样本会保留。</p>
            <div v-for="item in feedbackDatasets" :key="item.id" class="dataset-row">
              <div>
                <b>{{ item.name }} · {{ item.cases.length }} 条</b>
                <p v-for="sample in item.cases" :key="sample.question" class="muted">
                  {{ sample.source_mode === 'rag' ? '单轮 RAG' : sample.source_mode === 'agent' ? 'Agent 循环' : '默认模式' }}
                  · {{ sample.answerable === false ? '应拒答' : '应作答' }} · {{ sample.question }}
                </p>
              </div>
              <el-button type="primary" plain :disabled="evalBusy"
                :loading="evalBusy && regression?.id === item.id" @click="evaluate(item)">运行回归</el-button>
            </div>
          </section>
          <section class="panel" :class="{ 'result-panel': feedbackDatasets.length }">
            <h3>对话反馈</h3>
            <p class="muted">从“没有帮助”的回答开始，订正预期答案或标为应拒答。保存后可在反馈测评集运行回归。</p>
            <div v-for="item in feedbackItems" :key="item.id" class="chunk-card">
              <div class="panel-title">
                <b>{{ item.helpful ? '有帮助' : '没有帮助' }} · {{ item.question }}</b>
                <el-button @click="correctFeedback(item)">订正为测评样本</el-button>
              </div>
              <p>{{ item.answer }}</p><p v-if="item.comment">{{ item.comment }}</p>
            </div>
            <p v-if="!feedbackItems.length" class="muted">回答后点击“有帮助 / 没有帮助”，这里会显示记录。</p>
          </section>
        </template>
        <section v-if="page === 'models'" class="panel"><div class="panel-title"><h3>模型配置与连通测试</h3><el-button :loading="modelBusy" @click="testModels">测试三类模型</el-button></div><template v-if="modelStatus"><div class="config-grid"><label>生成模型<b>{{ modelStatus.generation }}</b></label><label>向量模型<b>{{ modelStatus.embedding }} · {{ modelStatus.dimension }} 维</b></label><label>重排模型<b>{{ modelStatus.rerank }}</b></label></div><p class="muted">当前后端：{{ modelStatus.provider }}。真实模型的 Key、地域地址和模型名在部署环境 .env 中配置，修改后重启 API 与 worker 并重建向量。</p><pre>{{ modelStatus.fingerprint }}</pre></template><pre v-if="modelTest">{{ JSON.stringify(modelTest, null, 2) }}</pre></section>
      </template>
    </main>

    <el-dialog v-model="appDialog" title="客服应用配置" width="600"><el-form label-position="top"><el-form-item label="应用名称"><el-input v-model="appForm.name" placeholder="应用名称"/></el-form-item><el-form-item label="检索策略"><el-select v-model="appForm.strategy"><el-option label="纯向量" value="dense"/><el-option label="混合检索" value="hybrid"/><el-option label="完整链路" value="full"/><el-option label="知识库自定义" value="custom"/></el-select></el-form-item><el-form-item label="运行模式"><el-select v-model="appForm.mode"><el-option label="单轮 RAG" value="rag"/><el-option label="Agent 循环" value="agent"/></el-select></el-form-item><el-form-item label="欢迎语"><el-input v-model="appForm.welcome"/></el-form-item><el-form-item label="依据不足时的回复"><el-input v-model="appForm.fallback"/></el-form-item><el-form-item label="回答提示词"><el-input v-model="appForm.prompt" type="textarea" :rows="4"/></el-form-item><el-form-item label="启用"><el-switch v-model="appForm.enabled"/></el-form-item></el-form><template #footer><el-button type="primary" :disabled="!appForm.name?.trim()" @click="saveApplication">保存应用</el-button></template></el-dialog>
    <el-dialog v-model="feedbackDialog" title="人工订正标准答案" width="min(600px, 94vw)">
      <p class="trace-query">{{ feedbackForm.question }}</p>
      <el-form label-position="top" @submit.prevent="saveFeedbackCase">
        <el-form-item label="测评集名称"><el-input v-model="feedbackForm.name" maxlength="120" placeholder="测评集名称"/></el-form-item>
        <el-form-item label="预期行为">
          <el-radio-group v-model="feedbackForm.answerable">
            <el-radio :value="true">应作答</el-radio><el-radio :value="false">应拒答</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="feedbackForm.answerable ? '标准答案' : '预期拒答内容'">
          <el-input v-model="feedbackForm.reference_answer" maxlength="5000" type="textarea" :rows="3"
            :placeholder="feedbackForm.answerable ? '正确的标准答案' : '例如，资料中未给出该项目的预算，无法回答。'"/>
        </el-form-item>
        <el-form-item :label="feedbackForm.answerable ? '原子事实（必填）' : '原子事实（可留空）'">
          <el-input v-model="feedbackForm.factsText" placeholder='原子事实 JSON 数组，例如 ["保修期为24个月"]' type="textarea" :rows="3"/>
          <p class="muted">请从原文提取事实，每条只写一个要点。应拒答样本可保留空数组。</p>
        </el-form-item>
      </el-form>
      <template #footer><el-button type="primary" :loading="savingFeedback" @click="saveFeedbackCase">保存测评样本</el-button></template>
    </el-dialog>
    <el-dialog v-model="kbDialog" title="创建知识库" width="420"><el-input v-model="newKbName" placeholder="知识库名称" @keyup.enter="createKb"/><template #footer><el-button type="primary" :disabled="!newKbName.trim()" @click="createKb">创建</el-button></template></el-dialog>
    <el-drawer v-model="chunkDialog" title="父块片段管理" size="min(650px, 100vw)"><div v-for="item in chunks" :key="item.id" class="chunk-card"><div class="panel-title"><b>片段 {{ item.ordinal + 1 }} · {{ item.metadata.location }}</b><el-button text @click="editChunk = { ...item }">编辑</el-button></div><p>{{ item.content }}</p></div><div v-if="editChunk" class="edit-box"><el-input v-model="editChunk.content" type="textarea" :rows="10"/><el-button type="primary" @click="saveChunk">保存并重新索引</el-button></div></el-drawer>
    <el-drawer v-model="traceDialog" title="运行记录" size="min(650px, 100vw)">
      <template v-if="trace">
        <p class="trace-query">{{ trace.query }}</p>
        <p class="muted">
          {{ trace.status }} <template v-if="Number.isFinite(trace.elapsed_ms)">· 总耗时 {{ trace.elapsed_ms }} ms</template>
          · 检索重试 {{ trace.grade_retries }} 次 · 答案重写 {{ trace.check_retries }} 次
        </p>
        <p v-if="trace.error">{{ trace.error }}</p>
        <p class="muted">条形长度按本次最慢节点的耗时计算。</p>
        <TraceSteps :key="trace.id" :steps="trace.steps"/>
      </template>
    </el-drawer>
  </div>
</template>
