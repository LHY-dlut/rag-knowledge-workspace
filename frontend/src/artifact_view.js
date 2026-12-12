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

const chartFont = 'system-ui, PingFang SC, Microsoft YaHei, sans-serif'
const chartTooltip = {
  renderMode: 'richText', confine: true, backgroundColor: '#fff', borderColor: '#e3e8f1',
  textStyle: { color: '#17233c', fontFamily: chartFont, fontSize: 12 },
}

export function numericOption(group) {
  const points = (group.points || []).filter(p => typeof p.value === 'number' && Number.isFinite(p.value))
  return {
    textStyle: { fontFamily: chartFont, color: '#66738a' },
    tooltip: { ...chartTooltip, trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: '#eef2ff' } } },
    grid: { top: 38, right: 14, bottom: 84, left: 54 },
    xAxis: {
      type: 'category', data: points.map(p => p.label),
      axisTick: { show: false }, axisLine: { lineStyle: { color: '#cbd3e3' } },
      axisLabel: {
        interval: 0, color: '#526078', margin: 24, width: 100, height: 51,
        lineHeight: 17, overflow: 'breakAll', lineOverflow: 'truncate',
      },
    },
    yAxis: {
      type: 'value', name: String(group.unit), min: Math.min(0, ...points.map(p => p.value)),
      nameTextStyle: { color: '#66738a' }, axisLabel: { color: '#66738a' },
      splitLine: { lineStyle: { color: '#e3e8f1', type: 'dashed' } },
    },
    series: [{
      type: 'bar', data: points.map(p => p.value), barMaxWidth: 46,
      label: { show: true, position: 'outside', color: '#17233c', fontWeight: 600 },
      itemStyle: { color: '#5068d6', borderRadius: [5, 5, 0, 0] },
      emphasis: { itemStyle: { color: '#3e56cf' } },
    }],
  }
}

export function graphOption(graph) {
  const nodes = (graph.nodes || []).map(n => ({ id: String(n.id), name: String(n.name),
    symbolSize: n.category === 'source' ? 32 : 20,
    itemStyle: { color: n.category === 'source' ? '#3e56cf' : '#147e66', borderColor: '#fff', borderWidth: 2 } }))
  const ids = new Set(nodes.map(n => n.id))
  const links = (graph.edges || []).filter(e => ids.has(String(e.source)) && ids.has(String(e.target)))
    .map(e => ({ source: String(e.source), target: String(e.target) }))
  return {
    textStyle: { fontFamily: chartFont },
    tooltip: { ...chartTooltip },
    series: [{
      type: 'graph', layout: 'force', data: nodes, links, roam: true,
      force: { repulsion: 180, edgeLength: 96, gravity: 0.18 },
      label: { show: true, position: 'bottom', width: 120, color: '#17233c', overflow: 'truncate' },
      lineStyle: { color: '#899ac9', width: 1.5, opacity: 0.75 },
      edgeSymbol: ['none', 'arrow'], edgeSymbolSize: 7,
      emphasis: { focus: 'adjacency' },
    }],
  }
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
