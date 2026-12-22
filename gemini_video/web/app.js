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
  const pattern = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\n]+\*|!?\[[^\]\n]*\]\([^\n)]*\))/g;
  let end = 0;
  for (const match of text.matchAll(pattern)) {
    parent.append(document.createTextNode(text.slice(end, match.index)));
    const token = match[0];
    let node;
    if (token.startsWith('`')) {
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
function renderMarkdown(text) {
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
      const cells = row => row.trim().replace(/^\||\|$/g, '').split('|').map(cell => cell.trim());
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
      index--; table.append(body); fragment.append(table); list = null; continue;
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
  byId('output').replaceChildren(fragment);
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
  panel.append(overview);
  if (kind === 'jugador') panel.append(playerCard(section, state));
  const rows = el('div', 'report-grid');
  const timeline = reportCard('Línea de tiempo', (section.events || []).length + ' EVENTOS OBSERVADOS');
  const list = el('div', 'timeline');
  if ((kind === 'clip' || kind === 'partidos' || kind === 'jugador') && (section.events || []).length) {
    const filters = el('div', 'clip-filters');
    for (const [key, label, values] of [
      ['team', 'Equipo', [...teams.values()].map(t => [t.id, t.name])],
      ['player', 'Jugador', [...players.values()].map(p => [p.id, (p.name || 'Jugador') + (p.jersey !== undefined ? ' #' + p.jersey : '')]).concat(section.events.some(e => (e.participants || []).some(p => p.unknown)) ? [['__unknown', 'Participante desconocido']] : [])],
      ['type', 'Tipo', [...new Set(section.events.map(e => e.type))].map(x => [x, x])]]) {
      const wrapper = el('label', '', label); const select = el('select');
      select.append(new Option('Todos', ''), ...values.map(([id, name]) => new Option(name, id)));
      select.value = (state.filters || {})[key] || '';
      select.addEventListener('change', () => { state.filters = {...state.filters, [key]: select.value}; drawReportBody(state, root); });
      wrapper.append(select); filters.append(wrapper);
    }
    timeline.append(filters);
  }
  const filters = state.filters || {};
  for (const event of [...(section.events || [])].sort((a,b) => a.time_s-b.time_s)) {
    if ((kind === 'clip' || kind === 'partidos' || kind === 'jugador') && ((filters.team && event.team_id !== filters.team) || (filters.type && event.type !== filters.type) || (filters.player && !(event.participants || []).some(p => filters.player === '__unknown' ? p.unknown : p.player_id === filters.player)))) continue;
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
      if (event.end_s !== undefined && event.end_s <= state.duration && event.end_s > event.time_s) {
        const select = el('button', 'secondary', 'Seleccionar recorte');
        select.addEventListener('click', () => document.querySelector('.media-panel')?.dispatchEvent(new CustomEvent('select-range', {detail:{start:event.time_s, end:event.end_s}})));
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
    const chart = reportCard('Tipos de evento', 'RECUENTO OBSERVADO');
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
  rows.append(side); panel.append(rows); root.append(panel);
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
  if (activeSection !== name && activeSection !== 'playground') api().stop_media(reportKinds[activeSection].kind);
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
        state.dto = result; state.cardIdentity = null; state.provenance = ''; state.rawError = ''; state.filters = {};
        const checkbox = document.querySelector('.media-verify input');
        if (activeSection === name && checkbox) { checkbox.checked = false; checkbox.disabled = !state.duration; }
        state.message = importFile ? 'Informe importado.' : 'Ejemplo sintético cargado.';
      }
    } catch (_) {
      state.message = importFile ? 'No se pudo importar el informe.' : 'No se pudo cargar el ejemplo.';
    } finally {
      state.pending = false;
      if (activeSection === name) {
        const view = byId('report-view');
        view.querySelectorAll('.toolbar-buttons button').forEach(button => { button.disabled = false; });
        view.querySelector('.report-status').textContent = state.message;
        drawReportBody(state, view.querySelector('.report-body'));
      }
    }
  }
  example.addEventListener('click', () => loadReport(false));
  open.addEventListener('click', () => loadReport(true));
  buttons.append(example, open); toolbar.append(summary, buttons); root.append(toolbar, message);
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
  const cancel = el('button', 'secondary', 'Cancelar recorte');
  controls.append(trim, cancel);
  const status = el('p', 'report-status'); status.setAttribute('role', 'status');
  const progress = el('progress'); progress.max = 1; progress.hidden = true;
  if (kind === 'partidos') {
    const tools = el('details', 'media-tools'); tools.append(el('summary', '', 'Reproductor y recorte'), playerControls, playerStatus, controls, progress, status);
    panel.append(choose, name, verifyLabel, tools);
  } else panel.append(choose, name, playerControls, verifyLabel, playerStatus, controls, progress, status);
  let busy = false, filename = null, playing = false;
  function update(data) {
    if (!data) return;
    const priorVerified = state.verified, priorDuration = state.duration;
    busy = !!data.busy; filename = data.filename; playing = !!data.playing;
    state.verified = !!data.verified; state.duration = data.duration; state.filename = data.filename; verify.checked = state.verified;
    if (panel.isConnected) panel.dispatchEvent(new Event('clip-media-changed', {bubbles:true}));
    verify.disabled = !filename || !state.dto; play.disabled = !filename; stop.disabled = !playing;
    playerStatus.textContent = data.player_status || '';
    if (filename) playTime.max = data.duration;
    name.textContent = filename ? filename + ' · ' + Number(data.duration).toFixed(3) + ' s' : 'Ningún vídeo seleccionado.';
    status.textContent = data.status || '';
    choose.disabled = busy || state.pending; trim.disabled = busy || state.pending || !filename; cancel.disabled = !busy;
    progress.hidden = !busy; if (data.progress !== null && data.progress !== undefined) progress.value = data.progress; else progress.removeAttribute('value');
    if (filename) { start.max = end.max = data.duration; }
    if (panel.isConnected && (priorVerified !== state.verified || priorDuration !== state.duration)) {
      const body = document.querySelector('.report-body'); if (body) drawReportBody(state, body);
    }
  }
  async function refresh() { try { update(await api().media_state(kind)); } catch (_) { status.textContent = 'No se pudo consultar el vídeo.'; } }
  choose.addEventListener('click', async () => {
    choose.disabled = true;
    try { const result = await api().choose_media(kind); if (result.error) status.textContent = result.error; else if (result.cancelled) status.textContent = 'Selección cancelada.'; else { update(result); } }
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
  if (state.attempts?.length) { const history = el('details'); history.append(el('summary', '', 'Intentos de generación')); for (const attempt of state.attempts) { history.append(el('p', 'chart-note', attempt.provenance)); if (attempt.raw) { const raw = el('details'); raw.append(el('summary', '', 'Respuesta parcial o no validada'), el('pre', 'report-prose', attempt.raw)); history.append(raw); } } panel.append(history); }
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
      (state.attempts ||= []).push({provenance:['Intento', attempt.project, attempt.model, attempt.filename, attempt.finish_reason || (attempt.error ? 'Error' : ''), attempt.metrics, attempt.cleanup_failed ? 'No se pudo eliminar el archivo remoto' : ''].filter(Boolean).join(' · '), raw:attempt.raw || (attempt.dto?.report.sections[0].partial ? attempt.dto.report.sections[0].source_text : '')});
      if ((kind === 'partidos' || kind === 'jugador') && result.result.dto && state.dto && result.result.dto.report.sections[0].partial) {
        state.rawError = result.result.dto.report.sections[0].source_text;
        state.attemptProvenance = ['Último intento', result.result.project, result.result.model, result.result.filename, result.result.finish_reason, result.result.metrics].filter(Boolean).join(' · ');
        state.message = 'Respuesta parcial conservada; se mantiene el informe anterior.';
      } else if (result.result.dto) {
        if (kind === 'jugador') state.cardIdentity = requestIdentity;
        state.attemptProvenance = ''; state.dto = result.result.dto; state.filters = {}; state.verified = false; state.rawError = '';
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
