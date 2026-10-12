import test from 'node:test'
import assert from 'node:assert/strict'
import { qualityMetrics, qualityText, qualitySummary, graphP95Text } from '../src/evaluation_metrics.js'

test('all four metrics have independent columns', () => {
  assert.deepEqual(qualityMetrics.map(([key]) => key), ['faithfulness', 'answer_relevancy', 'context_precision', 'context_recall'])
})

test('old refusal scores cannot inflate answer metrics or erase context scores', () => {
  const data = { results: [
    { metrics: { rejected: false, faithfulness: 0.5, answer_relevancy: 0, context_recall: 1 } },
    { metrics: { rejected: true, faithfulness: 1, answer_relevancy: 1, context_recall: 0 } },
  ] }
  assert.deepEqual(qualitySummary(data, 'faithfulness'), { value: 0.5, n: 1 })
  assert.deepEqual(qualitySummary(data, 'answer_relevancy'), { value: 0, n: 1 })
  assert.deepEqual(qualitySummary(data, 'context_recall'), { value: 0.5, n: 2 })
  assert.equal(qualityText(data.results[1], 'answer_relevancy'), '拒答，不适用')
})

test('missing, boolean, nonfinite and invalid scores are not zero', () => {
  const data = { results: [null, true, NaN, Infinity, -0.1, 1.1].map(value => ({ metrics: { faithfulness: value } })) }
  assert.deepEqual(qualitySummary(data, 'faithfulness'), { value: null, n: 0 })
  assert.equal(qualityText(data.results[0], 'faithfulness'), '缺失 / 不适用')
})

test('legitimate zero remains a valid score', () => {
  assert.deepEqual(qualitySummary({ results: [{ metrics: { context_precision: 0 } }] }, 'context_precision'), { value: 0, n: 1 })
})

test('aggregate-only history does not invent a denominator', () => {
  assert.deepEqual(qualitySummary({ metrics: { faithfulness: 0.9 } }, 'faithfulness'), { value: 0.9, n: null })
})

test('evaluation elapsed time is never relabeled as answer latency', () => {
  assert.equal(graphP95Text({ metrics: { elapsed_ms: 12345 } }), '未记录')
  assert.equal(graphP95Text({ latency: { graph: { p95_ms: 12345 } } }), '12.35 s')
})
