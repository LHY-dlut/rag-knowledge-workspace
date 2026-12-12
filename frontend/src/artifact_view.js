// Build chart options locally from the validated data. Never accept model JS,
// arbitrary ECharts options, HTML tooltips or a formatter function from payloads.
export function mergeArtifacts(current = [], incoming = []) {
  const items = new Map(current.map(item => [item.id, item]))
  for (const item of incoming) if (item?.id) items.set(item.id, item)
  return [...items.values()]
}

export const artifactNames = { chart: '图表', report: '报告', webpage: '网页' }

export function applyRunArtifacts(message, state) {
  message.artifacts = mergeArtifacts(message.artifacts, state.artifacts || [])
  // The original done event can still say pending after a newer review was saved.
  if (!message.artifact_review || message.artifact_review.status === 'pending') {
    message.artifact_review = state.artifact_review ?? message.artifact_review ?? null
  }
}

// Replay can continue after done with a decision made in a different tab.
export function applyArtifactEvent(message, name, value) {
  if (name === 'done') applyRunArtifacts(message, value)
  if (name === 'artifact_review') applyRunArtifacts(message, { artifact_review: value })
  if (name === 'artifact_ready') applyRunArtifacts(message, { artifacts: [value.artifact] })
  if (name === 'artifact_unavailable') message.artifactWarning = value.reason
}

export function conversionTypes(message) {
  const review = message.artifact_review
  if (message.role !== 'assistant' || !message.run_id || message.provisional || message.rejected ||
      !message.citations?.length || review?.status === 'pending') return []
  return Object.keys(artifactNames).filter(type =>
    !(review?.status === 'declined' && review.type === type) && !message.artifacts?.some(item => item.type === type))
}

export async function reviewArtifact(message, approved, request) {
  if (message.artifact_review?.status !== 'pending' || typeof approved !== 'boolean') return
  const result = await request(`/runs/${message.run_id}/artifact-review`, {
    method: 'POST', body: { approved },
  })
  applyRunArtifacts(message, { artifact_review: result.artifact_review, artifacts: [result.artifact] })
}

export async function convertArtifact(message, type, request, confirm) {
  if (!conversionTypes(message).includes(type)) return
  try {
    const action = await confirm(`将根据这条回答及其引用生成并保存${artifactNames[type]}。`, '确认生成成果', {
      confirmButtonText: '确认保存', cancelButtonText: '取消',
    })
    if (action !== 'confirm' || !conversionTypes(message).includes(type)) return
  } catch (reason) {
    if (reason === 'cancel' || reason === 'close') return
    throw reason
  }
  const item = await request(`/runs/${message.run_id}/artifacts`, {
    method: 'POST', body: { type, confirmed: true },
  })
  message.artifacts = mergeArtifacts(message.artifacts, [item])
}

export function numericOption(group) {
  const points = (group.points || []).filter(p => typeof p.value === 'number' && Number.isFinite(p.value))
  return {
    tooltip: { trigger: 'axis', renderMode: 'richText' },
    grid: { top: 20, right: 30, bottom: 160, left: 65 },
    xAxis: { type: 'category', data: points.map(p => p.label), axisLabel: { rotate: 20, width: 160, overflow: 'break' } },
    yAxis: { type: 'value', name: String(group.unit), min: Math.min(0, ...points.map(p => p.value)) },
    series: [{ type: 'bar', data: points.map(p => p.value), label: { show: true, position: 'top' },
      itemStyle: { color: '#42816e', borderRadius: [5, 5, 0, 0] } }],
  }
}

export function graphOption(graph) {
  const nodes = (graph.nodes || []).map(n => ({ id: String(n.id), name: String(n.name),
    symbolSize: n.category === 'source' ? 42 : 26,
    itemStyle: { color: n.category === 'source' ? '#42816e' : '#466fa1' } }))
  const ids = new Set(nodes.map(n => n.id))
  const links = (graph.edges || []).filter(e => ids.has(String(e.source)) && ids.has(String(e.target)))
    .map(e => ({ source: String(e.source), target: String(e.target) }))
  return { tooltip: { renderMode: 'richText' }, series: [{ type: 'graph', layout: 'force',
    data: nodes, links, roam: true, force: { repulsion: 200, edgeLength: 130 },
    label: { show: true, width: 180, overflow: 'truncate' }, edgeSymbol: ['none', 'arrow'] }] }
}

export async function downloadArtifact(item, token) {
  if (!/^[0-9a-f-]{36}$/i.test(item.id) || !['chart', 'report', 'webpage'].includes(item.type)) throw new Error('无效成果')
  const response = await fetch(`/api/artifacts/${item.id}/download`, { headers: { Authorization: `Bearer ${token}` } })
  if (!response.ok) throw new Error(`下载失败：HTTP ${response.status}`)
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url; link.download = `rag-${item.type}-${item.id.slice(0, 8)}.${item.type === 'chart' ? 'json' : 'html'}`
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
