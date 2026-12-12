export function documentTags(input) {
  return [...new Set(input.split(/[,，]/).map(tag => tag.trim()).filter(Boolean))]
}

export function manualFilters(documentIds, fileTypes, tags, filename) {
  const filters = { document_ids: documentIds, file_types: fileTypes, tags: documentTags(tags) }
  if (filename.trim()) filters.filename_contains = filename.trim()
  return filters
}
