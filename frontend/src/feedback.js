export function feedbackCase({ run_id, name, reference_answer, answerable = true, factsText = '' }) {
  if (!name.trim()) throw new Error('请填写测评集名称')
  if (!reference_answer.trim()) throw new Error(answerable ? '请填写标准答案' : '请填写预期的拒答内容')
  let facts
  try {
    facts = JSON.parse(factsText.trim() || '[]')
  } catch {
    throw new Error('请将原子事实填写为 JSON 数组，例如 ["保修期为24个月"]')
  }
  if (!Array.isArray(facts) || facts.length > 20 || facts.some(f => typeof f !== 'string' || !f.trim())) {
    throw new Error('原子事实应为字符串数组，最多 20 条，每条内容不能为空')
  }
  if (answerable && !facts.length) throw new Error('应作答样本至少需要一条原子事实')
  return {
    run_id, name: name.trim(), reference_answer: reference_answer.trim(), answerable,
    reference_facts: facts.map(fact => fact.trim()),
  }
}

export function feedbackEvaluation(kb_id, cases) {
  // Older saved cases predate source_mode. Keep the evaluation API's default in that case.
  const mode = cases[0]?.source_mode
  return mode ? { kb_id, cases, mode } : { kb_id, cases }
}
