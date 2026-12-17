export function enableNavigation({ board, field, range, increment, zoom, fit, reset, state }) {
  range.oninput = () => zoom(range.valueAsNumber, false)
  range.onkeydown = (event) => {
    if (!['ArrowRight', 'ArrowUp', 'ArrowLeft', 'ArrowDown'].includes(event.key)) return
    event.preventDefault()
    increment(['ArrowRight', 'ArrowUp'].includes(event.key) ? 1 : -1)
  }
  function keyboard(event) {
    if (
      event.ctrlKey ||
      event.altKey ||
      event.metaKey ||
      document.querySelector('dialog[open]') ||
      event.target.closest('input:not([type=range]), textarea, select, [contenteditable=true]')
    )
      return
    if (event.key === '+' || event.key === '=') increment(1)
    else if (event.key === '-') increment(-1)
    else if (['0', 'f', 'F', 'а', 'А'].includes(event.key)) fit()
    else if (event.key === 'Escape') reset()
    else return
    event.preventDefault()
  }
  document.addEventListener('keydown', keyboard)
  board.addEventListener('dblclick', (event) => zoom(Math.floor(state.zoom + 0.01) + 1, true, event))
  board.addEventListener(
    'wheel',
    (event) => {
      if (!event.deltaY || event.shiftKey) return
      event.preventDefault()
      const delta = event.deltaMode ? event.deltaY / 3 : event.deltaY / 100
      zoom(state.zoom - Math.max(-1, Math.min(1, delta)), false, event)
    },
    { passive: false },
  )

  let drag
  field.addEventListener('pointerdown', (e) => {
    if (e.pointerType === 'touch' || e.button !== 0 || e.target.closest('button')) return
    field.setPointerCapture(e.pointerId)
    drag = { x: field.scrollLeft + e.clientX, y: field.scrollTop + e.clientY }
    field.classList.add('panning')
  })
  field.onpointermove = (e) => {
    if (drag) field.scrollTo(drag.x - e.clientX, drag.y - e.clientY)
  }
  field.onlostpointercapture = () => {
    drag = null
    field.classList.remove('panning')
  }

  let distance = 0,
    origin = 0
  const span = (t) => Math.hypot(t[1].clientX - t[0].clientX, t[1].clientY - t[0].clientY)
  board.addEventListener(
    'touchstart',
    (event) => {
      if (event.touches.length === 2) {
        distance = span(event.touches)
        origin = state.zoom
      }
    },
    { passive: true },
  )
  board.addEventListener(
    'touchmove',
    (event) => {
      if (event.touches.length !== 2 || !distance) return
      if (event.cancelable) event.preventDefault()
      zoom(origin + (span(event.touches) - distance) / 80, false)
    },
    { passive: false },
  )
  board.addEventListener('touchend', () => {
    distance = 0
  })
  return () => document.removeEventListener('keydown', keyboard)
}
