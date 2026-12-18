import { uiText } from './i18n.js'

export const metadataTargets = ['component', 'connection', 'module', 'requirement', 'scenario',
  'implement', 'test', 'artifact']

// Locate the original source ranges. Only the server decides whether the model is valid.
function* sourceTokens(text) {
  for (const match of text.matchAll(/#[^\n\r]*|"(?:[^"\\\n\r]|\\.)*"|[A-Za-z_]\w*|-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?|->|\S/g)) {
    const raw = match[0]
    if (raw.startsWith('#')) continue
    const quoted = raw.startsWith('"')
    const value = quoted ? JSON.parse(raw) : raw
    yield { raw, value, quoted, start: match.index, end: match.index + raw.length }
  }
}

export function isV1(text) {
  const tokens = sourceTokens(text)
  return tokens.next().value?.raw === 'atlas' && tokens.next().value?.value === '1.0'
}

// Keep one replaceable range per value. A property called 'transition' or
// 'expect' can never be mistaken for a clause in the enclosing declaration.
function metadataBlock(t, start) {
  const fields = []
  let i = start + 2
  while (t[i]?.raw !== '}') {
    const keyword = t[i++]
    const first = i
    if (!keyword || !t[i]) throw Error()
    if (t[i].raw === '[') {
      while (t[i]?.raw !== ']') if (!t[i++]) throw Error()
    }
    i++
    fields.push({ keyword, start: t[first].start, end: t[i - 1].end, quoted: false,
      value: t.slice(first, i).map(token => token.raw).join('') })
  }
  return { fields, keyword: t[start], close: t[i], tokens: t.slice(start, i + 1) }
}

export function declarations(text) {
  const tokens = [...sourceTokens(text)]
  const v1 = tokens[1]?.value === '1.0'
  const items = []
  const counts = new Map()
  for (let i = 2; i < tokens.length;) {
    const start = i
    const type = tokens[i++].raw
    const extension = type === 'extend'
    const target = extension ? tokens[i++].raw : type
    if (!metadataTargets.includes(target) &&
        (extension || !['product', 'input', 'event', 'placement'].includes(target))) throw Error()
    let id = tokens[i++].raw
    if (target === 'implement') {
      i++
      id += '.' + tokens[i++].raw
    }
    const title = tokens[i]?.quoted ? tokens[i++] : null
    if (type === 'test') i += 2
    let namespace, meta
    if (extension && tokens[i]?.raw === 'namespace') {
      namespace = tokens[i + 1].raw
      i += 2
    }
    if (!['product', 'input', 'event'].includes(type)) {
      if (tokens[i++]?.raw !== '{') throw Error()
      while (tokens[i]?.raw !== '}') {
        if (!tokens[i] || tokens[i].raw === '{') throw Error()
        if (v1 && tokens[i].raw === 'meta' && tokens[i + 1]?.raw === '{') {
          meta = metadataBlock(tokens, i)
          i += meta.tokens.length
          break
        }
        i++
      }
      if (tokens[i++]?.raw !== '}') throw Error()
    }
    // Existing form and canvas code sees only the outer clauses. Insert new
    // clauses before meta, while keeping the complete block's end for deletion.
    const group = tokens.slice(start, i - (meta?.tokens.length || 0) - 1)
    const close = tokens[i - 1]
    group.push(meta ? { ...close, start: meta.keyword.start } : close)
    let key = type + ' ' + id
    if (extension) {
      key = 'extend ' + target + ' ' + id + (namespace ? ' namespace ' + namespace : '')
      const n = (counts.get(key) || 0) + 1
      counts.set(key, n)
      if (n > 1) key += ' #' + n
    }
    items.push({ key, type, target, namespace, id, title, v1, meta, tokens: group,
      start: group[0].start, end: close.end })
  }
  return items
}

// Group and annotation clauses finish a block. Their names are still legal IDs
// in e.g. 'expect link "..."' and 'call annotation "..."'.
export function metadataStart(tokens) {
  if (tokens[0].raw === 'implement') {
    let cursor = tokens.findIndex((t) => t.raw === 'status') + 2
    while (['handler', 'source', 'ticket', 'at'].includes(tokens[cursor]?.raw)) cursor += 2
    while (tokens[cursor]?.raw === 'call') cursor += 3
    return cursor
  }
  let end = tokens.length - 1
  for (const key of ['link', 'annotation', 'group']) {
    if (tokens[end - 2]?.raw !== key || !tokens[end - 1]?.quoted) continue
    if (['expect', 'initial', 'state', 'final'].includes(tokens[end - 3]?.raw)) break
    end -= 2
  }
  return end
}

export function patchFields(original, fields) {
  const patches = []
  for (const field of fields) {
    const { value, token, after, key, list } = field
    if ((token?.value ?? '') === value) continue
    const quoted = token?.quoted ?? !list
    const text = quoted ? JSON.stringify(value) : value
    if (!token) patches.push({ start: after.end, end: after.end, text: ' ' + key + ' ' + text })
    else if (key && !value) patches.push({ start: token.keyword.start, end: token.end, text: '' })
    else patches.push({ start: token.start, end: token.end, text })
  }
  let offset = 0,
    result = ''
  for (const patch of patches.sort((a, b) => a.start - b.start)) {
    result += original.slice(offset, patch.start) + patch.text
    offset = patch.end
  }
  return result + original.slice(offset)
}

const quote = JSON.stringify
const eol = (text) => text.includes('\r\n') ? '\r\n' : '\n'
const has = (dict, id) => Object.hasOwn(dict || {}, id)

function identifier(value) {
  if (!/^[A-Za-z_]\w*$/.test(value || '')) throw Error(uiText('Ожидается идентификатор из латинских букв, цифр и подчёркиваний.'))
  return value
}

function ensureNew(dict, id) {
  if (has(dict, identifier(id))) throw Error(uiText('Этот идентификатор уже занят.') + ' ' + id)
}

function fresh(dict, id) {
  if (!has(dict, id)) return id
  let n = 2
  while (has(dict, id + n)) n++
  return id + n
}

const list = (values) => values.map(identifier).join(', ')
const condition = (when) => when ? ' when ' + quote(when) : ''
const route = (path) => path?.length ? ' path ' + list(path) : ''

// Compare declarations by their token streams. Comments, indentation and
// ordering remain visible in the file diff even when they change no rule.
export function canvasChanges(before, changes) {
  const rows = []
  function signature(text) {
    const entries = new Map()
    const conditions = new Map()
    for (const item of declarations(text)) {
      const base = []
      for (let i = 0; i < item.tokens.length;) {
        const token = item.tokens[i]
        if (item.type === 'module' && token.raw === 'transition') {
          const start = i
          i += 7
          const key = item.id + '.' + item.tokens[start + 1].raw
          if (item.tokens[i]?.raw === 'when') {
            conditions.set(key, item.tokens[i + 1].value)
            i += 2
          }
          for (const clause of ['emit', 'path']) {
            if (item.tokens[i]?.raw !== clause) continue
            i += 2
            while (item.tokens[i]?.raw === ',') i += 2
          }
          entries.set(key,
            item.tokens.slice(start, i).map((v) => v.raw).join(' '))
        } else {
          base.push(token.raw)
          i++
        }
      }
      if (item.meta) base.push(...item.meta.tokens.map(token => token.raw))
      entries.set(item.key, base.join(' '))
    }
    return [entries, conditions]
  }
  for (const [file, text] of Object.entries(changes)) {
    const [old, previous] = signature(before[file])
    const [next, current] = signature(text)
    for (const key of new Set([...old.keys(), ...next.keys()])) {
      if (old.get(key) === next.get(key)) continue
      const op = !old.has(key) ? '+' : !next.has(key) ? '−' : 'Δ'
      const row = { file, key, op, layout: key.startsWith('placement ') }
      if (op === 'Δ' && previous.get(key) !== current.get(key))
        row.condition = [previous.get(key), current.get(key)]
      rows.push(row)
    }
  }
  return rows
}

export function findDeclaration(files, key) {
  for (const [file, text] of Object.entries(files)) {
    const item = declarations(text).find((item) => item.key === key)
    if (item) return { ...item, file }
  }
}

// All operations target editable files from /files. Read-only layers are
// available in the validated model but never used as write destinations.
function writer(files, layers, current) {
  const locate = (kind, id) => findDeclaration(files, kind + ' ' + id)
  const choose = (layer) => {
    const options = Object.keys(files).filter((file) => layers[file] === layer)
    if (!options.length) throw Error(uiText('Слой доступен только для чтения.'))
    return options.includes(current) ? current : options[0]
  }
  function append(layer, block, owner) {
    const file = owner?.file || choose(layer)
    const text = files[file], nl = eol(text)
    files[file] += (text.endsWith('\n') ? '' : nl) + nl + block.replaceAll('\n', nl) + nl
  }
  function insert(item, lines, before) {
    const t = item.tokens
    const token = before ? t.find((v) => v.raw === before) : t[metadataStart(t)]
    const text = files[item.file], nl = eol(text)
    const prefix = text.slice(0, token.start)
    const indent = /(?:^|\n)([ \t]*)$/.exec(prefix)?.[1]
    const start = token.start - (indent?.length || 0)
    files[item.file] = text.slice(0, start) + (indent == null ? nl : '') +
      lines.map((line) => '  ' + line + nl).join('') + text.slice(start)
  }
  function remove(item) {
    if (!item) return
    const text = files[item.file]
    const suffix = text.slice(item.end)
    const end = item.end + (/^[\t ]*\r?\n/.exec(suffix)?.[0].length || 0)
    files[item.file] = text.slice(0, item.start) + text.slice(end)
  }
  return { locate, append, insert, remove }
}

// A command can touch several declarations in the same file. Re-resolve
// offsets between commands and change only the tokens owned by that command.
function editTokens(files, item, change) {
  const t = item.tokens
  const patches = []
  const value = (token, next) => {
    if (next !== undefined) patches.push({ token, value: next })
  }
  function clause(cursor, key, next, mode = 'text') {
    let end = cursor
    let token
    const words = key.split(' ')
    if (words.every((part, i) => t[cursor + i]?.raw === part)) {
      end += words.length
      token = { ...t[end++], keyword: t[cursor] }
      if (mode === 'list') {
        while (t[end]?.raw === ',') {
          token.value += ', ' + t[end + 1].raw
          token.end = t[end + 1].end
          end += 2
        }
      }
    }
    if (next !== undefined)
      patches.push({ token, key, after: t[cursor - 1], value: next || '', list: mode !== 'text' })
    return end
  }
  change(t, value, clause)
  files[item.file] = patchFields(files[item.file], patches)
}

function architectureCommand(writer, files, op) {
  const kind = op.op
  const id = identifier(op.id)
  if (kind === 'delete') {
    if (!['component', 'connection'].includes(op.kind)) throw Error(uiText('Выберите объект карты.'))
    writer.remove(writer.locate(op.kind, id))
    if (op.kind === 'component') writer.remove(writer.locate('placement', id))
    return
  }
  const item = writer.locate(kind, id)
  if (kind === 'placement') {
    const fields = ['x', 'y', 'width', 'height']
    const values = fields.map((key) => {
      if (!Number.isSafeInteger(op[key]) || op[key] < 0) throw Error(uiText('Проверьте координаты и размеры.'))
      return String(op[key])
    })
    if (!item) return writer.append('analysis',
      `placement ${id} { ${fields.map((key, i) => key + ' ' + values[i]).join(' ')} }`,
      writer.locate('component', id))
    return editTokens(files, item, (t, set) => values.forEach((v, i) => set(t[4 + i * 2], v)))
  }
  if (kind === 'component') {
    const type = identifier(op.kind)
    const parent = op.parent ? identifier(op.parent) : ''
    if (!item) return writer.append('analysis',
      `component ${id} ${quote(op.title)} { kind ${type}${parent ? ' parent ' + parent : ''} }`)
    return editTokens(files, item, (t, set, clause) => {
      set(item.title, op.title)
      set(t[5], type)
      clause(6, 'parent', parent, 'id')
    })
  }
  const from = identifier(op.from), to = identifier(op.to)
  if (!item) return writer.append('analysis',
    `connection ${id} ${quote(op.title)} { from ${from} to ${to}${op.protocol ? ' protocol ' + quote(op.protocol) : ''} }`)
  editTokens(files, item, (t, set, clause) => {
    set(item.title, op.title)
    set(t[5], from)
    set(t[7], to)
    clause(8, 'protocol', op.protocol)
  })
}

function workflow(writer, data, op) {
  const { id, title, module, initial, when, outcome, retryable } = op
  ensureNew(data.scenarios, id)
  ensureNew(data.modules, module)
  const input = fresh(data.triggers, module + 'Action')
  const states = [`  initial Begin ${quote(initial)}`]
  if (!retryable) states.push(`  state Next ${quote(outcome)}`)
  writer.append('analysis', `input ${input} ${quote(op.action)}

module ${module} ${quote(op.moduleTitle)} {
${states.join('\n')}
  transition start Begin -> ${retryable ? 'Begin' : 'Next'} on ${input}${condition(when)}${route(op.path)}
}

scenario ${id} ${quote(title)} {
  priority normal
  given ${quote(op.given)}
  use item: ${module}
  step first: item.start
  expect result ${quote(op.expect)}
}`)
}

function changeCondition(writer, files, op) {
  const [module, edge] = op.ref.split('.')
  const item = writer.locate('module', identifier(module))
  editTokens(files, item, (tokens, set, clause) => {
    const n = tokens.findIndex((v, i) => v.raw === 'transition' && tokens[i + 1].raw === edge)
    if (n < 0) throw Error(uiText('Переход не найден.'))
    let at = clause(n + 7, 'when', op.when)
    if (op.path !== undefined) {
      at = clause(at, 'emit', undefined, 'list')
      clause(at, 'path', list(op.path), 'list')
    }
  })
}

function extendScenario(writer, data, op) {
  const s = data.scenarios[op.scenario]
  const scenario = writer.locate('scenario', s.id)
  const id = identifier(op.id)
  if (op.op === 'expect') {
    ensureNew(s.expects, id)
    return writer.insert(scenario, [`expect ${id} ${quote(op.title)}`])
  }
  const alternative = op.op === 'alternative'
  const at = s.steps.findIndex((step) => step.id === op.step)
  if (at < 0 || (!alternative && at !== s.steps.length - 1)) throw Error(uiText('Выберите последний шаг.'))
  const step = s.steps[at], alias = step.instance
  const mod = data.modules[s.use[alias]]
  const edge = mod.transitions[step.transition]
  let transition = id
  if (alternative) ensureNew(data.scenarios, id)
  else if (s.steps.some((step) => step.id === id)) throw Error(uiText('Этот идентификатор уже занят.'))
  if (op.op === 'append') {
    const [module, key] = op.ref.split('.')
    if (module !== mod.id || !has(mod.transitions, key) || mod.transitions[key].source !== edge.target)
      throw Error(uiText('Переход не найден.'))
    transition = key
  } else {
    const owner = writer.locate('module', mod.id)
    transition = alternative ? fresh(mod.transitions, id) : id
    ensureNew(mod.transitions, transition)
    const from = alternative ? edge.source : edge.target
    const additions = []
    let target = from, trigger = edge.on
    if (!op.retryable) {
      target = fresh(mod.states, id + 'Result')
      additions.push(`state ${target} ${quote(op.outcome)}`)
    }
    if (!alternative && op.action) {
      trigger = fresh(data.triggers, id + 'Action')
      writer.append('analysis', `input ${trigger} ${quote(op.action)}`, owner)
    }
    const path = alternative ? edge.path : op.path ?? (op.action ? [] : edge.path)
    additions.push(`transition ${transition} ${from} -> ${target} on ${trigger}${condition(op.when)}${route(path)}`)
    writer.insert(owner, additions)
  }
  if (alternative) {
    const prefix = s.steps.slice(0, at + 1)
    const aliases = new Set(prefix.map((row) => row.instance))
    const uses = Object.entries(s.use).filter(([key]) => aliases.has(key))
      .map(([key, module]) => `  use ${key}: ${module}`)
    const steps = prefix.map((row, i) =>
      `  step ${row.id}: ${row.instance}.${i === at ? transition : row.transition}${row.via ? ' via ' + row.via : ''}`)
    writer.append('analysis', `scenario ${id} ${quote(op.title)} {
  priority ${s.priority}
  given ${quote(s.given)}
${uses.join('\n')}
${steps.join('\n')}
  expect result ${quote(op.expect)}
}`, scenario)
  } else {
    writer.insert(writer.locate('scenario', s.id), [`step ${id}: ${alias}.${transition}`], 'expect')
    if (op.expect) writer.insert(writer.locate('scenario', s.id),
      [`expect ${fresh(s.expects, id + 'Result')} ${quote(op.expect)}`])
  }
}

function bindImplementation(writer, files, op) {
  const [module, edge] = op.ref.split('.')
  const ref = identifier(module) + '.' + identifier(edge)
  const item = writer.locate('implement', ref)
  const status = identifier(op.status)
  const at = op.at ? identifier(op.at) : ''
  if (!item) {
    const lines = ['status ' + status]
    if (op.handler) lines.push('handler ' + quote(op.handler))
    if (op.source) lines.push('source ' + quote(op.source))
    if (at) lines.push('at ' + at)
    for (const [id, call] of Object.entries(op.calls))
      if (call) lines.push('call ' + identifier(id) + ' ' + quote(call))
    return writer.append('code', `implement ${ref} {\n  ${lines.join('\n  ')}\n}`)
  }
  editTokens(files, item, (t, set, clause) => {
    set(t[6], status)
    let i = clause(7, 'handler', op.handler)
    i = clause(i, 'source', op.source)
    i = clause(i, 'ticket', undefined)
    i = clause(i, 'at', at, 'id')
    const remaining = new Map(Object.entries(op.calls))
    while (t[i]?.raw === 'call') {
      const id = t[i + 1].raw
      i = clause(i, 'call ' + id, remaining.get(id))
      remaining.delete(id)
    }
    for (const [id, call] of remaining) clause(i, 'call ' + identifier(id), call)
  })
}

function bindTest(writer, files, data, op) {
  const id = identifier(op.id)
  const scenario = identifier(op.scenario)
  const item = writer.locate('test', id)
  if (!op.edit) ensureNew(data.tests, id)
  if (!op.covers.length) throw Error(uiText('Выберите хотя бы одно ожидание.'))
  // Editing metadata must not reorder checks originally declared in the DSL.
  const chosen = new Set(op.covers)
  const kept = (data.tests[id]?.covers || []).filter((key) => chosen.delete(key))
  const covers = list([...kept, ...chosen])
  const level = op.level ? 'level ' + identifier(op.level) + '\n  ' : ''
  if (!item) return writer.append('tests',
    `test ${id} for ${scenario} {\n  ${level}target ${quote(op.target)}\n  covers ${covers}\n}`)
  editTokens(files, item, (t, set, clause) => {
    const cursor = t[5].raw === 'runner' ? 7 : 5
    clause(cursor, 'level', op.level, 'id')
    const target = t.findIndex((v) => v.raw === 'target') + 1
    set(t[target], op.target)
    clause(target + 1, 'covers', covers, 'list')
  })
}

export function applyCanvasCommands(files, layers, current, data, operations) {
  const next = { ...files }
  const text = writer(next, layers, current)
  for (const op of operations) {
    const layer = op.op === 'test' ? 'tests' : op.op === 'implement' ? 'code' : 'analysis'
    if (!Object.values(layers).includes(layer)) throw Error(uiText('Слой доступен только для чтения.'))
    switch (op.op) {
      case 'component': case 'connection': case 'placement': case 'delete':
        architectureCommand(text, next, op)
        break
      case 'workflow':
        workflow(text, data, op)
        break
      case 'condition':
        changeCondition(text, next, op)
        break
      case 'alternative': case 'next': case 'append': case 'expect':
        extendScenario(text, data, op)
        break
      case 'implement':
        bindImplementation(text, next, op)
        break
      case 'test':
        bindTest(text, next, data, op)
        break
      default: throw Error(uiText('Выберите объект карты.'))
    }
  }
  return next
}
