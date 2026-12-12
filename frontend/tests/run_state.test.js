import test from 'node:test'
import assert from 'node:assert/strict'
import { markInterruptedSteps, stepStatusText, traceRows } from '../src/run_state.js'

test('explicit cancellation settles only the active node without inventing its duration', () => {
  const input = [{ node: 'generate', status: 'completed', elapsed_ms: 20 }, { node: 'check', status: 'running' }]
  const stopped = markInterruptedSteps(input, 'cancelled')
  assert.equal(stepStatusText(stopped[1]), '已取消')
  assert.equal(stopped[1].elapsed_ms, undefined)
  assert.deepEqual(stopped[0], input[0])
  assert.equal(input[1].status, 'running')
})

test('disconnect does not report a backend cancellation or failure', () => {
  const [step] = markInterruptedSteps([{ node: 'grade', status: 'running' }], 'network')
  assert.equal(step.status, 'interrupted')
  assert.equal(stepStatusText(step), '连接中断，待恢复')
})

test('a persisted failure survives an interrupted subscriber', () => {
  const [step] = markInterruptedSteps([{ node: 'check', status: 'failed', elapsed_ms: 30 }], 'cancelled')
  assert.equal(step.status, 'failed')
  assert.equal(stepStatusText(step), '已失败 · 30 ms')
})

test('restored authoritative steps replace local uncertainty and retain a valid zero duration', () => {
  const transient = markInterruptedSteps([{ node: 'rewrite', status: 'running' }], 'network')
  assert.equal(stepStatusText(transient[0]), '连接中断，待恢复')
  const authoritative = { node: 'rewrite', status: 'completed', elapsed_ms: 0 }
  assert.equal(stepStatusText(authoritative), '已完成 · 0 ms')
  assert.equal(stepStatusText({ status: 'completed' }), '已完成')
})

test('live and persisted trace notes preserve policy, reason, reuse and transport', () => {
  const outputs = [
    { worker: 'retrieval_worker', reason: '检索证据' },
    { route: 'knowledge', applied_filters: { tags: ['售后', '家电'], filename_contains: 'X10' } },
    { retrieval_reuse: { cache_hit: false }, retrieval: { candidate_count: 8, source_count: 0 } },
    { retrieval_reuse: { cache_hit: true } },
    { grade_policy: { decision: 'direct', reason: '原文直接支持' }, grade: { passed: true, reason: '原文直接支持' } },
    { tool_transport: 'mcp' },
    { check: { passed: false, reason: '引用不足' }, feedback: '引用不足' },
  ]
  const live = traceRows(outputs.map(output => ({ output }))).map(row => row.notes)
  const restored = traceRows(outputs.map(output_summary => ({ output_summary }))).map(row => row.notes)
  assert.deepEqual(live, restored)
  assert.deepEqual(live[0], ['交给 retrieval_worker', '检索证据'])
  assert.deepEqual(live[1], ['路由 · knowledge', '标签 · 售后、家电', '文件名包含 · X10'])
  assert.match(live[2].join(' '), /证据 0 条.*缓存未命中/)
  assert.match(live[3][0], /缓存命中/)
  assert.match(live[4][0], /direct/)
  assert.equal(live[4].filter(value => value === '原文直接支持').length, 1)
  assert.match(live[5][0], /mcp/)
  assert.deepEqual(live[6], ['未通过', '引用不足'])
})

test('trace bars are relative to the slowest step, preserving zero and missing durations', () => {
  const bars = values => traceRows(values.map(elapsed_ms => ({ elapsed_ms }))).map(row => row.percent)
  assert.deepEqual(bars([20, 0, 80, undefined, NaN, -1]), [25, 0, 100, null, null, null])
  assert.deepEqual(bars([0]), [0])
  assert.deepEqual(bars([]), [])
})
