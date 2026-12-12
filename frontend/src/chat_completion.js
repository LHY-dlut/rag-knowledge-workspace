// A verified terminal answer is independent of the history-list request.
// Streaming failures still propagate to the existing interruption/cancel path.
export async function streamThenRefresh(stream, refresh) {
  await stream()
  try {
    await refresh()
    return null
  } catch (error) {
    return error
  }
}

export async function readConversation(id, activeRunId, request) {
  const readMessages = () => request(`/conversations/${id}/messages`)
  const messages = await readMessages()
  if (!activeRunId || messages.some(m => m.role === 'assistant' && m.run_id === activeRunId)) {
    return { messages }
  }
  const run = await request(`/runs/${activeRunId}`)
  if (run.conversation_id !== id) return { messages }
  if (run.status === 'queued' || run.status === 'running') {
    return { messages, resume: { run_id: run.id, conversation_id: id, query: run.query } }
  }
  // The answer may have committed between the history and run reads.
  return { messages: run.status === 'completed' ? await readMessages() : messages }
}
