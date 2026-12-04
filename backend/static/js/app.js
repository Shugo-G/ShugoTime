/* ShugoClock — Frontend SPA */

const API = '/api';

// ─── Estado global ───────────────────────────────────────────────────────────
let currentUser = null; // null = invitado, {username} = admin

let estado = {
  en_progreso: false,
  ciclo_activo: null,
  ultimo_ciclo: null,
};
let logPollingTimer = null;
let estadoPollingTimer = null;
let lastLogId = 0;
let logCicloId = null;
let logRelojFiltro = '';
let autoScroll = true;

// ─── Utilidades ──────────────────────────────────────────────────────────────
async function api(method, path, body) {
  const opts = {
    method,
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCookie('csrftoken') },
  };
  if (body !== undefined) opts.body = JSON.stringify(body);
  const res = await fetch(API + path, opts);
  const data = res.ok ? await res.json().catch(() => null) : null;
  if (res.status === 403 && currentUser && path !== '/me/') verificarSesion();
  if (!res.ok) throw { status: res.status, data };
  return data;
}

function getCookie(name) {
  const v = document.cookie.match('(^|;)\\s*' + name + '\\s*=\\s*([^;]+)');
  return v ? v.pop() : '';
}

function toast(msg, type = 'ok') {
  const c = document.getElementById('toast-container');
  const t = document.createElement('div');
  t.className = `toast ${type}`;
  t.textContent = msg;
  c.appendChild(t);
  setTimeout(() => t.remove(), 3500);
}

function badgeEstado(estado, activo) {
  if (!activo) return '<span class="badge badge-inactivo">Inactivo</span>';
  if (estado === 'ok')        return '<span class="badge badge-ok">OK</span>';
  if (estado === 'error')     return '<span class="badge badge-error">Error</span>';
  if (estado === 'pendiente') return '<span class="badge badge-pendiente">Pendiente</span>';
  return '';
}

// ─── Autenticación ───────────────────────────────────────────────────────────
// Roles: 'administrador' (vista completa) y 'recursos-humanos' (vista reducida)
const _ADMIN_PAGES = ['relojes', 'logs', 'ciclos', 'programacion', 'limpieza'];
const _ROL_LABELS = { 'administrador': 'Administrador', 'recursos-humanos': 'Recursos Humanos' };

function esAdmin() {
  return currentUser?.rol === 'administrador';
}

async function initAuth() {
  try {
    const data = await api('GET', '/me/');
    currentUser = data.authenticated ? data : null;
  } catch {
    currentUser = null;
  }
  applyAuthState();
}

// Si una llamada devuelve 403 puede ser que la sesion haya expirado
async function verificarSesion() {
  try {
    const data = await api('GET', '/me/');
    if (data.authenticated) return;
  } catch {}
  currentUser = null;
  applyAuthState();
  toast('La sesión expiró, volvé a iniciar sesión', 'error');
}

function applyAuthState() {
  const logueado = currentUser !== null;
  document.body.classList.toggle('sin-sesion', !logueado);

  if (estadoPollingTimer && !logueado) {
    clearInterval(estadoPollingTimer);
    estadoPollingTimer = null;
  }
  if (!logueado) {
    mostrarLogin();
    return;
  }

  const admin = esAdmin();
  document.querySelectorAll('nav a[data-admin-only]').forEach(el => {
    el.style.display = admin ? '' : 'none';
  });

  const btnLeer = document.getElementById('btn-leer-todos');
  if (btnLeer) btnLeer.style.display = admin ? '' : 'none';

  document.getElementById('auth-username-label').textContent = currentUser.nombre || currentUser.username;
  document.getElementById('auth-rol-label').textContent = _ROL_LABELS[currentUser.rol] || currentUser.rol;

  smsTab = admin ? 'enviado' : 'agentes';
  navTo('dashboard');

  if (!estadoPollingTimer) {
    estadoPollingTimer = setInterval(fetchEstado, 5000);
  }
}

function mostrarLogin() {
  document.getElementById('login-username').value = '';
  document.getElementById('login-password').value = '';
  document.getElementById('login-error').style.display = 'none';
  document.getElementById('modal-login').classList.add('open');
  setTimeout(() => document.getElementById('login-username').focus(), 50);
}

function cerrarLogin() {
  document.getElementById('modal-login').classList.remove('open');
}

async function submitLogin() {
  const username = document.getElementById('login-username').value.trim();
  const password = document.getElementById('login-password').value;
  const errorEl  = document.getElementById('login-error');

  if (!username || !password) {
    errorEl.textContent = 'Ingresá usuario y contraseña';
    errorEl.style.display = '';
    return;
  }

  try {
    const data = await api('POST', '/login/', { username, password });
    currentUser = { authenticated: true, ...data };
    cerrarLogin();
    applyAuthState();
    toast(`Bienvenido, ${data.nombre || data.username}`, 'ok');
  } catch (e) {
    errorEl.textContent = e.data?.error || 'Error al iniciar sesión';
    errorEl.style.display = '';
  }
}

async function cerrarSesion() {
  try { await api('POST', '/logout/', {}); } catch {}
  currentUser = null;
  applyAuthState();
  toast('Sesión cerrada', 'ok');
}

// ─── Navegacion ──────────────────────────────────────────────────────────────
function navTo(page) {
  if (!esAdmin() && _ADMIN_PAGES.includes(page)) page = 'dashboard';
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('nav a').forEach(a => a.classList.remove('active'));
  document.getElementById('page-' + page).classList.add('active');
  document.querySelector(`nav a[data-page="${page}"]`).classList.add('active');
  document.getElementById('topbar-title').textContent = {
    dashboard:     'Dashboard',
    relojes:       'Gestión de Relojes',
    logs:          'Logs de Lectura',
    ciclos:        'Ciclos de Lectura',
    sms:           'Notificaciones SMS',
    registros:     'Registros en Reloj',
    fichadas:      'Fichadas guardadas',
    programacion:  'Programación',
    limpieza:      'Limpieza de Relojes',
  }[page];

  if (page === 'dashboard')     renderDashboard();
  if (page === 'relojes')       renderRelojesTable();
  if (page === 'logs')          renderLogsPage();
  if (page === 'ciclos')        renderCiclos();
  if (page === 'sms')           renderSms();
  if (page === 'registros')     renderRegistros();
  if (page === 'fichadas')      renderFichadas();
  if (page === 'programacion')  renderProgramacion();
  if (page === 'limpieza')      renderLimpieza();
}

document.querySelectorAll('nav a[data-page]').forEach(a =>
  a.addEventListener('click', () => navTo(a.dataset.page))
);

// ─── Estado global (polling) ─────────────────────────────────────────────────
async function fetchEstado() {
  try {
    estado = await api('GET', '/estado/');
    updateCicloBanner();
    updateBtnLeer();
  } catch {}
}

function updateCicloBanner() {
  const banner = document.getElementById('ciclo-banner');
  const logBanner = document.getElementById('ciclo-banner-log');
  if (estado.en_progreso && estado.ciclo_activo) {
    const txt = `Ciclo #${estado.ciclo_activo.id} en progreso — ${estado.ciclo_activo.relojes_nombres?.join(', ') || 'cargando...'}`;
    if (banner) {
      banner.classList.add('visible');
      banner.querySelector('.cb-text').textContent = txt;
    }
    if (logBanner) {
      logBanner.classList.add('visible');
      logBanner.querySelector('.cb-text').textContent = txt;
    }
    startLogPolling(estado.ciclo_activo.id);
  } else {
    if (banner) banner.classList.remove('visible');
    if (logBanner) logBanner.classList.remove('visible');
    if (estado.en_progreso === false && logPollingTimer) {
      // Ciclo termino, hacer un fetch final de logs
      setTimeout(() => {
        fetchNuevosLogs();
        renderDashboardIfActive();
        renderRelojesIfActive();
      }, 1200);
    }
  }
}

function renderDashboardIfActive() {
  if (document.getElementById('page-dashboard').classList.contains('active'))
    renderDashboard();
}
function renderRelojesIfActive() {
  if (document.getElementById('page-relojes').classList.contains('active'))
    renderRelojesTable();
}

function updateBtnLeer() {
  document.querySelectorAll('.btn-leer-todos').forEach(btn => {
    btn.disabled = estado.en_progreso;
    btn.innerHTML = estado.en_progreso
      ? '<span class="spinner"></span> Leyendo...'
      : '▶ Leer todos';
  });
}

// ─── Dashboard ───────────────────────────────────────────────────────────────
async function renderDashboard() {
  await fetchEstado();
  const relojes = await api('GET', '/relojes/?page=1&page_size=100').catch(() => ({ results: [] }));
  const lista = relojes.results || relojes;

  const stats = document.getElementById('dash-stats');
  stats.innerHTML = `
    <div class="stat-card">
      <div class="label">Relojes activos</div>
      <div class="value">${estado.relojes_activos ?? '-'}</div>
    </div>
    <div class="stat-card">
      <div class="label">Con error</div>
      <div class="value error">${estado.relojes_con_error ?? '-'}</div>
    </div>
    <div class="stat-card">
      <div class="label">Ultimo ciclo</div>
      <div class="value" style="font-size:16px">${estado.ultimo_ciclo?.inicio_display ?? 'Nunca'}</div>
    </div>
    <div class="stat-card">
      <div class="label">Fichadas (ultimo ciclo)</div>
      <div class="value">${estado.ultimo_ciclo?.total_fichadas ?? '-'}</div>
    </div>
  `;

  const grid = document.getElementById('dash-relojes');
  if (!lista.length) {
    grid.innerHTML = '<p style="color:var(--muted)">No hay relojes registrados.</p>';
    return;
  }
  grid.innerHTML = lista.map(r => {
    const estadoClass = !r.activo ? 'estado-pendiente' : `estado-${r.ultimo_estado}`;
    const enProgreso = estado.en_progreso && estado.ciclo_activo?.relojes?.includes(r.id);
    return `
      <div class="reloj-card ${estadoClass}">
        <div class="rc-header">
          <span class="rc-nombre">${r.nombre}</span>
          ${enProgreso
            ? '<span class="badge badge-progreso">Leyendo</span>'
            : badgeEstado(r.ultimo_estado, r.activo)
          }
        </div>
        <div class="rc-ip">${r.ip}:${r.puerto}</div>
        <div class="rc-info">idadm: ${r.idadm}</div>
        ${r.ultimo_ciclo_ok_display
          ? `<div class="rc-ultimo">Ultimo OK: ${r.ultimo_ciclo_ok_display}</div>`
          : '<div class="rc-ultimo">Sin lectura exitosa</div>'
        }
        ${r.ultimo_estado === 'error' && r.ultimo_error
          ? `<div class="rc-error">${r.ultimo_error}</div>`
          : ''
        }
        ${esAdmin() ? `
        <div class="rc-actions">
          <button class="btn btn-ghost btn-sm" onclick="leerReloj(${r.id}, '${r.nombre}')"
            ${!r.activo || estado.en_progreso ? 'disabled' : ''}>
            ▶ Leer
          </button>
          <button class="btn btn-ghost btn-sm" onclick="pingReloj(${r.id}, '${r.nombre}')"
            ${!r.activo ? 'disabled' : ''}>
            ⬡ Ping
          </button>
        </div>` : ''}
      </div>
    `;
  }).join('');
}

// ─── Ping reloj ───────────────────────────────────────────────────────────────
async function pingReloj(id, nombre) {
  try {
    await api('POST', `/relojes/${id}/ping/`);
    toast(`${nombre}: conectado`, 'ok');
  } catch (e) {
    toast(e.data?.error || `${nombre}: sin respuesta`, 'error');
  }
}

// ─── Reiniciar reloj ─────────────────────────────────────────────────────────
async function reiniciarReloj(id, nombre) {
  if (!confirm(`¿Reiniciar el reloj "${nombre}"?`)) return;
  try {
    await api('POST', `/relojes/${id}/reiniciar/`);
    toast(`Reinicio enviado a ${nombre}`, 'ok');
  } catch (e) {
    toast(e.data?.error || `Error al reiniciar ${nombre}`, 'error');
  }
}

// ─── Leer reloj individual ───────────────────────────────────────────────────
async function leerReloj(id, nombre) {
  try {
    const res = await api('POST', `/relojes/${id}/leer/`);
    toast(`Lectura iniciada para ${nombre} (ciclo #${res.ciclo_id})`, 'info');
    navTo('logs');
    startLogPolling(res.ciclo_id);
    await fetchEstado();
  } catch (e) {
    toast(e.data?.error || 'Error al iniciar lectura', 'error');
  }
}

// ─── Leer todos ───────────────────────────────────────────────────────────────
async function leerTodos() {
  try {
    const res = await api('POST', '/relojes/leer-todos/');
    toast(`Ciclo #${res.ciclo_id} iniciado`, 'info');
    navTo('logs');
    startLogPolling(res.ciclo_id);
    await fetchEstado();
  } catch (e) {
    toast(e.data?.error || 'Error al iniciar ciclo', 'error');
  }
}

// ─── Tabla de relojes ─────────────────────────────────────────────────────────
async function renderRelojesTable() {
  const data = await api('GET', '/relojes/').catch(() => ({ results: [] }));
  const lista = data.results || data;

  const tbody = document.getElementById('relojes-tbody');
  if (!lista.length) {
    tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;color:var(--muted);padding:30px">No hay relojes. Agregue uno con el botón +</td></tr>`;
    return;
  }
  tbody.innerHTML = lista.map(r => `
    <tr>
      <td>${r.nombre}</td>
      <td class="mono">${r.ip}</td>
      <td class="mono">${r.puerto}</td>
      <td class="mono">${r.password}</td>
      <td class="mono">${r.idadm}</td>
      <td>${r.activo
        ? '<span class="chip-on">● Activo</span>'
        : '<span class="chip-off">● Inactivo</span>'}</td>
      <td>${badgeEstado(r.ultimo_estado, r.activo)}</td>
      <td>
        <div class="actions-cell">
          <button class="btn btn-ghost btn-sm" onclick="abrirModalReloj(${r.id})">Editar</button>
          <button class="btn btn-ghost btn-sm" onclick="verRegistrosReloj(${r.id})">Registros</button>
          <button class="btn btn-ghost btn-sm" onclick="pingReloj(${r.id}, '${r.nombre}')"
            ${!r.activo ? 'disabled' : ''}>Ping</button>
          <button class="btn btn-ghost btn-sm" onclick="reiniciarReloj(${r.id}, '${r.nombre}')"
            ${!r.activo ? 'disabled' : ''}>Reiniciar</button>
          <button class="btn btn-danger btn-sm" onclick="eliminarReloj(${r.id}, '${r.nombre}')">Borrar</button>
        </div>
      </td>
    </tr>
  `).join('');
}

// ─── Modal CRUD de reloj ──────────────────────────────────────────────────────
let editId = null;

function abrirModalReloj(id) {
  editId = id || null;
  const modal = document.getElementById('modal-reloj');
  const titulo = document.getElementById('modal-reloj-titulo');
  titulo.textContent = id ? 'Editar reloj' : 'Nuevo reloj';

  // Resetear form
  document.getElementById('f-nombre').value = '';
  document.getElementById('f-ip').value = '';
  document.getElementById('f-puerto').value = '4370';
  document.getElementById('f-password').value = '0';
  document.getElementById('f-idadm').value = '0';
  document.getElementById('f-activo').checked = true;

  if (id) {
    api('GET', `/relojes/${id}/`).then(r => {
      document.getElementById('f-nombre').value   = r.nombre;
      document.getElementById('f-ip').value       = r.ip;
      document.getElementById('f-puerto').value   = r.puerto;
      document.getElementById('f-password').value = r.password;
      document.getElementById('f-idadm').value    = r.idadm;
      document.getElementById('f-activo').checked = r.activo;
    });
  }

  modal.classList.add('open');
}

function cerrarModalReloj() {
  document.getElementById('modal-reloj').classList.remove('open');
}

async function guardarReloj() {
  const body = {
    nombre:   document.getElementById('f-nombre').value.trim(),
    ip:       document.getElementById('f-ip').value.trim(),
    puerto:   parseInt(document.getElementById('f-puerto').value),
    password: parseInt(document.getElementById('f-password').value),
    idadm:    parseInt(document.getElementById('f-idadm').value),
    activo:   document.getElementById('f-activo').checked,
  };

  if (!body.nombre || !body.ip) {
    toast('Nombre e IP son obligatorios', 'error');
    return;
  }

  try {
    if (editId) {
      await api('PATCH', `/relojes/${editId}/`, body);
      toast('Reloj actualizado', 'ok');
    } else {
      await api('POST', '/relojes/', body);
      toast('Reloj creado', 'ok');
    }
    cerrarModalReloj();
    renderRelojesTable();
  } catch (e) {
    const msg = e.data ? JSON.stringify(e.data) : 'Error al guardar';
    toast(msg, 'error');
  }
}

async function eliminarReloj(id, nombre) {
  if (!confirm(`¿Eliminar el reloj "${nombre}"? Esta acción no se puede deshacer.`)) return;
  try {
    await api('DELETE', `/relojes/${id}/`);
    toast(`Reloj "${nombre}" eliminado`, 'ok');
    renderRelojesTable();
  } catch {
    toast('Error al eliminar', 'error');
  }
}

// ─── Logs ─────────────────────────────────────────────────────────────────────
function renderLogsPage() {
  // Poblar select de ciclos
  api('GET', '/ciclos/?limite=50').then(data => {
    const lista = data.results || data;
    const sel = document.getElementById('log-ciclo-select');
    const current = sel.value;
    sel.innerHTML = '<option value="">— Todos —</option>' +
      lista.map(c => `<option value="${c.id}">Ciclo #${c.id} — ${c.inicio_display} (${c.estado})</option>`).join('');
    if (current) sel.value = current;
  });

  // Poblar select de relojes
  api('GET', '/relojes/').then(data => {
    const lista = data.results || data;
    const sel = document.getElementById('log-reloj-select');
    const current = sel.value;
    sel.innerHTML = '<option value="">— Todos —</option>' +
      lista.map(r => `<option value="${r.nombre}">${r.nombre}</option>`).join('');
    if (current) sel.value = current;
  }).catch(() => toast('No se pudo cargar la lista de relojes', 'error'));

  fetchLogs();
}

async function fetchLogs() {
  lastLogId = 0;
  logCicloId  = document.getElementById('log-ciclo-select').value  || null;
  logRelojFiltro = document.getElementById('log-reloj-select').value || '';
  document.getElementById('log-body').innerHTML = '';
  await fetchNuevosLogs();
}

function _crearFilaLog(l) {
  const row = document.createElement('div');
  row.className = 'log-row' + (l.advertencia ? ' warn' : '');
  row.innerHTML = `
    <span class="log-cell">${l.timestamp_display}</span>
    <span class="log-cell reloj">${l.reloj_nombre}</span>
    <span class="log-cell oper">${l.operacion}</span>
    <span class="log-cell det">${l.detalle}</span>
  `;
  return row;
}

async function fetchNuevosLogs() {
  const isInitial = lastLogId === 0;
  const params = new URLSearchParams();
  if (logCicloId)    params.set('ciclo', logCicloId);
  if (lastLogId)     params.set('after_id', lastLogId);
  if (logRelojFiltro) params.set('reloj', logRelojFiltro);
  params.set('page_size', '200');

  const data = await api('GET', `/logs/?${params}`).catch(() => null);
  if (!data) return;
  const logs = data.results || data;
  if (!logs.length) return;

  // logs llegan en orden -id (más reciente primero)
  logs.forEach(l => { lastLogId = Math.max(lastLogId, l.id); });

  const body = document.getElementById('log-body');

  if (isInitial) {
    // Carga inicial: el API ya trae orden descendente, agregar tal cual
    logs.forEach(l => body.appendChild(_crearFilaLog(l)));
    if (autoScroll) body.parentElement.scrollTop = 0;
  } else {
    // Polling: nuevas entradas van arriba del todo
    const fragment = document.createDocumentFragment();
    logs.forEach(l => fragment.appendChild(_crearFilaLog(l)));
    body.insertBefore(fragment, body.firstChild);
    if (autoScroll) body.parentElement.scrollTop = 0;
  }
}

function startLogPolling(cicloId) {
  if (logPollingTimer) return;
  if (document.getElementById('page-logs').classList.contains('active')) {
    if (cicloId && !logCicloId) {
      logCicloId = String(cicloId);
    }
  }
  logPollingTimer = setInterval(async () => {
    if (document.getElementById('page-logs').classList.contains('active')) {
      await fetchNuevosLogs();
    }
    await fetchEstado();
    if (!estado.en_progreso) {
      clearInterval(logPollingTimer);
      logPollingTimer = null;
      await fetchNuevosLogs();
      renderDashboardIfActive();
      renderRelojesIfActive();
    }
  }, 2000);
}

// ─── Ciclos ───────────────────────────────────────────────────────────────────
async function renderCiclos() {
  const data = await api('GET', '/ciclos/').catch(() => ({ results: [] }));
  const lista = data.results || data;
  const tbody = document.getElementById('ciclos-tbody');

  if (!lista.length) {
    tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;color:var(--muted);padding:30px">No hay ciclos registrados.</td></tr>`;
    return;
  }

  const badge = e => ({
    exitoso: '<span class="badge badge-ok">Exitoso</span>',
    error:   '<span class="badge badge-error">Error</span>',
    en_progreso: '<span class="badge badge-progreso">En progreso</span>',
  }[e] || e);

  tbody.innerHTML = lista.map(c => `
    <tr>
      <td>#${c.id}</td>
      <td>${c.inicio_display}</td>
      <td>${c.fin_display || '—'}</td>
      <td>${badge(c.estado)}</td>
      <td>${c.total_fichadas}</td>
      <td>${c.relojes_nombres?.join(', ') || '—'}</td>
    </tr>
  `).join('');
}

// ─── Notificaciones SMS ────────────────────────────────────────────────────────
let _smsRelojesCargados = false;
let smsTab = 'enviado'; // 'enviado' | 'pendiente' | 'omitido' | 'error' | 'agentes' | 'relojes'
let smsPagina = 1;
const _SMS_HISTORIAL = ['enviado', 'pendiente', 'omitido', 'error'];
const _SMS_VACIO = {
  enviado:   'No hay notificaciones SMS enviadas.',
  pendiente: 'No hay notificaciones SMS pendientes de envío.',
  omitido:   'No hay notificaciones SMS omitidas.',
  error:     'No hay notificaciones SMS fallidas.',
};

function switchSmsTab(tab) {
  smsTab = tab;
  smsPagina = 1;
  renderSms();
}

function irPaginaSms(pagina) {
  smsPagina = pagina;
  renderSms();
}

// Al cambiar un filtro se vuelve a la primera pagina
function buscarSms() {
  smsPagina = 1;
  renderSms();
}

async function renderSms() {
  if (!_smsRelojesCargados) {
    _smsRelojesCargados = true;
    api('GET', '/relojes/').then(data => {
      const lista = data.results || data;
      const sel = document.getElementById('sms-reloj-select');
      const current = sel.value;
      sel.innerHTML = '<option value="">— Todos —</option>' +
        lista.map(r => `<option value="${escHtml(r.nombre)}">${escHtml(r.nombre)}</option>`).join('');
      if (current) sel.value = current;
    }).catch(() => {});
  }

  // RRHH solo gestiona agentes; el historial de envios y los relojes son de administrador
  const admin = esAdmin();
  if (!admin) smsTab = 'agentes';
  document.querySelectorAll('[data-sms-historial]').forEach(b => { b.style.display = admin ? '' : 'none'; });
  document.getElementById('sms-tab-relojes').style.display = admin ? '' : 'none';

  for (const tab of [..._SMS_HISTORIAL, 'agentes', 'relojes']) {
    document.getElementById('sms-tab-' + tab).className = 'btn btn-sm ' + (smsTab === tab ? 'btn-primary' : 'btn-ghost');
  }

  const esAgentes = smsTab === 'agentes';
  const esRelojes = smsTab === 'relojes';
  const esHistorial = !esAgentes && !esRelojes;
  document.getElementById('sms-filtros-historial').style.display = esHistorial ? 'flex' : 'none';
  document.getElementById('sms-tabla-historial').style.display   = esHistorial ? '' : 'none';
  document.getElementById('sms-filtros-agentes').style.display   = esAgentes ? 'flex' : 'none';
  document.getElementById('sms-tabla-agentes').style.display     = esAgentes ? '' : 'none';
  document.getElementById('sms-tabla-relojes').style.display     = esRelojes ? '' : 'none';
  if (esAgentes) return renderSmsAgentes();
  if (esRelojes) return renderSmsRelojes();

  document.getElementById('sms-th-detalle').textContent =
    smsTab === 'error' ? 'Motivo del error' : smsTab === 'omitido' ? 'Motivo' : 'Detalle';

  const reloj  = document.getElementById('sms-reloj-select').value;
  const legajo = document.getElementById('sms-legajo').value.trim();
  const nombre = document.getElementById('sms-nombre').value.trim();
  const fecha  = document.getElementById('sms-fecha').value;
  const base = new URLSearchParams();
  if (reloj)  base.set('reloj', reloj);
  if (legajo) base.set('legajo', legajo);
  if (nombre) base.set('nombre', nombre);
  if (fecha)  base.set('fecha', fecha);

  const params = new URLSearchParams(base);
  params.set('estado', smsTab);
  params.set('page', smsPagina);

  const tbody = document.getElementById('sms-tbody');
  const paginado = document.getElementById('sms-paginado');

  const [resumen, data] = await Promise.all([
    api('GET', `/notificaciones-sms/resumen/?${base}`).catch(() => null),
    api('GET', `/notificaciones-sms/?${params}`).catch(e => ({ error: e })),
  ]);

  for (const tab of _SMS_HISTORIAL) {
    document.getElementById('sms-count-' + tab).textContent = resumen ? `(${resumen[tab] ?? 0})` : '';
  }

  // Pagina fuera de rango (ej. se procesaron pendientes): volver a la primera
  if (data.error?.status === 404 && smsPagina > 1) {
    smsPagina = 1;
    return renderSms();
  }
  if (data.error) {
    tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--danger);padding:30px">Error al cargar las notificaciones</td></tr>`;
    paginado.innerHTML = '';
    return;
  }

  const lista = data.results || [];
  if (!lista.length) {
    tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--muted);padding:30px">${_SMS_VACIO[smsTab]}</td></tr>`;
    paginado.innerHTML = '';
    return;
  }

  tbody.innerHTML = lista.map(n => {
    let detalle = n.detalle || '—';
    if (smsTab === 'pendiente' && n.intentos) detalle = `${n.intentos} intento(s). Último error: ${detalle}`;
    const fichada = n.fichada_hora_display ? `title="Fichada: ${escHtml(n.fichada_hora_display)}"` : '';
    return `
    <tr>
      <td ${fichada}>${escHtml(n.timestamp_display)}</td>
      <td>${escHtml(n.reloj_nombre || '—')}</td>
      <td>${escHtml((n.idper || '').replace(/^0+/, '') || '—')}</td>
      <td>${escHtml(n.nombre || '—')}</td>
      <td>${escHtml(n.telefono || '—')}</td>
      <td>${escHtml(n.tipo_fichada || '—')}</td>
      <td>${escHtml(detalle)}</td>
    </tr>`;
  }).join('');

  const total = data.count ?? lista.length;
  const porPagina = 50;
  const paginas = Math.max(1, Math.ceil(total / porPagina));
  const desde = (smsPagina - 1) * porPagina + 1;
  const hasta = desde + lista.length - 1;
  paginado.innerHTML = `
    <span>Mostrando ${desde}–${hasta} de ${total}</span>
    <button class="btn btn-ghost btn-sm" ${data.previous ? '' : 'disabled'} onclick="irPaginaSms(${smsPagina - 1})">‹ Anterior</button>
    <span>Página ${smsPagina} de ${paginas}</span>
    <button class="btn btn-ghost btn-sm" ${data.next ? '' : 'disabled'} onclick="irPaginaSms(${smsPagina + 1})">Siguiente ›</button>`;
}

function limpiarFiltrosSms() {
  document.getElementById('sms-legajo').value = '';
  document.getElementById('sms-nombre').value = '';
  document.getElementById('sms-fecha').value  = '';
  buscarSms();
}

// Agentes activos y habilitacion de SMS (persons_data.notif_cel)
let smsAgentes = [];

function escHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

async function renderSmsAgentes() {
  const tbody = document.getElementById('sms-ag-tbody');
  try {
    smsAgentes = await api('GET', '/agentes-sms/');
  } catch (e) {
    tbody.innerHTML = `<tr><td colspan="4" style="text-align:center;color:var(--danger);padding:30px">
      ${escHtml(e.data?.error || 'Error al cargar los agentes')}</td></tr>`;
    return;
  }
  filtrarSmsAgentes();
}

function filtrarSmsAgentes() {
  const q      = document.getElementById('sms-ag-buscar').value.trim().toLowerCase();
  const estado = document.getElementById('sms-ag-estado').value;
  const qNum   = q.replace(/^0+/, '');

  const lista = smsAgentes.filter(a => {
    if (estado === 'si' && !a.notif_cel) return false;
    if (estado === 'no' &&  a.notif_cel) return false;
    if (!q) return true;
    return (qNum && a.idper.replace(/^0+/, '').includes(qNum))
        || a.nombre.toLowerCase().includes(q)
        || a.celular.toLowerCase().includes(q);
  });

  const habilitados = smsAgentes.filter(a => a.notif_cel).length;
  document.getElementById('sms-count-agentes').textContent = `(${habilitados}/${smsAgentes.length})`;

  const tbody = document.getElementById('sms-ag-tbody');
  if (!lista.length) {
    tbody.innerHTML = '<tr><td colspan="4" style="text-align:center;color:var(--muted);padding:30px">No hay agentes que coincidan.</td></tr>';
    return;
  }

  tbody.innerHTML = lista.map(a => {
    let enviaA;
    if (!a.tiene_datos)               enviaA = '<span class="badge badge-pendiente">Sin datos personales</span>';
    else if (!a.celular)              enviaA = '<span class="badge badge-error">Sin celular</span>';
    else if (!a.celular_normalizado)  enviaA = `<span class="badge badge-error" title="Cargado: ${escHtml(a.celular)}">Celular no válido</span>`;
    else                              enviaA = escHtml(a.celular_normalizado);

    const titulo = a.tiene_datos ? '' : 'title="El agente no tiene fila en persons_data; cargar sus datos en el sistema de personal"';
    return `
      <tr>
        <td>${escHtml(a.idper.replace(/^0+/, '') || a.idper)}</td>
        <td>${escHtml(a.nombre)}</td>
        <td>${enviaA}</td>
        <td style="text-align:center" ${titulo}>
          <label class="toggle">
            <input type="checkbox" ${a.notif_cel ? 'checked' : ''} ${a.tiene_datos ? '' : 'disabled'}
              onchange="toggleNotifSms('${escHtml(a.idper)}', this)">
            <span class="toggle-slider"></span>
          </label>
        </td>
      </tr>`;
  }).join('');
}

async function toggleNotifSms(idper, checkbox) {
  const valor = checkbox.checked;
  checkbox.disabled = true;
  try {
    const actualizado = await api('PATCH', `/agentes-sms/${encodeURIComponent(idper)}/`, { notif_cel: valor });
    const i = smsAgentes.findIndex(a => a.idper === idper);
    if (i >= 0) smsAgentes[i] = actualizado;
    toast(`${actualizado.nombre}: SMS ${valor ? 'habilitado' : 'deshabilitado'}`, 'ok');
    if (valor && !actualizado.celular_normalizado) {
      toast('Atención: el agente no tiene un celular válido, no le llegarán SMS', 'error');
    }
    filtrarSmsAgentes();
  } catch (e) {
    checkbox.checked = !valor;
    checkbox.disabled = false;
    toast(e.data?.error || 'No se pudo actualizar la notificación', 'error');
  }
}

// Relojes desde los que se notifica por SMS (Reloj.notificar_sms)
async function renderSmsRelojes() {
  const tbody = document.getElementById('sms-rel-tbody');
  let relojes;
  try {
    const data = await api('GET', '/relojes/');
    relojes = data.results || data;
  } catch (e) {
    tbody.innerHTML = `<tr><td colspan="4" style="text-align:center;color:var(--danger);padding:30px">
      ${escHtml(e.data?.error || 'Error al cargar los relojes')}</td></tr>`;
    return;
  }

  const habilitados = relojes.filter(r => r.notificar_sms).length;
  document.getElementById('sms-count-relojes').textContent = `(${habilitados}/${relojes.length})`;

  if (!relojes.length) {
    tbody.innerHTML = '<tr><td colspan="4" style="text-align:center;color:var(--muted);padding:30px">No hay relojes cargados.</td></tr>';
    return;
  }

  tbody.innerHTML = relojes.map(r => `
    <tr>
      <td>${escHtml(r.nombre)}</td>
      <td>${escHtml(r.ip)}:${escHtml(r.puerto)}</td>
      <td>${r.activo ? '<span class="badge badge-ok">Activo</span>' : '<span class="badge badge-inactivo">Inactivo</span>'}</td>
      <td style="text-align:center">
        <label class="toggle">
          <input type="checkbox" ${r.notificar_sms ? 'checked' : ''}
            onchange="toggleSmsReloj(${r.id}, this)">
          <span class="toggle-slider"></span>
        </label>
      </td>
    </tr>
  `).join('');
}

async function toggleSmsReloj(id, checkbox) {
  const valor = checkbox.checked;
  checkbox.disabled = true;
  try {
    const r = await api('POST', `/relojes/${id}/notificar-sms/`, { notificar_sms: valor });
    toast(`${r.nombre}: SMS ${valor ? 'habilitado' : 'deshabilitado'}`, 'ok');
    renderSmsRelojes();
  } catch (e) {
    checkbox.checked = !valor;
    checkbox.disabled = false;
    toast(e.data?.error || 'No se pudo actualizar el reloj', 'error');
  }
}

// ─── Registros en reloj ───────────────────────────────────────────────────────
let _registrosPreselect = null;

function verRegistrosReloj(id) {
  _registrosPreselect = id;
  navTo('registros');
}

async function renderRegistros() {
  const data = await api('GET', '/relojes/').catch(() => ({ results: [] }));
  const lista = (data.results || data).filter(r => r.activo);
  const sel = document.getElementById('reg-reloj-select');
  sel.innerHTML = '<option value="">— Seleccione un reloj —</option>' +
    lista.map(r => `<option value="${r.id}">${r.nombre} (${r.ip})</option>`).join('');

  if (_registrosPreselect) {
    sel.value = String(_registrosPreselect);
    _registrosPreselect = null;
    await cargarRegistros();
  }
}

async function cargarRegistros() {
  const sel = document.getElementById('reg-reloj-select');
  const id = sel.value;
  if (!id) { toast('Seleccione un reloj', 'error'); return; }

  const nombre = sel.options[sel.selectedIndex].text;
  const btn = document.getElementById('reg-cargar-btn');
  const statusEl = document.getElementById('reg-status');
  const tbody = document.getElementById('reg-tbody');

  btn.disabled = true;
  btn.textContent = 'Cargando...';
  statusEl.textContent = `Conectando a ${nombre}...`;
  tbody.innerHTML = `<tr><td colspan="4" style="text-align:center;color:var(--muted);padding:30px">Leyendo registros del reloj...</td></tr>`;

  try {
    const data = await api('GET', `/relojes/${id}/registros/`);

    if (!data.registros.length) {
      _registrosData = [];
      document.getElementById('reg-filtros').style.display = 'none';
      tbody.innerHTML = `<tr><td colspan="4" style="text-align:center;color:var(--muted);padding:30px">El reloj no tiene registros almacenados.</td></tr>`;
      statusEl.textContent = '0 registros';
      return;
    }

    _registrosData = data.registros;
    document.getElementById('reg-legajo').value = '';
    document.getElementById('reg-nombre').value = '';
    document.getElementById('reg-fecha').value  = '';
    document.getElementById('reg-filtros').style.display = 'flex';
    filtrarRegistros();
  } catch (e) {
    statusEl.textContent = '';
    toast(e.data?.error || `Error al leer ${nombre}`, 'error');
    tbody.innerHTML = `<tr><td colspan="4" style="text-align:center;color:var(--muted);padding:30px">No se pudo conectar al reloj.</td></tr>`;
  } finally {
    btn.disabled = false;
    btn.textContent = 'Cargar';
  }
}

// ─── Registros filtrado ───────────────────────────────────────────────────────
let _registrosData = [];

function filtrarRegistros() {
  const legajo = document.getElementById('reg-legajo').value.trim().toLowerCase();
  const nombre = document.getElementById('reg-nombre').value.trim().toLowerCase();
  const fecha  = document.getElementById('reg-fecha').value;
  const tbody = document.getElementById('reg-tbody');
  const statusEl = document.getElementById('reg-status');

  let lista = _registrosData;
  if (legajo) lista = lista.filter(r => String(r.user_id).toLowerCase().includes(legajo));
  if (nombre) lista = lista.filter(r => (r.nombre || '').toLowerCase().includes(nombre));
  if (fecha)  lista = lista.filter(r => r.timestamp.slice(0, 10) === fecha);

  if (!lista.length) {
    tbody.innerHTML = `<tr><td colspan="4" style="text-align:center;color:var(--muted);padding:30px">Sin resultados para el filtro.</td></tr>`;
  } else {
    tbody.innerHTML = lista.map(r => `
      <tr>
        <td class="mono">${r.user_id}</td>
        <td>${r.nombre || '—'}</td>
        <td class="mono">${r.timestamp}</td>
        <td>${r.tipo}</td>
      </tr>
    `).join('');
  }

  statusEl.textContent = (legajo || nombre || fecha)
    ? `${lista.length} de ${_registrosData.length} registros`
    : `${_registrosData.length} registros`;
}

function limpiarFiltrosRegistros() {
  document.getElementById('reg-legajo').value = '';
  document.getElementById('reg-nombre').value = '';
  document.getElementById('reg-fecha').value  = '';
  filtrarRegistros();
}

// ─── Fichadas guardadas ───────────────────────────────────────────────────────
let _fichadasData    = [];
let _fichadasSortCol = 'hora';
let _fichadasSortDir = -1;  // -1 desc, 1 asc

async function renderFichadas() {
  await buscarFichadas();
}

async function buscarFichadas() {
  const reloj  = document.getElementById('fich-reloj').value;
  const legajo = document.getElementById('fich-legajo').value.trim();
  const nombre = document.getElementById('fich-nombre').value.trim();
  const desde  = document.getElementById('fich-desde').value;
  const hasta  = document.getElementById('fich-hasta').value;
  const tbody    = document.getElementById('fich-tbody');
  const statusEl = document.getElementById('fich-status');

  tbody.innerHTML = `<tr><td colspan="5" style="text-align:center;color:var(--muted);padding:30px">Buscando...</td></tr>`;
  statusEl.textContent = '';

  const params = new URLSearchParams();
  if (reloj)  params.set('reloj', reloj);
  if (legajo) params.set('legajo', legajo);
  if (nombre) params.set('nombre', nombre);
  if (desde)  params.set('fecha_desde', desde);
  if (hasta)  params.set('fecha_hasta', hasta);

  try {
    const data = await api('GET', `/fichadas/?${params}`);

    // Actualizar dropdown de relojes conservando selección
    const selReloj = document.getElementById('fich-reloj');
    const currentReloj = selReloj.value;
    selReloj.innerHTML = '<option value="">— Todos —</option>' +
      (data.relojes_disponibles || []).map(r => `<option value="${r}">${r}</option>`).join('');
    selReloj.value = currentReloj;

    statusEl.textContent = data.total > data.mostrados
      ? `Mostrando ${data.mostrados} de ${data.total} — use filtros para acotar`
      : `${data.total} registros`;

    _fichadasData = data.registros;
    _renderFichadasTable();
  } catch (e) {
    statusEl.textContent = '';
    toast(e.data?.error || 'Error al cargar fichadas', 'error');
    tbody.innerHTML = `<tr><td colspan="5" style="text-align:center;color:var(--muted);padding:30px">Error al cargar.</td></tr>`;
  }
}

function _renderFichadasTable() {
  const tbody = document.getElementById('fich-tbody');

  if (!_fichadasData.length) {
    tbody.innerHTML = `<tr><td colspan="5" style="text-align:center;color:var(--muted);padding:30px">Sin registros para los filtros seleccionados.</td></tr>`;
    return;
  }

  const sorted = [..._fichadasData].sort((a, b) => {
    const va = a[_fichadasSortCol] || '';
    const vb = b[_fichadasSortCol] || '';
    return va < vb ? -_fichadasSortDir : va > vb ? _fichadasSortDir : 0;
  });

  tbody.innerHTML = sorted.map(r => `
    <tr>
      <td class="mono">${r.legajo}</td>
      <td>${r.nombre || '—'}</td>
      <td class="mono">${r.hora}</td>
      <td>${r.tipo}</td>
      <td>${r.reloj}</td>
    </tr>
  `).join('');

  ['legajo', 'nombre', 'hora'].forEach(col => {
    const el = document.getElementById(`sort-${col}`);
    if (!el) return;
    if (col === _fichadasSortCol) {
      el.textContent = _fichadasSortDir === 1 ? '▲' : '▼';
      el.style.color = 'var(--primary)';
    } else {
      el.textContent = '⇅';
      el.style.color = 'var(--muted)';
    }
  });
}

function sortFichadas(col) {
  if (_fichadasSortCol === col) {
    _fichadasSortDir *= -1;
  } else {
    _fichadasSortCol = col;
    _fichadasSortDir = col === 'hora' ? -1 : 1;
  }
  _renderFichadasTable();
}

function limpiarFiltrosFichadas() {
  document.getElementById('fich-reloj').value  = '';
  document.getElementById('fich-legajo').value = '';
  document.getElementById('fich-nombre').value = '';
  document.getElementById('fich-desde').value  = '';
  document.getElementById('fich-hasta').value  = '';
  buscarFichadas();
}

// ─── Programación ─────────────────────────────────────────────────────────────
let _tareaEditId = null;

async function renderProgramacion() {
  const data = await api('GET', '/tareas/').catch(() => ({ results: [] }));
  const lista = data.results || data;

  const countEl = document.getElementById('prog-count');
  if (countEl) countEl.textContent = lista.length ? lista.length : '';

  const tbody = document.getElementById('prog-tbody');
  if (!lista.length) {
    tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--muted);padding:30px">No hay tareas programadas. Cree una con "+ Nueva tarea".</td></tr>`;
    return;
  }

  tbody.innerHTML = lista.map(t => {
    const relojesText = t.relojes_nombres && t.relojes_nombres.length
      ? t.relojes_nombres.join(', ')
      : '—';
    const estadoBadge = t.activo
      ? '<span class="badge badge-ok">Activa</span>'
      : '<span class="badge badge-inactivo">Pausada</span>';
    const dot = t.activo
      ? '<span style="color:var(--success);font-size:10px">●</span>'
      : '<span style="color:var(--muted);font-size:10px">●</span>';
    const toggleBtn = t.activo
      ? `<button class="btn btn-ghost btn-sm" onclick="toggleTarea(${t.id})" title="Pausar">⏸</button>`
      : `<button class="btn btn-ghost btn-sm" onclick="toggleTarea(${t.id})" title="Activar">▶</button>`;
    return `
      <tr>
        <td>${dot}</td>
        <td style="font-weight:600">${t.nombre}</td>
        <td class="mono" style="color:var(--primary)">${t.expresion_cron}</td>
        <td>${relojesText}</td>
        <td class="mono">${t.proxima_ejecucion_display || '—'}</td>
        <td>${estadoBadge}</td>
        <td>
          <div class="actions-cell">
            ${toggleBtn}
            <button class="btn btn-ghost btn-sm" onclick="abrirModalTarea(${t.id})">✎ Editar</button>
            <button class="btn btn-danger btn-sm" onclick="eliminarTarea(${t.id}, '${t.nombre.replace(/'/g, "\\'")}')">✕</button>
          </div>
        </td>
      </tr>
    `;
  }).join('');
}

function abrirModalTarea(id) {
  _tareaEditId = id || null;
  document.getElementById('modal-tarea-titulo').textContent = id ? 'Editar tarea' : 'Nueva tarea';
  document.getElementById('tp-nombre').value = '';
  document.getElementById('tp-cron').value = '';
  document.getElementById('tp-activo').checked = true;

  api('GET', '/relojes/').then(data => {
    const lista = data.results || data;
    const container = document.getElementById('tp-relojes-list');
    if (!lista.length) {
      container.innerHTML = '<span style="color:var(--muted);font-size:12px">No hay relojes registrados</span>';
    } else {
      container.innerHTML = lista.map(r => `
        <label style="display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px">
          <input type="checkbox" class="tp-reloj-cb" value="${r.id}" style="accent-color:var(--primary)">
          <span>${r.nombre}</span>
          <span style="color:var(--muted);font-size:11px">${r.ip}</span>
        </label>
      `).join('');
    }

    if (id) {
      api('GET', `/tareas/${id}/`).then(t => {
        document.getElementById('tp-nombre').value   = t.nombre;
        document.getElementById('tp-cron').value     = t.expresion_cron;
        document.getElementById('tp-activo').checked = t.activo;
        document.querySelectorAll('.tp-reloj-cb').forEach(cb => {
          cb.checked = t.relojes.includes(parseInt(cb.value));
        });
      });
    }
  }).catch(() => {
    document.getElementById('tp-relojes-list').innerHTML =
      '<span style="color:var(--muted);font-size:12px">Error al cargar relojes</span>';
  });

  document.getElementById('modal-tarea').classList.add('open');
}

function cerrarModalTarea() {
  document.getElementById('modal-tarea').classList.remove('open');
}

async function guardarTarea() {
  const nombre = document.getElementById('tp-nombre').value.trim();
  const cron   = document.getElementById('tp-cron').value.trim();
  const activo = document.getElementById('tp-activo').checked;
  const relojes = Array.from(document.querySelectorAll('.tp-reloj-cb:checked'))
    .map(cb => parseInt(cb.value));

  if (!nombre) { toast('El nombre es obligatorio', 'error'); return; }
  if (!cron)   { toast('La expresión CRON es obligatoria', 'error'); return; }

  try {
    if (_tareaEditId) {
      await api('PATCH', `/tareas/${_tareaEditId}/`, { nombre, expresion_cron: cron, activo, relojes });
      toast('Tarea actualizada', 'ok');
    } else {
      await api('POST', '/tareas/', { nombre, expresion_cron: cron, activo, relojes });
      toast('Tarea creada', 'ok');
    }
    cerrarModalTarea();
    renderProgramacion();
  } catch (e) {
    const msg = e.data ? JSON.stringify(e.data) : 'Error al guardar';
    toast(msg, 'error');
  }
}

async function toggleTarea(id) {
  try {
    const res = await api('POST', `/tareas/${id}/toggle/`);
    toast(res.activo ? 'Tarea activada' : 'Tarea pausada', 'ok');
    renderProgramacion();
  } catch {
    toast('Error al cambiar estado', 'error');
  }
}

async function eliminarTarea(id, nombre) {
  if (!confirm(`¿Eliminar la tarea "${nombre}"? Esta acción no se puede deshacer.`)) return;
  try {
    await api('DELETE', `/tareas/${id}/`);
    toast(`Tarea "${nombre}" eliminada`, 'ok');
    renderProgramacion();
  } catch {
    toast('Error al eliminar tarea', 'error');
  }
}

// ─── Limpieza de relojes ──────────────────────────────────────────────────────
let _limpiezaPendiente = null; // null = todos, number = id de reloj

async function renderLimpieza() {
  const tbody = document.getElementById('limpieza-tbody');
  tbody.innerHTML = '<tr><td colspan="5" style="text-align:center;color:var(--muted);padding:30px">Cargando...</td></tr>';
  try {
    const relojes = await api('GET', '/relojes/?page_size=200');
    const lista = relojes.results ?? relojes;
    const activos = lista.filter(r => r.activo);
    if (!activos.length) {
      tbody.innerHTML = '<tr><td colspan="5" style="text-align:center;color:var(--muted);padding:30px">Sin relojes activos.</td></tr>';
      return;
    }
    tbody.innerHTML = activos.map(r => `
      <tr>
        <td><strong>${r.nombre}</strong></td>
        <td class="mono">${r.ip}:${r.puerto}</td>
        <td>${r.ultimo_ciclo_ok_display ?? '<span style="color:var(--muted)">—</span>'}</td>
        <td>${badgeEstado(r.ultimo_estado, r.activo)}</td>
        <td>
          <button class="btn btn-danger btn-sm" onclick="confirmarLimpiar(${r.id}, '${r.nombre}')">
            ⌫ Limpiar
          </button>
        </td>
      </tr>
    `).join('');
  } catch {
    tbody.innerHTML = '<tr><td colspan="5" style="text-align:center;color:var(--danger);padding:30px">Error al cargar relojes.</td></tr>';
  }
}

function confirmarLimpiar(id, nombre) {
  _limpiezaPendiente = id;
  const desc = document.getElementById('modal-limpieza-desc');
  const titulo = document.getElementById('modal-limpieza-titulo');
  if (id === null) {
    titulo.textContent = 'Limpiar todos los relojes';
    desc.textContent = 'Se borrarán los registros locales de asistencia de todos los relojes activos. Esta acción no puede deshacerse.';
  } else {
    titulo.textContent = `Limpiar ${nombre}`;
    desc.textContent = `Se borrarán los registros locales de asistencia del reloj "${nombre}". Esta acción no puede deshacerse.`;
  }
  document.getElementById('limpieza-password').value = '';
  document.getElementById('limpieza-error').style.display = 'none';
  document.getElementById('modal-limpieza').classList.add('open');
  setTimeout(() => document.getElementById('limpieza-password').focus(), 50);
}

function cerrarModalLimpieza() {
  document.getElementById('modal-limpieza').classList.remove('open');
  _limpiezaPendiente = null;
}

async function ejecutarLimpieza() {
  const password = document.getElementById('limpieza-password').value;
  const errorEl  = document.getElementById('limpieza-error');
  const btn      = document.getElementById('btn-confirmar-limpieza');

  if (!password) {
    errorEl.textContent = 'Ingresá tu contraseña';
    errorEl.style.display = '';
    return;
  }

  btn.disabled = true;
  btn.textContent = 'Limpiando...';
  errorEl.style.display = 'none';

  try {
    if (_limpiezaPendiente === null) {
      const data = await api('POST', '/relojes/limpiar-todos/', { password });
      const ok    = data.resultados.filter(r => r.ok).length;
      const fail  = data.resultados.filter(r => !r.ok);
      cerrarModalLimpieza();
      if (fail.length) {
        const nombres = fail.map(r => `${r.nombre}: ${r.error}`).join('\n');
        toast(`${ok} OK, ${fail.length} con error`, 'error');
        console.warn('Errores en limpieza:', nombres);
      } else {
        toast(`${ok} reloj${ok !== 1 ? 'es' : ''} limpiado${ok !== 1 ? 's' : ''} correctamente`, 'ok');
      }
    } else {
      await api('POST', `/relojes/${_limpiezaPendiente}/limpiar/`, { password });
      cerrarModalLimpieza();
      toast('Reloj limpiado correctamente', 'ok');
    }
    renderLimpieza();
  } catch (e) {
    errorEl.textContent = e.data?.error || 'Error al ejecutar la limpieza';
    errorEl.style.display = '';
  } finally {
    btn.disabled = false;
    btn.textContent = 'Confirmar limpieza';
  }
}

// ─── Init ─────────────────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  initAuth();
});
