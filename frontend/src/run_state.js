// A disconnected subscriber does not determine the backend job's final state.
export function markInterruptedSteps(steps, reason) {
  const status = reason === 'cancelled' ? 'cancelled' : 'interrupted'
  return steps.map(step => step.status === 'running' ? { ...step, status } : step)
}

export function stepStatusText(step) {
  if (step.status === 'running') return '执行中'
  if (step.status === 'cancelled') return '已取消'
  if (step.status === 'interrupted') return '连接中断，待恢复'
  const label = step.status === 'failed' ? '已失败' : step.status === 'unavailable' ? '不可用' : '已完成'
  return Number.isFinite(step.elapsed_ms) ? `${label} · ${step.elapsed_ms} ms` : label
}

const nodeLabels = {
  planner_agent: '检索规划员', analyst_agent: '证据查证员',
  supervisor: '任务调度', route: '路由选择', authorize: '工具授权', tool: '工具调用',
  rewrite: '改写问题', retrieve: '检索证据', grade: '证据判断', generate: '生成草稿',
  check: '答案核验', fallback: '拒答', artifact: '生成成果', artifact_review: '成果确认',
}

function retrievalHit(step) {
  const live = step.output?.retrieval_reuse?.cache_hit
  if (typeof live === 'boolean') return live
  const saved = step.output_summary?.retrieval_reuse?.cache_hit
  return typeof saved === 'boolean' ? saved : null
}

export function retrievalSummary(steps) {
  const rounds = new Map()
  for (const step of steps) {
    if (step.node !== 'retrieve' || step.status !== 'completed') continue
    // Replayed events share an ordinal. An incomplete copy must not erase a known result.
    const key = step.ordinal ?? step
    const hit = retrievalHit(step)
    if (hit !== null || !rounds.has(key)) rounds.set(key, hit)
  }
  if (rounds.size < 2) return null
  const known = [...rounds.values()].filter(hit => hit !== null)
  const hits = known.filter(hit => hit).length
  return {
    rounds: rounds.size,
    calls: known.length ? known.length - hits : null,
    hits: known.length ? hits : null,
    unknown: rounds.size - known.length,
  }
}

function stepNotes(step) {
  const output = step.output ?? step.output_summary ?? {}
  const lines = []
  const add = value => { if (typeof value === 'string' && value.trim()) lines.push(value) }
  if (output.worker) add(`交给 ${output.worker}`)
  if (output.route) add(`路由 · ${output.route}`)
  if (output.memory_keys?.length) add('使用主题 · ' + output.memory_keys.join('、'))
  if (output.research_questions) {
    if (!output.research_questions.length) add('使用原问题检索')
    for (const question of output.research_questions) add('子问题 · ' + question)
  }
  const review = output.evidence_review
  if (review) {
    if (!review.valid_ids) add('来源编号无效，交由证据判断复核')
    if (review.source_ids?.length) add('相关来源 · ' + review.source_ids.join('、'))
    add(review.search_again ? '补查 · ' + review.followup : '交由证据判断')
  }
  const filters = output.applied_filters
  if (filters?.tags?.length) add(`标签 · ${filters.tags.join('、')}`)
  if (filters?.file_types?.length) add(`类型 · ${filters.file_types.join('、')}`)
  if (filters?.filename_contains) add(`文件名包含 · ${filters.filename_contains}`)
  if (filters?.document_ids?.length) add(`限定 ${filters.document_ids.length} 份文档`)
  if (output.tool_transport) add(`工具通道 · ${output.tool_transport}`)
  add(output.reason)
  if (output.standalone_query) add(`问题 · ${output.standalone_query}`)
  const retrieval = output.retrieval
  add(retrieval?.reason === 'no_ready_documents' ? '没有符合筛选条件的就绪文档' : retrieval?.reason)
  if (Number.isFinite(retrieval?.source_count)) {
    const count = Number.isFinite(retrieval.candidate_count) ? `候选 ${retrieval.candidate_count} 条 · ` : ''
    add(`${count}证据 ${retrieval.source_count} 条`)
  }
  const hit = retrievalHit(step)
  if (hit !== null) add(hit ? '缓存命中，复用上次检索' : '缓存未命中，执行检索')
  const policy = output.grade_policy
  const decision = { direct: '原文直判', model: '模型判断', empty: '无可用证据' }[policy?.decision]
  if (policy?.decision) add(`判断策略 · ${decision ? decision + ' · ' : ''}${policy.decision}`)
  add(policy?.reason)
  for (const judgment of [output.grade, output.check]) {
    if (typeof judgment?.passed === 'boolean') add(judgment.passed ? '通过' : '未通过')
    add(judgment?.reason)
  }
  add(output.feedback)
  add(output.error_type)
  return [...new Set(lines)]
}

export function traceRows(steps) {
  // Bar lengths compare nodes in this run. Missing durations are not zero.
  const durations = steps.map(({ elapsed_ms }) =>
    Number.isFinite(elapsed_ms) && elapsed_ms >= 0 ? elapsed_ms : null)
  const longest = Math.max(0, ...durations)
  return steps.map((step, index) => ({
    step,
    label: nodeLabels[step.node] || step.node,
    notes: stepNotes(step),
    percent: durations[index] === null ? null : longest ? durations[index] * 100 / longest : 0,
  }))
}
