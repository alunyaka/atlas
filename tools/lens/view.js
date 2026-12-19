// The CLI owns its whole document. In a workspace, contain every control,
// selection, keyboard shortcut and source capability in this one instance.
export function mountLens(host, snapshot, options = {}) {
const embedded = host !== document;
const root = embedded ? host.attachShadow({mode:'open'}) : document;
const body = embedded ? document.createElement('div') : document.body;
const cleanup = new AbortController();
const {signal} = cleanup;
const {t = value => value, locale = 'ru', source, canRead, navigate, modelLink} = options;
let fragment = embedded ? options.fragment || '' : location.hash.slice(1);

// Snapshot values are text, including symbol names, SQL identifiers and source code.
// The only markup in the viewer is the shell and the built-in Atlas icon sprite.
const $ = id => root.getElementById(id);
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
const count = x => span('count', x.toLocaleString(locale));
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
    dl.append(el('dt', '', key), el('dd', '', typeof val === 'boolean' ? (val ? t('Да') : t('Нет')) : text(val)));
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
let offsets = [], pageSlot = 0;
function page(items, draw, size = 40, cls = '') {
  const root = div('');
  const slot = pageSlot++;
  function show(start) {
    offsets[slot] = start;
    const list = div(cls, items.slice(start, start + size).map((item,i) => draw(item, start + i)));
    root.replaceChildren(list);
    if (items.length <= size) return;
    root.append(div('pager', tool('chevron-left', t('Предыдущая страница'), start && (() => flip(start - size))),
      span('muted', `${start + 1}–${Math.min(start + size, items.length)}${t(' из ')}${items.length}`),
      tool('chevron-right', t('Следующая страница'), start + size < items.length && (() => flip(start + size)))));
  }
  function flip(start) {
    show(start);
    root.scrollIntoView({block: 'nearest'});
    root.querySelector('button:not(:disabled), summary')?.focus();
    if (root.closest('#canvas')) wires();
  }
  show(offsets[slot] < items.length ? offsets[slot] : 0);
  return root;
}

const kinds = {
  project: [t('Проект'), 'boxes'], service: [t('Сервис'), 'server', 'blue'], file: [t('Файл'), 'file-code-2'],
  module: [t('Модуль'), 'box', 'blue'], route: [t('Маршрут'), 'route', 'red'],
  contract: [t('Контракт'), 'link-2', 'red'], class: [t('Класс'), 'box', 'violet'],
  method: [t('Метод'), 'square-code', 'violet'], function: [t('Функция'), 'code-xml', 'violet'],
  test: [t('Тест'), 'flask-conical', 'green'], table: [t('Таблица'), 'database', 'blue'],
  column: [t('Колонка'), 'rows-3', 'blue'], index: [t('Индекс'), 'list', 'blue'],
  migration: [t('Миграция'), 'git-branch', 'blue'], database: [t('База данных'), 'database', 'blue'],
  package: [t('Пакет'), 'package', 'gold'], constraint: [t('Ограничение'), 'sliders-horizontal', 'gold'],
  manifest: [t('Манифест'), 'files', 'gold'], image: [t('Стадия сборки'), 'boxes', 'gold'],
  technology: [t('Технология'), 'layers', 'gold'], scenario: [t('Сценарий'), 'workflow', 'red'],
};
const relations = {
  calls: t('вызывает'), declares: t('объявляет'), contains: t('содержит'), imports: t('импортирует'),
  installs: t('устанавливает из'), reads: t('читает'), writes: t('пишет в'), verifies: t('проверяет'),
  depends: t('зависит от'), copies: t('копирует из'), inherits: t('наследует'), launches: t('запускает'),
  pins: t('фиксирует'), resolves: t('разрешается в'), includes: t('включает'), constrains: t('ограничивает'),
  maps: t('сопоставлен с'), creates: t('создаёт'), drops: t('удаляет'), renames: t('переименовывает'),
  changes: t('меняет'), implements: t('реализует'), routes: t('ведёт к'), handles: t('обрабатывает'),
  uses: t('использует'), observes: t('наблюдает'), consumes: t('зависит от'), dispatches: t('передаёт в'),
};
const states = {
  changed: t('Изменено'), existing: t('Уже существовало'), added: t('Добавлено'), removed: t('Удалено'),
  moved: t('Перенос'), relocated: t('Сдвиг строк'), matched: t('Найдено'), missing: t('Нет реализации'),
  review: t('На проверку'), planned: t('В плане'), accepted: t('Принято'), rejected: t('Отклонено'),
  deferred: t('Отложено'), unknown: t('Неизвестно'), done: t('Реализовано'), partial: t('Частично'),
  passed: t('Пройдено'), failed: t('Ошибка'), skipped: t('Пропущено'), met: t('Выполнено'),
  pending: t('Ожидает'), deployed: t('Развёрнуто'), disabled: t('Выключено'), mismatch: t('Расхождение'),
  candidate: t('Предположение'), observed: t('Наблюдение'), path: t('Путь'), explicit: t('Явная связь'),
  declaration: t('Объявление'), lock: t('Lock-файл'), graph: t('Граф зависимостей'), sbom: 'SBOM',
  info: t('Сведения'), unsupported: t('Не поддерживается'), excluded: t('Исключено'), error: t('Ошибка'),
  base: t('Основа'), head: t('Текущая версия'), both: t('Обе версии'), direct: t('Прямое'), indirect: t('Косвенное'),
};
const statusName = value => lookup(states, value);
const kind = n => Object.hasOwn(kinds, n.kind) ? kinds[n.kind] : [n.kind, 'box', 'quiet'];
const glyph = n => span(kind(n)[2], icon(kind(n)[1]));
const address = n => n.path ? n.path + (n.line ? ':' + n.line + (n.end > n.line ? '–' + n.end : '') : '') : '';
const filename = path => path.split('/').pop();
const parentPath = path => path.slice(0, Math.max(0, path.lastIndexOf('/')));
const candidate = e => [e.confidence, e.certainty].some(c => c && !['confirmed','explicit'].includes(c));
const relation = e => lookup(relations, e.kind) + (candidate(e) ? t(' · предположение') : '');
function badge(status) {
  const [name, cls] = {
    added: ['plus', 'green'], removed: ['minus', 'red'], moved: ['arrow-right', 'blue'],
    changed: ['circle-dot', 'gold'], relocated: ['move', 'quiet'], impact: ['git-fork', 'violet'],
    passed: ['circle-check','green'], failed: ['circle-alert','red'], met: ['check-check','green'],
  }[status] || ['circle-dashed', 'gold'];
  return label(name, status === 'impact' ? t('Возможное влияние') : statusName(status), cls);
}

const layers = {
  overview: [t('Обзор'), 'map'],
  code: [t('Код'), 'code-xml', ['module', 'class', 'function', 'method']],
  routes: [t('API и маршруты'), 'route', ['route', 'contract']],
  packages: [t('Пакеты и сборки'), 'package', ['package', 'manifest', 'image', 'constraint', 'technology']],
  data: [t('Данные'), 'database', ['table', 'migration', 'index', 'column', 'database']],
  tests: [t('Тесты'), 'flask-conical', ['test']],
  scenarios: [t('Сценарии'), 'workflow'],
  changes: [t('Изменения'), 'git-pull-request'],
  impact: [t('Влияние'), 'git-fork'],
  report: [t('Поставка'), 'truck'],
  issues: [t('Диагностика'), 'circle-alert'],
};
const levels = [t('Обзор'), t('Файлы'), t('Символы'), t('Связи')];
let scan, nodes, forward, reverse, files, byPath, byKind, changes, impacts, bound, cases, tests, requirements;
const plural = new Intl.PluralRules(locale);
function number(n, forms) {
  const index = {one:0, few:1, many:2}[plural.select(n)] ?? 2;
  return n.toLocaleString(locale) + ' ' + forms[index];
}
const objectsLabel = n => number(n,[t('объект'),t('объекта'),t('объектов')]);
function splitSymbol(name) {
  // Prefer splitting on a qualified symbol boundary to breaking inside an identifier.
  return text(name).split(/(?<=[./_:])/).flatMap(word => [word,el('wbr')]);
}
function prepare(data) {
  if (data.schema !== 'atlas-scan/1') throw Error(t('Нужен снимок atlas-scan/1.'));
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
  indexFolders();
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

// Only indexed files can introduce a directory. Build the tree once per snapshot,
// and store each cross-branch edge just at the branches' lowest common parent.
let folders, fileByPath;
function indexFolders() {
  const branch = path => ({path, dirs: [], files: [], total: 0, objects: 0, links: new Map()});
  const top = branch('');
  folders = new Map([['', top]]);
  fileByPath = new Map();
  if (scan.mode === 'catalog') return;
  for (const file of files) {
    // Non-canonical paths from imported JSON stay searchable, outside this hierarchy.
    if (!file.path || file.path.split('/').some(part => !part || part === '.' || part === '..')) continue;
    fileByPath.set(file.path, file);
    let current = top;
    const count = byPath.get(file.path).length - 1;
    for (let i = file.path.indexOf('/'); i >= 0; i = file.path.indexOf('/', i + 1)) {
      const key = file.path.slice(0, i);
      if (!folders.has(key)) {
        const child = branch(key);
        current.dirs.push(child);
        folders.set(key, child);
      }
      current = folders.get(key);
      current.total++;
      current.objects += count;
    }
    current.files.push(file);
  }
  for (const dir of folders.values()) {
    dir.files.sort((a,b) => a.name.localeCompare(b.name));
    dir.dirs.sort((a,b) => b.total - a.total || a.path.localeCompare(b.path));
  }
  for (const edge of scan.edges) {
    const from = nodes.get(edge.source)?.path, to = nodes.get(edge.target)?.path;
    if (from === to || !fileByPath.has(from) || !fileByPath.has(to)) continue;
    let offset = 0;
    while (true) {
      const left = from.indexOf('/', offset), right = to.indexOf('/', offset);
      if (left < 0 && right < 0) break;
      const a = left < 0 ? '.' : from.slice(0, left);
      const b = right < 0 ? '.' : to.slice(0, right);
      if (a !== b) {
        const links = folders.get(offset ? from.slice(0, offset - 1) : '').links;
        const key = JSON.stringify([a,b]);
        if (!links.has(key)) links.set(key, {a, b, items: []});
        links.get(key).items.push(edge);
        break;
      }
      // Equal branches must both be folders, never the direct-files marker.
      if (left < 0 || right < 0) break;
      offset = left + 1;
    }
  }
}

const defaults = {layer: 'overview', zoom: '0', node: '', folder: '', direct: '', path: '', q: '',
  language: '', evidence: '', scope: '', service: '',
  scenario: '', kind: '', owner: '', ecosystem: '', profile: '', version: '', status: '', degree: ''};
const filters = ['kind', 'owner', 'profile', 'ecosystem', 'version', 'status', 'degree', 'service', 'language', 'scope', 'evidence'];
let state;
function readState() {
  const params = new URLSearchParams(fragment);
  state = {...defaults};
  for (const key of Object.keys(state)) state[key] = params.get(key) || defaults[key];
  if (!Object.hasOwn(layers, state.layer)) state.layer = 'overview';
  if (!nodes.has(state.node)) state.node = '';
  if (!cases.has(state.scenario)) state.scenario = '';
  // Only a test bound to this exact scenario can identify its own checks.
  // Discard unrelated selections from navigation history and pasted links.
  if (state.layer === 'scenarios' && state.scenario && state.node &&
      !bound.get(state.node)?.some(item => item.role === 'test' && item.scenarios.includes(state.scenario))) {
    state.node = '';
    params.delete('node');
    params.delete('path');
    fragment = String(params);
    if (embedded) navigate?.(fragment);
    else history.replaceState(null, '', '#' + fragment);
  }
  if (!/^[0123]$/.test(state.zoom) || (state.node && !params.has('zoom'))) state.zoom = state.node ? '3' : '0';
  if (!byPath.has(state.path)) state.path = '';
  if (state.layer === 'overview' && state.zoom === '3' && state.node) {
    const path = nodes.get(state.node).path;
    state.path = fileByPath.has(path) ? path : '';
  }
  if (fileByPath.has(state.path)) state.folder = parentPath(state.path);
  if (state.folder === '.' && state.zoom === '1') state.direct = '1';
  if (!folders.has(state.folder)) state.folder = '';
  if (state.zoom !== '1' || state.direct !== '1') state.direct = '';
}
// Keep the selection independent of the current projection. URL fragments stay local.
let back = [], ahead = [];
function position() {
  const canvas = $('canvas');
  return {hash: fragment, offsets: offsets.slice(), scroll: canvas.scrollTop, inspect: $('inspect').scrollTop,
    focus: [...canvas.querySelectorAll('button')].indexOf(root.activeElement),
    expanded: [...canvas.querySelectorAll('details')].map(d => d.open)};
}
function go(patch, replace = false) {
  const next = {...state, ...patch};
  const query = new URLSearchParams();
  for (const key of Object.keys(defaults)) if (next[key]) query.set(key, next[key]);
  const hash = String(query);
  if (hash === fragment) { closePanels(); return; }
  if (!replace) {
    back = [...back.slice(-99), position()];
    ahead = [];
  }
  openHash(hash);
}
function openHash(hash, saved) {
  fragment = hash;
  if (embedded) navigate?.(hash);
  else history.replaceState(null, '', hash ? '#' + hash : location.pathname);
  readState();
  closePanels();
  render(saved);
}
function travel(from, to) {
  if (!from.length) return;
  to.push(position());
  const saved = from.pop();
  openHash(saved.hash, saved);
}
function switchLayer(layer) {
  go({...defaults, layer, node: state.node, scenario: state.scenario, zoom: layers[layer][2] ? '2' : '0'});
}
function focusNode(id) {
  const n = nodes.get(id);
  if (n) go({...defaults, node: id, path: n.path, zoom: '3'});
}
function openFolder(folder) {
  go({...defaults, folder});
}
function openFile(file) {
  go({...defaults, node: file.id, path: file.path, zoom: '2'});
}
function ascend() {
  if (state.zoom === '3' && state.path) return zoomTo(2);
  if (state.path || state.zoom !== '0') return openFolder(state.folder);
  if (state.folder) openFolder(parentPath(state.folder));
}
function zoomTo(index) {
  if (index < 0) return ascend();
  if (state.layer === 'overview' && +state.zoom === index && !state.direct) return;
  if (!index) return openFolder(state.folder);
  const scope = state.layer === 'overview' ? state.folder : '';
  const path = index >= 2 ? state.path : '';
  const node = path || (state.layer !== 'overview' && index === 3) ? state.node : '';
  go({...defaults, ...Object.fromEntries(filters.map(key => [key, state[key]])),
    node, zoom: String(index), folder: scope, path});
}
function breadcrumbs() {
  const parts = [];
  if (state.zoom === '3' && fileByPath.has(state.path)) parts.push(state.path);
  let dir = state.zoom === '0' ? parentPath(state.folder) : state.folder;
  while (dir) {
    parts.push(dir);
    dir = parentPath(dir);
  }
  parts.push('');
  parts.reverse();
  function crumb(path, full = false) {
    const file = fileByPath.get(path);
    const btn = button('ellipsis', () => {
      if (full) $('settings').close();
      file ? openFile(file) : openFolder(path);
    }, (full ? path : filename(path)) || t('Проект'));
    btn.title = path || t('Проект');
    btn.dataset.crumb = path;
    return btn;
  }
  const nav = el('nav','crumbs');
  nav.setAttribute('aria-label', t('Путь'));
  parts.forEach((path,i) => {
    if (parts.length > 4 && i && i < parts.length - 2) {
      if (i === 1) nav.append(button('', () => showDialog(t('Путь'),
        div('stack', parts.map(p => crumb(p,true)))), '…'), icon('chevron-right'));
      return;
    }
    nav.append(crumb(path));
    if (i < parts.length - 1) nav.append(icon('chevron-right'));
  });
  return nav;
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
  if (side === 'rail' ? !embedded && matchMedia('(min-width:901px)').matches : matchMedia('(min-width:1101px)').matches) {
    body.classList.toggle(cls);
  } else {
    closePanels();
    body.classList.add('show-' + side);
    $('layer-picker')?.setAttribute('aria-expanded', String(side === 'rail'));
    const panel = side === 'rail' ? $('rail') : $('inspect');
    for (const el of root.querySelectorAll('header, main, .map, nav, aside')) el.inert = el !== panel;
    panel.querySelector('button')?.focus();
  }
}
function closePanels() {
  body.classList.remove('show-info','show-rail');
  $('layer-picker')?.setAttribute('aria-expanded','false');
  for (const el of root.querySelectorAll('header, main, .map, nav, aside')) el.inert = false;
}
function shell() {
  const previous = tool('chevron-left', t('Назад'), back.length && (() => travel(back, ahead)));
  const next = tool('chevron-right', t('Вперёд'), ahead.length && (() => travel(ahead, back)));
  const menu = tool('menu', t('Слои карты'), () => launchPanel('rail'));
  menu.classList.add('menu');
  const repo = button('repo', () => go(defaults), icon('boxes'), span('ellipsis', scan.repo));
  repo.title = scan.repo;
  const sha = button('rev', () => switchLayer('issues'), icon('git-branch'),
    el('code', 'ellipsis', scan.diff ? short(scan.diff.base) + ' → ' + short(scan.revision) : short(scan.revision)));
  sha.title = [scan.diff?.base, scan.revision].filter(Boolean).join(' → ');
  if (embedded) {
    const [title, name] = layers[state.layer];
    const choose = button('action', () => launchPanel('rail'), icon(name), span('ellipsis',title), icon('chevron-down'));
    choose.id = 'layer-picker';
    choose.title = t('Слои карты');
    choose.setAttribute('aria-controls','rail');
    choose.setAttribute('aria-expanded','false');
    $('history').replaceChildren(previous, next, choose);
  } else $('history').replaceChildren(menu, previous, next, repo, sha);
  const partial = scan.partial || scan.diff?.partial;
  const status = button('label ' + (partial ? 'gold' : 'quiet'), () => switchLayer('issues'),
    icon(partial ? 'circle-alert' : 'git-branch'), span('wide', partial ? t('Неполный снимок') : t('Снимок')));
  if (partial) status.classList.add('partial');
  status.title = partial ? t('Неполный снимок · Диагностика') : t('Сведения о снимке');
  if (embedded && !partial && scan.mode !== 'catalog') {
    status.querySelector('span').textContent = short(scan.revision);
    status.title = sha.title;
  }
  $('tools').replaceChildren(status, tool('panel-left', t('Сведения об объекте'), () => launchPanel('info')));
  $('search').value = state.q;
  const totals = {scenarios: cases.size, changes: scan.diff?.changes.length, impact: impacts.size,
    issues: scan.issues.length};
  $('layers').replaceChildren();
  for (const [key, [title, name, types]] of Object.entries(layers)) {
    if (embedded && !options.project && (
      (key === 'scenarios' && !scan.bindings) || (key === 'report' && !scan.report) ||
      (key === 'changes' && !scan.diff) || (key === 'impact' && !scan.impact))) continue;
    if (key === 'overview' || key === 'scenarios') $('layers').append(el('h3', '', key === 'overview' ? t('Проект') : t('Проверка')));
    const total = types ? types.reduce((a,t) => a + (byKind.get(t)?.length || 0), 0) : totals[key];
    const btn = button('', () => switchLayer(key), icon(name), span('grow', title), total ? count(total) : null);
    btn.dataset.layer = key;
    if (state.layer === key && !state.q) btn.setAttribute('aria-current', 'page');
    $('layers').append(btn);
  }
  const shortcuts = button('', () => { closePanels(); help(); }, icon('keyboard'), t('Клавиши'));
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
    hint = [n.ecosystem, t('запрос ') + (n.requested || t('неизвестен')), t('версия ') + (n.version || n.resolved || t('неизвестна')),
      n.scope, n.testOnly && t('только тесты'), n.service || n.module, n.owner, text(n.profiles), hint].filter(Boolean).join(' · ');
  }
  if (n.kind === 'manifest' && n.declarations != null) hint += t(' · Объявлений ') + n.declarations;
  if (n.kind === 'service') hint = [n.owner, n.profile, short(n.revision), n.stale && t('Устаревший снимок')].filter(Boolean).join(' · ');
  const info = div('grow', div('wrap', el('b','',n.name), ...tags, annotations(n)), hint && div('muted', hint));
  const result = nodeButton(n, 'item', glyph(n), info, span('kind',kind(n)[0]), icon('chevron-right'));
  if (n.id === state.node) result.classList.add('active');
  return result;
}
function list(items, draw = n => row(n)) {
  return items.length ? page(items, draw, 40, 'list') : div('empty', note(t('Объектов по этому запросу нет.')),
    button('action', () => go(defaults), t('К обзору')));
}
// The directory contains a permission-filtered page. Follow only its own
// edges, even when two services use the same path or the same package name.
function serviceMap(services) {
  function serviceRow(service) {
    const parent = (reverse.get(service.id) || []).find(edge => edge.kind === 'contains');
    const project = nodes.get(parent?.source);
    const edges = forward.get(service.id) || [];
    const linked = kind => edges.filter(e => e.kind === kind).map(e => nodes.get(e.target)).filter(Boolean);
    const packages = linked('declares');
    const sources = linked('contains');
    const meta = [service.owner, service.profile, service.revision && t('SHA сервиса') + ' ' + short(service.revision)].filter(Boolean).join(' · ');
    const title = div('service-title', project && nodeButton(project,'link',glyph(project),project.name),
      nodeButton(service,'service-id',glyph(service),service.name,icon('chevron-right')),
      span('muted',meta), service.stale && span('gold',t('Устаревший снимок')));
    const targets = div('service-targets');
    if (packages.length) targets.append(page(packages,pkg => nodeButton(pkg,'service-package',
      glyph(pkg),div('grow',el('b','',pkg.name),div('muted',
        [pkg.ecosystem,pkg.version || pkg.requested,statusName(pkg.evidence)].filter(Boolean).join(' · '))),
      icon('chevron-right')),4,'service-packages'));
    else targets.append(note(t('В этой выборке нет пакетов сервиса.')));
    const row = div('service-row',title, packages.length ? icon('arrow-right') : span(''),targets);
    if (sources.length) row.append(details(t('Файлы и тесты сервиса') + ' · ' + sources.length,
      page(sources,n => jump(n.id),8,'wrap')));
    return row;
  }
  const panel = div('service-map',el('h3','section-title',t('Сервисы и пакеты')),page(services,serviceRow,6));
  const contracts = scan.edges.filter(e => e.kind === 'consumes');
  if (contracts.length) panel.append(el('h3','section-title',t('Контракты')),page(contracts,e =>
    div('wrap',jump(e.source),span('muted',e.name,e.version ? ' · ' + e.version : ''),icon('arrow-right'),jump(e.target)),10));
  return panel;
}
const fileCount = value => number(value,[t('файл'),t('файла'),t('файлов')]);
const symbolCount = value => number(value,[t('символ'),t('символа'),t('символов')]);
const linkCount = value => number(value,[t('связь'),t('связи'),t('связей')]);
const totals = dir => fileCount(dir.total) + ' · ' + symbolCount(dir.objects);
function folderCard(dir) {
  const open = () => openFolder(dir.path);
  const title = button('folder-title', open, icon('files'),
    div('grow',div('ellipsis',filename(dir.path)),div('muted',totals(dir))), icon('chevron-right'));
  title.dataset.folder = dir.path;
  title.title = dir.path;
  const branch = div('branch');
  for (const child of dir.dirs.slice(0,3)) {
    const btn = button('file', () => openFolder(child.path),icon('files'),
      span('grow ellipsis',filename(child.path)),count(child.total));
    btn.title = child.path + ' · ' + totals(child);
    branch.append(btn);
  }
  for (const file of dir.files.slice(0,3 - branch.childElementCount)) {
    const btn = button('file', () => openFile(file),icon('file-code-2'),
      span('grow ellipsis',file.name),count(byPath.get(file.path).length - 1));
    btn.title = file.path + ' · ' + symbolCount(byPath.get(file.path).length - 1);
    if (changes.has(file.id)) btn.append(badge(changes.get(file.id).status));
    branch.append(btn);
  }
  const more = dir.dirs.length + dir.files.length - branch.childElementCount;
  return el('article','folder',title,branch,more > 0 && button('more',open,t('Ещё ') + more,icon('arrow-right')));
}
function fileRow(n) {
  const file = row(n, span('count',symbolCount(byPath.get(n.path).length - 1)));
  file.onclick = () => openFile(n);
  return file;
}
function overview() {
  if (scan.mode === 'catalog' && byKind.has('service')) return serviceMap(byKind.get('service'));
  const root = div('architecture',folderMap());
  const dir = folders.get(state.folder);
  if (!state.folder) {
    const services = scan.nodes.filter(n => ['service','project','database'].includes(n.kind));
    if (services.length) {
      root.append(el('h3', 'section-title', t('Проекты, сервисы и данные')), page(services, n => row(n), 6));
    }
  }
  if (dir.dirs.length) root.append(el('h3','section-title',t('Каталоги')),page(dir.dirs,folderCard,12,'folders'));
  if (dir.files.length) root.append(el('h3','section-title',t('Файлы') + ' · ' + dir.files.length),list(dir.files,fileRow));
  const tables = state.folder ? [] : byKind.get('table') || [];
  if (tables.length) root.append(el('h3','section-title',t('Таблицы · ') + tables.length),page(tables,n => jump(n.id),18,'wrap'));
  if (!root.childElementCount) {
    return scan.nodes.length ? list(scan.nodes) : empty('map',t('Снимок без объектов'),
      t('Проверьте корни проекта и причины пропусков в диагностике.'));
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
  if (state.direct) {
    const direct = folders.get(state.folder).files;
    return list(direct.filter(file => byPath.get(file.path).some(selected)),fileRow);
  }
  const source = state.path ? byPath.get(state.path) : kinds ? kinds.flatMap(k => byKind.get(k) || []) : scan.nodes;
  const items = source.filter(n => selected(n) &&
    (!state.folder || (fileByPath.has(n.path) && n.path.startsWith(state.folder + '/'))));
  if (state.zoom === '1') {
    const subset = new Set(items.map(n => n.path));
    return list(files.filter(n => subset.has(n.path)),fileRow);
  }
  if (state.zoom === '3') {
    return list(items.filter(n => forward.has(n.id) || reverse.has(n.id)), n =>
      row(n, span('count',linkCount((forward.get(n.id)?.length || 0) + (reverse.get(n.id)?.length || 0)))));
  }
  const symbols = items.filter(n => n.kind !== 'file');
  if (state.path) symbols.sort((a,b) => a.line - b.line);
  const panel = div('');
  if (state.path) {
    const file = fileByPath.get(state.path);
    if (file) {
      panel.append(div('wrap file-label', nodeButton(file,'link',icon('network'),t('Связи файла')), sourceButton(file)));
      if (byPath.get(file.path).length === 1) {
        panel.append(div('empty',el('code','',file.path),note(t('В снимке нет символов для этого файла.'))));
        return panel;
      }
    }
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
      n.profile,n.language,n.service,n.technology,n.scope,n.evidence,n.module,kind(n)[0]], () => fileByPath.get(n.path) === n ? fileRow(n) : row(n),
      (bound.get(n.id) || []).flatMap(x => [x.key,x.key.split(':').slice(1).join(':')]));
  }
  if (!filters.some(f => state[f])) {
    for (const dir of folders.values()) {
      if (dir.path) add(filename(dir.path), [dir.path], () =>
        result(button('',() => openFolder(dir.path)),{title:filename(dir.path),id:dir.path},t('Папка'),'files'), [dir.path]);
    }
    for (const requirement of requirements.values()) {
      add(requirement.id, [requirement.title,requirement.text],
        () => result(requirementButton(requirement.id),requirement,t('Требование'),'layers'),[requirement.title]);
    }
    for (const scenario of cases.values()) {
      const linked = scenario.requirements.map(id => requirements.get(id));
      add(scenario.id, [scenario.title,scenario.requirements,scenario.given,
        ...linked.flatMap(r => [r?.title, r?.text]), ...scenario.expectations.map(e => e.title)],
        () => result(scenarioButton(scenario.id,scenario.title),scenario,t('Сценарий'),'workflow'));
    }
    for (const issue of scan.issues) add(issue.path,[issue.reason], () => diagnostic(issue));
  }
  found.sort((a,b) => a.rank - b.rank);
  return [found.length, list(found, r => r.draw())];
}

function facet(key, title, values, names = statusName) {
  const select = el('select', '', el('option', '', t('Все')));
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
    facet('kind',t('Тип объекта'),all.map(n => n.kind), v => kind({kind:v})[0]),
    facet('owner',t('Владелец'),all.map(n => n.owner), text),
    facet('service',t('Сервис'),all.map(n => n.service), text),
    facet('language',t('Язык'),all.map(n => n.language), text),
    facet('scope',t('Область'),all.map(n => n.scope), text),
    facet('evidence',t('Основание'),all.map(n => n.evidence)),
    facet('profile',t('Профиль или цель'),all.flatMap(n => n.profiles || [n.profile || scan.profile]),text),
    facet('ecosystem',t('Экосистема'),all.map(n => n.ecosystem),text),
    facet('version',t('Версия или запрос'),all.flatMap(n => [n.requested,n.version,n.resolved]),text),
    facet('status',t('Изменение'),scan.diff?.changes.map(c => c.status) || []),
    facet('degree',t('Влияние'),[...impacts.values()].map(n => n.degree)));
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
  showDialog(t('Фильтры'), form, div('between',button('quiet', () => apply(true),t('Сбросить')),
    button('primary', () => apply(false),t('Применить'))));
}
function showDialog(title, ...children) {
  const modal = $('settings');
  modal.replaceChildren(div('between', el('h2','',title), tool('x',t('Закрыть'),() => modal.close())), ...children);
  modal.showModal();
}
function help() {
  showDialog(t('Работа с картой'), facts([[t('/ или Ctrl K'),t('Поиск во всём снимке')],['Enter',t('Открыть первый результат')],
    [t('− и +'),t('Переключить масштаб')],['Alt ↑',t('На уровень выше')],
    [t('Alt ← и Alt →'),t('Назад и вперёд')],['Esc',t('Закрыть панель или поиск')]]),
    note(t('Стрелки ведут от потребителя к зависимости, от целого к части. Выберите соседа на карте, чтобы раскрыть его связи.')),
    note(t('Слои меняют содержимое карты и сохраняют объект в правой панели. Скопируйте адрес вкладки, чтобы вернуться к нему в этом сеансе.')));
}
function zoomBar() {
  const z = Number(state.zoom);
  const stops = levels.map((title,i) => {
    const btn = button('',() => zoomTo(i),title);
    btn.dataset.zoom = String(i);
    btn.setAttribute('aria-pressed',String(z === i && state.layer === 'overview'));
    return btn;
  });
  return div('steps',tool('minus',t('Отдалить'), (z > 0 || state.folder) && (() => zoomTo(z - 1))),stops,
    tool('plus',t('Приблизить'), z < 3 && (() => zoomTo(z + 1))));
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
  col.append(div('side-title',incoming ? t('Входящие') : t('Исходящие'),count(items.length)));
  col.append(items.length ? page(items, edges => {
    const e = edges[0], n = nodes.get(incoming ? e.source : e.target);
    const lines = edges.map(edge => edge.line).filter(Boolean);
    const hint = relation(e) + (lines.length ? t(' · стр. ') + lines.slice(0,4).join(', ') +
      (lines.length > 4 ? '…' : '') : '');
    const btn = nodeButton(n, 'neighbor', div('wrap',label(kind(n)[1],kind(n)[0],kind(n)[2]),annotations(n)),
      el('b','',n.name),span('muted',address(n)),span('relation',hint));
    if (candidate(e)) btn.classList.add('candidate');
    return btn;
  },5,'stack') : note(t('В снимке не найдено')));
  return col;
}
function wires() {
  root.querySelector('.diagram')?.reflow();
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
    button('link phone',() => launchPanel('info'),t('Сведения'),icon('arrow-right')));
  focus.id = 'focus';
  const lines = svg('svg',{id:'wires','aria-hidden':'true'});
  const graph = div('',lines,side(neighbors(n,true),true),focus,side(neighbors(n,false),false));
  graph.id = 'graph';
  const root = div('explore', graph);
  const links = bound.get(n.id) || [];
  if (links.length) {
    const scenarios = new Set(links.flatMap(item => item.scenarios));
    root.append(el('h3','section-title',t('Сценарии модели')),page([...scenarios],id => scenarioButton(id),6,'stack'));
  }
  if (scan.mode !== 'catalog' && ['package','image','manifest'].includes(n.kind)) root.append(dependencyPaths(n));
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
  const panel = div('',el('h3','section-title',upstream ? t('Пути в сборки') : t('Пакеты по рецепту сборки')));
  if (!paths.length) panel.append(note(t('Явных путей до сборки в снимке нет.')));
  else panel.append(page(paths, path => chain(path),6));
  if (limited) panel.append(note(t('Пути показаны частично. Ограничены глубина и число результатов.')));
  panel.append(note(t('Рецепт сборки не подтверждает наличие пакета в работающем образе.')));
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
  status:t('Состояние'), version:t('Версия'), scope:t('Область'), evidence:t('Основание'), language:t('Язык'),
  declarations:t('Объявлений'), format:t('Формат'), group:t('Группа'), origin:t('Источник'), service:t('Сервис'),
  module:t('Модуль'), ecosystem:t('Экосистема'), profiles:t('Цели'), classifier:t('Классификатор'),
  testOnly:t('Только тесты'), artifactDigest:t('Хеш сборки'), marker:t('Условие'), packageType:t('Тип пакета'),
  extras:t('Опции'), scalaBinary:'Scala', dialect:t('Диалект'), table:t('Таблица'), unique:t('Уникальный'),
  contractType:t('Тип контракта'), environment:t('Среда'), contact:t('Контакт'), published:t('Публикация'),
  stale:t('Устарел'), method:t('Метод HTTP'), handler:t('Обработчик'), purl:'PURL',
  body:t('Тело'), signature:t('Сигнатура'), location:t('Строки'), path:t('Путь'), assertions:t('Утверждения'),
  digest:t('Содержимое'), requested:t('Запрошено'), resolved:t('Выбрано'),
};
function section(title, ...children) {
  return el('section','', el('h3','',title), ...children);
}
function inspector(n) {
  const aside = $('inspect');
  const close = tool('x',t('Закрыть сведения'), closePanels);
  aside.replaceChildren(div('between phone', t('Сведения'), close));
  if (!n && state.layer === 'scenarios' && cases.has(state.scenario)) {
    const scenario = cases.get(state.scenario);
    const steps = new Set(scenario.steps.map(step => step.transition));
    const bindings = scan.bindings.items.filter(item => item.node && (item.role === 'test'
      ? item.scenarios.includes(scenario.id) : steps.has(item.key.replace(/^implement:/,''))));
    aside.append(section(t('Сценарий'),el('code','muted',scenario.id),
      facts([[t('Владелец'),scenario.owner],[t('Шаги'),scenario.steps.length],[t('Ожидания'),scenario.expectations.length]])));
    if (bindings.length) aside.append(section(t('Привязки сценария'),page(bindings,item =>
      div('stack binding',jump(item.node),el('code','muted',item.key)),7)));
    return;
  }
  if (!n) return summaryPanel(aside);
  const delta = changes.get(n.id), links = bound.get(n.id) || [];
  const clear = tool('x',t('Снять выбор'),() => go({...defaults,layer:state.layer}));
  clear.classList.add('clear-selection');
  clear.append(span('phone',t('Снять выбор')));
  aside.append(el('section','stack',div('between',label(kind(n)[1],kind(n)[0],kind(n)[2]),clear),
    el('h2','',splitSymbol(n.name)),
    n.path && el('code','quiet',address(n)), annotations(n),
    div('wrap',n.path && sourceButton(n), state.zoom !== '3' && nodeButton(n,'link',icon('network'),t('Связи')))));
  if (delta) aside.append(section(t('Две версии'), deltaInfo(delta)));
  if (links.length) {
    aside.append(section(t('В модели'),page(links, item => div('stack binding',
      div('wrap',el('b','',item.key),statusName(item.status)),note(item.reason),
      item.covers?.length ? note(t('Ожидания · ') + item.covers.join(', ')) : null,
      page(item.scenarios,id => scenarioButton(id),5,'stack')),3)));
  } else if ((!embedded || scan.bindings) && scan.mode !== 'catalog' &&
      ['test','function','method','route','package'].includes(n.kind)) {
    aside.append(section(t('В модели'),scan.bindings ? note(t('Нет прямой привязки к сценарию.')) :
      button('link',() => switchLayer('scenarios'),t('Как подключить сценарии'),icon('arrow-right'))));
  }
  const baseOnly = delta?.before?.id === n.id && n.id !== delta?.after?.id;
  const meta = [[t('Владелец'),n.owner || links.find(x => x.owner)?.owner || t('Не указан')],
    [t('Профиль'),n.profile || scan.profile], [scan.mode === 'catalog' ?
      n.revision ? t('SHA сервиса') : t('ID выборки') : t('Ревизия'),
      short(n.revision || (baseOnly ? scan.diff.base : scan.revision))]];
  if (n.kind === 'package') {
    meta.push([t('Запрошено'),n.requested || t('Неизвестно')],[t('Выбрано'),n.resolved || n.version || t('Неизвестно')],
      [t('Зависимость'),n.direct == null ? t('Неизвестно') : n.direct ? t('Прямая') : t('Транзитивная')]);
  }
  for (const key of ['ecosystem','scope','evidence','testOnly','profiles','service','module','group','marker','extras',
    'version','declarations','origin','packageType','classifier','scalaBinary','artifactDigest','purl','status','dialect',
    'table','unique','contractType','format','language','handler','environment','contact','published','stale']) {
    if (key === 'version' && n.kind === 'package') continue;
    meta.push([fieldNames[key], typeof n[key] === 'string' ? statusName(n[key]) : n[key]]);
  }
  aside.append(section(t('Свойства'),facts(meta)));
  if (n.history?.length) aside.append(section(t('История'),page(n.history,r => note(r.name + ' · ' + address(r)),6)));
  if (impacts.has(n.id)) aside.append(section(t('Возможное влияние'),impactPaths(impacts.get(n.id))));
  aside.append(section(t('Источник'),el('code','',n.id),
    n.signature && details(t('Отпечаток сигнатуры'),el('code','',n.signature))));
  if (!embedded || options.project || scan.report) aside.append(section(t('Наблюдения'),reportLink()));
}
function reportLink() {
  const r = scan.report;
  const target = r?.target ? t(' · цель ') + short(r.target) : '';
  const hint = r ? t('Отчёт · ') + (short(r.revision) || t('нет ревизии')) + target : t('Нет сведений о поставке');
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
    const catalog = scan.mode === 'catalog';
    const label = k !== 'test' ? title : catalog ? t('Примеры тестов') : t('Тесты по имени');
    const row = button('item legend',() => go({...defaults,zoom:k === 'file' ? '1' : '2',kind:k}),
      span(tone,icon(name)),label,count(items.length));
    if (k === 'test') row.title = catalog ? t('В выборке до пяти примеров на сервис.') :
      t('Функции test_* и verify_* в доступном коде. Привязки в модели и результаты запусков учитываются отдельно.');
    stats.append(row);
  }
  aside.append(section(t('Состав снимка'),el('h2','',objectsLabel(scan.nodes.length)),meter,stats));
  const connections = div('stack', facts([[t('Файлов'),files.length],[t('Связей'),scan.edges.length],
    [t('Профиль'),scan.profile],[scan.mode === 'catalog' ? t('ID выборки') : t('Ревизия'),short(scan.revision)]]));
  if (embedded && !options.project && scan.mode !== 'catalog' && !scan.bindings && !scan.report) {
    connections.append(note(t('Показаны данные из снимка. Готовность и покрытие не оценивались.')));
  }
  if (options.project) connections.append(note(t('Только доступные файлы, указанные в реализации, компонентах и тестах.')));
  if (scan.mode === 'commit') connections.append(note(t('Правки вне коммита не учтены.')));
  if (scan.partial) connections.append(button('link gold',() => switchLayer('issues'),
    icon('circle-alert'),t('Что пропущено'),icon('arrow-right')));
  aside.append(section(t('Область анализа'), connections));
  if (embedded && !scan.bindings && !scan.report) return;
  aside.append(section(t('Проверка'),div('stack',
    (!embedded || scan.bindings) && button('link',() => switchLayer('scenarios'),
      icon('workflow'),scan.bindings ? t('Сценарии · ') + cases.size : t('Подключить модель')),
    (!embedded || options.project || scan.report) && reportLink())));
}

function sourceButton(n, side = 'head', title = t('Исходник')) {
  const change = changes.get(n.id);
  if (change && change.before?.id === n.id && n.id !== change.after?.id) side = 'base';
  if (!source || (canRead && !canRead(n,side))) return title === t('Исходник') ?
    span('muted',t('Исходник недоступен')) : el('code','muted',title);
  const btn = button('action',() => openSource(n,side), icon('file-code-2'), title);
  btn.dataset.source = side;
  return btn;
}
async function openSource(n, side) {
  const modal = $('source');
  const revision = side === 'base' ? scan.diff?.base : scan.revision;
  const panel = div('code-view',note(t('Загрузка…')));
  panel.tabIndex = 0;
  panel.setAttribute('aria-label',t('Исходник'));
  const close = tool('x',t('Закрыть исходник'),() => modal.close());
  modal.replaceChildren(div('between',el('code','',address(n)),span('muted',short(revision)),close),panel);
  modal.showModal();
  try {
    const data = await source(n,side);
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
      modal.querySelector('.scroll-hint')?.remove();
      if (panel.scrollWidth > panel.clientWidth) {
        modal.append(span('muted scroll-hint',icon('arrow-right'),t('Длинные строки можно прокрутить вправо')));
      }
      modal.append(div('pager',tool('chevron-left',t('Строки выше'),index && (() => show(Math.max(0,index-300)))),
        span('muted',`${index+1}–${end}${t(' из ')}${lines.length}`),
        tool('chevron-right',t('Строки ниже'),end < lines.length && (() => show(end)))));
    };
    if (panel.isConnected) show(start);
  } catch {
    panel.replaceChildren(empty('file-code-2',t('Исходник недоступен'),
      embedded ? t('Проверьте доступ к файлу и выбранную версию проекта.') :
        t('Для просмотра откройте локальный репозиторий с нужной ревизией. Сохранённый снимок содержит только адреса.')));
  }
}
function diagnostic(d) {
  return div('diagnostic', div('wrap',label('circle-alert',statusName(d.code),'gold'),
    d.side && span('muted', statusName(d.side)),el('code','',d.path)),note(d.reason));
}
function diagnostics() {
  const issues = scan.diff?.issues || scan.issues;
  return div('stack',facts([[scan.mode === 'catalog' ? t('ID выборки') : t('Текущая версия'),scan.revision],[t('Основа'),scan.diff?.base],[t('Профиль'),scan.profile],
    [t('Режим'),lookup({commit:t('Коммит Git'),index:t('Индекс Git'),worktree:t('Рабочая копия'),catalog:t('Каталог')},scan.mode)],
    [t('Корни'),scan.roots],[t('Исключения'),scan.excluded],[t('Вне анализа'),scan.otherFiles],[t('Схема'),scan.schema],
    [t('Анализатор'),scan.analyzer]]),
    scan.mode === 'commit' && note(t('Правки вне коммита не учтены.')),
    el('h3','section-title',t('Сообщения · ') + issues.length),page(issues,diagnostic));
}
function render(saved) {
  offsets = saved?.offsets.slice() || [];
  pageSlot = 0;
  const canvas = $('canvas'), n = nodes.get(state.node), layer = state.layer, z = +state.zoom;
  shell();
  let title = layers[layer][0], info = '', content;
  const overviewMode = layer === 'overview' && !state.q;
  if (state.q) {
    const [total, results] = searchResults();
    title = t('Поиск по снимку');
    info = t('Найдено · ') + total;
    content = results;
  } else if (overviewMode && z === 0) {
    title = scan.mode === 'catalog' ? t('Карта сервисов') : options.project ? t('Техническая карта') : t('Карта проекта');
    info = [fileCount(files.length),objectsLabel(scan.nodes.length),linkCount(scan.edges.length)].join('  ·  ');
    if (state.folder) {
      title = filename(state.folder);
      info = totals(folders.get(state.folder));
    }
    content = overview();
  } else if (overviewMode && z === 3 && n) {
    title = n.name;
    info = address(n) || kind(n)[0];
    content = graph(n);
  } else if (overviewMode || layers[layer][2]) {
    title = overviewMode ? filename(state.path) || levels[z] : title;
    info = layer === 'tests' ? t('Определения в коде. Сведения о запуске — в поставке.') : '';
    if (state.direct) info = fileCount(folders.get(state.folder).files.length) + ' · ' + t('Без подпапок');
    if (overviewMode && z === 3) info = t('Выберите объект');
    content = nodeList();
  } else if (layer === 'issues') {
    content = diagnostics();
  } else if (layer === 'scenarios') {
    const scenario = cases.get(state.scenario);
    if (scenario) title = scenario.title;
    info = scenario?.id || scan.bindings?.summary || '';
    if (options.project && scan.bindings?.testsAvailable === false && !scenario) info = '';
    content = scenarioView(scenario);
  } else if (layer === 'changes' || layer === 'impact') {
    info = scan.diff ? short(scan.diff.base) + ' → ' + short(scan.revision) : '';
    content = comparison(layer);
  } else {
    title = scan.report?.command === 'plan' ? t('План · ') + (scan.report.title || scan.report.project) : t('Поставка');
    info = scan.report ? [t('Отчёт'),scan.report.project,short(scan.report.revision)].filter(Boolean).join(' · ') : '';
    content = releaseView();
  }
  const heading = div('grow',el('h1','',title),info && note(info));
  if (overviewMode && (state.folder || z) && fileByPath.size) heading.prepend(breadcrumbs());
  const tools = div('row');
  if (z !== 3 && (state.q || overviewMode || layers[layer][2] || ['changes','impact'].includes(layer))) {
    const total = filters.filter(f => state[f]).length;
    tools.append(button(total ? 'active action' : 'action',filterDialog,icon('sliders-horizontal'),
      span('wide',t('Фильтры')),total || null));
  }
  if (state.scenario && layer === 'scenarios') tools.append(button('action',()=>switchLayer('scenarios'),icon('list'),t('Все')));
  if (z === 3 && n && n.path && n.kind !== 'file' && byPath.has(n.path)) {
    tools.append(button('action',() => zoomTo(2),icon('files'),span('wide',t('К файлу'))));
  }
  if (layer === 'scenarios' && cases.has(state.scenario) && modelLink) {
    tools.append(modelLink('scenario', state.scenario));
  }
  $('heading').replaceChildren(heading,tools);
  $('zoom').replaceChildren();
  if (!state.q && (overviewMode || layers[layer][2])) $('zoom').append(zoomBar());
  canvas.replaceChildren(content);
  inspector(n);
  if (saved) {
    canvas.querySelectorAll('details').forEach((d,i) => { d.open = saved.expanded[i] ?? d.open; });
    canvas.querySelectorAll('button')[saved.focus]?.focus({preventScroll:true});
  }
  canvas.scrollTop = saved?.scroll || 0;
  $('inspect').scrollTop = saved?.inspect || 0;
  if (!embedded) document.title = `${title} · ${scan.repo} · Atlas`;
  wires();
}
function start(data) {
  prepare(data);
  readState();
  $('veil').onclick = closePanels;
  if (!embedded) root.querySelector('.brand').append(tool('panel-left-close',t('Свернуть слои'),() => launchPanel('rail')));
  $('find').prepend(icon('search'));
  $('search').oninput = e => {
    if (!e.target.value && state.q && back.length) return travel(back,ahead);
    go({layer:'overview', zoom:'0', path:'', folder:'', q:e.target.value}, !!state.q);
  };
  $('search').onkeydown = e => {
    if (e.key === 'Enter' && !e.isComposing) {
      e.preventDefault();
      $('canvas').querySelector('button')?.click();
      if (!root.querySelector('dialog[open]')) $('canvas').focus();
    }
  };
  window.addEventListener('keydown',e => {
    const target = e.composedPath()[0];
    if (e.defaultPrevented || root.querySelector('dialog[open]') ||
        (embedded && (document.querySelector('dialog[open], body.drawer') ||
        (target !== $('search') && target.matches?.('input, select, textarea, [contenteditable]'))))) return;
    if (e.key === 'Escape') {
      if (body.classList.contains('show-info') || body.classList.contains('show-rail')) closePanels();
      else if (state.q) back.length ? travel(back,ahead) : go({q:''});
      else $('search').blur();
      return;
    }
    if (target === $('search') && !e.altKey) return;
    if (e.key === '/' || ((e.metaKey || e.ctrlKey) && e.key === 'k')) {
      closePanels();
      $('search').focus();
      $('search').select();
    } else if (e.altKey && e.key === 'ArrowLeft') travel(back,ahead);
    else if (e.altKey && e.key === 'ArrowRight') travel(ahead,back);
    else if (e.altKey && e.key === 'ArrowUp' && state.layer === 'overview' && !state.q) ascend();
    else if (!e.metaKey && !e.ctrlKey && $('zoom').childElementCount && ['-','+','='].includes(e.key)) {
      zoomTo(Math.max(-1,Math.min(3,Number(state.zoom) + (e.key === '-' ? -1 : 1))));
    } else return;
    e.preventDefault();
  }, {signal});
  if (!embedded) window.addEventListener('hashchange',()=> {
    fragment = location.hash.slice(1);
    readState();
    render();
  }, {signal});
  window.addEventListener('resize',closePanels,{signal});
  const observer = new ResizeObserver(wires);
  observer.observe($('canvas'));
  signal.addEventListener('abort', () => observer.disconnect());
  document.fonts.ready.then(() => { if (!signal.aborted) wires(); });
  render();
}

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
    panel.append(details(t('Возможные соответствия'),page(change.candidates,id => jump(id),5,'stack')));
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
  if (!data && options.project) return empty('git-pull-request',t('Нужна вторая ревизия'),
    t('Выберите версию в списке «Сравнить» над картой. Доступны версии из истории этой ветки.'));
  if (!data) return empty('git-pull-request',t('Нужна вторая ревизия'),
    t('Укажите основу сравнения в локальном репозитории. Снимки будут собраны с одними настройками.'),
    './atlas view --base HEAD~1');
  const root = div('stack');
  if (data.partial) root.append(label('circle-alert',t('Часть данных недоступна. Список может быть неполным.'),'gold'));
  if (!impact) {
    const filtered = data.changes.filter(x => selected(x.after || x.before));
    const show = entries => page(entries, d => div('review-entry',row(d.after || d.before),
      details(t('Адреса и поля'),deltaInfo(d))), 20);
    const shifts = filtered.filter(d => d.status === 'relocated');
    root.append(note(t('Объектов · ') + filtered.length + t('   Связей в сравнении · ') + data.edges.length));
    if (shifts.length) root.append(details(t('Сдвиги строк · ') + shifts.length,show(shifts)));
    const main = filtered.filter(d => d.status !== 'relocated');
    if (main.length) root.append(show(main));
    if (data.edges.length) root.append(details(t('Изменения связей · ') + data.edges.length,
      page(data.edges,e => div('wrap review-entry',badge(e.status),jump(e.source),relation(e),jump(e.target)),20)));
    return root;
  }
  if (data.truncated) root.append(label('circle-alert',t('Пути показаны частично. Глубина до ') + data.depth + t(' шагов.'),'gold'));
  root.append(note(t('Технические связи помогают выбрать проверки. Остальные тесты тоже могут потребоваться.')));
  const matches = data.items.filter(item => selected(nodes.get(item.id) || item));
  if (!matches.length) root.append(note(t('Для выбранных условий потребителей в выдаче нет.')));
  const grouped = group(matches, item => item.degree + '-' + item.status);
  for (const entries of grouped.values()) {
    const {degree,status} = entries[0];
    const title = statusName(degree) + t(' влияние · ') + statusName(status).toLowerCase() + ' · ' + entries.length;
    const section = details(title,page(entries, item => div('review-entry',row(nodes.get(item.id) || item),
      details(t('Пути влияния · ') + item.paths.length,impactPaths(item))),12));
    section.open = degree === 'direct' && status === 'existing';
    root.append(section);
  }
  const bindings = data.bindings || [];
  if (bindings.length) root.prepend(details(t('Затронутые привязки · ') + bindings.length,
    page(bindings,b => div('review-entry stack',div('wrap',jump(b.node),statusName(b.side),statusName(b.status)),
      b.scenario && (b.side !== 'base' && cases.has(b.scenario) ? scenarioButton(b.scenario) : note(b.title)),
      facts([[t('Шаг'),b.step],[t('Владелец'),b.owner],[t('Ожидания'),b.expectations],[t('Тесты'),b.tests],[t('Пробелы'),b.gaps]])),10)));
  return root;
}
function requirementButton(id) {
  const rule = requirements.get(id);
  const title = rule?.title || id;
  function open() {
    const linked = [...cases.values()].filter(s => s.requirements.includes(id));
    showDialog(title,el('code','muted',id),note(rule?.text || t('Описание отсутствует')),
      modelLink?.('requirement',id),
      el('h3','',t('Сценарии · ') + linked.length),page(linked,scenario => {
        const btn = scenarioButton(scenario.id);
        btn.addEventListener('click',() => $('settings').close());
        return btn;
      },8,'stack'));
  }
  const link = button('link',open,icon('layers'),title,icon('arrow-up-right'));
  link.title = t('Требование · ') + id;
  link.dataset.requirement = id;
  return link;
}
function scenarioView(scenario) {
  if (!scan.bindings) return empty('workflow',t('Подключите модель Atlas'),
    t('Укажите путь к модели, чтобы увидеть шаги, условия и ожидаемые результаты рядом с кодом.'),
    './atlas view --model examples/atlas');
  const restricted = scan.bindings.testsAvailable === false;
  const unavailable = t('Для этой области тесты недоступны');
  if (!scenario) {
    const gaps = scan.bindings.gaps || [];
    const panel = div('');
    if (restricted) panel.append(note(unavailable));
    else if (gaps.length) panel.append(details(t('Ожидания без подтверждённой проверки · ') + gaps.length,
      page(gaps,g => div('diagnostic',scenarioButton(g.scenario),note(g.title)),10)));
    panel.append(page([...cases.values()], s => {
      const covered = s.expectations.filter(e => !e.gap).length;
      const btn = scenarioButton(s.id);
      btn.className = 'item';
      btn.replaceChildren(span('red',icon('workflow')),div('grow',el('b','',s.title),div('muted',s.id)),
        restricted ? span('muted') : span(covered < s.expectations.length ? 'gold' : 'green',covered + t(' из ') + s.expectations.length),
        icon('chevron-right'));
      btn.title = restricted ? unavailable : t('Ожидания с привязками к тестам');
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
      div('wrap',el('code','muted',step.transition),ref?.node ? jump(ref.node) : span('muted',s.implementation === 'unknown' ? t('Реализация недоступна') : t('Нет обработчика')),
        ref && span('muted',statusName(ref.status)))));
  },25);
  const checks = page(s.expectations, expectation => {
    const entry = div('check',div('wrap',el('b','',expectation.title),el('code','muted',expectation.id)));
    if (restricted) return entry;
    const links = div('wrap');
    if (expectation.gap) links.append(label('circle-alert',t('Нет подтверждённой проверки'),'gold'));
    for (const name of expectation.declaredTests || expectation.tests) {
      const item = tests.get(name);
      const active = item?.node && item.node === state.node;
      const title = (active ? t('Этот тест · ') : '') + name;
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
    div('wrap',span('muted',t('Прямые требования · ') + direct.length),
      direct.length ? page(direct,requirementButton,6,'wrap') : null),
    related.length ? details(t('Через общие шаги · ') + related.length, page(related,requirementButton,8,'wrap')) : null);
  return div('scenario',intent,facts([[t('Условие'),s.given],[t('Владелец'),s.owner],
    [t('По модели'),statusName(s.implementation)]]),
    el('h3','section-title',t('Путь по модели')),steps,
    el('h3','section-title',restricted ? t('Ожидания') : t('Ожидания с тестами · ') + covered + t(' из ') + s.expectations.length),
    note(restricted ? unavailable : t('Привязки в модели. Для проверки результата запуска откройте поставку.')),
    node?.kind === 'test' && note(t('В фокусе · ') + node.name),checks);
}
function releaseView() {
  const r = scan.report;
  if (!r) return empty('truck',t('Нет сведений о поставке'),
    t('Сформируйте отчёт командой release или plan и откройте его со снимком нужной ревизии.'),
    './atlas view --report report.json');
  if (!(r.schema === 'atlas-plan/1' && r.command === 'plan' && Array.isArray(r.items) ||
        r.schema === 'atlas-release/1' && r.command === 'release' && Array.isArray(r.results))) return empty('circle-alert',t('Неизвестный отчёт'),
    t('Поддерживаются результаты команд release и plan.'));
  const available = r.available == null ? t('Неизвестно') : r.available ? t('Включено') : t('Выключено');
  const panel = div('stack report');
  const matched = scan.revision === r.revision && (!r.profile || scan.profile === r.profile)
    && (!scan.bindings || scan.bindings.product === r.project)
    && (!r.modelDigest || !scan.bindings || r.modelDigest === scan.bindings.modelDigest);
  if (!matched) {
    panel.append(label('circle-alert',t('Отчёт не подтверждает текущий снимок. Проверьте проект, ревизию и профиль.'),'gold'));
  }
  const provenance = details(t('Основание отчёта'),facts([[t('Версия формата'),r.schema],
    [t('Проект'),r.project],[t('Основа'),r.base],[t('Цель'),r.target],[t('Ревизия'),r.revision],[t('Источник'),r.publisher],
    [t('Цель согласована'),r.decision ? r.decision === 'approve' : null],[t('Сборка совпала'),r.releaseMatched],
    [t('Модель совпала'),r.modelMatched],[t('Отпечаток'),r.fingerprint]]));
  panel.append(note(r.summary),provenance);
  if (matched) {
    const link = button('link',() => switchLayer('issues'),icon('git-branch'),t('Снимок ') + short(r.revision),icon('arrow-right'));
    panel.append(link);
  }
  panel.append(facts([[t('Цель'),r.target],
    [t('Сборка'),r.build],[t('Образ'),r.artifact],[t('Среда'),r.environment],[t('Аудитория'),r.audience],
    [t('Функция'),r.feature],[t('Доступность'),available],[t('Состояние'),statusName(r.status)],[t('На дату'),r.asOf]]));
  if (r.command === 'plan') {
    for (const [key,label] of [['unexpected',t('Зависимости вне плана')],['conflicts',t('Конфликты')]]) {
      if (r[key]?.length) panel.append(el('h3','gold',label),page(r[key],item => el('code','',item),10,'stack'));
    }
    for (const [key,title] of [['intended',t('Основа → цель')],['actual',t('Основа → снимок')],['deviations',t('Отклонения от цели')]]) {
      const d = r[key];
      if (d) panel.append(details(title,facts([[t('Добавлено'),d.added],[t('Изменено'),d.changed],
        [t('Удалено'),d.removed],[t('Новые зависимости'),d.dependenciesAdded],[t('Удалённые зависимости'),d.dependenciesRemoved]])));
    }
    panel.append(el('h3','section-title',t('Ожидания')),page(r.items,item => div('review-entry stack',
      div('wrap',badge(item.status),el('b','',item.title)),
      facts([[t('Сценарий'),item.scenario],[t('Ожидание'),item.expectation],[t('По модели'),statusName(item.implementation)],
        [t('Тесты'),item.tests?.length ? item.tests : t('Нет привязки')],[t('Не найдены'),item.missingTests],[t('Результат'),statusName(item.result)],
        [t('Совпадает с целью'),item.samePromise],[t('Доступность'),available]])),12));
  } else {
    panel.append(page(r.issues || [],note),el('h3','section-title',t('Наблюдения')),
      facts([[t('Запуск'),r.run],[t('Среда запуска'),r.testEnvironment],[t('Дата'),r.testedAt],[t('Область'),lookup({deployment:t('Развёртывание'),build:t('Сборка')},r.testScope)]]),
      r.results.length ? page(r.results,test => div('review-entry',div('wrap',badge(test.status),
        el('b','',test.test)),note(text(test.checks))),20) : note(t('Нет результатов проверок по этой сборке.')));
    for (const [key,title] of [['deployments',t('Развёртывания')],['observations',t('История запусков')],['migrations',t('Миграции')]]) {
      if (r[key]?.length) panel.append(details(title + ' · ' + r[key].length,
        page([...r[key]].reverse(),ev => div('review-entry',facts([['ID',ev.id],[t('Дата'),ev.created],[t('Среда'),ev.environment],
          [t('Сборка'),ev.build],[t('Образ'),ev.artifact],[t('Включено'),ev.enabled],[t('Состояние'),statusName(ev.status)]])),10)));
    }
  }
  return panel;
}

// Aggregate only cross-directory edges. Each label opens the actual evidence.
// Lay out short acyclic chains by depth. Dense or cyclic data uses a row per pair.
function folderMap() {
  const dir = folders.get(state.folder);
  const edges = dir.links;
  if (!edges.size) return null;
  const name = key => key === '.' ? t('Здесь') : filename(key);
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
    const open = () => key === '.' ? go({...defaults, folder:state.folder, zoom:'1', direct:'1'}) : openFolder(key);
    const target = button('directory',open,
      div('row',icon(key === '.' ? 'boxes' : 'files'),el('b','ellipsis',name(key))),
      span('muted',t('Файлов · ') + (key === '.' ? dir.files.length : folders.get(key).total)));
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
    const arrows = svg('svg',{'aria-label':t('Число связей между каталогами')});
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
  const panel = div('directory-map',div('between section-title',el('h3','',t('Связи каталогов')),
    span('muted',t('Число связей · нажмите для разбора'))),draw && diagram,div(draw ? 'pairs fallback' : 'pairs',links.map(pairRow)));
  if (ranked.length > links.length) panel.append(details(t('Другие связи · ') + (ranked.length-links.length),
    page(ranked.slice(links.length),pairRow,8,'pairs')));
  return panel;
}

function embeddedShell() {
  const part = (tag,id,...children) => {
    const element = el(tag,'',...children);
    element.id = id;
    return element;
  };
  const sheet = el('link');
  sheet.rel = 'stylesheet';
  sheet.href = '/view.css';
  body.hidden = true;
  sheet.onload = () => {
    if (signal.aborted) return;
    body.hidden = false;
    wires();
  };
  sheet.onerror = () => {
    if (!signal.aborted) root.replaceChildren(note(t('Не удалось загрузить стили карты. Обновите страницу.')));
  };
  const query = part('input','search');
  query.type = 'search';
  query.autocomplete = 'off';
  query.spellcheck = false;
  const fitSearch = () => {
    query.placeholder = matchMedia('(max-width: 380px)').matches ? t('Поиск') : t('Поиск по снимку');
  };
  fitSearch();
  window.addEventListener('resize', fitSearch, {signal});
  query.setAttribute('aria-label',t('Поиск по снимку'));
  const canvas = part('div','canvas');
  canvas.tabIndex = 0;
  canvas.setAttribute('aria-label',t('Содержимое карты'));
  body.className = 'embedded';
  if (!host.childElementCount) body.classList.add('no-controls');
  body.append(part('nav','rail',part('div','layers'),part('div','foot')),
    el('header','',part('div','history'),part('label','find',query,el('kbd','','/')),
      el('slot'),part('div','tools')),
    el('section','map',part('div','heading'),canvas,part('div','zoom')),
    part('aside','inspect'),part('button','veil'),part('dialog','source'),part('dialog','settings'));
  root.append(sheet,body);
  for (const [id,label] of [['rail',t('Слои карты')],['zoom',t('Масштаб карты')],['inspect',t('Сведения об объекте')],
    ['veil',t('Закрыть панель')],['source',t('Исходник')],['settings',t('Настройки карты')]]) {
    $(id).setAttribute('aria-label',label);
  }
  $('zoom').setAttribute('role','group');
}

function destroy() {
  cleanup.abort();
  for (const dialog of root.querySelectorAll('dialog[open]')) dialog.close();
  if (embedded) root.replaceChildren();
}
try {
  if (embedded) embeddedShell();
  start(snapshot);
  return destroy;
} catch (error) {
  destroy();
  throw error;
}
}

if (document.querySelector('script[data-lens-standalone]')) {
  const source = async (n, side) => {
    const response = await fetch('/source?' + new URLSearchParams({id:n.id,side}));
    if (!response.ok) throw Error();
    return response.json();
  };
  fetch('/snapshot.json').then(r => r.json()).then(data => mountLens(document,data,{source})).catch(err => {
    document.getElementById('canvas').textContent = 'Не удалось открыть карту. ' + err.message;
  });
}
