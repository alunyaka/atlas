// Step emphasis changes only paint. The layout, bundled edges and camera stay
// those of the complete route, including while a parent system is collapsed.
export function focusStep(board, elements, cursor, level) {
  const path = cursor?.focus && cursor.stepPath
  const enabled = !!path?.length
  if (!enabled && !board.classList.contains('pb-focused')) return
  board.classList.toggle('pb-focused', enabled)
  const participants = new Set()
  let anchor
  for (const edge of path || []) {
    for (let node of [edge.source, edge.target]) {
      for (let part = node; part; part = part.owner) participants.add(part.id)
      if (anchor || (cursor.wire && edge.id !== cursor.wire)) continue
      // When a link collapses into one container it has no line or label.
      while (node.owner && (!level || (level === 1 && node.kind === 'table'))) node = node.owner
      anchor = node.id
    }
  }
  for (const [id, button] of elements) {
    const card = button.parentElement.matches('.am-system,.am-component,.am-noted')
      ? button.parentElement : button
    card.classList.toggle('pb-part', participants.has(id))
    card.classList.toggle('pb-muted', enabled && !participants.has(id))
    button.classList.toggle('pb-anchor', id === anchor)
  }
}
