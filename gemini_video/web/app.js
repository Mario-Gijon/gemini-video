'use strict';
const byId = id => document.getElementById(id);
const api = () => window.pywebview.api;
let current = null;
let revision = -1;
let connected = false;
let refreshing = false;
let renderedModel = null;
let modelPending = false;
let outputState = "empty";
const compact = window.matchMedia('(max-width: 1000px)');
function collapse(value) {
  byId('shell').classList.toggle('collapsed', value);
  const button = byId('collapse');
  button.setAttribute('aria-expanded', String(!value));
  button.setAttribute('aria-label', value ? 'Expandir barra lateral' : 'Plegar barra lateral');
  button.title = button.getAttribute('aria-label');
  button.firstElementChild.textContent = value ? '⇥' : '⇤';
  button.lastElementChild.textContent = value ? 'Expandir barra' : 'Plegar barra';
}
collapse(compact.matches);
compact.addEventListener('change', event => collapse(event.matches));
byId('collapse').addEventListener('click', () => collapse(!byId('shell').classList.contains('collapsed')));

// Render a small Markdown subset using DOM nodes only. Links and images remain text.
function inline(parent, text) {
  const pattern = /(<br\s*\/?>|`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\n]+\*|!?\[[^\]\n]*\]\([^\n)]*\))/gi;
  let end = 0;
  for (const match of text.matchAll(pattern)) {
    parent.append(document.createTextNode(text.slice(end, match.index)));
    const token = match[0];
    let node;
    if (/^<br/i.test(token)) node = document.createElement('br');
    else if (token.startsWith('`')) {
      node = document.createElement('code'); node.textContent = token.slice(1, -1);
    } else if (token.startsWith('**')) {
      node = document.createElement('strong'); node.textContent = token.slice(2, -2);
    } else if (token.startsWith('*')) {
      node = document.createElement('em'); node.textContent = token.slice(1, -1);
    } else {
      const match = /^(!?)\[([^\]]*)\]\(/.exec(token);
      node = document.createTextNode(match ? (match[1] ? '[Imagen: ' + match[2] + ']' : match[2]) : token);
    }
    parent.append(node);
    end = match.index + token.length;
  }
  parent.append(document.createTextNode(text.slice(end)));
}
function renderMarkdown(text, target = byId('output')) {
  // HTML is never inserted into the DOM. Only a line break is represented.
  text = String(text).replace(/<(script|style|iframe|object)\b[^>]*>[\s\S]*?(?:<\/\1\s*>|$)/gi, '')
    .replace(/<(?!br\s*\/?>)[^>\n]*>/gi, '');
  const fragment = document.createDocumentFragment();
  const lines = text.split('\n');
  let code = null, list = null, listType = '';
  for (let index = 0; index < lines.length; index++) {
    const line = lines[index];
    if (/^\s*```/.test(line)) {
      if (code) { code = null; } else {
        const pre = document.createElement('pre');
        code = document.createElement('code'); pre.append(code); fragment.append(pre);
      }
      list = null; continue;
    }
    if (code) { code.append(document.createTextNode(line + '\n')); continue; }
    const separator = lines[index + 1];
    if (line.includes('|') && separator && /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(separator)) {
      const cells = row => {
        const parts = []; let cell = '', escaped = false;
        for (const ch of row.trim()) {
          if (escaped) { cell += ch; escaped = false; }
          else if (ch === '\\') escaped = true;
          else if (ch === '|') { parts.push(cell.trim()); cell = ''; }
          else cell += ch;
        }
        parts.push(cell.trim());
        if (!parts[0]) parts.shift();
        if (!parts[parts.length - 1]) parts.pop();
        return parts;
      };
      const table = document.createElement('table');
      const head = document.createElement('thead');
      const header = document.createElement('tr');
      for (const cell of cells(line)) {
        const th = document.createElement('th'); inline(th, cell); header.append(th);
      }
      head.append(header); table.append(head);
      const body = document.createElement('tbody');
      index += 2;
      while (index < lines.length && lines[index].includes('|') && lines[index].trim()) {
        const row = document.createElement('tr');
        for (const cell of cells(lines[index])) {
          const td = document.createElement('td'); inline(td, cell); row.append(td);
        }
        body.append(row); index++;
      }
      index--; table.append(body);
      const scroll = document.createElement('div'); scroll.className = 'markdown-table';
      scroll.append(table); fragment.append(scroll); list = null; continue;
    }
    const heading = /^(#{1,6})\s+(.+)$/.exec(line);
    const item = /^\s*([-*]|\d+\.)\s+(.+)$/.exec(line);
    const quote = /^>\s?(.*)$/.exec(line);
    if (item) {
      const type = /\d/.test(item[1]) ? 'ol' : 'ul';
      if (!list || listType !== type) {
        list = document.createElement(type); fragment.append(list); listType = type;
      }
      const li = document.createElement('li'); inline(li, item[2]); list.append(li); continue;
    }
    list = null;
    if (!line.trim()) continue;
    const node = document.createElement(heading ? 'h' + Math.min(heading[1].length, 6) : quote ? 'blockquote' : 'p');
    inline(node, heading ? heading[2] : quote ? quote[1] : line);
    fragment.append(node);
  }
  target.replaceChildren(fragment);
}
function options() {
  const caps = modelCapabilities();
  const common = {model: byId('model').value};
  if (!caps || !caps.thinking_levels.length) return common;
  common.thinking = byId('thinking').value;
  if (!current.filename) return common;
  const mode = byId('mode').value;
  const raw = byId('fps').value.trim();
  return {...common, mode, resolution: byId('resolution').value,
    fps: mode === 'AGENTIC' || !raw ? null : Number(raw)};
}
function modelCapabilities() {
  return current && current.catalog.models.find(c => c.model === byId('model').value);
}
function configureModel(caps) {
  const id = caps ? caps.model : null;
  if (renderedModel === id) return;
  renderedModel = id;
  fill('mode', caps ? Object.keys(caps.modes) : [], 'AGENTIC');
  fill('thinking', caps ? caps.thinking_levels : [], 'HIGH');
  fill('resolution', caps ? caps.resolutions : [], 'HIGH');
  modeChanged();
}
function modeChanged() {
  const caps = modelCapabilities();
  const disabled = !caps || !caps.modes[byId('mode').value] || !caps.modes[byId('mode').value].fps;
  byId('fps').disabled = disabled;
  if (disabled) byId('fps').value = '';
}
function actions() {
  const caps = modelCapabilities();
  byId('analyze').disabled = !current || current.busy || !current.configured
    || modelPending || !caps || (current.filename && !caps.video) || !byId('prompt').value.trim();
}
function fill(id, values, selected) {
  byId(id).replaceChildren(...values.map(value => {
    const option = document.createElement('option');
    option.value = value; option.textContent = value; return option;
  }));
  byId(id).value = selected;
}
function apply(state) {
  current = state;
  if (!modelPending) {
    const catalog = state.catalog;
    const ids = catalog.models.map(c => c.model);
    const model = byId('model');
    if (JSON.stringify(Array.from(model.options, o => o.value)) !== JSON.stringify(ids)) {
      fill('model', ids, catalog.selected || '');
    } else {
      model.value = catalog.selected || '';
    }
    configureModel(modelCapabilities());
  }
  connected = true;
  if (state.revision !== revision) {
    revision = state.revision;
    byId('demo').hidden = !state.demo;
    byId('access').textContent = state.access;
    byId('filename').textContent = state.filename || 'Ningún vídeo seleccionado';
    byId('input-kind').textContent = state.filename ? 'Entrada de vídeo' : 'Entrada de texto';
    byId('video-help').textContent = state.filename ? 'Puedes cambiar o retirar el vídeo' : 'Vídeo opcional · Arrástralo aquí o selecciónalo';
    byId('remove-video').hidden = !state.filename;
    byId('remove-video').disabled = state.busy;
    const caps = modelCapabilities();
    const media = !!(state.filename && caps && Object.keys(caps.modes).length);
    for (const id of ['mode-field', 'resolution-field', 'fps-field']) byId(id).hidden = !media;
    byId('thinking-field').hidden = !(caps && caps.thinking_levels.length);
    if (state.filename && caps && !caps.video) {
      byId('video-help').textContent = 'Este modelo solo admite texto aquí. Retira el vídeo o elige otro modelo.';
    }
    byId('update-models').disabled = !state.configured || state.catalog.loading || state.busy;
    byId('model-status').textContent = state.catalog.status || (state.catalog.loaded
      ? 'Catálogo del proyecto cargado.' : 'Modelo predeterminado disponible sin consultar el catálogo.');
    byId('prompt').placeholder = state.filename ? 'Describe qué quieres analizar en el vídeo…' : 'Escribe una instrucción…';
    byId('status').textContent = state.status;
    byId('choose').disabled = state.busy;
    byId('settings').disabled = false;
    const edit = byId('edit-project').value;
    for (const id of ['project', 'edit-project']) {
      const el = byId(id); const chosen = id === 'project' ? state.selected : edit;
      el.replaceChildren(new Option('Selecciona un proyecto', ''), ...state.profiles.map(p => new Option(p.name, p.id)));
      el.value = chosen || '';
    }
    for (const id of ['model', 'mode', 'thinking', 'resolution', 'prompt']) byId(id).disabled = state.busy;
    byId('fps').disabled = state.busy || !media || !(caps.modes[byId('mode').value] || {}).fps;
    byId('copy').disabled = !state.result;
    byId('save').disabled = !state.result;
    if (state.result) {
      renderMarkdown(state.result.text);
      outputState = 'result';
      byId('metrics').textContent = state.result.metrics;
      const warnings = [];
      if (state.result.partial) warnings.push('Respuesta parcial · Se alcanzó MAX_TOKENS. No se reintentará automáticamente.');
      if (state.result.cleanup_failed) warnings.push('No se pudo eliminar el archivo remoto.');
      byId('warning').textContent = warnings.join('\n');
      byId('warning').hidden = !warnings.length;
    } else if (state.busy) {
      byId('output').textContent = 'Esperando la respuesta…';
      outputState = 'waiting';
      byId('metrics').textContent = 'Esperando datos de uso.';
      byId('warning').hidden = true;
    } else if (outputState !== 'empty') {
      byId('output').textContent = 'No hay una respuesta disponible.';
      byId('metrics').textContent = 'Sin datos de uso.';
      byId('warning').hidden = true;
      outputState = 'empty';
    }
  }
  actions();
}
async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try { apply(await api().state()); }
  catch (_) { byId('status').textContent = 'Se perdió la conexión con la interfaz.'; }
  finally { refreshing = false; }
}
async function invoke(operation) {
  try { await operation(); await refresh(); }
  catch (_) { byId('status').textContent = 'No se pudo completar la operación.'; }
}
function analyze() {
  if (byId('analyze').disabled) return;
  const fps = byId('fps');
  if (current.filename && !fps.disabled && fps.value && (!fps.checkValidity() || Number(fps.value) <= 0)) {
    byId('status').textContent = 'FPS debe ser mayor que 0 y hasta 24.';
    fps.focus(); return;
  }
  invoke(() => api().analyze(byId('prompt').value, options()));
}
byId('mode').addEventListener('change', modeChanged);
byId('model').addEventListener('change', async () => {
  const model = byId('model').value;
  modelPending = true; actions();
  try {
    await api().select_model(model);
    const state = await api().state();
    modelPending = false;
    revision = -1; apply(state);
  } catch (_) {
    modelPending = false;
    byId('status').textContent = 'No se pudo seleccionar el modelo.';
    await refresh();
  }
});
byId('update-models').addEventListener('click', () => invoke(() => api().update_models()));
byId('prompt').addEventListener('input', actions);
byId('prompt').addEventListener('keydown', event => {
  if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') { event.preventDefault(); analyze(); }
});
byId('analyze').addEventListener('click', analyze);
byId('choose').addEventListener('click', () => invoke(() => api().choose_video()));
byId('remove-video').addEventListener('click', () => invoke(() => api().remove_video()));
byId('copy').addEventListener('click', () => invoke(() => api().copy_result()));
byId('save').addEventListener('click', () => invoke(() => api().save_result()));
const dialog = byId('settings-dialog');
function profileError(code) {
  return ({
    key_empty: 'Introduce una clave para continuar.',
    key_format: 'No se recibió una clave de texto válida.',
    storage_permissions: 'No se pudo acceder al almacenamiento privado. Revisa sus permisos y disponibilidad.',
    profile_state: 'No se pudo actualizar el proyecto. Revisa los datos y el estado de los proyectos.'
  })[code] || 'No se pudo actualizar el proyecto.';
}
byId('project').addEventListener('change', async () => {
  let error = '';
  try {
    const ok = await api().profile_action('select', byId('project').value || null, null, null);
    if (!ok) error = profileError((await api().state()).profile_error);
  }
  catch (_) { error = 'No se pudo seleccionar el proyecto.'; }
  revision = -1; await refresh();
  if (error) byId('status').textContent = error;
});
byId('settings').addEventListener('click', () => {
  const demo = current && current.demo;
  byId('key-label').hidden = !!demo;
  byId('replace-key').hidden = !!demo;
  byId('settings-help').textContent = demo ? 'Usa solo nombres ficticios. No introduzcas claves ni datos reales; la simulación vive solo en memoria.' : 'Copia el nombre manualmente desde AI Studio. La clave se guarda de forma privada en este equipo.';
  byId('key-status').textContent = '';
  dialog.showModal();
});
byId('close-settings').addEventListener('click', () => dialog.close());
dialog.addEventListener('close', () => { byId('key').value = ''; });
byId('settings-form').addEventListener('submit', event => event.preventDefault());
for (const [button, action] of [['add-project','add'], ['rename-project','rename'], ['replace-key','replace'], ['delete-project','delete']]) {
  byId(button).addEventListener('click', async () => {
    const id = byId('edit-project').value || null;
    const name = byId('project-name').value;
    const key = byId('key').value;
    byId('key').value = '';
    if (action === 'delete' && (!id || !window.confirm('¿Eliminar este proyecto y su clave?'))) return;
    try {
      const ok = await api().profile_action(action, id, name, current.demo ? null : key);
      const state = await api().state();
      byId('key-status').textContent = ok ? 'Proyecto actualizado.' : profileError(state.profile_error);
      if (ok) { byId('project-name').value = ''; await refresh(); }
    } catch (_) { byId('key-status').textContent = 'No se pudo actualizar el proyecto.'; }
  });
}
const drop = byId('drop');
for (const name of ['dragenter', 'dragover']) drop.addEventListener(name, () => drop.classList.add('over'));
for (const name of ['dragleave', 'drop']) drop.addEventListener(name, () => drop.classList.remove('over'));
// Prevent WebKit from navigating to dropped content anywhere in the document.
document.addEventListener('dragover', event => event.preventDefault());
document.addEventListener('drop', event => event.preventDefault());
window.addEventListener('pywebviewready', () => { refresh(); setInterval(refresh, 300); });

// The report workspace consumes only validated semantic DTOs from the bridge.
const reportKinds = {
  clips: {kind: 'clip', title: 'Clips', eyebrow: 'ANÁLISIS DE SECUENCIAS', description: 'Una mirada clara a cada momento del juego.', context: 'Contexto del clip', placeholder: 'Describe la jugada o el foco de observación…'},
  partidos: {kind: 'partidos', title: 'Partidos', eyebrow: 'VISIÓN DE EQUIPO', description: 'Explora el partido a través de la evidencia observada.', context: 'Contexto del partido', placeholder: 'Equipos, competición o aspectos a observar…'},
  jugadores: {kind: 'jugador', title: 'Jugadores', eyebrow: 'PERFIL DE JUEGO', description: 'Reúne las acciones y observaciones de un jugador.', context: 'Contexto del jugador', placeholder: 'Jugador, dorsal o rol que quieres observar…'}
};
const reportState = {};
let activeSection = 'playground';
function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}
function stamp(seconds) {
  const value = Math.floor(seconds);
  return Math.floor(value / 60) + ':' + String(value % 60).padStart(2, '0');
}
function reportCard(title, subtitle) {
  const card = el('section', 'report-card');
  const header = el('div', 'report-card-head');
  header.append(el('h2', '', title));
  if (subtitle) header.append(el('span', 'card-caption', subtitle));
  card.append(header); return card;
}
function renderReport(section, root, state, kind) {
  if (kind === 'clip' && section.advanced_clip) {
    const data = section.advanced_clip;
    const panel = el('div', 'report-content');
    const overview = reportCard('Lectura táctica', section.partial ? 'PARCIAL' : 'INFORME');
    if (section.partial) overview.append(el('p', 'partial-banner', 'Respuesta parcial · La evidencia puede estar incompleta.'));
    const prose = el('div', 'report-prose');
    if (data.report_markdown) renderMarkdown(data.report_markdown, prose);
    else prose.textContent = 'Sin narrativa disponible.';
    overview.append(prose);
    if (data.metadata?.coverage) overview.append(el('p', 'chart-note', 'Cobertura indicada · ' + data.metadata.coverage));
    if (data.limitations?.length) overview.append(el('p', 'limitations', data.limitations.join(' · ')));
    if (section.clip_structure_recovery) {
      const note = section.clip_structure_recovery;
      const labels = {
        jersey_decimal:'Dorsales decimales normalizados',
        invalid_optional:'Campos opcionales inválidos omitidos',
        invalid_record:'Registros inválidos omitidos',
        invalid_collection:'Bloques inválidos no disponibles',
        missing_reference:'Referencias no disponibles omitidas',
        invalid_markdown:'Narrativas inválidas omitidas',
        invalid_suggestions:'Sugerencias inválidas omitidas',
        dangling_optional_reference:'Referencias opcionales sin destino omitidas',
        invalid_limitations:'Limitaciones inválidas omitidas'
      };
      overview.append(el('p', 'chart-note', 'Recuperación estructural · Respuesta del proveedor: ' + note.provider_finish));
      const detail = el('details');
      detail.append(el('summary', '', 'Detalle de recuperación'));
      for (const [key, count] of Object.entries(note.counts))
        detail.append(el('p', 'chart-note', (labels[key] || 'Omisión') + ' · ' + count));
      overview.append(detail);
    }
    if (section.clip_recovery) {
      const recovery = el('details');
      recovery.append(el('summary', '', 'Recuperación parcial'));
      for (const note of section.clip_recovery_omissions || []) {
        recovery.append(el('p', 'chart-note', note.collection + ' · ' + note.id + ' · ' + note.field + ' omitido por referencia no disponible.'));
      }
      recovery.append(el('p', 'chart-note', 'La respuesta original conserva el contenido recibido.'));
      overview.append(recovery);
    }
    if (data.custom_answer_markdown) {
      const answer = reportCard('Respuesta al foco');
      const content = el('div', 'report-prose'); renderMarkdown(data.custom_answer_markdown, content);
      answer.append(content); panel.append(answer);
    }
    panel.prepend(overview);
    const raw = el('details'); raw.append(el('summary', '', 'Respuesta original'), el('pre', 'report-prose', section.source_text));
    overview.append(raw); root.append(panel); return;
  }
  const teams = new Map((section.teams || []).map(x => [x.id, x]));
  const players = new Map((section.players || []).map(x => [x.id, x]));
  const events = new Map((section.events || []).map(x => [x.id, x]));
  const panel = el('div', 'report-content');
  const overview = reportCard('Lectura general', section.partial ? 'PARCIAL' : 'INFORME');
  if (section.partial) overview.append(el('div', 'partial-banner', 'Informe parcial · La evidencia puede estar incompleta.'));
  const narrative = section.narrative || [];
  if (narrative.length) narrative.forEach(n => overview.append(el('p', 'report-prose', n.text)));
  else if (section.source_text) overview.append(el('p', 'report-prose', section.source_text));
  else overview.append(el('p', 'report-prose muted', 'Sin narrativa disponible.'));
  if (state.provenance) overview.append(el('p', 'chart-note', state.provenance));
  if (narrative.length && section.source_text) { const raw = el('details'); raw.append(el('summary', '', 'Respuesta original'), el('pre', 'report-prose', section.source_text)); overview.append(raw); }
  if (section.context) overview.append(el('p', 'limitations', 'Contexto: ' + section.context));
  if (section.coverage) { const coverage = el('div', 'coverage'); coverage.append(el('b', '', 'Cobertura'), el('span', '', section.coverage)); overview.append(coverage); }
  if (section.limitations && section.limitations.length) overview.append(el('p', 'limitations', 'Limitaciones: ' + section.limitations.join(' · ')));
  const viewSelector = el('div', 'toolbar-buttons'); viewSelector.setAttribute('aria-label', 'Vista del informe');
  const availableViews = [['all','Todo'], ['report','Informe']];
  if ((section.events || []).length || (section.findings || []).length || (section.attributes || []).length) availableViews.push(['evidence','Evidencias']);
  if ((section.events || []).length) availableViews.push(['visuals','Visualizaciones']);
  if (!availableViews.some(([id]) => id === state.view)) state.view = 'all';
  for (const [id,label] of availableViews) { const b = el('button', 'secondary', label); b.setAttribute('aria-pressed', String(state.view === id)); b.addEventListener('click', () => { state.view = id; drawReportBody(state, root); }); viewSelector.append(b); }
  panel.append(viewSelector, overview);
  if (kind === 'jugador') panel.append(playerCard(section, state));
  const rows = el('div', 'report-grid');
  const timeline = reportCard('Línea de tiempo', (section.events || []).length + ' EVENTOS OBSERVADOS');
  const list = el('div', 'timeline');
  const participantJersey = p => p.jersey !== undefined ? p.jersey : players.get(p.player_id)?.jersey;
  const participantTeam = p => p.team_id || players.get(p.player_id)?.team_id;
  const jerseyMatches = (event, jersey, team) => {
    const participants = (event.participants || []).filter(p => !team || participantTeam(p) === team);
    if (jersey === '__unknown') return participants.some(p => participantJersey(p) === undefined) || (!team && !(event.participants || []).length);
    return participants.some(p => participantJersey(p) !== undefined && String(participantJersey(p)) === jersey);
  };
  if ((kind === 'clip' || kind === 'partidos' || kind === 'jugador') && (section.events || []).length) {
    const filters = el('div', 'clip-filters');
    const teamFilter = (state.filters || {}).team || '';
    const jerseys = new Set(); let unknownJersey = false;
    for (const event of section.events) {
      if (teamFilter && event.team_id !== teamFilter) continue;
      if (!teamFilter && !(event.participants || []).length) unknownJersey = true;
      for (const participant of event.participants || []) {
        if (teamFilter && participantTeam(participant) !== teamFilter) continue;
        const jersey = participantJersey(participant);
        if (jersey === undefined) unknownJersey = true; else jerseys.add(jersey);
      }
    }
    for (const [key, label, values] of [
      ['team', 'Equipo', [...teams.values()].map(t => [t.id, t.name])],
      ['player', 'Jugador', [...players.values()].map(p => [p.id, (p.name || 'Jugador') + (p.jersey !== undefined ? ' #' + p.jersey : '')]).concat(section.events.some(e => (e.participants || []).some(p => p.unknown)) ? [['__unknown', 'Participante desconocido']] : [])],
      ['type', 'Tipo', [...new Set(section.events.map(e => e.type))].map(x => [x, x])],
      ['jersey', 'Dorsal', [...jerseys].sort((a,b) => a-b).map(n => [String(n), '#' + n]).concat(unknownJersey ? [['__unknown', 'Dorsal desconocido']] : [])]]) {
      const wrapper = el('label', '', label); const select = el('select');
      select.append(new Option('Todos', ''), ...values.map(([id, name]) => new Option(name, id)));
      select.value = (state.filters || {})[key] || '';
      select.addEventListener('change', () => { state.filters = {...state.filters, [key]: select.value, ...(key === 'team' ? {jersey:''} : {})}; drawReportBody(state, root); });
      wrapper.append(select); filters.append(wrapper);
    }
    timeline.append(filters);
  }
  const filters = state.filters || {};
  for (const event of [...(section.events || [])].sort((a,b) => a.time_s-b.time_s)) {
    if ((kind === 'clip' || kind === 'partidos' || kind === 'jugador') && ((filters.team && event.team_id !== filters.team) || (filters.type && event.type !== filters.type) || (filters.jersey && !jerseyMatches(event, filters.jersey, filters.team)) || (filters.player && !(event.participants || []).some(p => filters.player === '__unknown' ? p.unknown : p.player_id === filters.player)))) continue;
    const row = el('div', 'event'); row.id = 'event-' + event.id;
    const time = el('a', 'time', stamp(event.time_s)); time.href = '#event-' + event.id; time.title = 'Tiempo del archivo · sin reproducción';
    if (state.verified && event.time_s < state.duration) {
      const jump = el('button', 'secondary event-play', '▶ Reproducir evento');
      jump.title = 'Abrir reproductor externo en el tiempo del archivo';
      jump.addEventListener('click', async () => {
        const ok = await api().play_media(kind, event.time_s, true);
        const status = document.querySelector('.player-status');
        if (status) status.textContent = ok ? 'Reproductor externo abierto.' : 'No se pudo reproducir este evento; verifica la selección y el tiempo.';
        if (ok) document.querySelector('.media-panel')?.dispatchEvent(new Event('media-refresh'));
      });
      row.append(jump);
      if (kind !== 'clip' && event.end_s !== undefined && event.end_s <= state.duration && event.end_s > event.time_s) {
        const select = el('button', 'secondary', 'Seleccionar recorte');
        select.addEventListener('click', () => document.querySelector('.media-panel')?.dispatchEvent(
          new CustomEvent('select-range', {detail:{start:event.time_s, end:event.end_s}})));
        row.append(select);
      }
    }
    const body = el('div', 'event-body');
    body.append(el('strong', '', event.type), el('small', 'event-id', ' · ' + event.id));
    if (event.description) body.append(el('p', '', event.description));
    const details = [];
    if (event.team_id && teams.has(event.team_id)) details.push(teams.get(event.team_id).name);
    for (const participant of event.participants || []) {
      const p = players.get(participant.player_id);
      if (p) details.push((p.name || 'Jugador') + (p.jersey !== undefined ? ' · #' + p.jersey : ''));
      else if (participant.jersey !== undefined) details.push('#' + participant.jersey);
      else if (participant.unknown) details.push('Participante desconocido');
    }
    if (event.game_clock) details.push('Reloj de juego aproximado ' + event.game_clock);
    if (event.end_s !== undefined) details.push('Hasta ' + stamp(event.end_s));
    if (event.outcome) details.push('Desenlace: ' + event.outcome);
    if (event.confidence) details.push('Confianza: ' + event.confidence);
    if (event.zone) details.push('Zona: ' + event.zone);
    if (event.limitations) details.push('Limitaciones: ' + event.limitations.join(', '));
    if (details.length) body.append(el('small', '', details.join('  /  ')));
    row.append(time, body); list.append(row);
  }
  if (!list.childElementCount) list.append(el('p', 'muted', 'No hay eventos registrados.'));
  timeline.append(list, el('p', 'evidence-note', 'Tiempos del archivo · el reloj de juego se muestra por separado. Verifica el vídeo para reproducir eventos.'));
  rows.append(timeline);
  const side = el('div', 'report-side');
  const roster = reportCard('En la muestra', 'IDENTIDADES OBSERVADAS');
  if ((section.teams || []).length) for (const team of section.teams) {
    const teamRow = el('div', 'team-row'); teamRow.append(el('span', 'team-dot'), el('strong', '', team.name)); roster.append(teamRow);
    const members = (section.players || []).filter(p => p.team_id === team.id);
    for (const player of members) roster.append(el('div', 'player-row', (player.jersey !== undefined ? '#' + player.jersey + '  ' : '') + (player.name || 'Jugador sin nombre') + (player.role ? ' · ' + player.role : '')));
  }
  for (const player of (section.players || []).filter(p => !p.team_id)) roster.append(el('div', 'player-row', (player.jersey !== undefined ? '#' + player.jersey + '  ' : '') + (player.name || 'Jugador sin nombre')));
  if (!(section.teams || []).length && !(section.players || []).length) roster.append(el('p', 'muted', 'Sin identidades registradas.'));
  side.append(roster);
  const observed = section.events || [];
  if (observed.length) {
    const counts = new Map();
    observed.forEach(event => counts.set(event.type, (counts.get(event.type) || 0) + 1));
    const chart = reportCard('Tipos de evento', 'RECUENTO OBSERVADO'); chart.classList.add('visualization-card');
    const maximum = Math.max(...counts.values());
    for (const [type, count] of counts) {
      const line = el('div', 'bar-row');
      const label = el('div', 'bar-label'); label.append(el('span', '', type), el('strong', '', String(count)));
      const track = el('div', 'bar-track'); const fill = el('div', 'bar-fill'); fill.style.width = (100 * count / maximum) + '%'; track.append(fill);
      line.append(label, track); chart.append(line);
    }
    chart.append(el('p', 'chart-note', 'Solo eventos registrados en este informe; no son estadísticas del partido.'));
    side.append(chart);
  }
  const findings = [...(section.findings || []).map(f => ({title:'Hallazgo', text:f.text, refs:f.evidence_ids, confidence:f.confidence, limitations:f.limitations})), ...(section.attributes || []).map(a => ({title:a.name, text:(a.assessment ? a.assessment + ' · ' : '') + a.justification, refs:a.evidence_ids, confidence:a.confidence, limitations:a.limitations}))];
  if (findings.length) {
    const insights = reportCard('Claves observadas', 'LECTURA CUALITATIVA');
    for (const finding of findings) {
      const item = el('div', 'insight'); item.append(el('strong', '', finding.title), el('p', '', finding.text));
      if (finding.confidence) item.append(el('p', 'chart-note', 'Confianza: ' + finding.confidence));
      if (finding.limitations && finding.limitations.length) item.append(el('p', 'chart-note', 'Limitaciones: ' + finding.limitations.join(' · ')));
      const refs = (finding.refs || []).map(id => events.get(id)).filter(Boolean);
      if (refs.length) { const links = el('small', 'evidence-links', 'Evidencia · '); refs.forEach((event, index) => { if (index) links.append(document.createTextNode(' / ')); const link = el('a', '', event.id + ' · ' + stamp(event.time_s)); link.href = '#event-' + event.id; link.addEventListener('click', () => { if (state.filters && Object.values(state.filters).some(Boolean)) { state.filters = {}; drawReportBody(state, root); setTimeout(() => document.getElementById('event-' + event.id)?.scrollIntoView(), 0); } }); links.append(link); }); item.append(links); }
      insights.append(item);
    }
    side.append(insights);
  }
  rows.append(side); panel.append(rows);
  if (state.view === 'report') rows.hidden = true;
  if (state.view === 'evidence' || state.view === 'visuals') { overview.hidden = true; panel.querySelector('.player-card')?.setAttribute('hidden',''); }
  if (state.view === 'evidence') panel.querySelector('.visualization-card')?.setAttribute('hidden','');
  if (state.view === 'visuals') { timeline.hidden = true; for (const child of side.children) if (!child.classList.contains('visualization-card')) child.hidden = true; }
  root.append(panel);
}
function playerCard(section, state) {
  const card = el('section', 'player-card');
  const player = (section.players || [])[0] || {};
  const identity = state.cardIdentity || {name:player.name || 'Jugador', team:'', jersey:player.jersey === undefined ? '' : String(player.jersey), position:player.role || ''};
  card.append(el('div', 'player-card-kicker', 'PERFIL DE JUEGO · MUESTRA OBSERVADA'), el('h2', '', identity.name));
  const details = [identity.team, identity.jersey ? '#' + identity.jersey : '', identity.position].filter(Boolean).join(' · ');
  if (details) card.append(el('p', 'player-card-meta', details));
  card.append(el('h3', '', 'Evidencia observada'));
  const supported = (section.attributes || []).filter(a => (a.evidence_ids || []).length);
  if (!supported.length) card.append(el('p', '', 'Sin atributos vinculados a eventos en este informe.'));
  supported.forEach(a => card.append(el('p', '', a.name + ' · ' + a.justification + ' [' + a.evidence_ids.join(', ') + ']')));
  card.append(el('p', 'player-card-note', 'Muestra limitada y posible sesgo de selección. La ausencia de acciones negativas no demuestra capacidad.'));
  const button = el('button', 'secondary', 'Exportar tarjeta SVG'); const status = el('p', 'player-card-note'); status.setAttribute('role','status');
  button.addEventListener('click', async () => { button.disabled = true; try { const result = await api().save_player_card(state.dto.report, identity); status.textContent = result.saved ? 'Tarjeta guardada.' : result.cancelled ? 'Guardado cancelado.' : result.error; } catch (_) { status.textContent = 'No se pudo guardar la tarjeta.'; } finally { button.disabled = false; } });
  card.append(button, status); return card;
}
function showSection(name) {
  if (activeSection !== name && activeSection === 'clips') {
    disposeClipPlayer();
    clipViewChain = clipViewChain.then(() => api().clip_view(false)).catch(() => {});
  } else if (activeSection !== name && activeSection !== 'playground') api().stop_media(reportKinds[activeSection].kind);
  activeSection = name;
  document.querySelectorAll('.nav').forEach(button => {
    const active = button.dataset.section === name;
    button.classList.toggle('active', active);
    if (active) button.setAttribute('aria-current', 'page'); else button.removeAttribute('aria-current');
  });
  byId('playground-view').hidden = name !== 'playground';
  byId('report-view').hidden = name === 'playground';
  byId('crumb').textContent = name === 'playground' ? 'Playground' : reportKinds[name].title;
  if (name === 'playground') return;
  if (name === 'clips') {
    if (activeSection !== name || !byId('report-view').querySelector('.clip-workspace')) {
      clipViewChain = clipViewChain.then(() => api().clip_view(true)).catch(() => {});
      mountClips();
    }
    return;
  }
  const config = reportKinds[name];
  const state = reportState[name] || (reportState[name] = {context:'', prompt:'', dto:null, message:'', pending:false, verified:false, duration:null});
  const root = byId('report-view'); root.replaceChildren(); root.classList.toggle('half-workspace', name === 'partidos');
  const hero = el('div', 'report-hero');
  const intro = el('div', 'report-intro'); intro.append(el('div', 'eyebrow', config.eyebrow), el('h1', '', config.title), el('p', '', config.description));
  const badge = el('div', 'hero-badge'); badge.append(el('span', 'badge-icon', '✦'), el('span', '', 'TU ESPACIO DE\nOBSERVACIÓN'));
  hero.append(intro, badge); root.append(hero);
  const toolbar = el('div', 'report-toolbar');
  const summary = el('div'); summary.append(el('strong', '', 'Informes locales'), el('p', '', 'Abre un informe o explora un ejemplo sintético.'));
  const buttons = el('div', 'toolbar-buttons');
  const example = el('button', 'secondary', 'Ver ejemplo');
  const open = el('button', 'primary', 'Importar informe');
  const message = el('p', 'report-status', state.message); message.setAttribute('role','status');
  example.disabled = open.disabled = state.pending;
  async function loadReport(importFile) {
    if (state.pending) return;
    state.pending = true;
    state.message = importFile ? 'Esperando selección del informe…' : 'Cargando ejemplo…';
    example.disabled = open.disabled = true;
    message.textContent = state.message;
    try {
      const result = await (importFile ? api().choose_report(config.kind) : api().report_fixture(config.kind));
      if (!result) throw Error();
      if (result.error) state.message = result.error;
      else if (result.cancelled) state.message = 'Importación cancelada.';
      else {
        await api().stop_media(config.kind);
        await api().verify_media(config.kind, false);
        state.verified = false;
        state.dto = result; state.documentId = result.document_id; state.lineageId = null; state.loadedAttempts = []; state.attempts = []; state.cardIdentity = null; state.provenance = ''; state.rawError = ''; state.filters = {};
        const checkbox = document.querySelector('.media-verify input');
        if (activeSection === name && checkbox) { checkbox.checked = false; checkbox.disabled = !state.duration; }
        state.message = importFile ? 'Informe importado.' : 'Ejemplo sintético cargado.';
      }
    } catch (_) {
      state.message = importFile ? 'No se pudo importar el informe.' : 'No se pudo cargar el ejemplo.';
    } finally {
      state.pending = false;
      if (activeSection === name) {
        showSection(name);
      }
    }
  }
  example.addEventListener('click', () => loadReport(false));
  open.addEventListener('click', () => loadReport(true));
  buttons.append(example, open);
  if (state.dto && state.documentId) {
    const save = el('button', 'secondary', 'Guardar informe e intentos');
    save.addEventListener('click', async () => { save.disabled = true; try { const indexes = (state.attempts || []).map(a => a.documentIndex).filter(Number.isInteger); const result = await api().save_document(config.kind, state.documentId, indexes, state.lineageId || null); state.message = result.saved ? 'Informe e intentos guardados.' : result.cancelled ? 'Guardado cancelado.' : result.error; message.textContent = state.message; } catch (_) { message.textContent = 'No se pudo guardar.'; } finally { save.disabled = false; } });
    buttons.append(save);
  }
  toolbar.append(summary, buttons); root.append(toolbar, message);
  const compare = reportCard('Comparar resultados guardados', 'DOS ARCHIVOS ELEGIDOS EXPLÍCITAMENTE');
  compare.append(el('p', 'chart-note', 'Abre A y B por separado. Los datos se muestran como fueron guardados; el cargo real es desconocido.'));
  const compareButtons = el('div', 'toolbar-buttons');
  for (const slot of ['A', 'B']) {
    const button = el('button', 'secondary', 'Abrir ' + slot);
    button.addEventListener('click', async () => {
      button.disabled = true;
      try {
        const result = await api().open_saved_result(config.kind);
        if (result.document) { state.verified = false; await api().verify_media(config.kind, false); await api().stop_media(config.kind); (state.compare ||= {})[slot] = result; showSection(name); }
        else if (result.error) { state.message = result.error; message.textContent = result.error; }
      } catch (_) { message.textContent = 'No se pudo abrir el resultado.'; }
      finally { button.disabled = false; }
    });
    compareButtons.append(button);
  }
  compare.append(compareButtons);
  const columns = el('div', 'compare-grid');
  for (const slot of ['A', 'B']) {
    const column = reportCard('Resultado ' + slot, state.compare?.[slot] ? 'ARCHIVO VALIDADO' : 'SIN ABRIR');
    const loaded = state.compare?.[slot];
    if (loaded) {
      const doc = loaded.document, currentReport = doc.current, section = currentReport.report.sections[0];
      const result = currentReport.result, p = result?.provenance, m = p?.metadata;
      column.append(el('p', 'chart-note', 'Origen: ' + ({generated:'Generado', imported:'Importado', example:'Ejemplo sintético'}[currentReport.origin]) + ' · Intentos guardados: ' + doc.attempts.length + (section.partial ? ' · PARCIAL' : '')));
      if (m) {
        const identity = p.identity ? [p.identity.name, p.identity.team, p.identity.jersey && ('#' + p.identity.jersey), p.identity.position].filter(Boolean).join(' · ') : '';
        column.append(el('p', 'chart-note', [p.source_basename, 'Solicitud: ' + p.created_at, p.source_mtime ? 'Modificado: ' + p.source_mtime : 'Modificación desconocida', p.half || '', identity, m.project || 'Proyecto desconocido', m.finish_reason].filter(Boolean).join(' · ')));
        column.append(el('p', 'chart-note', 'Modelo: ' + m.options.model + ' · Tokens: ' + (m.usage.total_token_count ?? 'sin dato') + ' · Estimación histórica no verificada; cargo real desconocido'));
        for (const [label, value] of [['Foco explícito', result.focus === undefined ? (p.focus === undefined ? 'No disponible en este archivo' : p.focus) : result.focus], ['Modelo y ajustes efectivos', m.options], ['Métricas comunicadas', m.usage], ['Estimación histórica no verificada (USD)', m.cost_estimate], ['Tiempos (segundos)', m.seconds]]) { const details = el('details'); details.append(el('summary', '', label), el('pre', 'report-prose', JSON.stringify(value, null, 2))); column.append(details); }
      } else column.append(el('p', 'chart-note', 'Modelo, ajustes, métricas y fuente de generación desconocidos.'));
      const raw = el('details'); raw.append(el('summary', '', 'Respuesta original'), el('pre', 'report-prose', section.source_text)); column.append(raw);
      if (doc.attempts.length) { const attempts = el('details'); attempts.append(el('summary', '', 'Intentos guardados por separado')); doc.attempts.forEach((attempt, i) => { const entry = el('details'); entry.append(el('summary', '', 'Intento ' + (i + 1)), el('pre', 'report-prose', JSON.stringify(attempt, null, 2))); attempts.append(entry); }); column.append(attempts); }
      const use = el('button', 'secondary', 'Mostrar informe ' + slot);
      use.addEventListener('click', async () => {
        state.dto = loaded.dto; state.documentId = loaded.document_id; state.lineageId = loaded.document_id; state.loadedAttempts = doc.attempts; state.attempts = []; state.cardIdentity = p?.identity || null;
        state.provenance = m ? ['Archivo abierto', p.source_basename, p.created_at, m.project, m.options.model, m.finish_reason].filter(Boolean).join(' · ') : 'Archivo abierto · ' + currentReport.origin;
        state.rawError = ''; state.filters = {}; state.verified = false;
        await api().stop_media(config.kind); await api().verify_media(config.kind, false);
        showSection(name);
      });
      column.append(use);
    }
    columns.append(column);
  }
  compare.append(columns); root.append(compare);
  const context = el('details', 'context-box'); const title = el('summary', '', 'Preparar contexto'); context.append(title, el('p', '', 'Contexto y foco acompañan al vídeo en una única solicitud explícita.'));
  context.open = true;
  if (name === 'jugadores') {
    const identity = el('div', 'clip-filters');
    state.identity ||= {name:'', team:'', jersey:'', position:''};
    for (const [key,label] of [['name','Nombre del jugador (obligatorio)'],['team','Equipo'],['jersey','Dorsal'],['position','Posición']]) {
      const wrapper = el('label', '', label); const input = el('input'); input.maxLength = 120; input.value = state.identity[key];
      input.addEventListener('input', () => { state.identity[key] = input.value; document.querySelector('.clip-generation')?.dispatchEvent(new Event('identity-change')); }); wrapper.append(input); identity.append(wrapper);
    }
    context.append(identity);
  }
  const contextGrid = el('div', 'context-grid');
  for (const [field, label, placeholder] of [['context', config.context, config.placeholder], ['prompt', 'Instrucción de trabajo', '¿Qué te gustaría investigar?']]) {
    const wrapper = el('label', '', label); const input = el('textarea'); input.rows = 2; input.placeholder = placeholder; input.value = state[field]; input.addEventListener('input', () => { state[field] = input.value; }); wrapper.append(input); contextGrid.append(wrapper);
  }
  context.append(contextGrid); root.append(context);
  root.append(mediaPanel(config.kind, state));
  root.append(clipGeneration(state, config.kind, name));
  const body = el('div', 'report-body'); root.append(body);
  drawReportBody(state, body);
}
function mediaPanel(kind, state) {
  if (!['partidos', 'jugador'].includes(kind)) throw Error('Sección de vídeo no válida.');
  const panel = reportCard('Vídeo local', 'RECORTE EN SEGUNDOS DEL ARCHIVO');
  panel.classList.add('media-panel');
  panel.append(el('p', 'chart-note', 'Reproducción local en una ventana FFplay independiente. El inicio puede saltar al fotograma clave anterior al tiempo solicitado. Pausa con la barra espaciadora y desplázate con las flechas en esa ventana. El informe no verifica la identidad del vídeo.'));
  const choose = el('button', 'secondary', 'Seleccionar vídeo');
  const name = el('p', 'media-name', 'Ningún vídeo seleccionado.');
  const playerControls = el('div', 'media-controls');
  const playLabel = el('label', '', 'Reproducir desde (s)');
  const playTime = el('input'); playTime.type = 'number'; playTime.min = '0'; playTime.step = '0.001'; playTime.value = '0'; playLabel.append(playTime);
  const play = el('button', 'secondary', 'Abrir reproductor');
  const stop = el('button', 'secondary', 'Cerrar reproductor');
  playerControls.append(playLabel, play, stop);
  const verifyLabel = el('label', 'media-verify');
  const verify = el('input'); verify.type = 'checkbox';
  verifyLabel.append(verify, document.createTextNode(' He comprobado que este vídeo corresponde al informe actual'));
  const playerStatus = el('p', 'player-status'); playerStatus.setAttribute('role', 'status');
  const controls = el('div', 'media-controls');
  function input(label) {
    const wrapper = el('label', '', label); const field = el('input');
    field.type = 'number'; field.min = '0'; field.step = '0.001'; field.placeholder = '0.000';
    wrapper.append(field); controls.append(wrapper); return field;
  }
  const start = input('Inicio (s)'); const end = input('Fin (s)');
  const trim = el('button', 'primary', 'Guardar recorte MP4');
  const cancel = el('button', 'secondary', 'Cancelar operación');
  controls.append(trim, cancel);
  const status = el('p', 'report-status'); status.setAttribute('role', 'status');
  const progress = el('progress'); progress.max = 1; progress.hidden = true;
  const extra = el('details', 'media-tools'); extra.append(el('summary', '', 'Compilación y división manual'));
  extra.append(el('p', 'chart-note', 'Una sola fuente · añade hasta 20 intervalos en el orden deseado, máximo una hora total. Se permiten solapamientos y repeticiones. La división prepara dos recortes que debes guardar por separado.'));
  const extraButtons = el('div', 'toolbar-buttons');
  const addRange = el('button', 'secondary', 'Añadir intervalo'); const compile = el('button', 'primary', 'Guardar compilación MP4');
  const middleLabel = el('label', '', 'Punto de división (s)'); const middle = el('input'); middle.type = 'number'; middle.min = '0'; middle.step = '0.001'; middleLabel.append(middle);
  const first = el('button', 'secondary', 'Preparar primera parte'); const second = el('button', 'secondary', 'Preparar segunda parte');
  const rangeList = el('ol'); let ranges = [];
  function drawRanges() { rangeList.replaceChildren(); ranges.forEach((range, index) => { const row = el('li', '', range[0] + '–' + range[1] + ' s '); const remove = el('button', 'secondary', 'Quitar'); remove.addEventListener('click', () => { ranges.splice(index, 1); drawRanges(); }); row.append(remove); rangeList.append(row); }); }
  addRange.addEventListener('click', () => { const a=Number(start.value), b=Number(end.value); if (!start.value || !end.value || !Number.isFinite(a) || !Number.isFinite(b) || a < 0 || a >= b || b > state.duration || ranges.length >= 20 || ranges.reduce((sum,r) => sum+r[1]-r[0], b-a) > 3600) { status.textContent = 'Intervalo no válido o límite de compilación alcanzado.'; return; } ranges.push([a,b]); drawRanges(); });
  compile.addEventListener('click', async () => { if (!ranges.length) { status.textContent = 'Añade intervalos de este vídeo.'; return; } compile.disabled = true; try { const result = await api().compile_media(kind, ranges); if (result.error) status.textContent = result.error; else if (result.cancelled) status.textContent = 'Guardado cancelado.'; else await refresh(); } catch (_) { status.textContent = 'No se pudo iniciar la compilación.'; } finally { compile.disabled = busy || !filename; } });
  function split(which) { const mid = Number(middle.value); if (!middle.value || !Number.isFinite(mid) || mid <= 0 || mid >= state.duration) { status.textContent = 'Introduce un punto interior al vídeo.'; return; } start.value = which === 1 ? 0 : mid; end.value = which === 1 ? mid : state.duration; status.textContent = 'Intervalo preparado. Guarda esta parte con un nombre propio y después prepara la otra.'; }
  first.addEventListener('click', () => split(1)); second.addEventListener('click', () => split(2));
  extraButtons.append(addRange, compile); extra.append(extraButtons, rangeList, middleLabel, first, second);
  if (kind === 'partidos') {
    const tools = el('details', 'media-tools'); tools.append(el('summary', '', 'Reproductor y recorte'), playerControls, playerStatus, controls, extra, progress, status);
    panel.append(choose, name, verifyLabel, tools);
  } else panel.append(choose, name, playerControls, verifyLabel, playerStatus, controls, extra, progress, status);
  let busy = false, filename = null, playing = false;
  function update(data) {
    if (!data) return;
    const priorVerified = state.verified, priorDuration = state.duration;
    if (filename !== data.filename) { ranges = []; drawRanges(); }
    busy = !!data.busy; filename = data.filename; playing = !!data.playing;
    state.verified = !!data.verified; state.duration = data.duration; state.filename = data.filename; verify.checked = state.verified;
    if (panel.isConnected) panel.dispatchEvent(new Event('clip-media-changed', {bubbles:true}));
    verify.disabled = !filename || !state.dto; play.disabled = !filename; stop.disabled = !playing;
    playerStatus.textContent = data.player_status || '';
    if (filename) playTime.max = data.duration;
    name.textContent = filename ? filename + ' · ' + Number(data.duration).toFixed(3) + ' s' : 'Ningún vídeo seleccionado.';
    status.textContent = data.status || '';
    choose.disabled = busy || state.pending; trim.disabled = compile.disabled = addRange.disabled = first.disabled = second.disabled = busy || state.pending || !filename; cancel.disabled = !busy;
    progress.hidden = !busy; if (data.progress !== null && data.progress !== undefined) progress.value = data.progress; else progress.removeAttribute('value');
    if (filename) { start.max = end.max = data.duration; }
    if (panel.isConnected && (priorVerified !== state.verified || priorDuration !== state.duration)) {
      const body = document.querySelector('.report-body'); if (body) drawReportBody(state, body);
    }
  }
  async function refresh() { try { update(await api().media_state(kind)); } catch (_) { status.textContent = 'No se pudo consultar el vídeo.'; } }
  choose.addEventListener('click', async () => {
    choose.disabled = true;
    try { const result = await api().choose_media(kind); if (result.error) status.textContent = result.error; else if (result.cancelled) status.textContent = 'Selección cancelada.'; else { ranges = []; drawRanges(); update(result); } }
    catch (_) { status.textContent = 'No se pudo seleccionar el vídeo.'; }
    finally { choose.disabled = busy || state.pending; }
  });
  play.addEventListener('click', async () => {
    if (!playTime.value || !playTime.validity.valid || Number(playTime.value) >= state.duration) { playerStatus.textContent = 'Introduce un tiempo válido del archivo.'; return; }
    const ok = await api().play_media(kind, Number(playTime.value), false);
    await refresh();
    if (!ok) playerStatus.textContent = 'No se pudo iniciar el reproductor.';
  });
  stop.addEventListener('click', async () => { await api().stop_media(kind); await refresh(); });
  verify.addEventListener('change', async () => {
    const ok = await api().verify_media(kind, verify.checked);
    state.verified = ok && verify.checked;
    verify.checked = state.verified;
    drawReportBody(state, document.querySelector('.report-body'));
  });
  trim.addEventListener('click', async () => {
    if (!start.value || !end.value || !start.validity.valid || !end.validity.valid || Number(start.value) >= Number(end.value)) { status.textContent = 'Introduce un inicio y un fin válidos en segundos del archivo.'; return; }
    trim.disabled = true;
    try { const result = await api().trim_media(kind, Number(start.value), Number(end.value)); if (result.error) status.textContent = result.error; else if (result.cancelled) status.textContent = 'Guardado cancelado.'; else await refresh(); }
    catch (_) { status.textContent = 'No se pudo iniciar el recorte.'; }
    finally { trim.disabled = busy || !filename; }
  });
  cancel.addEventListener('click', async () => { await api().cancel_trim(kind); await refresh(); });
  panel.addEventListener('select-range', event => { if (state.verified) { start.value = event.detail.start; end.value = event.detail.end; status.textContent = 'Intervalo seleccionado; revisa los tiempos y guarda el recorte.'; panel.scrollIntoView({block:'center'}); } });
  panel.addEventListener('media-refresh', refresh);
  refresh();
  const timer = setInterval(() => { if (!panel.isConnected) clearInterval(timer); else if (busy || playing) refresh(); }, 1000);
  return panel;
}
function clipGeneration(state, kind, sectionName) {
  const panel = reportCard(kind === 'clip' ? 'Analizar clip' : kind === 'jugador' ? 'Analizar jugador' : 'Analizar una mitad', 'UNA SOLICITUD EXPLÍCITA');
  panel.classList.add('clip-generation');
  panel.append(el('p', 'chart-note', 'El análisis describe únicamente lo visible. Identidades, reloj y zonas pueden ser desconocidos. No se genera al cambiar de vista.'));
  const fields = el('div', 'clip-filters');
  let half;
  if (kind === 'partidos') {
    const label = el('label', '', 'Mitad del vídeo'); half = el('select');
    half.append(new Option('Selecciona una mitad', ''), new Option('Primera mitad', 'first'), new Option('Segunda mitad', 'second'));
    half.value = state.half || ''; half.addEventListener('change', () => { state.half = half.value; sync(); }); label.append(half); fields.append(label);
    panel.append(el('p', 'chart-note', 'Selecciona un vídeo de una sola mitad. El reloj de juego es aproximado y distinto de los segundos del archivo. Cada acción genera una única solicitud.'));
  }
  const projectLabel = el('label', '', 'Proyecto'); const project = el('select'); projectLabel.append(project);
  const modelLabel = el('label', '', 'Modelo'); const model = el('select'); modelLabel.append(model);
  fields.append(projectLabel, modelLabel);
  const labels = {};
  for (const [id, label] of [['mode','Procesamiento'], ['thinking','Razonamiento'], ['resolution','Resolución'], ['fps','FPS opcional']]) {
    const wrapper = el('label', '', label); const input = id === 'fps' ? el('input') : el('select');
    if (id === 'fps') { input.type = 'number'; input.min = '0.001'; input.max = '24'; input.step = 'any'; }
    wrapper.append(input); fields.append(wrapper); labels[id] = {wrapper, input};
  }
  const button = el('button', 'primary', 'Generar análisis');
  if (document.getElementById('scenario')) {
    const mockLabel = el('label', '', 'Respuesta sintética'); const mock = el('select');
    for (const [value, text] of [['success','STOP'], ['partial','MAX_TOKENS'], ['error','Error']]) mock.append(new Option(text, value));
    mock.value = document.getElementById('scenario').value;
    mock.addEventListener('change', () => { document.getElementById('scenario').value = mock.value; });
    mockLabel.append(mock); fields.append(mockLabel);
  }
  panel.append(fields, button);
  if (state.loadedAttempts?.length) { const saved = el('details'); saved.append(el('summary', '', 'Intentos abiertos del documento')); state.loadedAttempts.forEach((attempt, i) => { const item = el('details'); item.append(el('summary', '', 'Intento guardado ' + (i + 1)), el('pre', 'report-prose', JSON.stringify(attempt, null, 2))); saved.append(item); }); panel.append(saved); }
  if (state.attempts?.length) { const history = el('details'); history.append(el('summary', '', 'Intentos de generación')); for (const attempt of state.attempts) { history.append(el('p', 'chart-note', attempt.provenance)); if (Number.isInteger(attempt.index)) { const save = el('button', 'secondary', 'Guardar este intento'); const status = el('span', 'chart-note'); save.addEventListener('click', async () => { save.disabled = true; try { const result = await api().save_attempt(kind, attempt.index); status.textContent = result.saved ? ' Resultado guardado.' : result.cancelled ? ' Guardado cancelado.' : ' ' + result.error; } catch (_) { status.textContent = ' No se pudo guardar.'; } finally { save.disabled = false; } }); history.append(save, status); } if (attempt.raw) { const raw = el('details'); raw.append(el('summary', '', 'Respuesta parcial o no validada'), el('pre', 'report-prose', attempt.raw)); history.append(raw); } } panel.append(history); }
  if (state.rawError) { const raw = el('details'); raw.append(el('summary', '', 'Respuesta parcial o no validada'), el('pre', 'report-prose', state.rawError)); panel.append(raw); }
  function choices(select, entries, value) {
    const existing = Array.from(select.options, o => [o.value, o.textContent]);
    if (JSON.stringify(existing) !== JSON.stringify(entries)) select.replaceChildren(...entries.map(([v, t]) => new Option(t, v)));
    if (select.value !== (value || '')) select.value = value || '';
  }
  let selectionPending = false;
  function sync() {
    if (!current) return;
    if (!selectionPending) choices(project, [['', 'Selecciona un proyecto'], ...current.profiles.map(p => [p.id, p.name])], current.selected);
    if (!selectionPending) choices(model, current.catalog.models.map(c => [c.model, c.model]), current.catalog.selected);
    const caps = current.catalog.models.find(c => c.model === model.value);
    for (const [id, choices] of [['mode', caps ? Object.keys(caps.modes) : []], ['thinking', caps ? caps.thinking_levels : []], ['resolution', caps ? caps.resolutions : []]]) {
      const item = labels[id]; item.wrapper.hidden = !choices.length;
      const previous = state.clipOptions?.[id];
      const selected = choices.includes(previous) ? previous : (choices.includes(id === 'mode' ? 'AGENTIC' : 'HIGH') ? (id === 'mode' ? 'AGENTIC' : 'HIGH') : choices[0] || '');
      const existing = Array.from(item.input.options, o => o.value);
      if (JSON.stringify(existing) !== JSON.stringify(choices)) item.input.replaceChildren(...choices.map(x => new Option(x,x)));
      if (item.input.value !== selected) item.input.value = selected;
      item.input.disabled = !!current.busy || !!state.pending;
    }
    labels.fps.wrapper.hidden = !(caps && caps.modes[labels.mode.input.value]?.fps);
    const fps = state.clipOptions?.fps || '';
    if (labels.fps.input.value !== fps && document.activeElement !== labels.fps.input) labels.fps.input.value = fps;
    labels.fps.input.disabled = !!current.busy || !!state.pending;
    button.disabled = selectionPending || !!state.pending || !!current.busy || !state.filename || !current.configured || !caps?.video || (kind === 'partidos' && !state.half) || (kind === 'jugador' && !state.identity?.name.trim());
    project.disabled = model.disabled = !!current.busy || !!state.pending;
  }
  project.addEventListener('change', async () => { selectionPending = true; try { await api().profile_action('select', project.value); await refresh(); } finally { selectionPending = false; sync(); } });
  model.addEventListener('change', async () => { selectionPending = true; try { await api().select_model(model.value); await refresh(); } finally { selectionPending = false; sync(); } });
  for (const [id, item] of Object.entries(labels)) item.input.addEventListener(id === 'fps' ? 'input' : 'change', () => {
    state.clipOptions = {...state.clipOptions, [id]: item.input.value}; if (id === 'mode') sync();
  });
  button.addEventListener('click', async () => {
    if (button.disabled) return;
    const caps = current.catalog.models.find(c => c.model === model.value);
    const data = {model:model.value};
    if (caps.thinking_levels.length) Object.assign(data, {mode:labels.mode.input.value, thinking:labels.thinking.input.value, resolution:labels.resolution.input.value, fps:labels.fps.wrapper.hidden || !labels.fps.input.value ? null : Number(labels.fps.input.value)});
    const requestIdentity = kind === 'jugador' ? {...state.identity} : null;
    state.pending = true; state.message = 'Iniciando análisis…'; sync();
    const status = document.querySelector('#report-view > .report-status'); if (status) status.textContent = state.message;
    try {
      if (!await (kind === 'clip' ? api().analyze_clip(state.context, state.prompt, data) : api().analyze_report(kind, state.context, state.prompt, data, state.half || null, requestIdentity))) throw Error();
      let result;
      do { await new Promise(resolve => setTimeout(resolve, 300)); result = await api().report_result(kind); } while (result.busy);
      if (!result.result) throw Error();
      const attempt = result.result;
      (state.attempts ||= []).push({index:attempt.attempt_index, documentIndex:attempt.document_attempt_index, provenance:['Intento', attempt.project, attempt.model, attempt.filename, attempt.finish_reason || (attempt.error ? 'Error' : ''), attempt.metrics, attempt.cleanup_failed ? 'No se pudo eliminar el archivo remoto' : ''].filter(Boolean).join(' · '), raw:attempt.raw || (attempt.dto?.report.sections[0].partial ? attempt.dto.report.sections[0].source_text : '')});
      if ((kind === 'partidos' || kind === 'jugador') && result.result.dto && state.dto && result.result.dto.report.sections[0].partial) {
        state.rawError = result.result.dto.report.sections[0].source_text;
        state.attemptProvenance = ['Último intento', result.result.project, result.result.model, result.result.filename, result.result.finish_reason, result.result.metrics].filter(Boolean).join(' · ');
        state.message = 'Respuesta parcial conservada; se mantiene el informe anterior.';
      } else if (result.result.dto) {
        if (kind === 'jugador') state.cardIdentity = requestIdentity;
        state.attemptProvenance = ''; state.dto = result.result.dto; state.documentId = result.result.document_id; state.filters = {}; state.verified = false; state.rawError = '';
        await api().verify_media(kind, false);
        state.provenance = ['Generación', result.result.project, result.result.model, result.result.filename, result.result.finish_reason, result.result.metrics, result.result.cleanup_failed ? 'No se pudo eliminar el archivo remoto' : ''].filter(Boolean).join(' · ');
        state.message = 'Análisis recibido. Confirma la correspondencia del vídeo para reproducir eventos.';
      } else {
        state.attemptProvenance = ['Último intento', result.result.project, result.result.model, result.result.filename, result.result.finish_reason, result.result.metrics].filter(Boolean).join(' · ');
        state.message = result.result.error || 'No se pudo analizar el clip.';
        if (result.result.raw) state.rawError = result.result.raw;
      }
    } catch (_) { state.message = 'No se pudo iniciar o completar el análisis.'; }
    finally {
      state.pending = false;
      if (activeSection === sectionName) showSection(sectionName);
    }
  });
  panel.addEventListener('identity-change', sync);
  panel.closest('#report-view')?.addEventListener('clip-media-changed', sync, {once:true});
  setTimeout(sync, 0);
  const timer = setInterval(() => { if (!panel.isConnected) clearInterval(timer); else sync(); }, 1000);
  return panel;
}
function drawReportBody(state, root) {
  root.replaceChildren();
  byId('report-view').classList.toggle('has-report', !!state.dto);
  if (state.dto && state.dto.report && state.dto.report.sections.length) renderReport(state.dto.report.sections[0], root, state, reportKinds[activeSection].kind);
  else { const empty = el('div', 'report-empty'); empty.append(el('span', 'empty-orbit', '✦'), el('h2', '', 'Tu próxima observación empieza aquí'), el('p', '', 'Importa un informe local o abre el ejemplo para conocer esta vista.')); root.append(empty); }
}
document.querySelectorAll('.nav').forEach(button => button.addEventListener('click', () => showSection(button.dataset.section)));

// Clips owns its player and layout. Other report workspaces keep their existing controls.
let clipViewChain = Promise.resolve();
let clipMount = null;
function disposeClipPlayer() {
  if (!clipMount) return;
  clipMount.dispose();
  clipMount = null;
}
function clipSeek(seconds, autoplay = false) {
  const player = clipMount;
  if (!player || !player.state.verified || !player.state.selection || player.state.sourceChanged ||
      typeof seconds !== 'number' ||
      !Number.isFinite(seconds) || seconds < 0 || seconds >= player.state.duration) return false;
  return player.seek(seconds, autoplay);
}
function mountClips() {
  disposeClipPlayer();
  const state = reportState.clips ||= {
    context:'', prompt:'', dto:null, message:'', pending:false, verified:false,
    duration:null, configOpen:true, extraOpen:false, attempts:[]
  };
  const root = byId('report-view');
  root.classList.remove('half-workspace', 'has-report');
  root.replaceChildren();
  const page = el('div', 'clip-workspace');
  page.append(el('h1', 'clip-title', 'Clips'));
  const stage = el('section', 'clip-stage');
  const dropZone = el('div', 'clip-drop'); dropZone.id = 'clip-drop';
  const choose = el('button', 'primary', 'Seleccionar vídeo…');
  const dropText = el('span', '', 'Arrastra aquí un vídeo MP4 o MOV');
  dropZone.append(dropText, choose);
  const playerArea = el('div', 'clip-player-area'); playerArea.hidden = true;
  const screen = el('div', 'clip-screen');
  const video = el('video', 'clip-video'); video.preload = 'metadata'; video.playsInline = true;
  screen.append(video);
  const controls = el('div', 'clip-player-controls');
  const play = el('button', 'secondary', '▶ Reproducir');
  const position = el('input', 'clip-position'); position.type = 'range'; position.min = '0'; position.max = '1'; position.step = '0.01'; position.value = '0'; position.setAttribute('aria-label', 'Posición del vídeo');
  const clock = el('span', 'clip-clock', '0:00 / 0:00');
  const volumeLabel = el('label', 'clip-volume', 'Volumen');
  const volume = el('input'); volume.type = 'range'; volume.min = '0'; volume.max = '1'; volume.step = '0.05'; volume.value = '1'; volumeLabel.append(volume);
  const speedLabel = el('label', 'clip-speed', 'Velocidad'); const speed = el('select');
  for (const n of [0.5, 0.75, 1, 1.25, 1.5, 2]) speed.append(new Option(n + '×', String(n)));
  speed.value = '1'; speedLabel.append(speed);
  const fullscreen = el('button', 'secondary', 'Pantalla completa');
  controls.append(play, position, clock, volumeLabel, speedLabel, fullscreen);
  const fileInfo = el('div', 'clip-file-info');
  const fileName = el('span', 'filename');
  const change = el('button', 'secondary', 'Cambiar vídeo');
  const clear = el('button', 'secondary', 'Retirar');
  fileInfo.append(fileName, change, clear);
  const playerStatus = el('p', 'clip-player-status'); playerStatus.setAttribute('role','status');
  const fallback = el('button', 'secondary', 'Abrir en FFplay'); fallback.hidden = true;
  playerArea.append(screen, controls, fileInfo, playerStatus, fallback);
  stage.append(playerArea, dropZone);
  page.append(stage);
  const setup = el('div', 'clip-setup');
  const saved = el('div', 'clip-saved-slot');
  const body = el('div', 'clip-results');
  const footer = el('div', 'clip-footer');
  page.append(setup, saved, body, footer); root.append(page);
  let selection = null, previewUrl = null, failed = false, disposed = false, lastVerified = false, lastAssociation = '';
  let refreshPending = false, busyMedia = false;
  const safeTime = () => Number.isFinite(video.currentTime) ? video.currentTime : 0;
  function showClock() {
    const duration = Number.isFinite(video.duration) ? video.duration : (state.duration || 0);
    position.max = String(Math.max(duration, 1)); position.value = String(safeTime());
    clock.textContent = stamp(safeTime()) + ' / ' + stamp(duration);
    play.textContent = video.paused ? '▶ Reproducir' : 'Ⅱ Pausar';
    state.clipVisuals?.sync(safeTime());
  }
  async function seek(seconds, autoplay) {
    if (failed || !previewUrl || !Number.isFinite(seconds) || seconds < 0 ||
        seconds >= state.duration || !Number.isFinite(video.duration) || seconds >= video.duration) return false;
    const requested = selection, source = previewUrl;
    try {
      const verified = await api().verify_clip_source(requested);
      const media = await api().media_state('clip');
      if (disposed || !verified || !media.verified || media.source_changed || media.selection !== requested ||
          selection !== requested || previewUrl !== source || !state.verified ||
          !state.selection) {
        update(media); return false;
      }
      video.currentTime = seconds;
      if (autoplay) await video.play();
      showClock(); return true;
    } catch (_) { playerStatus.textContent = 'No se pudo mover la reproducción.'; return false; }
  }
  function unload() {
    video.pause(); video.removeAttribute('src'); video.load();
    previewUrl = null; failed = false;
  }
  function update(data) {
    if (disposed || !data) return;
    const next = data.selection || null;
    const url = data.preview_url || null;
    const changed = selection !== next || previewUrl !== url;
    if (changed) {
      unload(); selection = next; previewUrl = url;
      controls.hidden = false; fallback.hidden = true; playerStatus.textContent = '';
      if (url) { video.src = url; video.load(); }
      state.verified = false;
    }
    state.selection = next; state.duration = data.duration || null; state.filename = data.filename || null;
    state.sourceChanged = !!data.source_changed;
    state.verified = !!data.verified; state.association = data.association || 'unknown';
    state.associationBasis = data.association_basis; busyMedia = !!data.busy;
    playerArea.hidden = !state.filename; dropZone.classList.toggle('compact-drop', !!state.filename);
    dropText.textContent = state.filename ? 'O arrastra otro vídeo aquí' : 'Arrastra aquí un vídeo MP4 o MOV';
    choose.hidden = !!state.filename;
    fileName.textContent = state.filename ? state.filename + ' · ' + stamp(state.duration) : '';
    choose.disabled = change.disabled = clear.disabled = !!state.pending || busyMedia || !!current?.busy;
    if (data.status?.includes('archivo cambió')) {
      playerStatus.textContent = data.status; fallback.hidden = true; controls.hidden = true;
    }
    if (data.synthetic && state.filename) playerStatus.textContent = 'Vista previa sintética del navegador.';
    if (!url && state.filename && !state.sourceChanged) {
      failed = true; controls.hidden = true; fallback.hidden = false;
      playerStatus.textContent = 'Vista integrada no disponible. Puedes abrir el vídeo con FFplay.';
    }
    if (changed || lastVerified !== state.verified || lastAssociation !== state.association) {
      lastVerified = state.verified; lastAssociation = state.association;
      drawClipResults(state, body); drawClipFooter(state, footer);
    }
    syncClipSetup(state);
    showClock();
  }
  async function refreshMedia() {
    if (disposed || refreshPending) return;
    refreshPending = true;
    try { update(await api().media_state('clip')); }
    catch (_) { if (!disposed) playerStatus.textContent = 'No se pudo consultar el vídeo.'; }
    finally { refreshPending = false; }
  }
  async function select() {
    choose.disabled = change.disabled = true;
    try {
      await clipViewChain;
      const result = await api().choose_media('clip');
      if (result?.error) playerStatus.textContent = result.error;
      else if (result?.cancelled) playerStatus.textContent = 'Selección cancelada.';
      else { playerStatus.textContent = ''; update(result); }
    } catch (_) { playerStatus.textContent = 'No se pudo seleccionar el vídeo.'; }
    finally { choose.disabled = change.disabled = !!state.pending || busyMedia; }
  }
  choose.addEventListener('click', select); change.addEventListener('click', select);
  clear.addEventListener('click', async () => {
    try { if (await api().clear_clip_media()) await refreshMedia(); }
    catch (_) { playerStatus.textContent = 'No se pudo retirar el vídeo.'; }
  });
  for (const event of ['dragenter','dragover']) dropZone.addEventListener(event, e => { e.preventDefault(); dropZone.classList.add('over'); });
  for (const event of ['dragleave','drop']) dropZone.addEventListener(event, e => { e.preventDefault(); dropZone.classList.remove('over'); });
  // GTK supplies the native descriptor. The browser demo consumes only a synthetic filename.
  dropZone.addEventListener('drop', () => setTimeout(refreshMedia, 700));
  play.addEventListener('click', async () => {
    try { if (video.paused) await video.play(); else video.pause(); }
    catch (_) { playerStatus.textContent = 'No se pudo reproducir el vídeo.'; }
    showClock();
  });
  position.addEventListener('input', () => { if (Number.isFinite(video.duration)) video.currentTime = Number(position.value); showClock(); });
  volume.addEventListener('input', () => { video.volume = Number(volume.value); });
  speed.addEventListener('change', () => { video.playbackRate = Number(speed.value); });
  fullscreen.addEventListener('click', async () => {
    try {
      if (document.fullscreenElement || document.webkitFullscreenElement) {
        const exit = document.exitFullscreen || document.webkitExitFullscreen; await exit.call(document);
      } else {
        const enter = playerArea.requestFullscreen || playerArea.webkitRequestFullscreen;
        if (!enter) throw Error();
        await enter.call(playerArea);
      }
    } catch (_) { playerStatus.textContent = 'Pantalla completa no disponible en este entorno.'; }
  });
  for (const event of ['timeupdate','durationchange','play','pause','ended','loadedmetadata']) video.addEventListener(event, showClock);
  video.addEventListener('error', () => {
    if (!previewUrl || disposed) return;
    failed = true; controls.hidden = true; fallback.hidden = false;
    playerStatus.textContent = 'Este códec no se pudo reproducir en WebKit. Puedes probar FFplay.';
  });
  fallback.addEventListener('click', async () => {
    try {
      const t = Math.min(safeTime(), Math.max(0, (state.duration || 0) - .01));
      const ok = await api().play_media('clip', t, false);
      playerStatus.textContent = ok ? 'FFplay iniciado. Usa sus controles en la ventana externa.' : 'No se pudo iniciar FFplay.';
    } catch (_) { playerStatus.textContent = 'No se pudo iniciar FFplay.'; }
  });
  clipMount = {state, seek, time: safeTime, dispose() {
    disposed = true; clearInterval(timer); state.clipVisuals?.dispose(); state.clipVisuals = null; unload(); page.remove();
  }};
  page.addEventListener('clip-refresh', refreshMedia);
  page.addEventListener('clip-chart-change', () => requestAnimationFrame(() => state.exportSync?.()));
  drawClipSetup(state, setup); drawClipSaved(state, saved); drawClipResults(state, body); drawClipFooter(state, footer);
  const timer = setInterval(() => { refreshMedia(); syncClipSetup(state); }, 800);
  clipViewChain.then(refreshMedia);
}

function drawClipSetup(state, root) {
  root.replaceChildren();
  const card = el('section', 'clip-section');
  const details = el('details', 'clip-config'); details.open = state.configOpen !== false;
  const summary = el('summary', '', state.lastSetup ? 'Configuración · ' + state.lastSetup : 'Configuración del análisis');
  details.append(summary);
  const fields = el('div', 'clip-fields');
  const field = (label, node) => { const wrap = el('label', '', label); wrap.append(node); fields.append(wrap); return wrap; };
  const project = el('select'), model = el('select');
  field('Proyecto', project); field('Modelo', model);
  const inputs = {};
  for (const [id, label] of [['mode','Procesamiento'],['thinking','Razonamiento'],['resolution','Resolución'],['fps','FPS opcionales']]) {
    const node = el(id === 'fps' ? 'input' : 'select');
    if (id === 'fps') { node.type = 'number'; node.min = '0.001'; node.max = '24'; node.step = 'any'; node.placeholder = 'Sin especificar'; }
    inputs[id] = {node, wrap:field(label, node)};
  }
  details.append(fields);
  details.addEventListener('toggle', () => { if (details.isConnected) state.configOpen = details.open; });
  const extra = el('details', 'clip-extra'); extra.open = !!state.extraOpen;
  extra.append(el('summary', '', 'Instrucciones adicionales (opcionales)'));
  for (const [key,label,placeholder] of [['context','Contexto','Información que ayude a interpretar la secuencia…'],['prompt','Foco','Qué quieres investigar…']]) {
    const wrap = el('label', '', label); const input = el('textarea'); input.rows = 2; input.maxLength = 20000; input.placeholder = placeholder; input.value = state[key] || '';
    input.addEventListener('input', () => { state[key] = input.value; }); wrap.append(input); extra.append(wrap);
  }
  extra.addEventListener('toggle', () => { if (extra.isConnected) state.extraOpen = extra.open; });
  const action = el('div', 'clip-action');
  const analyze = el('button', 'primary', state.dto ? 'Analizar de nuevo' : 'Analizar clip');
  const status = el('span', 'report-status', state.message); status.setAttribute('role','status');
  const progress = el('progress'); progress.hidden = true;
  action.append(analyze, progress, status); card.append(details, extra, action); root.append(card);
  let selecting = false;
  function choices(node, entries, value) {
    const existing = Array.from(node.options, o => [o.value, o.textContent]);
    if (JSON.stringify(existing) !== JSON.stringify(entries)) node.replaceChildren(...entries.map(([v,t]) => new Option(t,v)));
    node.value = value || '';
  }
  function sync() {
    if (!current) return;
    if (!selecting) {
      choices(project, [['','Selecciona un proyecto'], ...current.profiles.map(p => [p.id,p.name])], current.selected);
      choices(model, current.catalog.models.map(c => [c.model,c.model]), current.catalog.selected);
    }
    const caps = current.catalog.models.find(c => c.model === model.value);
    for (const [id, values, preferred] of [
      ['mode', caps ? Object.keys(caps.modes) : [], 'AGENTIC'],
      ['thinking', caps?.thinking_levels || [], 'HIGH'],
      ['resolution', caps?.resolutions || [], 'HIGH']
    ]) {
      const item = inputs[id], old = state.clipOptions?.[id];
      const selected = values.includes(old) ? old : values.includes(preferred) ? preferred : values[0] || '';
      choices(item.node, values.map(v => [v,v]), selected);
      item.wrap.hidden = !values.length;
    }
    const fps = inputs.fps, fpsAllowed = !!caps?.modes[inputs.mode.node.value]?.fps;
    fps.wrap.hidden = !fpsAllowed;
    if (document.activeElement !== fps.node) fps.node.value = state.clipOptions?.fps || '';
    const locked = selecting || state.pending || !!current.busy;
    project.disabled = model.disabled = locked;
    for (const item of Object.values(inputs)) item.node.disabled = locked;
    analyze.disabled = locked || !state.filename || state.sourceChanged || !current.configured || !caps?.video;
    analyze.textContent = state.dto ? 'Analizar de nuevo' : 'Analizar clip';
    progress.hidden = !state.pending;
    if (state.pending) {
      const elapsed = Math.max(0, Math.floor((Date.now() - state.startedAt) / 1000));
      status.textContent = (current.status || 'Analizando…') + ' · ' + stamp(elapsed);
    } else status.textContent = state.message || '';
    state.setupData = () => {
      const data = {model:model.value};
      if (caps?.thinking_levels.length) Object.assign(data, {
        mode:inputs.mode.node.value, thinking:inputs.thinking.node.value,
        resolution:inputs.resolution.node.value,
        fps:fpsAllowed && fps.node.value ? Number(fps.node.value) : null
      });
      return data;
    };
    state.checkFps = () => fps.wrap.hidden || !fps.node.value || fps.node.validity.valid && Number(fps.node.value) > 0;
  }
  state.syncSetup = sync;
  for (const [node, action] of [[project, () => api().profile_action('select', project.value || null)],
                                  [model, () => api().select_model(model.value)]]) {
    node.addEventListener('change', async () => {
      selecting = true;
      try { await action(); revision = -1; await refresh(); }
      catch (_) { state.message = 'No se pudo actualizar la configuración.'; }
      finally { selecting = false; sync(); }
    });
  }
  for (const [id, item] of Object.entries(inputs)) item.node.addEventListener(id === 'fps' ? 'input' : 'change', () => {
    state.clipOptions = {...state.clipOptions, [id]:item.node.value};
    if (id === 'mode' && !capsFps()) state.clipOptions.fps = '';
    sync();
  });
  function capsFps() { return !!current?.catalog.models.find(c => c.model === model.value)?.modes[inputs.mode.node.value]?.fps; }
  analyze.addEventListener('click', async () => {
    if (analyze.disabled || !state.checkFps()) { state.message = 'Revisa los FPS opcionales.'; sync(); return; }
    const data = state.setupData(), projectName = current.profiles.find(p => p.id === current.selected)?.name || '';
    const selection = state.selection;
    state.pending = true; state.startedAt = Date.now(); state.message = 'Iniciando análisis…'; sync();
    try {
      if (!await api().analyze_clip(state.context, state.prompt, data)) throw Error();
      let response;
      do { await new Promise(resolve => setTimeout(resolve, 300)); response = await api().report_result('clip'); } while (response.busy);
      const attempt = response.result;
      if (!attempt) throw Error();
      (state.attempts ||= []).push({index:attempt.attempt_index, documentIndex:attempt.document_attempt_index,
        provenance:[attempt.project, attempt.model, attempt.filename, attempt.finish_reason || 'Error'].filter(Boolean).join(' · '),
        raw:attempt.raw || ''});
      if (attempt.dto) {
        state.dto = attempt.dto; state.documentId = attempt.document_id; state.rawError = '';
        state.resultSelection = attempt.selection || selection;
      state.verified = !!state.verified;
        state.provenance = ['Generación', attempt.project, attempt.model, attempt.filename, attempt.finish_reason].filter(Boolean).join(' · ');
        state.metrics = attempt.metrics || '';
        state.lastSetup = [projectName, data.model, data.mode, data.thinking, data.resolution, data.fps && (data.fps + ' FPS')].filter(Boolean).join(' · ');
        state.message = attempt.finish_reason === 'MAX_TOKENS' ? 'Respuesta parcial conservada.' : 'Análisis recibido.';
        if (attempt.finish_reason === 'STOP') { state.configOpen = false; state.extraOpen = false; }
      } else {
        state.message = attempt.error || 'No se pudo analizar el clip.';
        if (attempt.raw) state.rawError = attempt.raw;
      }
    } catch (_) { state.message = 'No se pudo iniciar o completar el análisis.'; }
    finally { state.pending = false; if (activeSection === 'clips' && clipMount?.state === state) refreshClipsPanels(state); }
  });
  sync();
}
function syncClipSetup(state) { state.syncSetup?.(); }
function refreshClipsPanels(state) {
  const page = document.querySelector('.clip-workspace'); if (!page) return;
  drawClipSetup(state, page.querySelector('.clip-setup'));
  drawClipSaved(state, page.querySelector('.clip-saved-slot'));
  drawClipResults(state, page.querySelector('.clip-results'));
  drawClipFooter(state, page.querySelector('.clip-footer'));
  document.querySelector('.clip-workspace')?.dispatchEvent(new Event('clip-refresh'));
}

function drawClipSaved(state, root) {
  root.replaceChildren();
  const details = el('details', 'clip-saved'); details.append(el('summary', '', 'Abrir análisis guardado o importar informe'));
  const actions = el('div', 'toolbar-buttons'); const status = el('span', 'report-status'); status.setAttribute('role','status');
  for (const [label, method] of [['Abrir análisis guardado','open_saved_result'], ['Importar informe','choose_report'], ['Ver ejemplo','report_fixture']]) {
    const button = el('button', 'secondary', label);
    button.addEventListener('click', async () => {
      button.disabled = true;
      try {
        const result = await api()[method]('clip');
        if (result?.error) { status.textContent = result.error; return; }
        if (result?.cancelled) { status.textContent = 'Apertura cancelada.'; return; }
        const dto = result?.dto || result;
        if (!dto?.report?.sections?.length || dto.report.sections[0].kind !== 'clip') throw Error();
        const documentId = result.document_id || dto.document_id;
        if (!await api().activate_clip_document(documentId)) throw Error();
        state.dto = dto; state.documentId = documentId;
        state.lineageId = result.document ? result.document_id : null;
        state.attempts = []; state.loadedAttempts = result.document?.attempts || [];
        state.resultSelection = null; state.verified = false; state.rawError = ''; state.lastSetup = '';
        const provenance = result.document?.current?.result?.provenance;
        const meta = provenance?.metadata;
        state.provenance = meta ? ['Archivo abierto', provenance.source_basename, meta.project, meta.options?.model, meta.finish_reason].filter(Boolean).join(' · ') : 'Informe local importado';
        state.metrics = meta ? JSON.stringify({usage:meta.usage, seconds:meta.seconds, cost_estimate:meta.cost_estimate}, null, 2) : '';
        state.configOpen = false; state.extraOpen = false; state.message = 'Informe abierto.';
        refreshClipsPanels(state);
      } catch (_) { status.textContent = 'No se pudo abrir el informe.'; }
      finally { button.disabled = false; }
    });
    actions.append(button);
  }
  details.append(actions, status);
  if (state.loadedAttempts?.length) {
    const history = el('details'); history.append(el('summary', '', 'Intentos del archivo'));
    for (const [index, attempt] of state.loadedAttempts.entries()) {
      const row = el('details'); row.append(el('summary', '', 'Intento ' + (index + 1)), el('pre', 'report-prose', JSON.stringify(attempt, null, 2))); history.append(row);
    }
    details.append(history);
  }
  root.append(details);
}

function drawClipResults(state, root) {
  if (!root) return;
  state.clipVisuals?.dispose();
  state.clipVisuals = null;
  root.replaceChildren();
  if (!state.dto?.report?.sections?.length) return;
  const section = state.dto.report.sections[0];
  const heading = el('h2', 'clip-results-title', 'Resultado'); root.append(heading);
  if (state.provenance) root.append(el('p', 'chart-note', state.provenance));
  if (section.advanced_clip) {
    renderReport(section, root, state, 'clip');
  } else {
    const card = reportCard('Lectura del clip', section.partial ? 'PARCIAL' : 'INFORME');
    if (section.partial) card.append(el('p', 'partial-banner', 'Respuesta parcial · La evidencia puede estar incompleta.'));
    const prose = el('div', 'report-prose');
    if (section.narrative?.length) for (const item of section.narrative) prose.append(el('p', '', item.text));
    else if (section.source_text) renderMarkdown(section.source_text, prose);
    card.append(prose);
    if (section.limitations?.length) card.append(el('p', 'limitations', section.limitations.join(' · ')));
    const raw = el('details'); raw.append(el('summary', '', 'Respuesta original'), el('pre', 'report-prose', section.source_text || '')); card.append(raw);
    root.append(card);
  }
  if (state.filename && state.association !== 'mismatch') {
    const label = el('label', 'media-verify clip-verify'); const check = el('input'); check.type = 'checkbox'; check.checked = !!state.verified;
    label.append(check, document.createTextNode(state.verified
      ? ' Vídeo verificado por contenido · SHA-256' + (state.associationBasis === 'user_confirmed' ? ' · Confirmado por el usuario' : '')
      : ' He comprobado que este vídeo corresponde al informe'));
    check.addEventListener('change', async () => {
      const wanted = check.checked;
      try {
        const ok = await api().verify_media('clip', wanted, state.selection);
        state.verified = !!ok && wanted; check.checked = state.verified;
        if (state.verified) state.resultSelection = state.selection;
        drawClipResults(state, root);
      } catch (_) { check.checked = false; state.verified = false; }
    });
    root.append(label);
  } else if (state.filename) {
    root.append(el('p', 'chart-note', state.verified
      ? 'Vídeo verificado por contenido' + (state.associationBasis === 'user_confirmed' ? ' · Asociación confirmada por el usuario' : ' · SHA-256')
      : 'Este vídeo no coincide con el original del informe. Selecciona el vídeo correspondiente.'));
  }
  const advanced = section.advanced_clip;
  if (advanced) {
    const host = el('div', 'clip-visuals-slot'); root.append(host);
    if (state.tacticsSource !== advanced) {
      state.tacticsSource = advanced; state.tacticsView = {};
    }
    state.clipVisuals = ClipVisuals.render(host, advanced, state.dto.clip_visualizations?.[section.id], {
      duration: section.duration_s ?? advanced.metadata?.duration_s,
      currentTime: () => clipMount?.time() || 0,
      saved: state.tacticsView,
      verified: () => !!state.verified && !!state.selection,
      canSeek: t => !!state.verified && !!state.selection &&
        Number.isFinite(t) && t >= 0 && t < state.duration && !state.sourceChanged,
      seek: t => clipSeek(t)
    });
  }
  const evidence = advanced?.evidence || [];
  if (evidence.length) {
    const card = reportCard('Buscar evidencias', 'SEGUNDOS DEL ARCHIVO');
    const search = el('input', 'clip-evidence-search');
    search.type = 'search'; search.placeholder = 'Buscar por observación o identificador';
    search.setAttribute('aria-label', 'Buscar evidencias');
    const list = el('div', 'clip-evidence-list');
    const update = () => {
      list.replaceChildren();
      const query = search.value.trim().toLocaleLowerCase();
      const matches = evidence.filter(item => [item.id, item.observation].join(' ').toLocaleLowerCase().includes(query));
      for (const item of matches) {
        const row = el('div', 'clip-event');
        const jump = el('button', 'secondary clip-jump', stamp(item.start_s));
        jump.disabled = !state.verified || state.sourceChanged || item.start_s >= state.duration;
        jump.title = 'Ir a esta evidencia';
        jump.addEventListener('click', () => clipSeek(item.start_s));
        const text = el('div', 'clip-event-text');
        text.append(el('strong', '', item.id), el('p', '', item.observation || ''));
        row.append(jump, text); list.append(row);
      }
      if (!matches.length) list.append(el('p', 'chart-note', 'No hay evidencias que coincidan.'));
    };
    search.addEventListener('input', update); update();
    card.append(search, list); root.append(card);
  }
  const events = advanced?.events || section.events || [];
  if (events.length) {
    const timeline = reportCard('Línea de tiempo', 'SEGUNDOS DEL ARCHIVO');
    const types = new Map((advanced?.event_types || []).map(x => [x.id, x.label]));
    const list = el('div', 'clip-timeline');
    for (const event of [...events].sort((a,b) => a.time_s-b.time_s)) {
      const row = el('div', 'clip-event');
      const jump = el('button', 'secondary clip-jump', stamp(event.time_s));
      jump.title = 'Ir a este momento del vídeo'; jump.disabled = !state.verified || event.time_s >= state.duration;
      jump.addEventListener('click', () => clipSeek(event.time_s));
      const text = el('div', 'clip-event-text');
      text.append(el('strong', '', event.type || types.get(event.type_id) || 'Evento'));
      if (event.description) text.append(el('p', '', event.description));
      row.append(jump, text);
      list.append(row);
    }
    timeline.append(list); root.append(timeline);
  }
  const structured = el('details', 'clip-structured'); structured.append(el('summary', '', 'Datos estructurados del informe'),
    el('pre', 'report-prose', JSON.stringify(advanced || section, null, 2))); root.append(structured);
}

function drawClipFooter(state, root) {
  root.replaceChildren();
  if (!state.dto && !state.attempts?.length) return;
  if (state.metrics) {
    const metrics = el('details', 'clip-metrics'); metrics.append(el('summary', '', 'Uso, coste y tiempos'), el('pre', 'report-prose', state.metrics)); root.append(metrics);
  }
  if (state.documentId) {
    const save = el('button', 'secondary', 'Guardar informe e intentos…');
    const status = el('span', 'report-status'); status.setAttribute('role','status');
    save.addEventListener('click', async () => {
      save.disabled = true;
      try {
        const indexes = (state.attempts || []).map(a => a.documentIndex).filter(Number.isInteger);
        const result = await api().save_document('clip', state.documentId, indexes, state.lineageId || null);
        status.textContent = result.saved ? 'Informe guardado.' : result.cancelled ? 'Guardado cancelado.' : result.error;
      } catch (_) { status.textContent = 'No se pudo guardar.'; }
      finally { save.disabled = false; }
    });
    root.append(save, status);
    drawClipExport(state, root);
  }
}

function drawClipExport(state, root) {
  const section = state.dto?.report?.sections?.[0];
  if (!section) return;
  const available = state.clipVisuals?.available || [];
  const extra = !!section.advanced_clip?.custom_answer_markdown;
  if (state.exportDocumentId !== state.documentId) {
    state.exportDocumentId = state.documentId; state.exportChoices = [];
    state.exportPdfKeys = [];
  }
  const details = el('details', 'clip-export');
  details.append(el('summary', '', 'Exportar informe y gráficos'));
  details.open = !!state.exportOpen;
  details.addEventListener('toggle', () => { if (details.isConnected) state.exportOpen = details.open; });
  details.append(el('p', 'chart-note', 'Selecciona los archivos. Varias salidas se guardan en un ZIP local.'));
  const formats = el('div', 'clip-export-formats');
  const names = [['pdf','PDF con gráficos'],['report','Informe Markdown'],['extra','Respuesta al foco Markdown'],
    ['png','Gráfico visible PNG'],['svg','Gráfico visible SVG'],['original','Vídeo original intacto'],['json','JSON técnico']];
  const choice = new Set(state.exportChoices || []);
  function check(parent, label, checked, onChange, disabled = false) {
    const wrap = el('label', 'clip-export-check'), input = el('input'); input.type = 'checkbox';
    input.checked = checked; input.disabled = disabled;
    input.addEventListener('change', () => onChange(input.checked)); wrap.append(input, document.createTextNode(label)); parent.append(wrap);
    return input;
  }
  const graphLabel = el('p', 'chart-note');
  const pdfBox = el('details', 'clip-export-sub'); pdfBox.append(el('summary', '', 'Gráficos incluidos en el PDF'));
  const pdfList = el('div', 'clip-export-formats'); pdfBox.append(pdfList);
  const pdfKeys = new Set(state.exportPdfKeys || []);
  const pdfInputs = new Map();
  for (const chart of available) {
    pdfInputs.set(chart.id, check(pdfList, chart.id + ' · ' + chart.name, pdfKeys.has(chart.id), on => {
      if (on) pdfKeys.add(chart.id); else pdfKeys.delete(chart.id);
      state.exportPdfKeys = [...pdfKeys]; sync();
    }));
  }
  const run = el('button', 'primary', 'Guardar selección…'), cancel = el('button', 'secondary', 'Cancelar exportación');
  const status = el('p', 'report-status'); status.setAttribute('role','status');
  const progress = el('progress'); progress.max = 1; progress.hidden = true;
  let busy = false, polling = false;
  for (const [id,label] of names) {
    const disabled = (id === 'extra' && !extra) || (['png','svg'].includes(id) && !available.length);
    check(formats, label, choice.has(id), on => {
      if (on) choice.add(id); else choice.delete(id);
      state.exportChoices = [...choice];
      if (id === 'pdf' && on && !pdfKeys.size) {
        const key = state.clipVisuals?.snapshot()?.id || available[0]?.id;
        if (key) { pdfKeys.add(key); pdfInputs.get(key).checked = true; state.exportPdfKeys = [...pdfKeys]; }
      }
      sync();
    }, disabled);
  }
  function sync() {
    const chart = state.clipVisuals?.snapshot();
    graphLabel.textContent = chart ? 'Gráfico visible · ' + chart.note : 'No hay un gráfico visible con estos filtros.';
    pdfBox.hidden = !choice.has('pdf') || !available.length;
    run.disabled = busy || !choice.size || ((choice.has('png') || choice.has('svg')) && !chart)
      || (choice.has('pdf') && available.length > 0 && !pdfKeys.size)
      || (choice.has('original') && !state.verified);
    cancel.disabled = !busy; progress.hidden = !busy;
  }
  state.exportSync = sync;
  function chartFor(id) {
    const currentChart = state.clipVisuals?.snapshot();
    if (currentChart?.id === id) return currentChart;
    const host = el('div');
    const data = section.advanced_clip;
    const flags = state.dto.clip_visualizations?.[section.id];
    const saved = {key:id, filter:{...(state.tacticsView?.filter || {})}, selected:''};
    const visual = ClipVisuals.render(host, data, flags, {duration:section.duration_s ?? data?.metadata?.duration_s,
      saved, currentTime:() => clipMount?.time() || 0});
    const snapshot = visual?.snapshot(); visual?.dispose(); return snapshot;
  }
  async function poll() {
    if (polling) return;
    polling = true;
    try {
      do {
        const data = await api().clip_export_state();
        busy = !!data.busy; status.textContent = data.status || '';
        if (Number.isFinite(data.progress)) progress.value = data.progress; else progress.removeAttribute('value');
        sync();
        if (busy) await new Promise(resolve => setTimeout(resolve, 500));
      } while (busy && details.isConnected);
    } catch (_) { busy = false; status.textContent = 'No se pudo consultar la exportación.'; sync(); }
    finally { polling = false; }
  }
  run.addEventListener('click', async () => {
    busy = true; sync();
    try {
      const chart = state.clipVisuals?.snapshot() || null;
      const pdfCharts = choice.has('pdf') ? [...pdfKeys].map(chartFor) : [];
      if (pdfCharts.some(c => !c)) throw Error('Algún gráfico no tiene datos con los filtros actuales.');
      const result = await api().export_clip(state.documentId, [...choice], chart, pdfCharts, state.selection);
      if (result.error || result.cancelled) { busy = false; status.textContent = result.error || 'Guardado cancelado.'; sync(); }
      else if (result.started) { status.textContent = 'Preparando exportación…'; await poll(); }
      else throw Error();
    } catch (error) { busy = false; status.textContent = error.message || 'No se pudo exportar.'; sync(); }
  });
  cancel.addEventListener('click', async () => { await api().cancel_clip_export(); });
  details.append(formats, graphLabel, pdfBox, run, cancel, progress, status);
  root.append(details); sync();
  api().clip_export_state().then(data => { if (data.busy && details.isConnected) poll(); }).catch(() => {});
}
