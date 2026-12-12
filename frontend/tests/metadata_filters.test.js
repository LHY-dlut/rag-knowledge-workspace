import test from 'node:test'
import assert from 'node:assert/strict'
import { documentTags, manualFilters } from '../src/metadata_filters.js'

test('upload and explicit filtering share tag normalization, without parsing question text', () => {
  const raw = ' 售后，维修, 售后 , , '
  assert.deepEqual(documentTags(raw), ['售后', '维修'])
  assert.deepEqual(manualFilters(['d'], ['md'], raw, ' X10 '), {
    document_ids: ['d'], file_types: ['md'], tags: ['售后', '维修'], filename_contains: 'X10',
  })
  assert.deepEqual(manualFilters([], [], ' ', ' '), { document_ids: [], file_types: [], tags: [] })
})
