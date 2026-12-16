import { icon, button, esc, statesLabel, edgesLabel, theme, tile } from './model.js'

const priority = { critical: 'Критический', high: 'Высокий', normal: 'Обычный' }
const status = { done: 'Готово', doing: 'В работе', planned: 'В плане', none: 'Нет привязки' }
const prose = (s) => esc(s).replace(/\d[ \d]* ₽/g, (n) => n.replaceAll(' ', '\u00a0'))
export const crumb = (title) =>
  `<div class="crumb"><a href="#/">${icon('arrow-left', 15)}Карта продукта</a>${icon('chevron-right', 14)}<span>${esc(title)}</span></div>`

export function linkCase(s, step) {
  const suffix = step?.id ? '/' + step.id : ''
  return `<a class="item-link" href="#/scenario/${s.id}${suffix}">${icon('route', 17)}<span>${prose(s.title)}</span>${icon('chevron-right', 16)}</a>`
}

function statusPill(binding) {
  const k = binding?.status || 'none'
  return `<span class="pill ${k}"><i></i>${status[k]}</span>`
}
function implementation(model, ref) {
  const b = model.data.implements[ref]
  return `<div class="code-row">${icon('square-code', 17)}<span>Реализация</span>
      ${statusPill(b)}${b?.handler ? `<code>${esc(b.handler)}</code>` : ''}${b?.ticket ? `<code>${esc(b.ticket)}</code>` : ''}
    </div>`
}

export function moduleList(model) {
  return `<div class="module-list panel">
    <div class="list-row list-header"><span>Модуль</span><span>Состояния</span><span>Переходы</span><span>Реализовано</span></div>
    ${model.modules
      .map(
        (m) => `<a href="#/module/${m.id}" class="list-row ${theme(m.id)}">
      <div class="name">${tile(m.id)}<div><strong>${esc(m.title)}</strong><code>${m.id}</code></div></div>
      <span class="total">${m.size}</span><span class="total">${m.edges.length}</span>
      <div class="completion">${m.ready} / ${m.edges.length}<div class="bar"><span style="width:${m.edges.length ? (100 * m.ready) / m.edges.length : 0}%"></span></div></div>
      ${icon('chevron-right')}</a>`,
      )
      .join('')}</div>`
}

function stepDetails(model, mod, t) {
  const consumers = model.modules.flatMap((m) =>
    m.edges
      .filter((e) => t.emit.includes(e.on))
      .map((e) => {
        const ref = m.id + '.' + e.id
        return `<a class="receiver" href="#/module/${m.id}/${e.id}">${icon('corner-down-right', 15)}${ref}
      ${statusPill(model.data.implements[ref])}${icon('arrow-up-right', 14)}</a>`
      }),
  )
  return `${t.when ? `<p><b>Условие</b> ${esc(t.when)}</p>` : ''}
    <p><b>Событие</b> ${esc(model.data.triggers[t.on].title)} <code>${t.on}</code></p>
    ${t.emit.length ? `<p><b>Публикует</b> ${t.emit.map((id) => `${esc(model.data.triggers[id].title)} <code>${id}</code>`).join(', ')}</p>` : '<p>Исходящее событие не публикуется.</p>'}
    ${consumers.length ? `<div class="receivers"><b>Возможные получатели</b>${consumers.join('')}</div>` : ''}
    ${implementation(model, mod.id + '.' + t.id)}`
}

export function moduleView(model, mod, selected) {
  const related = model.scenarios.filter((s) => s.steps.some((step) => step.mod === mod))
  return `<div class="page">${crumb('Модули')}
    <div class="name hero">${tile(mod.id, 26)}<div>
      <h1>${esc(mod.title)}</h1>
      <div class="stats"><code>${mod.id}</code><i></i>${statesLabel(mod.size)}<i></i>${edgesLabel(mod.edges.length)}</div>
    </div></div>
    <div class="columns"><div>
      <div class="section-title"><h2>Переходы</h2><span>Реализовано ${mod.ready} из ${mod.edges.length}</span></div>
      <div class="panel t-list">
      ${
        mod.edges
          .map((t) => {
            const ref = mod.id + '.' + t.id
            const cases = related.filter((s) => s.steps.some((step) => step.ref === ref))
            return `<details id="edge-${t.id}" ${selected === t.id ? 'open' : ''}>
          <summary><div class="stack">
            <div class="state-pair"><strong>${esc(mod.states[t.source].title)}</strong>${icon('arrow-right', 16)}<strong>${esc(mod.states[t.target].title)}</strong></div>
            <code>${ref}</code></div>${statusPill(model.data.implements[ref])}${icon('chevron-down', 16)}</summary>
          <div class="inside">${stepDetails(model, mod, t)}
          <h3>Сценарии · ${cases.length}</h3>${cases
            .map((s) =>
              linkCase(
                s,
                s.steps.find((step) => step.ref === ref),
              ),
            )
            .join('')}</div></details>`
          })
          .join('') || '<p class="empty">У модуля нет переходов</p>'
      }
      </div></div>
      <section><div class="section-title"><h2>Сценарии · ${related.length}</h2></div>
        <div class="panel link-list">${related.map(linkCase).join('') || '<p class="empty">Модуль пока не участвует в сценариях</p>'}</div>
      </section>
    </div></div>`
}

export function gapsView(model) {
  return `<div class="page">${crumb('Проверки')}
    <h1>Проверки без автотеста</h1>
    <p class="intro">С тестами связано ${model.ready} из ${model.total} проверок. Результаты запусков не учитываются.</p>
    <div class="gap-grid">${
      model.gaps
        .map(
          ({ scenario: s, title, id }) =>
            `<a class="panel gap" href="#/scenario/${s.id}"><div class="section-title"><span class="priority ${s.priority}">${priority[s.priority]} приоритет</span>${icon('arrow-up-right')}</div>
      <h2>${prose(s.title)}</h2><p>${prose(title)}</p><code>${s.id}.${id}</code></a>`,
        )
        .join('') || '<p>Все проверки связаны с тестами.</p>'
    }
    </div></div>`
}

function checksView(s, test) {
  const n = test ? test.covers.length : s.checks.filter((c) => c.bound.length).length
  return `<div class="section-title"><h2>Проверки</h2><span>${test ? 'Этот тест' : 'С тестами'} · ${n} из ${s.checks.length}</span></div>
    <div class="panel checks">${s.checks
      .map((check) => {
        const hit = test ? check.bound.includes(test) : !!check.bound.length
        return `<div data-check="${check.id}" data-covered="${hit}">
        ${
          !check.bound.length
            ? `<div class="unbound">${icon('circle-dashed', 16)}Без теста</div>`
            : test && hit
              ? `<div class="bound">${icon('link-2', 17)}Этот тест</div>`
              : `<div class="other">${icon('flask-conical', 16)}${test ? 'Другой тест' : 'Автотест'}</div>`
        }
        <p>${prose(check.title)}</p>
        ${check.bound
          .filter((t) => t !== test)
          .map((t) => `<a class="tag-link" href="#/test/${t.id}">${t.id} ${icon('arrow-up-right', 14)}</a>`)
          .join('')}
      </div>`
      })
      .join('')}</div>
    ${
      test
        ? `<div class="panel source"><div class="section-title"><h3>${icon('file-code-2', 16)}${esc(test.runner)}</h3>${button('copy-target', 'copy', 'Скопировать путь', 16)}</div><code id="target">${esc(test.target)}</code>
      <div class="muted">${icon('info', 15)}Нет данных о запусках</div></div>`
        : '<p class="muted disclaimer">Показаны связи с тестами. Данных о запусках нет.</p>'
    }`
}

function stepTitle(model, s) {
  if (model.data.product.id === 'Market') {
    if (s.ref === 'Payment.duplicate') return 'Банк повторил подтверждение того же списания'
    if (s.ref === 'Order.decline') return 'Превышен лимит возврата'
  }
  return prose(model.data.triggers[s.edge.on].title)
}

function routeStrip(model, s) {
  const ready = s.steps.filter((step) => model.data.implements[step.ref]?.status === 'done').length
  const last = s.steps.at(-1)
  const summary = esc(last.mod.title) + ' · ' + esc(last.mod.states[last.edge.target].title)
  return `<div class="path-strip" aria-label="Быстрый переход к шагу">
    <div>${s.steps
      .map((step) => {
        const label = `Шаг ${step.num} · ${esc(step.mod.title)} (${step.instance}) · ${stepTitle(model, step)}`
        return `<button data-via="${step.id}" title="${label}" aria-label="${label}">${tile(step.mod.id, 16)}<span>${step.num}</span></button>`
      })
      .join(icon('arrow-right', 13))}</div>
    <div class="summary"><span>Реализовано <b>${ready} из ${s.steps.length}</b> шагов</span>
      <button data-via="${last.id}">Итог · ${summary} ${icon('arrow-down', 13)}</button></div>
  </div>`
}

function stepRow(model, s) {
  const { mod, edge: t, viaStep: via } = s
  const src = mod.states[t.source].title,
    dst = mod.states[t.target].title
  const b = model.data.implements[s.ref]
  const instance = s.instance.endsWith('_a') ? ' А' : s.instance.endsWith('_b') ? ' Б' : ''
  return `<details data-step="${s.id}" id="step-${s.id}" class="step ${theme(mod.id)}">
    <summary><span class="step-n">${s.num}</span>
      <span class="step-name">${tile(mod.id, 18)}<span>${esc(mod.title)}${instance}</span></span>
      <span class="stack"><strong>${stepTitle(model, s)}</strong>
        <span class="step-route">${esc(src)} ${icon(t.source === t.target ? 'rotate-ccw' : 'arrow-right', 13)} ${esc(dst)}</span>
      </span>${b?.status !== 'done' ? statusPill(b) : ''}${icon('chevron-down', 16)}</summary>
    <div class="inside">
      <div class="step-detail-head"><code>${s.instance}.${t.id}</code>
        ${via ? `<button class="from" data-via="${via.id}">Из шага ${via.num} · ${esc(via.mod.title)} ${icon('arrow-up-right', 14)}</button>` : '<span class="muted">Внешнее событие</span>'}</div>
      ${stepDetails(model, mod, t)}
      <a class="tag-link" href="#/module/${mod.id}/${t.id}">Перейти к ${s.ref}${icon('arrow-up-right', 14)}</a>
    </div>
  </details>`
}

export function routeView(model, s, test) {
  return `<div class="page">${crumb(test ? 'Автотесты' : 'Сценарии')}
    <div class="route-title"><h1>${test ? `${icon('flask-conical', 24)}${test.id}` : esc(s.title)}</h1>
      <span class="priority ${s.priority}">${priority[s.priority]} приоритет</span></div>
    ${test ? `<a class="scenario-link" href="#/scenario/${s.id}">${icon('route', 17)}${prose(s.title)}${icon('arrow-up-right', 16)}</a>` : ''}
    <p class="intro">${prose(s.given)}</p>
    ${routeStrip(model, s)}
    <div class="columns route-cols">
      <section>
        <div class="section-title"><h2>Маршрут по модели</h2><code>${s.id}</code></div>
        <div class="steps panel">${s.steps.map((step) => stepRow(model, step)).join('')}</div>
      </section>
      <section class="check-panel">${checksView(s, test)}</section>
    </div>
  </div>`
}

export function wireView(model, key) {
  const link = model.links.get(key)
  return `<div class="dialog-head"><h2>${esc(model.data.modules[link.from].title)} → ${esc(model.data.modules[link.to].title)}</h2>${button('dismiss', 'x', 'Закрыть')}</div>
    ${[...link.events].map((k) => `<p>${esc(model.data.triggers[k].title)} <code>${k}</code></p>`).join('')}
    <h3>Сценарии · ${link.scenarios.size}</h3>${[...link.scenarios].map(linkCase).join('')}`
}
