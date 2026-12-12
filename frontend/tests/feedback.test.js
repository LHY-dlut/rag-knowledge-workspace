import test from 'node:test'
import assert from 'node:assert/strict'
import { feedbackCase, feedbackEvaluation } from '../src/feedback.js'
import { decisionText } from '../src/evaluation_metrics.js'

const form = { run_id: 'r', name: '订正', question: '预算是多少？', reference_answer: '无法确定', factsText: '[]' }

test('answerable examples require a non-empty list of facts by default', () => {
  for (const factsText of ['', '[]', '[" "]', '[0]', '{}', 'bad json']) {
    assert.throws(() => feedbackCase({ ...form, factsText }), /原子事实/)
  }
  assert.deepEqual(feedbackCase({ ...form, reference_answer: ' 50 万元 ', factsText: '["预算为50万元"]' }), {
    run_id: 'r', name: '订正', reference_answer: '50 万元', reference_facts: ['预算为50万元'], answerable: true,
  })
})

test('a corrected refusal permits empty facts but still needs a human reference answer', () => {
  for (const factsText of ['', '[]']) {
    assert.deepEqual(feedbackCase({ ...form, answerable: false, factsText }), {
      run_id: 'r', name: '订正', reference_answer: '无法确定', reference_facts: [], answerable: false,
    })
  }
  assert.throws(() => feedbackCase({ ...form, reference_answer: ' ', answerable: false }), /拒答/)
})

test('regression labels compare answerability only and distinguish missing decisions from failures', () => {
  assert.equal(decisionText({ answerable: false, metrics: { rejected: true }, decision_correct: true }), '应拒答 / 拒答 · 符合预期')
  assert.equal(decisionText({ answerable: true, metrics: { rejected: true }, decision_correct: false }), '应作答 / 拒答 · 不符预期')
  assert.equal(decisionText({ answerable: false, metrics: { rejected: false }, decision_correct: false }), '应拒答 / 已作答 · 不符预期')
  assert.equal(decisionText({}), '未标注 / 未完成 · 未判定')
})

test('regression reuses the source mode and resolved scope while old cases use the API default', () => {
  for (const mode of ['rag', 'agent']) {
    const cases = [{ source_mode: mode, question: '代号是什么？', filters: { tags: ['售后'], filename_contains: 'X10' },
      history: [{ role: 'user', content: '星河项目' }], answerable: false, reference_facts: [] }]
    assert.deepEqual(feedbackEvaluation('kb', cases), { kb_id: 'kb', mode, cases })
  }
  const old = [{ question: '旧样本' }]
  assert.deepEqual(feedbackEvaluation('kb', old), { kb_id: 'kb', cases: old })
})
