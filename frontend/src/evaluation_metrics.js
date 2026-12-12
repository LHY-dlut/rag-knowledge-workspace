export const qualityMetrics = [
  ['faithfulness', 'Faithfulness'],
  ['answer_relevancy', 'Answer Relevancy'],
  ['context_precision', 'Context Precision'],
  ['context_recall', 'Context Recall'],
]

const answerMetrics = new Set(['faithfulness', 'answer_relevancy'])

export function qualityValue(row, key) {
  if (answerMetrics.has(key) && row.metrics?.rejected === true) return null
  const value = row.metrics?.[key]
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 1 ? value : null
}

export function qualityText(row, key) {
  if (answerMetrics.has(key) && row.metrics?.rejected === true) return '拒答，不适用'
  return qualityValue(row, key)?.toFixed(3) ?? '缺失 / 不适用'
}

export function qualitySummary(evaluation, key) {
  if (Array.isArray(evaluation?.results)) {
    const values = evaluation.results.map(row => qualityValue(row, key)).filter(v => v !== null)
    return { value: values.length ? values.reduce((a, b) => a + b, 0) / values.length : null, n: values.length }
  }
  return { value: qualityValue({ metrics: evaluation?.metrics }, key), n: evaluation?.metric_counts?.[key]?.valid ?? null }
}

export function summaryText(evaluation, key) {
  const { value, n } = qualitySummary(evaluation, key)
  return `${value?.toFixed(3) ?? '缺失 / 不适用'}（n=${n ?? '未记录'}）`
}

export function graphP95Text(evaluation) {
  const duration = evaluation?.latency?.graph?.p95_ms
  return typeof duration === 'number' && Number.isFinite(duration) ? `${(duration / 1000).toFixed(2)} s` : '未记录'
}

const decisionErrors = {
  grade_response_invalid: '证据判断格式异常',
  grade_evidence_invalid: '证据片段无效',
  check_response_invalid: '答案核验格式异常',
  light_response_invalid: '轻量核验格式异常',
  citation_invalid: '引用缺失、格式或编号无效',
  check_evidence_invalid: '核验片段无效',
}

export function decisionText(row) {
  const expected = row.answerable === true ? '应作答' : row.answerable === false ? '应拒答' : '未标注'
  if (row.decision_error) {
    const reason = decisionErrors[row.decision_error] ?? '核验异常'
    return `${expected} / 技术拒答 · ${reason}，未判定`
  }
  const actual = row.metrics?.rejected === true ? '拒答' : row.metrics?.rejected === false ? '已作答' : '未完成'
  const match = row.decision_correct === true ? '符合预期' : row.decision_correct === false ? '不符预期' : '未判定'
  return `${expected} / ${actual} · ${match}`
}
