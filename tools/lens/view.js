'use strict';

// Snapshot values are text, including symbol names, SQL identifiers and source code.
// The only markup in the viewer is the shell and the built-in Atlas icon sprite.
const $ = id => document.getElementById(id);
function el(tag, cls, ...children) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  node.append(...children.flat().filter(c => c != null && c !== false));
  return node;
}
const div = (cls, ...children) => el('div', cls, ...children);
const span = (cls, ...children) => el('span', cls, ...children);
const note = text => el('p', '', text);
const text = x => Array.isArray(x) ? x.join(', ') : String(x ?? '');
const short = x => text(x).slice(0, 8);
const lookup = (dictionary, key) => Object.hasOwn(dictionary, key) ? dictionary[key] : key;
const count = x => span('count', x.toLocaleString('ru'));
const label = (name, value, cls = '') => span('label ' + cls, icon(name), value);
function svg(tag, attrs = {}) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k,v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
}
function icon(name) {
  const result = svg('svg', {'aria-hidden': 'true'});
  result.append(svg('use', {href: '/assets/icons.svg#' + name}));
  return result;
}
function button(cls, fn, ...children) {
  const node = el('button', cls, ...children);
  node.type = 'button';
  node.onclick = fn;
  return node;
}
function tool(name, hint, fn) {
  const node = button('tool', fn, icon(name));
  node.title = hint;
  node.setAttribute('aria-label', hint);
  node.disabled = !fn;
  return node;
}
function details(title, ...children) {
  return el('details', '', el('summary', '', title), ...children);
}
function facts(rows) {
  const dl = el('dl');
  for (const [key, val] of rows) {
    if (val == null || text(val) === '') continue;
    dl.append(el('dt', '', key), el('dd', '', typeof val === 'boolean' ? (val ? 'Да' : 'Нет') : text(val)));
  }
  return dl;
}
function empty(name, title, explanation, example) {
  return div('empty', icon(name), el('h2', '', title), note(explanation),
    example && el('code', 'sample', example));
}
function group(items, key) {
  const groups = new Map();
  for (const item of items) {
    const k = key(item);
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(item);
  }
  return groups;
}
// Replace a page in place, keeping focus on the newly visible objects.
function page(items, draw, size = 40, cls = '') {
  const root = div('');
  function show(start) {
    const list = div(cls, items.slice(start, start + size).map((item,i) => draw(item, start + i)));
    root.replaceChildren(list);
    if (items.length <= size) return;
    root.append(div('pager', tool('chevron-left', 'Предыдущая страница', start && (() => flip(start - size))),
      span('muted', `${start + 1}–${Math.min(start + size, items.length)} из ${items.length}`),
      tool('chevron-right', 'Следующая страница', start + size < items.length && (() => flip(start + size)))));
  }
  function flip(start) {
    show(start);
    root.scrollIntoView({block: 'nearest'});
    root.querySelector('button:not(:disabled), summary')?.focus();
    if (root.closest('#canvas')) wires();
  }
  show(0);
  return root;
}

const kinds = {
  project: ['Проект', 'boxes'], service: ['Сервис', 'server', 'blue'], file: ['Файл', 'file-code-2'],
  module: ['Модуль', 'box', 'blue'], route: ['Маршрут', 'route', 'red'],
  contract: ['Контракт', 'link-2', 'red'], class: ['Класс', 'box', 'violet'],
  method: ['Метод', 'square-code', 'violet'], function: ['Функция', 'code-xml', 'violet'],
  test: ['Тест', 'flask-conical', 'green'], table: ['Таблица', 'database', 'blue'],
  column: ['Колонка', 'rows-3', 'blue'], index: ['Индекс', 'list', 'blue'],
  migration: ['Миграция', 'git-branch', 'blue'], database: ['База данных', 'database', 'blue'],
  package: ['Пакет', 'package', 'gold'], constraint: ['Ограничение', 'sliders-horizontal', 'gold'],
  manifest: ['Манифест', 'files', 'gold'], image: ['Стадия сборки', 'boxes', 'gold'],
  technology: ['Технология', 'layers', 'gold'], scenario: ['Сценарий', 'workflow', 'red'],
};
const relations = {
  calls: 'вызывает', declares: 'объявляет', contains: 'содержит', imports: 'импортирует',
  installs: 'устанавливает из', reads: 'читает', writes: 'пишет в', verifies: 'проверяет',
  depends: 'зависит от', copies: 'копирует из', inherits: 'наследует', launches: 'запускает',
  pins: 'фиксирует', resolves: 'разрешается в', includes: 'включает', constrains: 'ограничивает',
  maps: 'сопоставлен с', creates: 'создаёт', drops: 'удаляет', renames: 'переименовывает',
  changes: 'меняет', implements: 'реализует', routes: 'ведёт к', handles: 'обрабатывает',
  uses: 'использует', observes: 'наблюдает', consumes: 'зависит от', dispatches: 'передаёт в',
};
const states = {
  changed: 'Изменено', existing: 'Уже существовало', added: 'Добавлено', removed: 'Удалено',
  moved: 'Перенос', relocated: 'Сдвиг строк', matched: 'Найдено', missing: 'Нет реализации',
  review: 'На проверку', planned: 'В плане', accepted: 'Принято', rejected: 'Отклонено',
  deferred: 'Отложено', unknown: 'Неизвестно', done: 'Реализовано', partial: 'Частично',
  passed: 'Пройдено', failed: 'Ошибка', skipped: 'Пропущено', met: 'Выполнено',
  pending: 'Ожидает', deployed: 'Развёрнуто', disabled: 'Выключено', mismatch: 'Расхождение',
  candidate: 'Предположение', observed: 'Наблюдение', path: 'Путь', explicit: 'Явная связь',
  declaration: 'Объявление', lock: 'Lock-файл', graph: 'Граф зависимостей', sbom: 'SBOM',
  info: 'Сведения', unsupported: 'Не поддерживается', excluded: 'Исключено', error: 'Ошибка',
  base: 'Основа', head: 'Текущая версия', both: 'Обе версии', direct: 'Прямое', indirect: 'Косвенное',
};
const statusName = value => lookup(states, value);
const kind = n => Object.hasOwn(kinds, n.kind) ? kinds[n.kind] : [n.kind, 'box', 'quiet'];
const glyph = n => span(kind(n)[2], icon(kind(n)[1]));
const address = n => n.path ? n.path + (n.line ? ':' + n.line + (n.end > n.line ? '–' + n.end : '') : '') : '';
const filename = path => path.split('/').pop();
const directory = path => path.includes('/') ? path.split('/')[0] : '';
const candidate = e => [e.confidence, e.certainty].some(c => c && !['confirmed','explicit'].includes(c));
const relation = e => lookup(relations, e.kind) + (candidate(e) ? ' · предположение' : '');
function badge(status) {
  const [name, cls] = {
    added: ['plus', 'green'], removed: ['minus', 'red'], moved: ['arrow-right', 'blue'],
    changed: ['circle-dot', 'gold'], relocated: ['move', 'quiet'], impact: ['git-fork', 'violet'],
    passed: ['circle-check','green'], failed: ['circle-alert','red'], met: ['check-check','green'],
  }[status] || ['circle-dashed', 'gold'];
  return label(name, status === 'impact' ? 'Возможное влияние' : statusName(status), cls);
}

const layers = {
  overview: ['Обзор', 'map'],
  code: ['Код', 'code-xml', ['module', 'class', 'function', 'method']],
  routes: ['API и маршруты', 'route', ['route', 'contract']],
  packages: ['Пакеты и сборки', 'package', ['package', 'manifest', 'image', 'constraint', 'technology']],
  data: ['Данные', 'database', ['table', 'migration', 'index', 'column', 'database']],
  tests: ['Тесты', 'flask-conical', ['test']],
  scenarios: ['Сценарии', 'workflow'],
  changes: ['Изменения', 'git-pull-request'],
  impact: ['Влияние', 'git-fork'],
  report: ['Поставка', 'truck'],
  issues: ['Диагностика', 'circle-alert'],
};
const levels = ['Обзор', 'Файлы', 'Символы', 'Связи'];
let scan, nodes, forward, reverse, files, byPath, byKind, changes, impacts, bound, cases, tests, requirements;
const plural = new Intl.PluralRules('ru');
function number(n, forms) {
  const index = {one:0, few:1, many:2}[plural.select(n)] ?? 2;
  return n.toLocaleString('ru') + ' ' + forms[index];
}
const objectsLabel = n => number(n,['объект','объекта','объектов']);
function splitSymbol(name) {
  // Prefer splitting on a qualified symbol boundary to breaking inside an identifier.
  return text(name).split(/(?<=[./_:])/).flatMap(word => [word,el('wbr')]);
}
function prepare(data) {
  if (data.schema !== 'atlas-scan/1') throw Error('Нужен снимок atlas-scan/1.');
  scan = data;
  if (scan.mode === 'catalog') {
    // Use only the declaring service in this authorized catalog page.
    const all = new Map(scan.nodes.map(n => [n.id,n]));
    const owners = new Map();
    for (const e of scan.edges) {
      const service = all.get(e.source);
      if (e.kind === 'declares' && service?.kind === 'service') {
        owners.set(e.target,owners.has(e.target) ? null : service);
      }
    }
    scan.nodes = scan.nodes.map(n => {
      const owner = owners.get(n.id);
      if (!owner) return n;
      return {...n, owner:owner.owner, service:owner.name, contact:owner.contact, profile:owner.profile,
        revision:owner.revision, published:owner.published, stale:owner.stale};
    });
  }
  nodes = new Map(scan.nodes.map(n => [n.id, n]));
  byPath = group(scan.nodes, n => n.path);
  byKind = group(scan.nodes, n => n.kind);
  files = byKind.get('file') || [];
  forward = group(scan.edges, e => e.source);
  reverse = group(scan.edges, e => e.target);
  changes = new Map();
  for (const delta of scan.diff?.changes || []) {
    for (const n of [delta.before, delta.after].filter(Boolean)) {
      changes.set(n.id, delta);
      if (!nodes.has(n.id)) nodes.set(n.id, n);
    }
  }
  impacts = new Map((scan.impact?.items || []).map(n => [n.id, n]));
  bound = group(scan.bindings?.items || [], item => item.node);
  cases = new Map((scan.bindings?.scenarios || []).map(s => [s.id, s]));
  requirements = new Map((scan.bindings?.requirements || []).map(r => [r.id, r]));
  tests = new Map((scan.bindings?.items || []).filter(t => t.role === 'test')
    .map(t => [t.key.replace(/^test:/, ''), t]));
}

const defaults = {layer: 'overview', zoom: '0', node: '', folder: '', path: '', q: '',
  language: '', evidence: '', scope: '', service: '',
  scenario: '', kind: '', owner: '', ecosystem: '', profile: '', version: '', status: '', degree: ''};
const filters = ['kind', 'owner', 'profile', 'ecosystem', 'version', 'status', 'degree', 'service', 'language', 'scope', 'evidence'];
let state;
function readState() {
  const params = new URLSearchParams(location.hash.slice(1));
  state = {...defaults};
  for (const key of Object.keys(state)) state[key] = params.get(key) || defaults[key];
  if (!Object.hasOwn(layers, state.layer)) state.layer = 'overview';
  if (!nodes.has(state.node)) state.node = '';
  if (!cases.has(state.scenario)) state.scenario = '';
  if (!/^[0123]$/.test(state.zoom) || (state.node && !params.has('zoom'))) state.zoom = state.node ? '3' : '0';
}
// Keep the selection independent of the current projection. URL fragments stay local.
let back = [], ahead = [];
function go(patch, replace = false) {
  const next = {...state, ...patch};
  const query = new URLSearchParams();
  for (const key of Object.keys(defaults)) if (next[key]) query.set(key, next[key]);
  const hash = '#' + query;
  if (hash === location.hash) { closePanels(); return; }
  if (!replace) {
    back = [...back.slice(-99), location.hash];
    ahead = [];
  }
  openHash(hash);
}
function openHash(hash) {
  history.replaceState(null, '', hash || location.pathname);
  readState();
  closePanels();
  render();
}
function travel(from, to) {
  if (!from.length) return;
  to.push(location.hash);
  openHash(from.pop());
}
function switchLayer(layer) {
  go({...defaults, layer, node: state.node, scenario: state.scenario, zoom: layers[layer][2] ? '2' : '0'});
}
function focusNode(id) {
  const n = nodes.get(id);
  if (n) go({...defaults, node: id, path: n.path, zoom: '3'});
}
function zoomTo(index) {
  const current = nodes.get(state.node);
  const items = state.path ? byPath.get(state.path) || [] : scan.nodes;
  const n = current || items.find(item => item.kind !== 'file' && selected(item)) || items[0] || files[0];
  const path = state.path || n?.path || '';
  if (index === 3 && n) return focusNode(n.id);
  go({...defaults, node: state.node, zoom: String(index),
    folder: index === 1 ? state.folder || directory(path) : '', path: index === 2 ? path : ''});
}
function nodeButton(n, cls, ...children) {
  const btn = button(cls, () => focusNode(n.id), ...children);
  btn.dataset.node = n.id;
  btn.title = [n.name, address(n)].filter(Boolean).join(' · ');
  return btn;
}
function jump(id) {
  const n = nodes.get(id);
  return n ? nodeButton(n, 'jump', glyph(n), n.name) : el('code', '', id);
}
function scenarioButton(id, title) {
  const btn = button('link', () => go({...defaults, node: state.node, layer: 'scenarios', scenario: id}),
    icon('workflow'), title || cases.get(id)?.title || id);
  btn.dataset.scenario = id;
  return btn;
}
function launchPanel(side) {
  const cls = side === 'rail' ? 'folded' : 'closed';
  if (matchMedia(side === 'rail' ? '(min-width:901px)' : '(min-width:1101px)').matches) {
    document.body.classList.toggle(cls);
  } else {
    closePanels();
    document.body.classList.add('show-' + side);
    const panel = side === 'rail' ? $('rail') : $('inspect');
    for (const el of document.querySelectorAll('header, main, nav, aside')) el.inert = el !== panel;
    panel.querySelector('button')?.focus();
  }
}
function closePanels() {
  document.body.classList.remove('show-info','show-rail');
  for (const el of document.querySelectorAll('header, main, nav, aside')) el.inert = false;
}
function shell() {
  const previous = tool('chevron-left', 'Назад', back.length && (() => travel(back, ahead)));
  const next = tool('chevron-right', 'Вперёд', ahead.length && (() => travel(ahead, back)));
  const menu = tool('menu', 'Слои карты', () => launchPanel('rail'));
  menu.classList.add('menu');
  const repo = button('repo', () => go(defaults), icon('boxes'), span('ellipsis', scan.repo));
  repo.title = scan.repo;
  const sha = button('rev', () => switchLayer('issues'), icon('git-branch'),
    el('code', 'ellipsis', scan.diff ? short(scan.diff.base) + ' → ' + short(scan.revision) : short(scan.revision)));
  sha.title = [scan.diff?.base, scan.revision].filter(Boolean).join(' → ');
  $('history').replaceChildren(menu, previous, next, repo, sha);
  const partial = scan.partial || scan.diff?.partial;
  const status = button('label ' + (partial ? 'gold' : 'green'), () => switchLayer('issues'),
    icon(partial ? 'circle-alert' : 'circle-check'), span('wide', partial ? 'Неполный снимок' : 'Снимок'));
  if (partial) status.classList.add('partial');
  status.title = partial ? 'Неполный снимок · Диагностика' : 'Сведения о снимке';
  $('tools').replaceChildren(status, tool('panel-left', 'Сведения об объекте', () => launchPanel('info')));
  $('search').value = state.q;
  const totals = {scenarios: cases.size, changes: scan.diff?.changes.length, impact: impacts.size,
    issues: scan.issues.length};
  $('layers').replaceChildren();
  for (const [key, [title, name, types]] of Object.entries(layers)) {
    if (key === 'overview' || key === 'scenarios') $('layers').append(el('h3', '', key === 'overview' ? 'Проект' : 'Проверка'));
    const total = types ? types.reduce((a,t) => a + (byKind.get(t)?.length || 0), 0) : totals[key];
    const btn = button('', () => switchLayer(key), icon(name), span('grow', title), total ? count(total) : null);
    btn.dataset.layer = key;
    if (state.layer === key && !state.q) btn.setAttribute('aria-current', 'page');
    $('layers').append(btn);
  }
  const shortcuts = button('', help, icon('keyboard'), 'Клавиши');
  $('foot').replaceChildren(shortcuts);
}

// Structure and search use one index. File counts always refer to this snapshot.
function annotations(n) {
  const change = changes.get(n.id);
  return [change && badge(change.status), impacts.has(n.id) && badge('impact')].filter(Boolean);
}
function row(n, ...tags) {
  let hint = address(n);
  if (n.kind === 'package') {
    hint = [n.ecosystem, 'запрос ' + (n.requested || 'неизвестен'), 'версия ' + (n.version || n.resolved || 'неизвестна'),
      n.scope, n.testOnly && 'только тесты', n.service || n.module, n.owner, text(n.profiles), hint].filter(Boolean).join(' · ');
  }
  if (n.kind === 'manifest' && n.declarations != null) hint += ' · Объявлений ' + n.declarations;
  if (n.kind === 'service') hint = [n.owner, n.profile, short(n.revision), n.stale && 'Устаревший снимок'].filter(Boolean).join(' · ');
  const info = div('grow', div('wrap', el('b','',n.name), ...tags, annotations(n)), hint && div('muted', hint));
  const result = nodeButton(n, 'item', glyph(n), info, span('kind',kind(n)[0]), icon('chevron-right'));
  if (n.id === state.node) result.classList.add('active');
  return result;
}
function list(items, draw = n => row(n)) {
  return items.length ? page(items, draw, 40, 'list') : div('empty', note('Объектов по этому запросу нет.'),
    button('action', () => go(defaults), 'К обзору'));
}
function overview() {
  const root = div('architecture',scan.mode === 'catalog' ? null : folderMap());
  const services = scan.nodes.filter(n => ['service','project','database'].includes(n.kind));
  if (services.length) {
    root.append(el('h3', 'section-title', 'Проекты, сервисы и данные'), page(services, n => row(n), 6));
  }
  if (files.length) {
    const folders = [...group(files, n => directory(n.path))].sort((a,b) => b[1].length - a[1].length);
    const total = n => (byPath.get(n.path)?.length || 1) - 1;
    root.append(div('between section-title', el('h3', '', 'Каталоги и файлы'), span('muted', 'Справа — число объектов')));
    root.append(page(folders, ([folder,items]) => {
      const open = () => go({...defaults, node: state.node, folder: folder || '.', zoom: '1'});
      const panel = el('article','folder',button('folder-title', open, icon(folder ? 'files' : 'boxes'),
        span('grow ellipsis',folder || 'В корне'), count(items.length), icon('chevron-right')));
      const branch = div('branch');
      const ranked = items.sort((a,b) => total(b) - total(a) || a.name.localeCompare(b.name));
      for (const n of ranked.slice(0,5)) {
        const content = byPath.get(n.path);
        const tone = ['test','route','table','image','manifest','class','function']
          .find(k => content.some(i => i.kind === k));
        const file = button('file', () => go({...defaults,node:n.id,path:n.path,zoom:'2'}),
          span(tone && kind({kind:tone})[2], icon('file-code-2')), span('grow ellipsis', n.name), count(total(n)));
        file.title = n.path;
        if (changes.has(n.id)) file.append(badge(changes.get(n.id).status));
        if (state.path === n.path || nodes.get(state.node)?.path === n.path) file.classList.add('active');
        branch.append(file);
      }
      panel.append(branch);
      if (items.length > 5) panel.append(button('more', open, 'Ещё ' + (items.length - 5), icon('arrow-right')));
      return panel;
    }, 12, 'folders'));
  }
  const tables = byKind.get('table') || [];
  if (tables.length) root.append(el('h3','section-title','Таблицы · ' + tables.length),page(tables,n => jump(n.id),18,'wrap'));
  if (!root.childElementCount) {
    return scan.nodes.length ? list(scan.nodes) : empty('map','Снимок без объектов',
      'Проверьте корни проекта и причины пропусков в диагностике.');
  }
  return root;
}
function selected(n) {
  if (state.kind && n.kind !== state.kind) return false;
  for (const key of ['owner','service','language','scope','evidence']) if (state[key] && n[key] !== state[key]) return false;
  if (state.profile && !(n.profiles || [n.profile || scan.profile]).includes(state.profile)) return false;
  if (state.ecosystem && state.ecosystem !== n.ecosystem) return false;
  if (state.version && ![n.version, n.requested, n.resolved].includes(state.version)) return false;
  if (state.status && changes.get(n.id)?.status !== state.status) return false;
  return !state.degree || impacts.get(n.id)?.degree === state.degree;
}
function nodeList() {
  const kinds = layers[state.layer][2];
  const items = (kinds ? kinds.flatMap(k => byKind.get(k) || []) : scan.nodes)
    .filter(n => selected(n) && (!state.path || n.path === state.path) &&
      (!state.folder || directory(n.path) === (state.folder === '.' ? '' : state.folder)));
  if (state.zoom === '1') {
    const subset = new Set(items.map(n => n.path));
    const found = files.filter(n => subset.has(n.path));
    return list(found, n => {
      const file = row(n, count((byPath.get(n.path)?.length || 1) - 1));
      file.onclick = () => go({...defaults, node:n.id, path:n.path, zoom:'2'});
      return file;
    });
  }
  const symbols = items.filter(n => n.kind !== 'file');
  if (state.path) symbols.sort((a,b) => a.line - b.line);
  const panel = div('');
  if (state.path) {
    const file = files.find(n => n.path === state.path);
    if (file) panel.append(div('wrap file-label', nodeButton(file,'link',icon('network'),'Связи файла'), sourceButton(file)));
  }
  panel.append(list(symbols));
  return panel;
}
function searchResults() {
  const needle = state.q.toLowerCase().trim();
  const tokens = needle.split(/\s+/);
  const found = [];
  function add(name, fields, draw, aliases = []) {
    const title = text(name).toLowerCase();
    const haystack = title + ' ' + [...fields,...aliases].join(' ').toLowerCase();
    if (tokens.every(t => haystack.includes(t))) {
      const exact = aliases.some(x => text(x).toLowerCase() === needle);
      const rank = title === needle || exact ? 0 : title.startsWith(needle) ? 1 : title.includes(needle) ? 2 : 3;
      found.push({rank, draw});
    }
  }
  function result(btn, record, type, glyph) {
    btn.className = 'item';
    const copy = div('grow',el('b','',record.title || record.id),div('muted',record.id));
    btn.replaceChildren(span('red',icon(glyph)),copy,span('kind',type),icon('chevron-right'));
    return btn;
  }
  for (const n of nodes.values()) {
    if (selected(n)) add(n.name, [n.id,n.path,n.owner,n.ecosystem,n.requested,n.version,n.profiles,
      n.profile,n.language,n.service,n.technology,n.scope,n.evidence,n.module,kind(n)[0]], () => row(n),
      (bound.get(n.id) || []).flatMap(x => [x.key,x.key.split(':').slice(1).join(':')]));
  }
  if (!filters.some(f => state[f])) {
    for (const requirement of requirements.values()) {
      add(requirement.id, [requirement.title,requirement.text],
        () => result(requirementButton(requirement.id),requirement,'Требование','layers'),[requirement.title]);
    }
    for (const scenario of cases.values()) {
      const linked = scenario.requirements.map(id => requirements.get(id));
      add(scenario.id, [scenario.title,scenario.requirements,scenario.given,
        ...linked.flatMap(r => [r?.title, r?.text]), ...scenario.expectations.map(e => e.title)],
        () => result(scenarioButton(scenario.id,scenario.title),scenario,'Сценарий','workflow'));
    }
    for (const issue of scan.issues) add(issue.path,[issue.reason], () => diagnostic(issue));
  }
  found.sort((a,b) => a.rank - b.rank);
  return [found.length, list(found, r => r.draw())];
}

function facet(key, title, values, names = statusName) {
  const select = el('select', '', el('option', '', 'Все'));
  select.options[0].value = '';
  for (const value of [...new Set(values.filter(Boolean))].sort()) {
    const opt = el('option', '', names(value));
    opt.value = value;
    select.append(opt);
  }
  select.name = key;
  select.value = state[key];
  return el('label','stack',title,select);
}
function filterDialog() {
  const all = [...nodes.values()];
  const form = div('form',
    facet('kind','Тип объекта',all.map(n => n.kind), v => kind({kind:v})[0]),
    facet('owner','Владелец',all.map(n => n.owner), text),
    facet('service','Сервис',all.map(n => n.service), text),
    facet('language','Язык',all.map(n => n.language), text),
    facet('scope','Область',all.map(n => n.scope), text),
    facet('evidence','Основание',all.map(n => n.evidence)),
    facet('profile','Профиль или цель',all.flatMap(n => n.profiles || [n.profile || scan.profile]),text),
    facet('ecosystem','Экосистема',all.map(n => n.ecosystem),text),
    facet('version','Версия или запрос',all.flatMap(n => [n.requested,n.version,n.resolved]),text),
    facet('status','Изменение',scan.diff?.changes.map(c => c.status) || []),
    facet('degree','Влияние',[...impacts.values()].map(n => n.degree)));
  for (const select of form.querySelectorAll('select')) {
    if (select.options.length === 1) select.parentNode.remove();
  }
  function apply(reset) {
    const patch = Object.fromEntries(filters.map(f => [f,'']));
    if (!reset) for (const field of form.querySelectorAll('select')) patch[field.name] = field.value;
    if (state.layer === 'overview' && !state.q && state.zoom === '0' && !reset) patch.zoom = '2';
    $('settings').close();
    go(patch);
  }
  showDialog('Фильтры', form, div('between',button('quiet', () => apply(true),'Сбросить'),
    button('primary', () => apply(false),'Применить')));
}
function showDialog(title, ...children) {
  const modal = $('settings');
  modal.replaceChildren(div('between', el('h2','',title), tool('x','Закрыть',() => modal.close())), ...children);
  modal.showModal();
}
function help() {
  showDialog('Работа с картой', facts([['/ или Ctrl K','Поиск во всём снимке'],['Enter','Открыть первый результат'],
    ['− и +','Переключить масштаб'],['Alt ← и Alt →','Назад и вперёд'],['Esc','Закрыть панель или поиск']]),
    note('Стрелки ведут от потребителя к зависимости, от целого к части. Выберите соседа на карте, чтобы раскрыть его связи.'),
    note('Слои меняют содержимое карты и сохраняют объект в правой панели. Скопируйте адрес вкладки, чтобы вернуться к нему в этом сеансе.'));
}
function zoomBar() {
  const z = Number(state.zoom);
  const stops = levels.map((title,i) => {
    const btn = button('',() => zoomTo(i),title);
    btn.dataset.zoom = String(i);
    btn.setAttribute('aria-pressed',String(z === i && state.layer === 'overview'));
    return btn;
  });
  return div('steps',tool('minus','Отдалить', z > 0 && (() => zoomTo(z - 1))),stops,
    tool('plus','Приблизить', z < 3 && (() => zoomTo(z + 1))));
}

// Local graph. Collapse repeated calls between two nodes, keeping every call site.
function neighbors(n, incoming) {
  const edges = (incoming ? reverse : forward).get(n.id) || [];
  const key = e => incoming ? e.source : e.target;
  const groups = group(edges.filter(e => nodes.has(key(e))), e => JSON.stringify([key(e),relation(e)]));
  return [...groups.values()].sort(([a],[b]) => Number(a.kind === 'contains') - Number(b.kind === 'contains'));
}
function side(items, incoming) {
  const col = div(incoming ? 'incoming' : 'outgoing');
  col.append(div('side-title',incoming ? 'Входящие' : 'Исходящие',count(items.length)));
  col.append(items.length ? page(items, edges => {
    const e = edges[0], n = nodes.get(incoming ? e.source : e.target);
    const lines = edges.map(edge => edge.line).filter(Boolean);
    const hint = relation(e) + (lines.length ? ' · стр. ' + lines.slice(0,4).join(', ') +
      (lines.length > 4 ? '…' : '') : '');
    const btn = nodeButton(n, 'neighbor', div('wrap',label(kind(n)[1],kind(n)[0],kind(n)[2]),annotations(n)),
      el('b','',n.name),span('muted',address(n)),span('relation',hint));
    if (candidate(e)) btn.classList.add('candidate');
    return btn;
  },5,'stack') : note('В снимке не найдено'));
  return col;
}
function wires() {
  document.querySelector('.diagram')?.reflow();
  const graph = $('graph');
  if (!graph) return;
  const stage = graph.getBoundingClientRect();
  const focus = $('focus').getBoundingClientRect();
  const lines = $('wires');
  const arrow = svg('marker',{id:'arrow',viewBox:'0 0 8 8',orient:'auto',markerWidth:6,markerHeight:6,refX:7,refY:4});
  arrow.append(svg('path',{d:'M0 0 L8 4 L0 8 Z'}));
  lines.replaceChildren(arrow);
  for (const neighbor of graph.querySelectorAll('.neighbor')) {
    const r = neighbor.getBoundingClientRect();
    const [a,b] = neighbor.closest('.incoming') ? [r,focus] : [focus,r];
    const x = a.right - stage.left, y = a.top + a.height/2 - stage.top;
    const end = b.left - stage.left, bottom = b.top + b.height/2 - stage.top;
    const mid = (x + end)/2;
    const path = svg('path', {d:`M${x},${y} C${mid},${y} ${mid},${bottom} ${end},${bottom}`, 'marker-end':'url(#arrow)'});
    if (neighbor.classList.contains('candidate')) path.setAttribute('stroke-dasharray','3 4');
    lines.append(path);
  }
}
function graph(n) {
  const focus = div('stack',label(kind(n)[1],kind(n)[0],kind(n)[2]), el('h2','',splitSymbol(n.name)),
    span('muted',address(n)), annotations(n), n.path ? sourceButton(n) : null,
    button('link phone',() => launchPanel('info'),'Сведения',icon('arrow-right')));
  focus.id = 'focus';
  const lines = svg('svg',{id:'wires','aria-hidden':'true'});
  const graph = div('',lines,side(neighbors(n,true),true),focus,side(neighbors(n,false),false));
  graph.id = 'graph';
  const root = div('explore', graph);
  const links = bound.get(n.id) || [];
  if (links.length) {
    const scenarios = new Set(links.flatMap(item => item.scenarios));
    root.append(el('h3','section-title','Сценарии модели'),page([...scenarios],id => scenarioButton(id),6,'stack'));
  }
  if (['package','image','manifest'].includes(n.kind)) root.append(dependencyPaths(n));
  if (impacts.has(n.id)) root.append(impactPaths(impacts.get(n.id)));
  return root;
}
// Stop at a bounded subset of actual dependency paths, including both
// the declaring manifest and each Docker stage that inherits or copies it.
function dependencyPaths(start) {
  const upstream = start.kind !== 'image';
  const paths = [], queue = [[start.id]];
  const permitted = new Set(['declares','includes','pins','resolves','depends','installs','inherits','copies','launches']);
  let limited = false, budget = 1000;
  for (let i=0; i<queue.length; i++) {
    const path = queue[i];
    const edges = (upstream ? reverse : forward).get(path.at(-1)) || [];
    for (const edge of edges) {
      if (--budget < 0 || paths.length === 60) { limited = true; break; }
      const id = upstream ? edge.source : edge.target;
      if (edge.kind === 'copies' && edge.manifest && upstream && !path.includes('manifest:' + edge.manifest)) continue;
      if (edge.kind === 'installs' && !upstream && path.some((from,i) => i &&
        (forward.get(path[i-1]) || []).some(e => e.target === from && e.kind === 'copies' && e.manifest && 'manifest:' + e.manifest !== id))) continue;
      if (!permitted.has(edge.kind) || path.includes(id) || !nodes.has(id)) continue;
      if (path.length >= 9) { limited = true; continue; }
      const next = [...path,id];
      queue.push(next);
      if (nodes.get(id).kind === (upstream ? 'image' : 'package')) paths.push(upstream ? [...next].reverse() : next);
    }
    if (budget < 0 || paths.length === 60) break;
  }
  const panel = div('',el('h3','section-title',upstream ? 'Пути в сборки' : 'Пакеты по рецепту сборки'));
  if (!paths.length) panel.append(note('Явных путей до сборки в снимке нет.'));
  else panel.append(page(paths, path => chain(path),6));
  if (limited) panel.append(note('Пути показаны частично. Ограничены глубина и число результатов.'));
  panel.append(note('Рецепт сборки не подтверждает наличие пакета в работающем образе.'));
  return panel;
}
function chain(ids, edges) {
  const node = div('chain');
  ids.forEach((id,i) => {
    if (i) {
      const e = edges?.[i-1];
      node.append(e ? span('muted',relation(e)) : icon('arrow-right'));
    }
    node.append(jump(id));
  });
  return node;
}

const fieldNames = {
  status:'Состояние', version:'Версия', scope:'Область', evidence:'Основание', language:'Язык',
  declarations:'Объявлений', format:'Формат', group:'Группа', origin:'Источник', service:'Сервис',
  module:'Модуль', ecosystem:'Экосистема', profiles:'Цели', classifier:'Классификатор',
  testOnly:'Только тесты', artifactDigest:'Хеш сборки', marker:'Условие', packageType:'Тип пакета',
  extras:'Опции', scalaBinary:'Scala', dialect:'Диалект', table:'Таблица', unique:'Уникальный',
  contractType:'Тип контракта', environment:'Среда', contact:'Контакт', published:'Публикация',
  stale:'Устарел', method:'Метод HTTP', handler:'Обработчик', purl:'PURL',
  body:'Тело', signature:'Сигнатура', location:'Строки', path:'Путь', assertions:'Утверждения',
  digest:'Содержимое', requested:'Запрошено', resolved:'Выбрано',
};
function section(title, ...children) {
  return el('section','', el('h3','',title), ...children);
}
function inspector(n) {
  const aside = $('inspect');
  const close = tool('x','Закрыть сведения', closePanels);
  aside.replaceChildren(div('between phone', 'Сведения', close));
  if (!n) return summaryPanel(aside);
  const delta = changes.get(n.id), links = bound.get(n.id) || [];
  const clear = tool('x','Снять выбор',() => go({...defaults,layer:state.layer}));
  clear.classList.add('clear-selection');
  clear.append(span('phone','Снять выбор'));
  aside.append(el('section','stack',div('between',label(kind(n)[1],kind(n)[0],kind(n)[2]),clear),
    el('h2','',splitSymbol(n.name)),
    n.path && el('code','quiet',address(n)), annotations(n),
    div('wrap',n.path && sourceButton(n), state.zoom !== '3' && nodeButton(n,'link',icon('network'),'Связи'))));
  if (delta) aside.append(section('Две версии', deltaInfo(delta)));
  if (links.length) {
    aside.append(section('В модели',page(links, item => div('stack binding',
      div('wrap',el('b','',item.key),statusName(item.status)),note(item.reason),
      item.covers?.length ? note('Ожидания · ' + item.covers.join(', ')) : null,
      page(item.scenarios,id => scenarioButton(id),5,'stack')),3)));
  } else if (['test','function','method','route','package'].includes(n.kind)) {
    aside.append(section('В модели',scan.bindings ? note('Нет прямой привязки к сценарию.') :
      button('link',() => switchLayer('scenarios'),'Как подключить сценарии',icon('arrow-right'))));
  }
  const baseOnly = delta?.before?.id === n.id && n.id !== delta?.after?.id;
  const meta = [['Владелец',n.owner || links.find(x => x.owner)?.owner || 'Не указан'],
    ['Профиль',n.profile || scan.profile], ['Ревизия',short(n.revision || (baseOnly ? scan.diff.base : scan.revision))]];
  if (n.kind === 'package') {
    meta.push(['Запрошено',n.requested || 'Неизвестно'],['Выбрано',n.resolved || n.version || 'Неизвестно'],
      ['Зависимость',n.direct == null ? 'Неизвестно' : n.direct ? 'Прямая' : 'Транзитивная']);
  }
  for (const key of ['ecosystem','scope','evidence','testOnly','profiles','service','module','group','marker','extras',
    'version','declarations','origin','packageType','classifier','scalaBinary','artifactDigest','purl','status','dialect',
    'table','unique','contractType','format','language','handler','environment','contact','published','stale']) {
    if (key === 'version' && n.kind === 'package') continue;
    meta.push([fieldNames[key], typeof n[key] === 'string' ? statusName(n[key]) : n[key]]);
  }
  aside.append(section('Свойства',facts(meta)));
  if (n.history?.length) aside.append(section('История',page(n.history,r => note(r.name + ' · ' + address(r)),6)));
  if (impacts.has(n.id)) aside.append(section('Возможное влияние',impactPaths(impacts.get(n.id))));
  aside.append(section('Источник',el('code','',n.id),
    n.signature && details('Отпечаток сигнатуры',el('code','',n.signature))));
  aside.append(section('Наблюдения',reportLink()));
}
function reportLink() {
  const r = scan.report;
  const target = r?.target ? ' · цель ' + short(r.target) : '';
  const hint = r ? 'Отчёт · ' + (short(r.revision) || 'нет ревизии') + target : 'Нет сведений о поставке';
  return button('link',() => switchLayer('report'),icon('truck'),hint,icon('arrow-right'));
}
function summaryPanel(aside) {
  const meter = svg('svg',{class:'meter',viewBox:'0 0 1000 7',preserveAspectRatio:'none','aria-hidden':'true'});
  const stats = div('stats');
  let offset = 0;
  for (const [k,items] of [...byKind].sort((a,b) => b[1].length - a[1].length).slice(0,8)) {
    const [title,name,tone] = kind({kind:k});
    const width = items.length * 1000 / scan.nodes.length;
    meter.append(svg('rect',{x:offset,y:0,width,height:7,class:tone || 'quiet'}));
    offset += width;
    stats.append(button('item legend',() => go({...defaults,zoom:k === 'file' ? '1' : '2',kind:k}),
      span(tone,icon(name)),title,count(items.length)));
  }
  aside.append(section('Состав снимка',el('h2','',objectsLabel(scan.nodes.length)),meter,stats));
  const connections = div('stack', facts([['Файлов',files.length],['Связей',scan.edges.length],
    ['Профиль',scan.profile],['Ревизия',short(scan.revision)]]));
  if (scan.mode === 'commit') connections.append(note('Правки вне коммита не учтены.'));
  if (scan.partial) connections.append(button('link gold',() => switchLayer('issues'),
    icon('circle-alert'),'Что пропущено',icon('arrow-right')));
  aside.append(section('Область анализа', connections));
  aside.append(section('Проверка',div('stack',
    button('link',() => switchLayer('scenarios'),icon('workflow'),scan.bindings ? 'Сценарии · ' + cases.size : 'Подключить модель'),
    reportLink())));
}

function sourceButton(n, side = 'head', title = 'Исходник') {
  const change = changes.get(n.id);
  if (change && change.before?.id === n.id && n.id !== change.after?.id) side = 'base';
  const btn = button('action',() => openSource(n,side), icon('file-code-2'), title);
  btn.dataset.source = side;
  return btn;
}
async function openSource(n, side) {
  const modal = $('source');
  const revision = side === 'base' ? scan.diff?.base : scan.revision;
  const panel = div('code-view',note('Загрузка…'));
  const close = tool('x','Закрыть исходник',() => modal.close());
  modal.replaceChildren(div('between',el('code','',address(n)),span('muted',short(revision)),close),panel);
  modal.showModal();
  try {
    const response = await fetch('/source?' + new URLSearchParams({id:n.id, side}));
    if (!response.ok) throw Error();
    const data = await response.json();
    if (data.path !== n.path) throw Error();
    const lines = data.text.replace(/\r?\n$/,'').split(/\r?\n/);
    const start = Math.max(0, Math.min(n.line - 4, lines.length - 1));
    const show = index => {
      const code = el('pre');
      const end = Math.min(index + 300, lines.length);
      for (let i=index; i<end; i++) code.append(span(i+1 >= n.line && i+1 <= n.end ? 'marked' : '',
        el('i','',i+1), lines[i] + '\n'));
      panel.replaceChildren(code);
      panel.scrollTop = panel.scrollLeft = 0;
      modal.querySelector('.pager')?.remove();
      modal.append(div('pager',tool('chevron-left','Строки выше',index && (() => show(Math.max(0,index-300)))),
        span('muted',`${index+1}–${end} из ${lines.length}`),
        tool('chevron-right','Строки ниже',end < lines.length && (() => show(end)))));
    };
    if (panel.isConnected) show(start);
  } catch {
    panel.replaceChildren(empty('file-code-2','Исходник недоступен',
      'Для просмотра откройте локальный репозиторий с нужной ревизией. Сохранённый снимок содержит только адреса.'));
  }
}
function diagnostic(d) {
  return div('diagnostic', div('wrap',label('circle-alert',statusName(d.code),'gold'),
    d.side && span('muted', statusName(d.side)),el('code','',d.path)),note(d.reason));
}
function diagnostics() {
  const issues = scan.diff?.issues || scan.issues;
  return div('stack',facts([['Текущая версия',scan.revision],['Основа',scan.diff?.base],['Профиль',scan.profile],
    ['Режим',lookup({commit:'Коммит Git',index:'Индекс Git',worktree:'Рабочая копия',catalog:'Каталог'},scan.mode)],
    ['Корни',scan.roots],['Исключения',scan.excluded],['Вне анализа',scan.otherFiles],['Схема',scan.schema],
    ['Анализатор',scan.analyzer]]),
    scan.mode === 'commit' && note('Правки вне коммита не учтены.'),
    el('h3','section-title','Сообщения · ' + issues.length),page(issues,diagnostic));
}
function render() {
  const canvas = $('canvas'), n = nodes.get(state.node), layer = state.layer, z = +state.zoom;
  shell();
  let title = layers[layer][0], info = '', content;
  const overviewMode = layer === 'overview' && !state.q;
  if (state.q) {
    const [total, results] = searchResults();
    title = 'Поиск по снимку';
    info = 'Найдено · ' + total;
    content = results;
  } else if (overviewMode && z === 0) {
    title = 'Карта проекта';
    info = [number(files.length,['файл','файла','файлов']),objectsLabel(scan.nodes.length),number(scan.edges.length,['связь','связи','связей'])].join('  ·  ');
    content = overview();
  } else if (overviewMode && z === 3 && n) {
    title = n.name;
    info = address(n) || kind(n)[0];
    content = graph(n);
  } else if (overviewMode || layers[layer][2]) {
    title = overviewMode ? state.path || state.folder || levels[z] : title;
    info = layer === 'tests' ? 'Определения в коде. Сведения о запуске — в поставке.' : '';
    content = nodeList();
  } else if (layer === 'issues') {
    content = diagnostics();
  } else if (layer === 'scenarios') {
    const scenario = cases.get(state.scenario);
    if (scenario) title = scenario.title;
    info = scenario?.id || scan.bindings?.summary || '';
    content = scenarioView(scenario);
  } else if (layer === 'changes' || layer === 'impact') {
    info = scan.diff ? short(scan.diff.base) + ' → ' + short(scan.revision) : '';
    content = comparison(layer);
  } else {
    title = scan.report?.command === 'plan' ? 'План · ' + (scan.report.title || scan.report.project) : 'Поставка';
    info = scan.report ? ['Отчёт',scan.report.project,short(scan.report.revision)].filter(Boolean).join(' · ') : '';
    content = releaseView();
  }
  const heading = div('grow',el('h1','',title),info && note(info));
  const tools = div('row');
  if (z !== 3 && (state.q || overviewMode || layers[layer][2] || ['changes','impact'].includes(layer))) {
    const total = filters.filter(f => state[f]).length;
    tools.append(button(total ? 'active action' : 'action',filterDialog,icon('sliders-horizontal'),
      span('wide','Фильтры'),total || null));
  }
  if (state.scenario && layer === 'scenarios') tools.append(button('action',()=>switchLayer('scenarios'),icon('list'),'Все'));
  if (z === 3 && n && n.path && n.kind !== 'file' && byPath.has(n.path)) {
    tools.append(button('action',() => zoomTo(2),icon('files'),span('wide','К файлу')));
  }
  $('heading').replaceChildren(heading,tools);
  $('zoom').replaceChildren();
  if (!state.q && (overviewMode || layers[layer][2])) $('zoom').append(zoomBar());
  canvas.replaceChildren(content);
  canvas.scrollTop = 0;
  inspector(n);
  $('inspect').scrollTop = 0;
  document.title = `${title} · ${scan.repo} · Atlas`;
  wires();
}
function start(data) {
  prepare(data);
  readState();
  $('veil').onclick = closePanels;
  document.querySelector('.brand').append(tool('panel-left-close','Свернуть слои',() => launchPanel('rail')));
  $('find').prepend(icon('search'));
  $('search').oninput = e => go({layer:'overview', zoom:'0', path:'', folder:'', q:e.target.value}, !!state.q);
  $('search').onkeydown = e => {
    if (e.key === 'Enter' && !e.isComposing) {
      e.preventDefault();
      $('canvas').querySelector('button')?.click();
      if (!document.querySelector('dialog[open]')) $('canvas').focus();
    }
  };
  window.addEventListener('keydown',e => {
    if (document.querySelector('dialog[open]')) return;
    if (e.key === 'Escape') {
      if (document.body.classList.contains('show-info') || document.body.classList.contains('show-rail')) closePanels();
      else if (state.q) go({q:''});
      else $('search').blur();
      return;
    }
    if (e.target === $('search') && !e.altKey) return;
    if (e.key === '/' || ((e.metaKey || e.ctrlKey) && e.key === 'k')) {
      closePanels();
      $('search').focus();
      $('search').select();
    } else if (e.altKey && e.key === 'ArrowLeft') travel(back,ahead);
    else if (e.altKey && e.key === 'ArrowRight') travel(ahead,back);
    else if (!e.metaKey && !e.ctrlKey && $('zoom').childElementCount && ['-','+','='].includes(e.key)) {
      zoomTo(Math.max(0,Math.min(3,Number(state.zoom) + (e.key === '-' ? -1 : 1))));
    } else return;
    e.preventDefault();
  });
  window.addEventListener('hashchange',()=> { readState(); render(); });
  window.addEventListener('resize',closePanels);
  new ResizeObserver(wires).observe($('canvas'));
  document.fonts.ready.then(wires);
  render();
}
fetch('/snapshot.json').then(r => r.json()).then(start).catch(err => {
  $('canvas').replaceChildren(empty('octagon-alert','Не удалось открыть карту',err.message));
});

// Review projections. Keep the two revisions separate, even when both contain
// a symbol with the same ID. An inferred impact is never a recorded test run.
function deltaInfo(change) {
  const panel = div('stack',div('wrap',badge(change.status),change.certainty && statusName(change.certainty)));
  const fields = change.fields.map(f => lookup(fieldNames,f));
  if (fields.length) panel.append(note(fields.join(' · ')));
  for (const [side,n] of [['base',change.before],['head',change.after]]) {
    if (!n) continue;
    const hint = short(scan.diff[side]) + ' · ' + address(n);
    panel.append(sourceButton(n,side,hint));
  }
  if (change.candidates?.length) {
    panel.append(details('Возможные соответствия',page(change.candidates,id => jump(id),5,'stack')));
  }
  return panel;
}
function impactPaths(entry) {
  return page(entry.paths, path => div('trail',
    div('wrap',span('muted',statusName(path.side)),span('muted',statusName(path.certainty))),
    chain([...path.ids].reverse(),[...path.edges].reverse())),4);
}
function comparison(layer) {
  const impact = layer === 'impact';
  const data = impact ? scan.impact : scan.diff;
  if (!data) return empty('git-pull-request','Нужна вторая ревизия',
    'Укажите основу сравнения в локальном репозитории. Снимки будут собраны с одними настройками.',
    './atlas view --base HEAD~1');
  const root = div('stack');
  if (data.partial) root.append(label('circle-alert','Часть данных недоступна. Список может быть неполным.','gold'));
  if (!impact) {
    const filtered = data.changes.filter(x => selected(x.after || x.before));
    const show = entries => page(entries, d => div('review-entry',row(d.after || d.before),
      details('Адреса и поля',deltaInfo(d))), 20);
    const shifts = filtered.filter(d => d.status === 'relocated');
    root.append(note('Объектов · ' + filtered.length + '   Связей в сравнении · ' + data.edges.length));
    if (shifts.length) root.append(details('Сдвиги строк · ' + shifts.length,show(shifts)));
    const main = filtered.filter(d => d.status !== 'relocated');
    if (main.length) root.append(show(main));
    if (data.edges.length) root.append(details('Изменения связей · ' + data.edges.length,
      page(data.edges,e => div('wrap review-entry',badge(e.status),jump(e.source),relation(e),jump(e.target)),20)));
    return root;
  }
  if (data.truncated) root.append(label('circle-alert','Пути показаны частично. Глубина до ' + data.depth + ' шагов.','gold'));
  root.append(note('Технические связи помогают выбрать проверки. Остальные тесты тоже могут потребоваться.'));
  const matches = data.items.filter(item => selected(nodes.get(item.id) || item));
  if (!matches.length) root.append(note('Для выбранных условий потребителей в выдаче нет.'));
  const grouped = group(matches, item => item.degree + '-' + item.status);
  for (const entries of grouped.values()) {
    const {degree,status} = entries[0];
    const title = statusName(degree) + ' влияние · ' + statusName(status).toLowerCase() + ' · ' + entries.length;
    const section = details(title,page(entries, item => div('review-entry',row(nodes.get(item.id) || item),
      details('Пути влияния · ' + item.paths.length,impactPaths(item))),12));
    section.open = degree === 'direct' && status === 'existing';
    root.append(section);
  }
  const bindings = data.bindings || [];
  if (bindings.length) root.prepend(details('Затронутые привязки · ' + bindings.length,
    page(bindings,b => div('review-entry stack',div('wrap',jump(b.node),statusName(b.side),statusName(b.status)),
      b.scenario && (b.side !== 'base' && cases.has(b.scenario) ? scenarioButton(b.scenario) : note(b.title)),
      facts([['Шаг',b.step],['Владелец',b.owner],['Ожидания',b.expectations],['Тесты',b.tests],['Пробелы',b.gaps]])),10)));
  return root;
}
function requirementButton(id) {
  const rule = requirements.get(id);
  const title = rule?.title || id;
  function open() {
    const linked = [...cases.values()].filter(s => s.requirements.includes(id));
    showDialog(title,el('code','muted',id),note(rule?.text || 'Описание отсутствует'),
      el('h3','','Сценарии · ' + linked.length),page(linked,scenario => {
        const btn = scenarioButton(scenario.id);
        btn.addEventListener('click',() => $('settings').close());
        return btn;
      },8,'stack'));
  }
  const link = button('link',open,icon('layers'),title,icon('arrow-up-right'));
  link.title = 'Требование · ' + id;
  link.dataset.requirement = id;
  return link;
}
function scenarioView(scenario) {
  if (!scan.bindings) return empty('workflow','Подключите модель Atlas',
    'Укажите путь к модели, чтобы увидеть шаги, условия и ожидаемые результаты рядом с кодом.',
    './atlas view --model examples/atlas');
  if (!scenario) {
    const gaps = scan.bindings.gaps || [];
    const panel = div('');
    if (gaps.length) panel.append(details('Ожидания без подтверждённой проверки · ' + gaps.length,
      page(gaps,g => div('diagnostic',scenarioButton(g.scenario),note(g.title)),10)));
    panel.append(page([...cases.values()], s => {
      const covered = s.expectations.filter(e => !e.gap).length;
      const btn = scenarioButton(s.id);
      btn.className = 'item';
      btn.replaceChildren(span('red',icon('workflow')),div('grow',el('b','',s.title),div('muted',s.id)),
        span(covered < s.expectations.length ? 'gold' : 'green',covered + ' из ' + s.expectations.length),icon('chevron-right'));
      btn.title = 'Ожидания с привязками к тестам';
      return btn;
    },30,'list'));
    return panel;
  }
  const s = scenario, bindings = scan.bindings.items;
  const implementations = new Map(bindings.filter(i => i.role === 'implement').map(i => [i.key,i]));
  const steps = page(s.steps, (step,index) => {
    const ref = implementations.get('implement:' + step.transition);
    return div('step',span('number',index + 1),div('grow',el('b','',step.title),
      div('wrap',span('quiet',[step.from,step.to].filter(Boolean).join(' → ')),
        step.condition && span('gold',text(step.condition))),
      div('wrap',el('code','muted',step.transition),ref?.node ? jump(ref.node) : span('muted','Нет обработчика'),
        ref && span('muted',statusName(ref.status)))));
  },25);
  const checks = page(s.expectations, expectation => {
    const entry = div('check',div('wrap',el('b','',expectation.title),el('code','muted',expectation.id)));
    const links = div('wrap');
    if (expectation.gap) links.append(label('circle-alert','Нет подтверждённой проверки','gold'));
    for (const name of expectation.declaredTests || expectation.tests) {
      const item = tests.get(name);
      const active = item?.node && item.node === state.node;
      const title = (active ? 'Этот тест · ' : '') + name;
      const btn = item?.node ? nodeButton(nodes.get(item.node),'jump' + (active ? ' active' : ''),icon('flask-conical'),title)
        : el('code','',name);
      links.append(btn);
      if (!expectation.tests.includes(name)) links.append(span('gold',statusName(item?.status)));
    }
    entry.append(links);
    return entry;
  },30);
  const node = nodes.get(state.node);
  const covered = s.expectations.filter(e => !e.gap).length;
  const direct = s.directRequirements?.map(r => r.id) || s.requirements;
  const related = s.relatedRequirements || [];
  const intent = div('intent',
    div('wrap',span('muted','Прямые требования · ' + direct.length),
      direct.length ? page(direct,requirementButton,6,'wrap') : null),
    related.length ? details('Через общие шаги · ' + related.length, page(related,requirementButton,8,'wrap')) : null);
  return div('scenario',intent,facts([['Условие',s.given],['Владелец',s.owner],
    ['По модели',statusName(s.implementation)]]),
    el('h3','section-title','Путь по модели'),steps,
    el('h3','section-title',`Ожидания с тестами · ${covered} из ${s.expectations.length}`),
    note('Привязки в модели. Для проверки результата запуска откройте поставку.'),
    node?.kind === 'test' && note('В фокусе · ' + node.name),checks);
}
function releaseView() {
  const r = scan.report;
  if (!r) return empty('truck','Нет сведений о поставке',
    'Сформируйте отчёт командой release или plan и откройте его со снимком нужной ревизии.',
    './atlas view --report report.json');
  if (!(r.schema === 'atlas-plan/1' && r.command === 'plan' && Array.isArray(r.items) ||
        r.schema === 'atlas-release/1' && r.command === 'release' && Array.isArray(r.results))) return empty('circle-alert','Неизвестный отчёт',
    'Поддерживаются результаты команд release и plan.');
  const available = r.available == null ? 'Неизвестно' : r.available ? 'Включено' : 'Выключено';
  const panel = div('stack report');
  const matched = scan.revision === r.revision && (!r.profile || scan.profile === r.profile)
    && (!scan.bindings || scan.bindings.product === r.project)
    && (!r.modelDigest || !scan.bindings || r.modelDigest === scan.bindings.modelDigest);
  if (!matched) {
    panel.append(label('circle-alert','Отчёт не подтверждает текущий снимок. Проверьте проект, ревизию и профиль.','gold'));
  }
  const provenance = details('Основание отчёта',facts([['Версия формата',r.schema],
    ['Проект',r.project],['Основа',r.base],['Цель',r.target],['Ревизия',r.revision],['Источник',r.publisher],
    ['Цель согласована',r.decision ? r.decision === 'approve' : null],['Сборка совпала',r.releaseMatched],
    ['Модель совпала',r.modelMatched],['Отпечаток',r.fingerprint]]));
  panel.append(note(r.summary),provenance);
  if (matched) {
    const link = button('link',() => switchLayer('issues'),icon('git-branch'),'Снимок ' + short(r.revision),icon('arrow-right'));
    panel.append(link);
  }
  panel.append(facts([['Цель',r.target],
    ['Сборка',r.build],['Образ',r.artifact],['Среда',r.environment],['Аудитория',r.audience],
    ['Функция',r.feature],['Доступность',available],['Состояние',statusName(r.status)],['На дату',r.asOf]]));
  if (r.command === 'plan') {
    for (const [key,label] of [['unexpected','Зависимости вне плана'],['conflicts','Конфликты']]) {
      if (r[key]?.length) panel.append(el('h3','gold',label),page(r[key],item => el('code','',item),10,'stack'));
    }
    for (const [key,title] of [['intended','Основа → цель'],['actual','Основа → снимок'],['deviations','Отклонения от цели']]) {
      const d = r[key];
      if (d) panel.append(details(title,facts([['Добавлено',d.added],['Изменено',d.changed],
        ['Удалено',d.removed],['Новые зависимости',d.dependenciesAdded],['Удалённые зависимости',d.dependenciesRemoved]])));
    }
    panel.append(el('h3','section-title','Ожидания'),page(r.items,item => div('review-entry stack',
      div('wrap',badge(item.status),el('b','',item.title)),
      facts([['Сценарий',item.scenario],['Ожидание',item.expectation],['По модели',statusName(item.implementation)],
        ['Тесты',item.tests?.length ? item.tests : 'Нет привязки'],['Не найдены',item.missingTests],['Результат',statusName(item.result)],
        ['Совпадает с целью',item.samePromise],['Доступность',available]])),12));
  } else {
    panel.append(page(r.issues || [],note),el('h3','section-title','Наблюдения'),
      facts([['Запуск',r.run],['Среда запуска',r.testEnvironment],['Дата',r.testedAt],['Область',lookup({deployment:'Развёртывание',build:'Сборка'},r.testScope)]]),
      r.results.length ? page(r.results,test => div('review-entry',div('wrap',badge(test.status),
        el('b','',test.test)),note(text(test.checks))),20) : note('Нет результатов проверок по этой сборке.'));
    for (const [key,title] of [['deployments','Развёртывания'],['observations','История запусков'],['migrations','Миграции']]) {
      if (r[key]?.length) panel.append(details(title + ' · ' + r[key].length,
        page([...r[key]].reverse(),ev => div('review-entry',facts([['ID',ev.id],['Дата',ev.created],['Среда',ev.environment],
          ['Сборка',ev.build],['Образ',ev.artifact],['Включено',ev.enabled],['Состояние',statusName(ev.status)]])),10)));
    }
  }
  return panel;
}

// Aggregate only cross-directory edges. Each label opens the actual evidence.
// Lay out short acyclic chains by depth. Dense or cyclic data uses a row per pair.
function folderMap() {
  const edges = new Map(), fileCounts = new Map();
  const folder = n => directory(n.path || '') || '.';
  for (const n of files) fileCounts.set(folder(n),(fileCounts.get(folder(n)) || 0) + 1);
  for (const e of scan.edges) {
    const source = nodes.get(e.source), target = nodes.get(e.target);
    if (!source?.path || !target?.path || folder(source) === folder(target)) continue;
    const a = folder(source), b = folder(target);
    if (!fileCounts.has(a) || !fileCounts.has(b)) continue;
    const key = JSON.stringify([a,b]);
    if (!edges.has(key)) edges.set(key,{a,b,items:[]});
    edges.get(key).items.push(e);
  }
  if (!edges.size) return null;
  const name = key => key === '.' ? 'В корне' : key;
  const ranked = [...edges.values()].sort((a,b) => b.items.length - a.items.length);
  const links = ranked.slice(0,4);
  function open(pair) {
    const byType = [...group(pair.items,relation)];
    $('settings').classList.add('evidence');
    showDialog(name(pair.a) + ' → ' + name(pair.b), div('wrap',byType.map(([type,items]) =>
      span('label quiet',type + ' · ' + items.length))),
      page(pair.items,edge => {
        const a = nodes.get(edge.source), b = nodes.get(edge.target);
        const title = n => button('link',() => {
          $('settings').close();
          focusNode(n.id);
        },n.name);
        return div('review-entry',div('wrap', title(a),span('muted',relation(edge)),title(b)),
          note([edge.line ? a.path + ':' + edge.line : address(a),address(b)].join(' → ')));
      },10));
    $('settings').onclose = () => $('settings').classList.remove('evidence');
  }
  function card(key) {
    const target = button('directory',() => go({...defaults,folder:key,zoom:'1'}),
      div('row',icon(key === '.' ? 'boxes' : 'files'),el('b','ellipsis',name(key))),
      span('muted','Файлов · ' + fileCounts.get(key)));
    target.title = name(key);
    target.dataset.directory = key;
    return target;
  }
  function pairRow(link) {
    return div('pair',card(link.a),button('link',() => open(link),link.items.length,icon('arrow-right')),card(link.b));
  }
  const diagram = div('diagram');
  const levels = new Map(links.flatMap(link => [[link.a,0],[link.b,0]]));
  for (let i=0;i<levels.size;i++) {
    for (const {a,b} of links) levels.set(a,Math.max(levels.get(b)+1,levels.get(a)));
  }
  const columns = group([...levels.keys()],key => levels.get(key));
  const draw = levels.size <= 6 && Math.max(...levels.values()) <= 2 &&
    [...columns.values()].every(group => group.length <= 3) &&
    links.every(({a,b}) => levels.get(a) === levels.get(b)+1);
  if (draw) {
    for (let i=columns.size-1;i>=0;i--) diagram.append(div('cluster',columns.get(i).map(card)));
    const arrows = svg('svg',{'aria-label':'Число связей между каталогами'});
    diagram.append(arrows);
    diagram.reflow = () => {
      const area = diagram.getBoundingClientRect();
      if (!area.width) return;
      const cards = new Map([...diagram.querySelectorAll('button')].map(btn => [btn.dataset.directory,btn.getBoundingClientRect()]));
      arrows.replaceChildren();
      for (const pair of links) {
        const a = cards.get(pair.a), b = cards.get(pair.b);
        const x = a.right-area.left, y = a.top+a.height/2-area.top;
        const end = b.left-area.left, bottom = b.top+b.height/2-area.top;
        const mx = (x+end)/2, my = (y+bottom)/2;
        const link = svg('g',{role:'button',tabindex:'0','aria-label':name(pair.a) + ' → ' + name(pair.b) + ' · ' + pair.items.length});
        const line = svg('path',{d:`M${x},${y} C${mx},${y} ${mx},${bottom} ${end},${bottom}`});
        const direction = svg('path',{d:`M${end-5},${bottom-3} l5,3 -5,3`});
        const tag = svg('rect',{x:mx-21,y:my-11,rx:7,width:42,height:22});
        const title = svg('text',{x:mx,y:my+4,'text-anchor':'middle'});
        title.textContent = pair.items.length;
        link.append(line,direction,tag,title);
        link.onclick = () => open(pair);
        link.onkeydown = e => {
          if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(pair); }
        };
        arrows.append(link);
      }
    };
  }
  const panel = div('directory-map',div('between section-title',el('h3','','Связи каталогов'),
    span('muted','Число связей · нажмите для разбора')),draw && diagram,div(draw ? 'pairs fallback' : 'pairs',links.map(pairRow)));
  if (ranked.length > links.length) panel.append(details('Другие связи · ' + (ranked.length-links.length),
    page(ranked.slice(links.length),pairRow,8,'pairs')));
  return panel;
}
