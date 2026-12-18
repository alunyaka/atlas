import { renderObservations } from './observations.js'
import { routeEvidence } from './deviation.js'
import { uiText } from './i18n.js'
import { icon, button, esc, statesLabel, edgesLabel, theme, tile } from './model.js'
import { annotationButton, withAnnotation } from './annotations.js'
import { metadataCard } from './metadata.js'
import {
  prose,
  priorityPill,
  statusPill,
  implementation,
  visible,
  requirementBody,
  relatedRules,
  testLink,
  checkLink,
  testSource,
} from './trace.js'

export const crumb = (title, id, item) =>
  `<div class="crumb"><a href="#/">${icon('arrow-left', 15)}${uiText('Карта продукта')}</a>${icon('chevron-right', 14)}<span>${esc(title)}</span>${id ? `${icon('chevron-right', 14)}<code>${esc(id)}</code>` : ''}${annotationButton(item)}</div>`

export function linkCase(s, step) {
  const suffix = step?.id ? '/' + esc(step.id) : ''
  return `<a class="item-link" href="#/scenario/${esc(s.id)}${suffix}">${icon('route', 17)}<span>${prose(s.title)}</span>${icon('chevron-right', 16)}</a>`
}

export function requirementView(model, req) {
  return `<div class="page">${crumb(uiText('Требования'), req.id, req)}
    ${metadataCard(req)}${requirementBody(model, req)}</div>`
}

export function moduleList(model) {
  const code = visible(model, 'code')
  return `<div class="module-list panel ${code ? '' : 'no-code'}">
    <div class="list-row list-header"><span>${uiText('Модуль')}</span><span>${uiText('Состояния')}</span><span>${uiText('Переходы')}</span>${code ? `<span>${uiText('Реализовано')}</span>` : ''}</div>
    ${model.modules
      .map(
        (m) => `<a href="#/module/${esc(m.id)}" class="list-row ${theme(m.id)}">
      <div class="name">${tile(m.id)}<div><strong>${esc(m.title)}</strong><code>${esc(m.id)}</code></div></div>
      <span class="total">${m.size}</span><span class="total">${m.edges.length}</span>
      ${code ? `<div class="completion">${m.ready} / ${m.edges.length}<div class="bar"><span style="width:${m.edges.length ? (100 * m.ready) / m.edges.length : 0}%"></span></div></div>` : ''}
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
        return `<a class="receiver" href="#/module/${esc(m.id)}/${esc(e.id)}">${icon('corner-down-right', 15)}${esc(ref)}
      ${statusPill(model, ref)}${icon('arrow-up-right', 14)}</a>`
      }),
  )
  return `${t.when ? `<p><b>${uiText('Условие')}</b> ${esc(t.when)}</p>` : ''}
    <p><b>${uiText('Событие')}</b> ${esc(model.data.triggers[t.on].title)} <code>${esc(t.on)}</code></p>
    ${t.emit.length ? `<p><b>${uiText('Публикует')}</b> ${t.emit.map((id) => `${esc(model.data.triggers[id].title)} <code>${esc(id)}</code>`).join(', ')}</p>` : `<p>${uiText('Исходящее событие не публикуется.')}</p>`}
    ${consumers.length ? `<div class="receivers"><b>${uiText('Возможные получатели')}</b>${consumers.join('')}</div>` : ''}
    ${withAnnotation(implementation(model, mod.id + '.' + t.id), visible(model, 'code') && model.data.implements[mod.id + '.' + t.id])}
    ${visible(model, 'code') ? metadataCard(model.data.implements[mod.id + '.' + t.id]) : ''}
    ${relatedRules(model, (r) => r.transitions.includes(mod.id + '.' + t.id))}`
}

export function moduleView(model, mod, selected) {
  const related = model.scenarios.filter((s) => s.steps.some((step) => step.mod === mod))
  return `<div class="page">${crumb(uiText('Модули'), null, mod)}
    <div class="name hero">${tile(mod.id, 26)}<div>
      <h1>${esc(mod.title)}</h1>
      <div class="stats"><code>${esc(mod.id)}</code><i></i>${statesLabel(mod.size)}<i></i>${edgesLabel(mod.edges.length)}</div>
    </div></div>
    ${metadataCard(mod)}
    <details class="panel state-scheme">
      <summary><b>${icon('workflow', 17)}${uiText('Схема состояний')}</b>${icon('chevron-down', 16)}</summary>
      <div id="state-graph" style="height:520px;position:relative;"></div>
    </details>
    <div class="columns"><div>
      <div class="section-title"><h2>${uiText('Переходы')}</h2>${visible(model, 'code') ? `<span>${uiText('Реализовано')} ${mod.ready} ${uiText('из')} ${mod.edges.length}</span>` : ''}</div>
      <div class="panel t-list">
      ${
        mod.edges
          .map((t) => {
            const ref = mod.id + '.' + t.id
            const cases = related.filter((s) => s.steps.some((step) => step.ref === ref))
            return `<details id="edge-${esc(t.id)}" ${selected === t.id ? 'open' : ''}>
          <summary><div class="stack">
            <div class="state-pair"><strong>${esc(mod.states[t.source].title)}</strong>${icon('arrow-right', 16)}<strong>${esc(mod.states[t.target].title)}</strong></div>
            <code>${esc(ref)}</code></div>${statusPill(model, ref)}${icon('chevron-down', 16)}</summary>
          <div class="inside">${stepDetails(model, mod, t)}
          <h3>${uiText('Сценарии ·')} ${cases.length}</h3>${cases
            .map((s) =>
              linkCase(
                s,
                s.steps.find((step) => step.ref === ref),
              ),
            )
            .join('')}</div></details>`
          })
          .join('') || `<p class="empty">${uiText('У модуля нет переходов')}</p>`
      }
      </div></div>
      <section><div class="section-title"><h2>${uiText('Сценарии ·')} ${related.length}</h2></div>
        <div class="panel link-list">${related.map(linkCase).join('') || `<p class="empty">${uiText('Модуль пока не участвует в сценариях')}</p>`}</div>
        ${relatedRules(model, (r) => r.transitions.some((ref) => ref.startsWith(mod.id + '.')))}
      </section>
    </div></div>`
}

export function gapsView(model) {
  if (!visible(model, 'tests'))
    return `<div class="page">${crumb(uiText('Проверки'))}<h1>${uiText('Слой скрыт')}</h1></div>`
  return `<div class="page">${crumb(uiText('Проверки'))}
    <h1>${uiText('Проверки без автотеста')}</h1>
    <p class="intro">${uiText('С тестами связано')} ${model.ready} ${uiText('из')} ${model.total} ${uiText('проверок. Результаты запусков не учитываются.')}</p>
    <div class="gap-grid">${
      model.gaps
        .map(
          ({ scenario: s, title, id }) =>
            `<a class="panel gap" href="${checkLink(s, { id })}"><div class="section-title">${priorityPill(s.priority)}${icon('arrow-up-right')}</div>
      <h2>${prose(s.title)}</h2><p>${prose(title)}</p><code>${esc(s.id)}.${esc(id)}</code></a>`,
        )
        .join('') || `<p>${uiText('Все проверки связаны с тестами.')}</p>`
    }
    </div></div>`
}

function checksView(model, s, test) {
  const tests = visible(model, 'tests')
  const n = test ? test.covers.length : s.checks.filter((c) => c.bound.length).length
  const hasRun = tests && model.source?.report?.results.some((r) => s.tests.some((t) => t.id === r.test))
  const note = hasRun
    ? uiText('Результаты запусков — в карточках автотестов.')
    : uiText('Данных о запусках нет.')
  return `<div class="section-title"><h2>${uiText('Проверки')}</h2>${tests ? `<span>${uiText('Связано')} ${n} ${uiText('из')} ${s.checks.length}</span>` : ''}</div>
    <div class="panel checks">${s.checks
      .map((check) => {
        const hit = test ? check.bound.includes(test) : !!check.bound.length
        const attrs = `id="check-${esc(check.id)}" data-check="${esc(check.id)}"`
        if (!tests) return `<div ${attrs}><p>${prose(check.title)}</p></div>`
        return `<div ${attrs} data-covered="${hit}">
        <div class="check-heading">${
          !check.bound.length
            ? `<div class="unbound">${icon('circle-dashed', 16)}${uiText('Без теста')}</div>`
            : test && hit
              ? `<div class="bound">${icon('link-2', 17)}${uiText('Этот тест')}</div>`
              : `<div class="other">${icon('flask-conical', 16)}${test ? uiText('Другой тест') : uiText('Автотест')}</div>`
        }<code class="check-id">${esc(check.id)}</code></div>
        <p>${prose(check.title)}</p>
        ${check.bound
          .filter((t) => t !== test)
          .map((t) => testLink(model, t))
          .join('')}
      </div>`
      })
      .join('')}</div>
    ${!tests ? '' : test ? testSource(model, test) : n ? `<p class="muted disclaimer">${uiText('Связи с тестами указаны в модели.')} ${note}</p>` : ''}
    ${relatedRules(model, (r) => r.scenarios.includes(s.id))}`
}

function scenarioOutcome(model, s) {
  const last = new Map(s.steps.map((step) => [step.instance, step]))
  const states = Object.entries(s.use).map(([instance, id]) => {
    const mod = model.data.modules[id]
    const step = last.get(instance)
    const state = mod.states[step?.edge.target ?? mod.initial]
    const label = `<span><b>${esc(mod.title)}</b> <code>${esc(instance)}</code></span><span>${esc(state.title)}</span>`
    return step
      ? `<button data-via="${esc(step.id)}">${label}<span>${uiText('Шаг')} ${step.num} ${icon('arrow-down', 13)}</span></button>`
      : `<div>${label}<span>${uiText('Без шагов')}</span></div>`
  })
  return `<details class="scenario-outcome">
    <summary>${uiText('Итог сценария')} ${icon('chevron-down', 14)}</summary>
    <div class="panel">${states.join('')}</div>
  </details>`
}

function routeTile(step, evidence, size) {
  if (step === evidence?.difference?.step)
    return `<span class="tile ob-alert">${icon('circle-alert', size)}</span>`
  // In a run report the Work module's usual checkmark would imply success.
  if (evidence && step.mod.id === 'Work')
    return `<span class="tile ob-work">${icon('workflow', size)}</span>`
  return tile(step.mod.id, size)
}

function routeStrip(model, s, evidence) {
  const ready = s.steps.filter((step) => model.data.implements[step.ref]?.status === 'done').length
  return `<div class="path-strip" aria-label="${uiText('Быстрый переход к шагу')}">
    <div>${s.steps
      .map((step) => {
        const title = model.data.triggers[step.edge.on].title
        const label = `${uiText('Шаг')} ${step.num} · ${esc(step.mod.title)} (${esc(step.instance)}) · ${prose(title)}${step.edge.when ? ' · ' + prose(step.edge.when) : ''}`
        const status = step.num <= evidence?.count ? 'matched' : step.id === evidence?.difference?.step.id ? 'different' : ''
        const info = status === 'matched' ? uiText('Шаг совпал') : uiText('Первое расхождение')
        const description = status ? label + ' · ' + info : label
        return `<button data-via="${esc(step.id)}"${status ? ` data-route-result="${status}"` : ''} title="${description}" aria-label="${description}">${routeTile(step, evidence, 16)}<span>${step.num}</span></button>`
      })
      .join(icon('arrow-right', 13))}</div>
    <div class="summary">${visible(model, 'code') ? `<span>${uiText('Реализовано')} <b>${ready} ${uiText('из')} ${s.steps.length}</b> ${uiText('шагов')}</span>` : ''}
      <button class="jump-to-steps" data-via="${esc(s.steps[0].id)}">${uiText('К шагам')} ${icon('arrow-down', 13)}</button>
      ${scenarioOutcome(model, s)}</div>
  </div>`
}

function stepDifference(step, difference) {
  if (step !== difference?.step) return ''
  const {expected, actual} = difference
  const from = expected.via || expected.id
  const to = actual.via || actual.id || actual.title
  return `<span class="ob-step-diff">
    <b>${uiText('Расхождение')}</b>
    <span title="${uiText('Ожидалось по модели')}">${esc(from)}</span> →
    <span title="${uiText('Записано в отчёте')}">${esc(to)}</span>
  </span>`
}

function stepRow(model, s, evidence) {
  const { mod, edge: t, viaStep: via } = s
  const src = mod.states[t.source].title,
    dst = mod.states[t.target].title
  const b = model.data.implements[s.ref]
  const instance = s.instance.endsWith('_a')
    ? ` ${uiText('А')}`
    : s.instance.endsWith('_b')
      ? ` ${uiText('Б')}`
      : ''
  return `<details data-step="${esc(s.id)}" id="step-${esc(s.id)}" class="step ${theme(mod.id)}">
    <summary><span class="step-n">${s.num}</span>
      <span class="step-name">${routeTile(s, evidence, 18)}<span>${esc(mod.title)}${instance}</span></span>
      <span class="stack"><strong>${prose(model.data.triggers[t.on].title)}</strong>
        ${t.when ? `<span class="step-condition">${prose(t.when)}</span>` : ''}
        <span class="step-route">${esc(src)} ${icon(t.source === t.target ? 'rotate-ccw' : 'arrow-right', 13)} ${esc(dst)}</span>
        ${stepDifference(s, evidence?.difference)}
      </span>${b?.status !== 'done' ? statusPill(model, s.ref) : ''}${icon('chevron-down', 16)}</summary>
    <div class="inside">
      <div class="step-detail-head"><code>${esc(s.instance)}.${esc(t.id)}</code>
        ${via ? `<button class="from" data-via="${esc(via.id)}">${uiText('Из шага')} ${via.num} · ${esc(via.mod.title)} ${icon('arrow-up-right', 14)}</button>` : `<span class="muted">${uiText('Внешнее событие')}</span>`}</div>
      ${stepDetails(model, mod, t)}
      <a class="tag-link" href="#/module/${esc(mod.id)}/${esc(t.id)}">${uiText('Перейти к')} ${esc(s.ref)}${icon('arrow-up-right', 14)}</a>
    </div>
  </details>`
}

function testCoverage(scenario, test) {
  const total = scenario.checks.length
  if (!total) return ''
  const gaps = scenario.checks.filter(check => !check.bound.length)
  const count = n => `<b>${n} ${uiText('из')} ${total}</b>`
  const gap = gaps.length ? `<a class="tc-gap" data-first-gap href="${checkLink(scenario, gaps[0])}">
    ${icon('circle-dashed', 15)}${uiText('Без теста')} · ${gaps.length > 1 ? gaps.length : esc(gaps[0].id)}
    ${icon('arrow-up-right', 14)}</a>` : ''
  return `<div class="tc-coverage" data-test-coverage>
    <span>${uiText('Этот тест')} ${count(test.covers.length)}</span>
    <span>${uiText('Весь сценарий')} ${count(total - gaps.length)}</span>${gap}</div>`
}

export function routeView(model, s, test) {
  const evidence = routeEvidence(model, test)
  if (test && !visible(model, 'tests'))
    return `<div class="page">${crumb(uiText('Автотесты'))}<h1>${uiText('Слой скрыт')}</h1></div>`
  return `<div class="page">${crumb(test ? uiText('Автотесты') : uiText('Сценарии'), null, test || s)}
    <div class="route-title"><h1>${test ? `${icon('flask-conical', 24)}${esc(test.id)}` : esc(s.title)}</h1>
      ${priorityPill(s.priority)}</div>
    ${test ? `<a class="scenario-link" href="#/scenario/${esc(s.id)}">${icon('route', 17)}${prose(s.title)}${icon('arrow-up-right', 16)}</a>` : ''}
    <p class="intro">${prose(s.given)}</p>
    ${metadataCard(test || s)}
    ${s.steps.some((step) => step.edge.path) ? `<a class="tag-link arch-back" href="#/architecture?${test ? 'test=' + esc(test.id) : 'scenario=' + esc(s.id)}&amp;zoom=3">${icon('network', 16)}${uiText('Показать на архитектуре')}</a>` : ''}
    ${test ? testCoverage(s, test) + renderObservations(model, test, evidence) : ''}
    ${routeStrip(model, s, evidence)}
    <div class="columns route-cols">
      <section>
        <div class="section-title"><h2>${uiText('Маршрут по модели')}</h2><code>${esc(s.id)}</code></div>
        <div class="steps panel">${s.steps.map((step) => stepRow(model, step, evidence)).join('')}</div>
      </section>
      <section class="check-panel">${checksView(model, s, test)}</section>
    </div>
  </div>`
}

export function wireView(model, key) {
  const link = model.links.get(key)
  return `<div class="dialog-head"><h2>${esc(model.data.modules[link.from].title)} → ${esc(model.data.modules[link.to].title)}</h2>${button('dismiss', 'x', uiText('Закрыть'))}</div>
    ${[...link.events].map((k) => `<p>${esc(model.data.triggers[k].title)} <code>${esc(k)}</code></p>`).join('')}
    <h3>${uiText('Сценарии ·')} ${link.scenarios.size}</h3>${[...link.scenarios].map(linkCase).join('')}`
}
