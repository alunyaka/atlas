import { createPlayback } from './playback-model.js'
import { renderPlayback } from './playback-view.js'

// Playback time is illustrative. Neither the DSL nor the reported steps provide durations.
export function playbackDelay(frame, cursor) {
  const calls = cursor.mode === 'model' ? frame.calls.length : 0
  return Math.max(1500, 3000 / Math.max(1, calls)) / cursor.speed
}

function count(data, cursor) {
  return cursor.mode === 'run' ? data.report.steps.length : data.frames.length
}

export function stepCursor(data, cursor) {
  const calls = cursor.mode === 'model' ? data.frames[cursor.position].calls.length : 0
  if (cursor.call + 1 < calls) cursor.call++
  else if (cursor.position + 1 < count(data, cursor)) {
    cursor.position++
    cursor.call = 0
  } else {
    cursor.playing = false
    cursor.ended = true
  }
}

// The selected scenario and test still belong to the map. Keep only the clock,
// a version-local list of frames and the branch return points in this controller.
export function mountPlayback(page, {model, index, state, panel, render, redraw, save, reveal, review, showMap}) {
  const inspector = page.querySelector('.am-inspector')
  const screen = page.querySelector('.pb-screen')
  const controls = screen.querySelector('.pb-controls')
  const body = screen.querySelector('.pb-body')
  const small = matchMedia('(max-width:760px)')
  const requested = new URLSearchParams(location.hash.split('?')[1])
  const history = []
  let timer, data, cursor
  const frames = () => createPlayback(model, index, state.scenario, state.chosenTest, state.show)
  const frame = () => count(data, cursor) ? data.frames[cursor.position] : null

  function place() {
    if (small.matches && cursor) {
      if (controls.parentElement !== page) page.querySelector('.rs-bar-row').after(controls)
    } else if (controls.parentElement !== screen) screen.prepend(controls)
    controls.hidden = inspector.classList.contains('reviewing')
  }
  const watch = new MutationObserver(place)
  watch.observe(inspector, {attributes: true, attributeFilter: ['class']})
  small.addEventListener('change', place)

  function schedule() {
    clearTimeout(timer)
    if (!cursor.playing || !frame()) return
    timer = setTimeout(() => {
      stepCursor(data, cursor)
      sync()
    }, playbackDelay(frame(), cursor))
  }
  function updateControls() {
    const origin = history.at(-1)
    cursor.back = origin ? '«' + origin.scenario.title + '»' +
      (state.show.tests && origin.test ? ' · ' + origin.test.id : '') : ''
    renderPlayback(controls, body, data, cursor)
    schedule()
  }
  function sync(rebuild = false) {
    const step = frame()
    const call = cursor.mode === 'model' && step?.calls[cursor.call]
    cursor.number = call?.number || ''
    cursor.wire = call?.id || null
    cursor.roots = new Set()
    const path = step && index.routes.get(data.scenario.id)[cursor.position].path
    cursor.stepPath = path
    for (const edge of path || []) {
      if (cursor.wire && edge.id !== cursor.wire) continue
      for (let node of [edge.source, edge.target]) {
        while (node.owner) node = node.owner
        cursor.roots.add(node.id)
      }
    }
    const previous = state.step
    state.step = step ? state.scenario.steps[cursor.position] : null
    page.dataset.playingStep = step?.id || ''
    page.dataset.playingCall = cursor.number
    updateControls()
    if (previous !== state.step && !small.matches) inspector.scrollTop = 0
    if (rebuild) render()
    else redraw(previous !== state.step)
    save(state)
  }
  function pause() {
    if (!cursor?.playing) return
    cursor.playing = false
    updateControls()
  }
  function seek(position, call = 0, rebuild = false) {
    const limit = count(data, cursor)
    cursor.position = Math.max(0, Math.min(position, limit - 1))
    const calls = cursor.mode === 'model' ? frame()?.calls || [] : []
    cursor.call = Number.isInteger(call) && calls[call] ? call : 0
    cursor.playing = false
    cursor.ended = !limit || (cursor.mode === 'run' && position >= limit)
    sync(rebuild)
  }
  function selectStep(id) {
    if (!cursor) return false
    const position = data.frames.findIndex(f => f.id === id)
    if (position < 0) return false
    // Choosing a step outside the reported prefix must be explicit.
    if (position < count(data, cursor)) seek(position)
    else pause()
    return true
  }
  function open(link) {
    if (cursor || !state.show.scenarios || !state.scenario?.steps.length) return
    review.close()
    data = frames()
    if (!data.frames.length) return
    const mode = link && requested.get('mode') === 'run' && data.report ? 'run' : 'model'
    cursor = state.playback = {position:0, call:0, speed:1, mode, focus:false}
    page.classList.add('is-playing')
    screen.hidden = false
    panel(true)
    inspector.scrollTop = 0
    place()
    const position = state.scenario.steps.indexOf(state.step)
    seek(position, link ? Number(requested.get('call')) - 1 : 0, true)
    if (link || state.view !== 'architecture' || small.matches) showMap(true)
    if (!link) {
      cursor.playing = true
      updateControls()
      controls.querySelector('[data-pb=toggle]')?.focus({preventScroll:true})
      if (small.matches) controls.scrollIntoView({block:'nearest'})
    }
  }
  function close(refresh = true) {
    if (!cursor) return false
    clearTimeout(timer)
    history.length = 0
    cursor = state.playback = data = null
    page.classList.remove('is-playing')
    delete page.dataset.playingStep
    delete page.dataset.playingCall
    controls.replaceChildren()
    body.replaceChildren()
    screen.hidden = true
    place()
    if (refresh) {
      render()
      save(state)
      reveal()
      const target = page.querySelector('.am-details [data-step][aria-pressed=true]')
      target?.focus({preventScroll:true})
    }
    return true
  }
  function layersChanged() {
    if (!cursor) return false
    if (!state.show.scenarios) {
      close(false)
      return false
    }
    data = frames()
    if (!data.report) cursor.mode = 'model'
    seek(cursor.position, cursor.call, true)
    return true
  }
  function branch(id) {
    const alternative = frame()?.alternatives.find(row => row.scenario === id)
    if (!alternative || cursor.mode !== 'model') return
    const {scenario, chosenTest:test, rule} = state
    const {position, call, mode} = cursor
    history.push({scenario, test, rule, position, call, mode})
    state.scenario = model.data.scenarios[id]
    state.rule = state.chosenTest = null
    data = frames()
    seek(data.frames.findIndex(f => f.id === alternative.step), 0, true)
    inspector.scrollTop = 0
  }
  function restore() {
    const origin = history.pop()
    if (!origin) return
    state.scenario = origin.scenario
    state.chosenTest = origin.test
    state.rule = origin.rule
    data = frames()
    cursor.mode = data.report ? origin.mode : 'model'
    seek(origin.position, origin.call, true)
    inspector.scrollTop = 0
  }
  function toggle() {
    if (cursor.ended || !frame()) return
    cursor.playing = !cursor.playing
    updateControls()
  }
  function command(name) {
    switch (name) {
      case 'close': return close()
      case 'whole':
      case 'focus':
        if (cursor.focus === (name === 'focus')) return
        cursor.focus = name === 'focus'
        renderPlayback(controls, body, data, cursor)
        redraw(false)
        return
      case 'toggle': return toggle()
      case 'previous': return seek(cursor.position - 1)
      case 'next': return seek(cursor.position + 1)
      case 'restart': return seek(0)
      case 'branches': return pause()
      case 'return': return restore()
      case 'continue':
        if (cursor.mode !== 'run' || !data.report.partial) return
        cursor.mode = 'model'
        return seek(data.report.steps.length)
      case 'show-map':
        pause()
        return showMap()
      case 'jump-details': {
        pause()
        panel(true)
        const checks = body.querySelector('details[data-pb-checks]')
        if (!checks) return
        checks.open = true
        const title = checks.querySelector('summary')
        title.focus({preventScroll:true})
        if (small.matches) title.scrollIntoView({block:'nearest'})
        else {
          const inset = controls.getBoundingClientRect().bottom + 8
          const box = title.getBoundingClientRect()
          if (box.top < inset || box.bottom > inspector.getBoundingClientRect().bottom)
            inspector.scrollTop += box.top - inset
        }
      }
    }
  }
  function click(event) {
    const el = event.target.closest('button,summary,[data-pb-number],a')
    if (!el) return
    const d = el.dataset
    if ('pbStart' in d) return open(false)
    if (!cursor) return
    if (d.pb) return command(d.pb)
    if (d.pbStep) return selectStep(d.pbStep)
    if (d.pbBranch) return branch(d.pbBranch)
    if (d.pbCall != null) return seek(cursor.position, Number(d.pbCall))
    if (d.pbNumber && cursor.mode === 'model') {
      event.stopPropagation()
      const [step, call] = d.pbNumber.split('.').map(Number)
      return seek(step - 1, call - 1)
    }
    if (el.matches('[data-review],[data-review-menu],[data-view],[data-p-view],[data-panel],[data-open-source],a')) pause()
  }
  function change(event) {
    if (!cursor) return
    const el = event.target
    if (el.matches('[data-pb-mode]') && data.report) {
      cursor.mode = el.value === 'run' ? 'run' : 'model'
      seek(cursor.position)
    } else if (el.matches('[data-pb-speed]') && [0.5,1,2].includes(Number(el.value))) {
      cursor.speed = Number(el.value)
      updateControls()
    }
  }
  function input(event) {
    if (cursor && event.target.matches('[data-pb-position]')) seek(event.target.valueAsNumber - 1)
  }
  function keyboard(event) {
    if (!cursor || document.querySelector('dialog[open]') || event.defaultPrevented) return
    if (event.key === 'Escape') {
      close()
    } else {
      if (!(controls.contains(event.target) || body.contains(event.target)) ||
          event.target.closest('input,select,textarea') || event.ctrlKey || event.metaKey || event.altKey) return
      if (event.key === 'ArrowLeft') command('previous')
      else if (event.key === 'ArrowRight') command('next')
      else if (event.key === ' ' && !event.target.closest('button,summary,a')) toggle()
      else return
    }
    event.preventDefault()
    event.stopImmediatePropagation()
  }
  function visibility() {
    if (document.hidden) pause()
  }
  page.addEventListener('click', click, true)
  page.addEventListener('change', change)
  page.addEventListener('input', input)
  document.addEventListener('keydown', keyboard, true)
  document.addEventListener('visibilitychange', visibility)
  return {
    start() { if (requested.get('play') === '1') open(true) },
    selectStep, pause, close, layersChanged,
    cleanup() {
      clearTimeout(timer)
      watch.disconnect()
      small.removeEventListener('change', place)
      document.removeEventListener('keydown', keyboard, true)
      document.removeEventListener('visibilitychange', visibility)
    },
  }
}
