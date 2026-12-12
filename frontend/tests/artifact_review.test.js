import test from 'node:test'
import assert from 'node:assert/strict'
import { streamChat } from '../src/api.js'
import { applyArtifactEvent, applyRunArtifacts, conversionTypes, convertArtifact, reviewArtifact } from '../src/artifact_view.js'

const pending = { type: 'chart', status: 'pending' }
const answer = () => ({ role: 'assistant', run_id: 'r', citations: [{ source_id: 'S1' }], artifacts: [] })

for (const status of ['approved', 'declined']) {
  test(`replay honors a later ${status} decision after the original pending done`, async t => {
    const message = answer(), saved = { id: '1', type: 'chart' }
    const replay = [
      ['artifact_review', pending],
      ['done', { answer: 'ok', artifact_review: pending, artifacts: [] }],
      ['artifact_review', { ...pending, status }],
    ]
    if (status === 'approved') replay.push(['artifact_ready', { artifact: saved }])
    const frames = replay.map(([name, data], index) =>
      `id: r:${index + 1}\nevent: ${name}\ndata: ${JSON.stringify(data)}\n\n`).join('')
    t.mock.method(globalThis, 'fetch', async url => {
      assert.equal(url, '/api/runs/r/events?after=0')
      return new Response(frames)
    })
    await streamChat({ run_id: 'r' }, 'test', (name, value) => applyArtifactEvent(message, name, value))
    assert.deepEqual(message.artifact_review, { type: 'chart', status })
    assert.deepEqual(message.artifacts, status === 'approved' ? [saved] : [])
    assert.deepEqual(conversionTypes(message), ['report', 'webpage'])
    applyArtifactEvent(message, 'done', { artifact_review: pending, artifacts: [] })
    assert.equal(message.artifact_review.status, status)
    await reviewArtifact(message, true, assert.fail)
  })
}

test('new chats always request review, including plain answers and fallback after a lost done event', async t => {
  const steps = [{ node: 'check', ordinal: 1, status: 'completed', output_summary: { check: { passed: true } } }]
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    if (url === '/api/chat/runs') {
      assert.equal(options.method, 'POST')
      calls.push(JSON.parse(options.body))
      return Response.json({ data: { run_id: 'r' } })
    }
    if (url === '/api/runs/r/events?after=0') {
      return new Response(calls.length === 1
        ? 'id: r:1\nevent: done\ndata: {"answer":"ok","artifact_review":null}\n\n' : '')
    }
    assert.equal(url, '/api/runs/r')
    return Response.json({ data: { status: 'completed', answer: 'ok', steps, artifact_review: pending } })
  })
  for (const output_type of ['answer', 'chart']) {
    const events = []
    await streamChat({ output_type, review_artifacts: false }, 'test', (name, data) => events.push([name, data]))
    const [name, data] = events.at(-1)
    assert.equal(name, 'done')
    assert.deepEqual(data.artifact_review, output_type === 'chart' ? pending : null)
    if (output_type === 'chart') assert.deepEqual(data.steps, steps)
  }
  assert.deepEqual(calls, [{ output_type: 'answer', review_artifacts: true }, { output_type: 'chart', review_artifacts: true }])
})

test('pending review blocks all conversions and only the review endpoint may persist an artifact', async () => {
  const message = answer()
  applyRunArtifacts(message, { artifact_review: pending })
  assert.deepEqual(conversionTypes(message), [])
  await convertArtifact(message, 'report', assert.fail, assert.fail)
  const saved = { id: '1', type: 'chart' }
  await reviewArtifact(message, true, async (url, options) => {
    assert.equal(url, '/runs/r/artifact-review')
    assert.deepEqual(options, { method: 'POST', body: { approved: true } })
    return { artifact_review: { ...pending, status: 'approved' }, artifact: saved }
  })
  applyRunArtifacts(message, { artifact_review: pending, artifacts: [saved] })
  assert.equal(message.artifact_review.status, 'approved')
  assert.deepEqual(message.artifacts, [saved])
  assert.deepEqual(conversionTypes(message), ['report', 'webpage'])
  await reviewArtifact(message, false, assert.fail)
})

test('declining preserves the answer and never offers the declined type again on this run', async () => {
  const message = { ...answer(), content: '回答', artifact_review: pending }
  await reviewArtifact(message, false, async (url, options) => {
    assert.equal(url, '/runs/r/artifact-review')
    assert.deepEqual(options.body, { approved: false })
    return { artifact_review: { ...pending, status: 'declined' }, artifact: null }
  })
  assert.equal(message.content, '回答')
  assert.deepEqual(message.artifacts, [])
  assert.deepEqual(conversionTypes(message), ['report', 'webpage'])
  await convertArtifact(message, 'chart', assert.fail, assert.fail)
})

test('ordinary conversion waits for explicit confirmation, including after closing a dialog', async () => {
  const message = answer()
  for (const action of ['close', 'cancel']) {
    await convertArtifact(message, 'webpage', assert.fail, async () => { throw action })
  }
  const order = []
  await convertArtifact(message, 'webpage', async (path, options) => {
    order.push('post')
    assert.equal(path, '/runs/r/artifacts')
    assert.deepEqual(options, { method: 'POST', body: { type: 'webpage', confirmed: true } })
    return { type: 'webpage', id: '2' }
  }, async () => { order.push('prompt'); return 'confirm' })
  assert.deepEqual(order, ['prompt', 'post'])
  assert.deepEqual(message.artifacts, [{ type: 'webpage', id: '2' }])
})

test('review failure keeps the application pending and invalid answers cannot be converted', async () => {
  const message = { ...answer(), artifact_review: pending }
  await assert.rejects(reviewArtifact(message, true, async () => { throw new Error('outage') }), /outage/)
  assert.deepEqual(message.artifact_review, pending)
  for (const overrides of [{ rejected: true }, { provisional: true }, { citations: [] }, { role: 'user' }]) {
    assert.deepEqual(conversionTypes({ ...answer(), ...overrides }), [])
  }
})
