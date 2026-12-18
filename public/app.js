import {groups, tools, workflows} from './catalog.js';
import {icon} from './icons.js';

const $ = (selector, root = document) => root.querySelector(selector);
const content = $('#content');
const navigation = $('#navigation');
const routes = new Map(tools.map(tool => [tool.id, tool]));
const cats = new Map(groups.map(([key, label, glyph]) => [key, {label, glyph}]));
const shortcuts = ['merge', 'split-extract', 'organize', 'compress', 'edit', 'pdf-office', 'office-pdf', 'protect-unlock'];
const helpDialog = $('#help-dialog');
const cmdDialog = $('#cmd-dialog');
const railScrim = $('#rail-scrim');
const limit = 500 * 1024 * 1024;
const codeExtensions = /\.(md|markdown|mdx|txt|py|pyw|js|mjs|cjs|ts|tsx|jsx|css|scss|json|yaml|yml|toml|sql|sh|bash|zsh|ps1|java|c|h|cpp|cc|hpp|cs|go|rs|rb|php|swift|kt|xml|ini|cfg|conf|diff|patch|r|lua|dart)$/i;
let state, stagedFiles, search = '', homeFilter = 'all', serial = 0, capabilitiesPromise;

document.querySelectorAll('[data-icon]').forEach(el => { el.innerHTML = icon(el.dataset.icon, 18); });
function setMenuOpen(open) {
  document.body.classList.toggle('menu-open', open);
  $('#menu').setAttribute('aria-expanded', String(open));
  railScrim.hidden = !open;
}
$('#help').addEventListener('click', () => helpDialog.showModal());
$('#close-help').addEventListener('click', () => helpDialog.close());
helpDialog.addEventListener('click', event => { if (event.target === helpDialog) helpDialog.close(); });
$('#menu').addEventListener('click', () => setMenuOpen(!document.body.classList.contains('menu-open')));
railScrim.addEventListener('click', () => setMenuOpen(false));

const themeColors = {aubergine:'#2D1E2F', riso:'#1E2433', dark:'#141918'};
function applyTheme(theme) {
  const chosen = themeColors[theme] ? theme : 'aubergine';
  if (chosen === 'aubergine') delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = chosen;
  document.querySelectorAll('[data-theme-pick]').forEach(btn => {
    const active = btn.dataset.themePick === chosen;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-pressed', String(active));
  });
  $('meta[name="theme-color"]')?.setAttribute('content', themeColors[chosen]);
  try { localStorage.setItem('paperwork-theme', chosen); } catch {}
}
document.querySelectorAll('[data-theme-pick]').forEach(btn => btn.addEventListener('click', () => applyTheme(btn.dataset.themePick)));
try { applyTheme(localStorage.getItem('paperwork-theme') || 'aubergine'); } catch { applyTheme('aubergine'); }

let cmdIndex = 0;
function renderCmd(query = '') {
  const words = query.toLowerCase().trim().split(/\s+/).filter(Boolean);
  const matches = tools.filter(t => words.every(w => `${t.title} ${t.description} ${cats.get(t.group)?.label || ''}`.toLowerCase().includes(w)));
  cmdIndex = Math.min(cmdIndex, Math.max(0, matches.length - 1));
  const list = $('#cmd-list');
  list.innerHTML = matches.length ? matches.map((t, i) => `<button type="button" class="cmd-item${i === cmdIndex ? ' active' : ''}" data-cmd-id="${t.id}" role="option" aria-selected="${i === cmdIndex}">
    <span class="cmd-item-icon">${icon(t.icon, 17)}</span>
    <span class="cmd-item-copy"><strong>${escape(t.title)}</strong><small>${escape(t.description)}</small></span>
  </button>`).join('') : '<div class="cmd-empty">No matching PDF tools found.</div>';
  list.querySelectorAll('[data-cmd-id]').forEach(btn => btn.addEventListener('click', () => {
    cmdDialog.close();
    location.hash = `tool/${btn.dataset.cmdId}`;
  }));
}
function openCmd() {
  cmdIndex = 0;
  const input = $('#cmd-input');
  input.value = '';
  renderCmd('');
  cmdDialog.showModal();
  input.focus();
}
$('#cmd-open').addEventListener('click', openCmd);
cmdDialog.addEventListener('click', event => { if (event.target === cmdDialog) cmdDialog.close(); });
$('#cmd-input').addEventListener('input', event => { cmdIndex = 0; renderCmd(event.target.value); });
$('#cmd-input').addEventListener('keydown', event => {
  const items = [...$('#cmd-list').querySelectorAll('[data-cmd-id]')];
  if (!items.length) return;
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    cmdIndex = (cmdIndex + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
    items.forEach((el, i) => {
      el.classList.toggle('active', i === cmdIndex);
      el.setAttribute('aria-selected', String(i === cmdIndex));
    });
    items[cmdIndex].scrollIntoView({block:'nearest'});
  } else if (event.key === 'Enter') {
    event.preventDefault();
    items[cmdIndex]?.click();
  }
});

function escape(text = '') {
  return String(text ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
}

function bytes(size) {
  return size < 1024 * 1024 ? `${Math.max(1, Math.round(size / 1024))} KB` : `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function route() {
  const [path, key] = (location.hash.slice(1) || 'tools').split('/');
  return {tool:path === 'tool' ? routes.get(key) : null, category:path === 'category' && cats.has(key) ? key : ''};
}

function navLink(key, label, glyph, href, active) {
  return `<a class="nav-item${active ? ' current' : ''}" href="${href}" ${active ? 'aria-current="page"' : ''} data-nav="${key}">${icon(glyph,18)}<span>${label}</span></a>`;
}

function renderNav(tool, category) {
  navigation.innerHTML = [
    navLink('all','All tools','grid','#tools', !tool && !category),
    '<div class="nav-rule"></div>',
    ...groups.map(([key,label,glyph]) => navLink(key,label,glyph,`#category/${key}`,category === key || tool?.group === key)),
    '<div class="nav-rule"></div>',
    navLink('workflow','Workflows','flow','#tool/workflow',tool?.id === 'workflow'),
  ].join('');
  $('#crumb').innerHTML = `<a href="#tools">Workspace</a><span>/</span><strong>${escape(tool?.title || cats.get(category)?.label || 'All tools')}</strong>`;
}

function render() {
  const {tool, category} = route();
  if (state) {
    state.controller?.abort();
    state.previewUrls.forEach(URL.revokeObjectURL);
    if (state.output) URL.revokeObjectURL(state.output.url);
  }
  state = null;
  setMenuOpen(false);
  renderNav(tool, category);
  if (tool) renderTool(tool);
  else renderLibrary(category);
  window.scrollTo(0,0);
}

function homeDestination(files) {
  const names = files.map(file => file.name.toLowerCase());
  if (names.every(name => /\.(jpe?g|png|webp|tiff?|bmp)$/.test(name))) return 'image-pdf';
  if (names.every(name => /\.pdf$/.test(name))) return files.length > 1 ? 'merge' : 'edit';
  if (names.length !== 1) return '';
  if (codeExtensions.test(names[0])) return 'markdown-pdf';
  const types = [[/\.(docx?|odt|xlsx?|ods|pptx?|odp)$/,'office-pdf']];
  return types.find(([pattern]) => pattern.test(names[0]))?.[1];
}

function card(tool) {
  return `<a href="#tool/${tool.id}" class="tool-card ${tool.group}">
    <span class="tool-symbol">${icon(tool.icon,20)}</span>
    <span class="tool-body">
      <strong>${escape(tool.title)}</strong>
      <span class="tool-description">${escape(tool.description)}</span>
    </span>
    <span class="tool-arrow" aria-hidden="true">${icon('arrowRight',16)}</span>
  </a>`;
}

function renderLibrary(category) {
  const group = cats.get(category);
  const filterTabs = !category ? `<div class="filter-bar" role="group" aria-label="Filter tools by category">
    <span class="filter-glider" aria-hidden="true"></span>
    <button type="button" class="filter-chip${homeFilter === 'all' ? ' active' : ''}" data-filter="all" aria-pressed="${homeFilter === 'all'}">All</button>
    ${groups.map(([key, label]) => `<button type="button" class="filter-chip${homeFilter === key ? ' active' : ''}" data-filter="${key}" aria-pressed="${homeFilter === key}">${escape(label)}</button>`).join('')}
    <button type="button" class="filter-chip${homeFilter === 'workflow' ? ' active' : ''}" data-filter="workflow" aria-pressed="${homeFilter === 'workflow'}">Workflows</button>
  </div>` : '';
  content.innerHTML = `
    ${category ? '' : `<section class="welcome">
      <div class="welcome-copy"><h1>Your PDF workspace</h1><p>Merge, edit, convert, and generate PDFs locally on your computer.</p>
        <div class="welcome-actions"><a href="#tool/markdown-pdf" class="welcome-pill">${icon('fileCode',16)} Markdown &amp; Code to PDF</a><a href="#tool/edit" class="welcome-pill">${icon('pen',16)} Edit PDF</a></div>
      </div>
      <div class="quick-drop" id="quick-drop">
        <div class="file-stack" aria-hidden="true"><span></span><span>${icon('pages',31)}</span></div>
        <div class="quick-copy"><strong>Start with a file</strong><p>Drop a PDF, image, Markdown, code, or Office file here</p></div>
        <label class="button light" for="quick-file" tabindex="0">Choose files</label>
        <input id="quick-file" class="sr-only" type="file" tabindex="-1" multiple accept=".pdf,.png,.jpg,.jpeg,.webp,.tif,.tiff,.bmp,.doc,.docx,.odt,.ppt,.pptx,.odp,.xls,.xlsx,.ods,.html,.htm,.md,.markdown,.txt,.py,.js,.ts,.tsx,.jsx,.css,.json,.yaml,.yml,.sql,.sh,.ps1,.java,.c,.cpp,.go,.rs">
        <p id="quick-error" class="quick-error" role="alert" hidden></p>
      </div>
    </section>`}
    <section class="library" aria-labelledby="library-title">
      <div class="library-head"><div>${category ? `<h1 id="library-title">${group.label}</h1>` : '<h2 id="library-title">All tools</h2>'}<p id="result-count" aria-live="polite"></p></div>
        <div class="search">${icon('search',19)}<input id="search" type="search" placeholder="Find a tool" aria-label="Find a tool" value="${escape(search)}"><kbd>/</kbd></div>
      </div>
      ${filterTabs}
      ${category ? `<div class="ferris-wrap">
        <div class="conveyor-head"><span class="conveyor-hint">Ferris wheel · hover to pause · drag or spin</span>
          <div class="conveyor-controls">
            <button type="button" class="conveyor-btn" id="belt-prev" aria-label="Spin wheel left">${icon('back',17)}</button>
            <button type="button" class="conveyor-btn ferris-toggle" id="wheel-toggle" aria-pressed="false">Pause</button>
            <button type="button" class="conveyor-btn" id="belt-next" aria-label="Spin wheel right">${icon('next',17)}</button>
          </div>
        </div>
        <div class="ferris-stage" id="ferris-stage">
          <svg class="ferris-frame" id="ferris-frame" aria-hidden="true">
            <g id="ferris-legs"></g>
            <circle class="ferris-rim" id="ferris-rim"></circle>
            <circle class="ferris-rim-mid" id="ferris-rim-mid"></circle>
            <circle class="ferris-rim-inner" id="ferris-rim-inner"></circle>
            <g id="ferris-spokes"></g>
            <circle class="ferris-hub-outer" id="ferris-hub-outer" r="20"></circle>
            <circle class="ferris-hub" id="ferris-hub" r="9"></circle>
          </svg>
          <div id="catalog" class="tool-grid ferris-wheel"></div>
        </div>
      </div>` : '<div id="catalog" class="tool-grid"></div>'}
    </section>
    <footer class="footer"><a href="#tools">Paperwork</a><span>${icon('shield',16)} Local processing</span></footer>`;
  const input = $('#search');
  let refreshWheel = null;
  const show = () => {
    const words = input.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
    const activeGroup = category || (words.length || homeFilter === 'all' ? '' : homeFilter);
    const essentialsOnly = !category && !words.length && homeFilter === 'all';
    const visible = essentialsOnly
      ? shortcuts.map(id => routes.get(id)).filter(Boolean)
      : tools.filter(tool => (!activeGroup || tool.group === activeGroup) && words.every(word =>
          `${tool.title} ${tool.description} ${cats.get(tool.group)?.label || ''}`.toLowerCase().includes(word)));
    $('#result-count').textContent = essentialsOnly
      ? `${visible.length} essentials · search or pick a category for all ${tools.length}`
      : `${visible.length} ${visible.length === 1 ? 'tool' : 'tools'}`;
    $('#catalog').innerHTML = visible.length ? visible.map(card).join('') :
      '<div class="empty"><h3>No tools found</h3><p>Try “merge”, “markdown”, “Word”, or another format.</p></div>';
    refreshWheel?.();
  };
  input.addEventListener('input', () => { search = input.value; show(); });
  const syncFilterPill = () => {
    const bar = $('.filter-bar');
    const active = bar?.querySelector('.filter-chip.active');
    const glider = bar?.querySelector('.filter-glider');
    if (!bar || !active || !glider) return;
    const left = active.offsetLeft;
    const top = active.offsetTop;
    const right = Math.max(0, bar.clientWidth - (left + active.offsetWidth));
    const bottom = Math.max(0, bar.clientHeight - (top + active.offsetHeight));
    glider.style.clipPath = `inset(${top}px ${right}px ${bottom}px ${left}px round 999px)`;
  };
  document.querySelectorAll('[data-filter]').forEach(chip => chip.addEventListener('click', () => {
    homeFilter = chip.dataset.filter;
    document.querySelectorAll('[data-filter]').forEach(btn => {
      const selected = btn === chip;
      btn.classList.toggle('active', selected);
      btn.setAttribute('aria-pressed', String(selected));
    });
    syncFilterPill();
    show();
  }));
  requestAnimationFrame(syncFilterPill);
  window.addEventListener('resize', syncFilterPill, {passive: true});
  show();
  if (category) {
    const stage = $('#ferris-stage');
    const wheel = $('#catalog');
    const legsGroup = $('#ferris-legs');
    const rim = $('#ferris-rim');
    const rimMid = $('#ferris-rim-mid');
    const rimInner = $('#ferris-rim-inner');
    const spokesGroup = $('#ferris-spokes');
    const hubOuter = $('#ferris-hub-outer');
    const hub = $('#ferris-hub');
    const toggle = $('#wheel-toggle');
    const prev = $('#belt-prev');
    const next = $('#belt-next');
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let phase = 0, impulse = 0, userPaused = reduced, hoverPaused = false, dragging = false, dragX = 0, lastTime = performance.now();
    let cards = [];
    const buildWheelGeometry = (cx, cy, r, h) => {
      const count = 16;
      const innerR = Math.max(48, r - 24);
      const midR = (r + innerR) / 2;
      const legY = h - 16;
      const legSpread = Math.min(r * 0.65, 170);
      legsGroup.innerHTML = `<line class="ferris-leg" x1="${cx.toFixed(1)}" y1="${cy.toFixed(1)}" x2="${(cx - legSpread).toFixed(1)}" y2="${legY.toFixed(1)}" />
        <line class="ferris-leg" x1="${cx.toFixed(1)}" y1="${cy.toFixed(1)}" x2="${(cx + legSpread).toFixed(1)}" y2="${legY.toFixed(1)}" />
        <line class="ferris-base" x1="${(cx - legSpread - 26).toFixed(1)}" y1="${legY.toFixed(1)}" x2="${(cx + legSpread + 26).toFixed(1)}" y2="${legY.toFixed(1)}" />`;
      const trussPts = [];
      const spokesHtml = Array.from({length: count}, (_, i) => {
        const a = (i / count) * Math.PI * 2;
        const aNext = ((i + 0.5) / count) * Math.PI * 2;
        const xOut = Math.cos(a) * r, yOut = Math.sin(a) * r;
        const xIn = Math.cos(a) * innerR, yIn = Math.sin(a) * innerR;
        const xMid = Math.cos(aNext) * midR, yMid = Math.sin(aNext) * midR;
        trussPts.push(`${xIn.toFixed(1)},${yIn.toFixed(1)} ${xMid.toFixed(1)},${yMid.toFixed(1)}`);
        return `<line x1="0" y1="0" x2="${xOut.toFixed(1)}" y2="${yOut.toFixed(1)}" />`;
      }).join('');
      spokesGroup.innerHTML = `<polygon class="ferris-truss" points="${trussPts.join(' ')}" />${spokesHtml}`;
    };
    refreshWheel = () => {
      cards = [...wheel.querySelectorAll('.tool-card')];
      const hasCards = cards.length > 0;
      $('#ferris-frame').style.opacity = hasCards ? '1' : '0.25';
      prev.disabled = cards.length < 2;
      next.disabled = cards.length < 2;
    };
    refreshWheel();
    if (reduced) {
      toggle.textContent = 'Play';
      toggle.setAttribute('aria-pressed', 'true');
    }
    toggle?.addEventListener('click', () => {
      userPaused = !userPaused;
      toggle.textContent = userPaused ? 'Play' : 'Pause';
      toggle.setAttribute('aria-pressed', String(userPaused));
    });
    prev?.addEventListener('click', () => { impulse -= 1.85; });
    next?.addEventListener('click', () => { impulse += 1.85; });
    stage.addEventListener('pointerenter', () => { hoverPaused = true; });
    stage.addEventListener('pointerleave', () => { hoverPaused = false; dragging = false; });
    stage.addEventListener('focusin', () => { hoverPaused = true; });
    stage.addEventListener('focusout', () => { if (!stage.contains(document.activeElement)) hoverPaused = false; });
    stage.addEventListener('wheel', event => {
      if (cards.length < 2) return;
      event.preventDefault();
      phase += (event.deltaY + event.deltaX) * 0.0022;
    }, {passive: false});
    stage.addEventListener('pointerdown', event => {
      if (event.target.closest('.tool-card') || event.button !== 0) return;
      dragging = true;
      dragX = event.clientX;
      stage.setPointerCapture(event.pointerId);
    });
    stage.addEventListener('pointermove', event => {
      if (!dragging) return;
      const dx = event.clientX - dragX;
      dragX = event.clientX;
      phase += dx * 0.0045;
    });
    for (const ev of ['pointerup', 'pointercancel']) stage.addEventListener(ev, () => { dragging = false; });
    let lastW = 0, lastR = 0;
    const tick = (now) => {
      if (!stage.isConnected) return;
      const dt = Math.min(0.05, (now - lastTime) / 1000);
      lastTime = now;
      const moving = !userPaused && !hoverPaused && !dragging && cards.length > 1;
      if (moving) phase += 0.16 * dt;
      if (Math.abs(impulse) > 0.001) {
        phase += impulse * dt;
        impulse *= Math.pow(0.04, dt);
      } else impulse = 0;
      const W = stage.clientWidth;
      const H = stage.clientHeight;
      const cx = W / 2;
      const cy = H - (W <= 720 ? 132 : 155);
      const R = Math.min(285, Math.max(115, Math.min(W * 0.36, cy - 36)));
      if (Math.abs(R - lastR) > 1 || Math.abs(W - lastW) > 1) {
        lastR = R;
        lastW = W;
        const innerR = Math.max(48, R - 24);
        rim.setAttribute('cx', cx); rim.setAttribute('cy', cy); rim.setAttribute('r', R);
        rimMid.setAttribute('cx', cx); rimMid.setAttribute('cy', cy); rimMid.setAttribute('r', (R + innerR) / 2);
        rimInner.setAttribute('cx', cx); rimInner.setAttribute('cy', cy); rimInner.setAttribute('r', innerR);
        hubOuter.setAttribute('cx', cx); hubOuter.setAttribute('cy', cy);
        hub.setAttribute('cx', cx); hub.setAttribute('cy', cy);
        buildWheelGeometry(cx, cy, R, H);
      }
      const t = now / 1000;
      const n = cards.length;
      const rock = n > 1 && n <= 3 ? Math.sin(phase * 1.6) * 0.28 : 0;
      const spokeAngleDeg = (n > 1 && n <= 3 ? rock : phase) * 180 / Math.PI;
      spokesGroup.setAttribute('transform', `translate(${cx.toFixed(1)}, ${cy.toFixed(1)}) rotate(${spokeAngleDeg.toFixed(2)})`);
      if (n === 1) {
        const sway = reduced ? 0 : Math.sin(t * 1.4) * 1.5;
        const hovered = cards[0].matches(':hover, :focus-visible');
        cards[0].style.transform = `translate3d(${cx.toFixed(1)}px, ${(cy - R + 8).toFixed(1)}px, 0) translate(-50%, 0) rotate(${sway.toFixed(2)}deg) scale(${hovered ? 1.04 : 1})`;
        cards[0].style.opacity = '1';
        cards[0].style.visibility = 'visible';
        cards[0].style.zIndex = '20';
        cards[0].style.pointerEvents = 'auto';
      } else if (n > 1 && n <= 3) {
        const spread = n === 2 ? 1.04 : 0.82;
        cards.forEach((el, i) => {
          const a = (i - (n - 1) / 2) * spread + rock;
          el.style.visibility = 'visible';
          const x = cx + R * Math.sin(a);
          const y = cy - R * Math.cos(a);
          const edge = Math.min(1, Math.abs(a) / (Math.PI * 0.5));
          const hovered = el.matches(':hover, :focus-visible');
          const tilt = (a / (Math.PI * 0.5)) * 8 + (moving && !hovered ? Math.sin(t * 1.8 + i * 1.4) * 1.4 : 0);
          const scale = (1 - edge * 0.06) * (hovered ? 1.06 : 1);
          el.style.transform = `translate3d(${x.toFixed(1)}px, ${(y + 8).toFixed(1)}px, 0) translate(-50%, 0) rotate(${tilt.toFixed(2)}deg) scale(${scale.toFixed(3)})`;
          el.style.opacity = '1';
          el.style.zIndex = String(hovered ? 35 : Math.round((1 - edge) * 20));
          el.style.pointerEvents = 'auto';
        });
      } else if (n > 3) {
        const visibleArc = Math.PI * 0.74;
        const step = Math.PI / 2.6;
        const totalSpan = n * step;
        cards.forEach((el, i) => {
          let a = ((i * step + phase) % totalSpan + totalSpan) % totalSpan;
          if (a > totalSpan / 2) a -= totalSpan;
          const visible = Math.abs(a) <= visibleArc;
          if (!visible) {
            el.style.opacity = '0';
            el.style.visibility = 'hidden';
            el.style.pointerEvents = 'none';
            el.style.zIndex = '0';
            return;
          }
          el.style.visibility = 'visible';
          const x = cx + R * Math.sin(a);
          const y = cy - R * Math.cos(a);
          const edge = Math.min(1, Math.abs(a) / (Math.PI * 0.5));
          const hovered = el.matches(':hover, :focus-visible');
          const tilt = (a / (Math.PI * 0.5)) * 8 + (moving && !hovered ? Math.sin(t * 1.8 + i * 1.4) * 1.4 : 0);
          const scale = (1 - edge * 0.08) * (hovered ? 1.06 : 1);
          el.style.transform = `translate3d(${x.toFixed(1)}px, ${(y + 8).toFixed(1)}px, 0) translate(-50%, 0) rotate(${tilt.toFixed(2)}deg) scale(${scale.toFixed(3)})`;
          el.style.opacity = '1';
          el.style.zIndex = String(hovered ? 35 : Math.round((1 - edge) * 20));
          el.style.pointerEvents = 'auto';
        });
      }
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }
  if (!category) {
    const begin = files => {
      if (!files.length) return;
      const id = homeDestination(files);
      if (!id) {
        const error = $('#quick-error');
        error.hidden = false;
        error.textContent = 'Choose PDFs, images, or one supported Office, HTML, Markdown, or code file.';
        return;
      }
      stagedFiles = files;
      location.hash = `tool/${id}`;
    };
    const picker = $('#quick-file');
    picker.addEventListener('change', () => begin([...picker.files]));
    wireDrop($('#quick-drop'), begin);
    keyboardLabel($('label[for="quick-file"]'), picker);
  }
}

function keyboardLabel(label, input) {
  label.addEventListener('keydown', event => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    event.preventDefault();
    input.click();
  });
}

function wireDrop(target, add) {
  target.addEventListener('dragover', event => {
    if (!event.dataTransfer.types.includes('Files')) return;
    event.preventDefault();
    target.classList.add('dragging');
  });
  target.addEventListener('dragleave', event => {
    if (!target.contains(event.relatedTarget)) target.classList.remove('dragging');
  });
  target.addEventListener('drop', event => {
    event.preventDefault();
    target.classList.remove('dragging');
    add([...event.dataTransfer.files]);
  });
}

function field(spec) {
  const {key,label,type = 'text',value = '',min,max,hint,choices,required,placeholder = ''} = spec;
  const id = `option-${key}`;
  const props = `id="${id}" name="${key}" ${required ? 'required' : ''} ${hint ? `aria-describedby="${id}-hint"` : ''}`;
  let control;
  if (choices) control = `<select ${props}>${choices.map(([val,text]) => `<option value="${escape(val)}" ${value === val ? 'selected' : ''}>${escape(text)}</option>`).join('')}</select>`;
  else if (type === 'image' || type === 'certificate') control = `<input ${props} type="file" accept="${type === 'image' ? '.png,.jpeg,.jpg,.webp' : '.p12,.pfx'}">`;
  else control = `<input ${props} type="${type}" value="${escape(value)}" placeholder="${escape(placeholder)}" ${min == null ? '' : `min="${min}"`} ${max == null ? '' : type === 'number' ? `max="${max}"` : `maxlength="${max}"`}>`;
  return `<div class="field"><label for="${id}">${escape(label)}</label>${control}${hint ? `<small id="${id}-hint">${escape(hint)}</small>` : ''}</div>`;
}

function renderTool(tool) {
  state = {tool, files:[], pages:[], marks:[], assets:new Map(), previewUrls:new Map(), page:0, inspection:0,
    busy:false, steps:[], fills:{}, sourceDirty:false, sourceView:'split'};
  content.innerHTML = `
    <div class="tool-head"><a href="#tools" class="back-link">${icon('back',17)} All tools</a>
    <div class="tool-title ${tool.group}"><span class="tool-symbol">${icon(tool.icon,27)}</span><div><h1>${escape(tool.title)}</h1><p>${escape(tool.description)}</p></div></div></div>
    <form id="job" class="workbench">
      <section class="work-area" aria-label="Document">
        <div class="panel">
          <div id="drop" class="drop">
            <span class="drop-icon">${icon('upload',26)}</span>
            <strong>${tool.min === 1 && tool.max === 1 ? 'Drop a file here' : 'Drop files here'}</strong>
            <p>${tool.accept === '.pdf' ? 'PDF files' : 'Supported files'} up to 500 MB total</p>
            <div class="drop-actions"><label class="button primary" for="file" tabindex="0">Choose ${tool.max > 1 ? 'files' : 'file'}</label>
            <span class="drop-compact-hint">${tool.max > 1 ? 'Drop more files or click to add' : 'Drop a different file to replace'}</span>
            ${tool.camera ? '<label class="button secondary" for="camera" tabindex="0">Use camera</label><input class="sr-only" tabindex="-1" id="camera" type="file" accept="image/*" capture="environment">' : ''}
            ${tool.accept === '.pdf' ? '<button type="button" class="button quiet" id="sample">Try a sample</button>' : ''}</div>
            <input class="sr-only" tabindex="-1" id="file" type="file" ${tool.max > 1 ? 'multiple' : ''} accept="${tool.accept}">
          </div>
          <div id="files" class="files" hidden></div>
        </div>
        <div id="workspace"></div>
      </section>
      <aside class="job-controls panel">
        <h2>${tool.id === 'workflow' ? 'Workflow steps' : 'Settings'}</h2>
        ${tool.help ? `<p class="panel-copy">${escape(tool.help)}</p>` : ''}
        <div id="fields">${(tool.fields || []).map(field).join('')}</div>
        <div id="controls"></div>
        <button type="submit" class="button primary full" id="run">${tool.id === 'workflow' ? 'Run workflow' : tool.id === 'edit' ? 'Save PDF' : tool.id === 'markdown-pdf' ? 'Generate PDF' : escape(tool.title)}</button>
        <div class="job-message" id="job-message" role="status" aria-live="polite"></div>
        <div id="output"></div>
      </aside>
    </form>`;
  const filePicker = $('#file');
  filePicker.addEventListener('change', () => { addFiles([...filePicker.files]); filePicker.value = ''; });
  keyboardLabel($('label[for="file"]'), filePicker);
  if (tool.camera) {
    const camera = $('#camera');
    camera.addEventListener('change', () => { addFiles([...camera.files]); camera.value = ''; });
    keyboardLabel($('label[for="camera"]'), camera);
  }
  $('#sample')?.addEventListener('click', async () => {
    const job = state;
    try {
      const response = await fetch('/api/sample');
      if (!response.ok) throw Error('The sample PDF could not be loaded.');
      const blob = await response.blob();
      if (state !== job) return;
      addFiles([new File([blob], 'sample-project.pdf', {type:'application/pdf'}),
        ...(tool.min > 1 ? [new File([blob], 'sample-appendix.pdf', {type:'application/pdf'})] : [])]);
    } catch (error) {
      if (state === job) message(error.message, true);
    }
  });
  wireDrop($('#drop'), addFiles);
  $('#job').addEventListener('submit', run);
  $('#fields').addEventListener('input', () => {
    clearOutput();
    if (tool.sourceEditor) updateSourcePreview();
  });
  $('#fields').addEventListener('change', () => {
    clearOutput();
    if (tool.sourceEditor) updateSourcePreview();
  });
  renderControls();
  if (tool.sourceEditor) renderSourceWorkbench();
  if (tool.id === 'translate') checkCapabilities();
  if (stagedFiles) {
    addFiles(stagedFiles);
    stagedFiles = null;
  }
}

function message(text = '', error = false) {
  const el = $('#job-message');
  el.textContent = text;
  el.classList.toggle('error', error);
}

function clearOutput() {
  if (state.output) URL.revokeObjectURL(state.output.url);
  state.output = null;
  $('#output').replaceChildren();
}

function addFiles(files) {
  if (!files.length || state.busy) return;
  const {tool} = state;
  const allowed = tool.accept.split(',');
  if (files.some(file => !allowed.some(ext => file.name.toLowerCase().endsWith(ext)))) {
    message('Choose a file in one of the supported formats.', true);
    return;
  }
  const current = tool.max === 1 ? [] : state.files;
  if (current.length + files.length > tool.max) {
    message(`This tool supports up to ${tool.max} ${tool.max === 1 ? 'file' : 'files'} per job.`, true);
    return;
  }
  if ([...current.map(entry => entry.file), ...files].reduce((sum, file) => sum + file.size, 0) > limit) {
    message('Keep the combined files below 500 MB.', true);
    return;
  }
  state.files = [...current, ...files.map(file => ({file,id:++serial}))];
  if (tool.max === 1) resetEditor();
  filesChanged();
}

function resetEditor() {
  state.page = 0;
  state.marks = [];
  state.selectedMark = null;
  state.assets.clear();
  state.fills = {};
  state.pages = [];
  state.previewUrls.forEach(URL.revokeObjectURL);
  state.previewUrls.clear();
  $('#pending')?.replaceChildren();
  $('#existing-fields')?.replaceChildren();
  if ($('#place-center')) $('#place-center').hidden = true;
  if ($('#suggest-fields')) $('#suggest-fields').hidden = true;
}

function move(list, index, delta) {
  if (index + delta < 0 || index + delta >= list.length) return;
  [list[index],list[index + delta]] = [list[index + delta],list[index]];
}

function actionButton(action, label, disabled = false) {
  return `<button class="icon-btn" type="button" data-action="${action}" aria-label="${label}" title="${label}" ${disabled ? 'disabled':''}>${icon(action,17)}</button>`;
}

async function filesChanged() {
  const job = state;
  const inspection = ++job.inspection;
  job.loading = false;
  clearOutput();
  message();
  const list = $('#files');
  $('#drop').classList.toggle('compact', !!state.files.length);
  list.hidden = !state.files.length;
  const listHeader = state.files.length > 1 ? `<div class="files-head"><span>${state.files.length} files selected</span><button type="button" class="button quiet clear-files" id="clear-files">Clear all</button></div>` : '';
  list.innerHTML = listHeader + state.files.map(({file}, i) => `<div class="file-row" data-index="${i}">
    <span class="file-type">${icon('file',19)}</span><div class="file-info"><strong>${escape(file.name)}</strong><small>${bytes(file.size)}</small></div>
    ${state.tool.max > 1 && !state.tool.compare && !state.tool.order ? actionButton('up','Move file up',i === 0) + actionButton('down','Move file down',i === state.files.length-1) : ''}
    ${actionButton('x','Remove file')}</div>`).join('');
  $('#clear-files')?.addEventListener('click', () => {
    if (state.busy) return;
    state.files = [];
    resetEditor();
    filesChanged();
    $('label[for="file"]')?.focus();
  });
  list.querySelectorAll('[data-action]').forEach(button => button.addEventListener('click', () => {
    if (state.busy) return;
    const i = Number(button.closest('.file-row').dataset.index);
    const action = button.dataset.action;
    if (action === 'x') {
      const [removed] = state.files.splice(i, 1);
      state.pages = state.pages.filter(page => page.id !== removed.id);
      for (const [key, url] of state.previewUrls) {
        if (key.startsWith(removed.id + ':')) {
          URL.revokeObjectURL(url);
          state.previewUrls.delete(key);
        }
      }
      if (!state.files.length || state.tool.compare) resetEditor();
    } else move(state.files, i, action === 'up' ? -1 : 1);
    filesChanged();
    const row = list.querySelector(`[data-index="${Math.min(i, state.files.length - 1)}"]`);
    (row?.querySelector('button:not(:disabled)') || $('label[for="file"]')).focus();
  }));
  if (state.tool.sourceEditor) {
    if (!state.files.length) {
      state.sourceDirty = false;
      updateSourceBadge();
      return;
    }
    const entry = state.files[0];
    if (entry.file.size <= 2 * 1024 * 1024) {
      try {
        const text = await entry.file.text();
        if (state !== job || state.inspection !== inspection) return;
        const editor = $('#source-editor');
        if (editor) {
          editor.value = text;
          state.sourceDirty = false;
          updateSourceBadge(`Loaded ${entry.file.name}`);
          updateSourcePreview();
        }
      } catch { /* Fall back to uploading the raw file on submit. */ }
    }
    return;
  }
  const area = $('#workspace');
  if (!state.files.length) {
    area.replaceChildren();
    $('#existing-fields')?.replaceChildren();
    return;
  }
  if (!(state.tool.canvas || state.tool.order || state.tool.compare)) return;
  const files = [...state.files];
  state.loading = true;
  area.innerHTML = '<div class="panel notice" role="status">Reading PDF pages…</div>';
  try {
    await Promise.all(files.map(async entry => {
      if (entry.info) return;
      const data = new FormData();
      data.append('file', entry.file);
      if (state.tool.id === 'forms') data.append('suggest','yes');
      entry.info = await responseData(await fetch('/api/inspect', {method:'POST', body:data}), 'json');
    }));
    if (state !== job || state.inspection !== inspection) return;
    if (state.tool.order) {
      for (const entry of state.files) {
        if (!entry.added) {
          state.pages.push(...Array.from({length:entry.info.pages}, (_, page) => ({id:entry.id, page})));
          entry.added = true;
        }
      }
      renderOrder();
    } else if (state.tool.compare) renderCompare();
    else {
      renderPreview();
      if (state.tool.id === 'forms') renderFields();
    }
  } catch (error) {
    if (state === job && state.inspection === inspection) {
      message(error.message, true);
      area.replaceChildren();
    }
  } finally {
    if (state === job && state.inspection === inspection) state.loading = false;
  }
}

async function responseData(response, body) {
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw Error(data.error || 'Paperwork could not process this request.');
  }
  return response[body]();
}

async function previewImage(entry, page, node, edits = []) {
  const job = state;
  const key = `${entry.id}:${page}${edits.length ? ':edited' : ''}`;
  const revision = String(++serial);
  node.dataset.revision = revision;
  const active = () => state === job && node.isConnected && node.dataset.revision === revision;
  try {
    let url = edits.length ? null : job.previewUrls.get(key);
    if (!url) {
      const data = new FormData();
      data.append('file', entry.file);
      data.append('page', String(page));
      if (edits.length) data.append('replacements', JSON.stringify(edits));
      const blob = await responseData(await fetch('/api/preview', {method:'POST',body:data}), 'blob');
      if (!active()) return;
      const previous = job.previewUrls.get(key);
      if (edits.length && previous) URL.revokeObjectURL(previous);
      else url = previous;
      if (!url) {
        url = URL.createObjectURL(blob);
        job.previewUrls.set(key, url);
      }
    }
    if (active()) node.src = url;
  } catch (error) {
    if (active()) message(error.message, true);
  }
}

function paging(count) {
  return `<div class="page-nav">${actionButton('back','Previous page',state.page < 1)}<span>Page ${state.page + 1} of ${count}</span>${actionButton('next','Next page',state.page + 1 >= count)}</div>`;
}

function wirePaging(draw) {
  $('#workspace').querySelectorAll('.page-nav button').forEach(button => button.addEventListener('click', () => {
    state.page += button.dataset.action === 'back' ? -1 : 1;
    draw();
    $('#workspace').querySelector('.page-nav button:not(:disabled)')?.focus();
  }));
}

function renderCompare() {
  if (state.files.length < 2) {
    $('#workspace').innerHTML = '<div class="panel notice">Add an updated PDF to compare with the original.</div>';
    return;
  }
  const count = Math.max(...state.files.map(item => item.info.pages));
  state.page = Math.min(state.page, count - 1);
  $('#workspace').innerHTML = `<section class="panel preview"><div class="preview-head"><h2>Side by side</h2>${paging(count)}</div>
    <div class="compare-grid">${state.files.map((entry,i) => `<div><strong>${i ? 'Updated' : 'Original'}</strong>
    ${entry.info.pages > state.page ? `<img alt="Page ${state.page + 1} of the ${i ? 'updated' : 'original'} PDF" data-compare="${i}">` : '<p>There is no page here.</p>'}</div>`).join('')}</div></section>`;
  document.querySelectorAll('[data-compare]').forEach(node => previewImage(state.files[Number(node.dataset.compare)], state.page, node));
  wirePaging(renderCompare);
}

function renderOrder() {
  $('#workspace').innerHTML = `<section class="panel preview"><div class="preview-head"><h2>Page order</h2><span>${state.pages.length} pages</span></div>
    <div class="order-grid">${state.pages.map((item, i) => {
      const entry = state.files.find(file => file.id === item.id);
      return `<div class="order-page" data-page="${i}"><img alt="${escape(entry.file.name)}, page ${item.page+1}" loading="lazy">
      <p title="${escape(entry.file.name)}">${escape(entry.file.name)} · ${item.page + 1}</p><div>
      ${actionButton('back','Move page earlier',i === 0)}${actionButton('next','Move page later',i === state.pages.length-1)}
      ${actionButton('plus','Duplicate page',state.pages.length >= 500)}${actionButton('x','Remove page')}</div></div>`;
    }).join('') || '<p>Add another PDF to restore pages to the output.</p>'}</div></section>`;
  const observer = new IntersectionObserver(entries => {
    for (const item of entries) {
      if (!item.isIntersecting || !item.target.isConnected) continue;
      observer.unobserve(item.target);
      const {id,page} = state.pages[Number(item.target.dataset.page)];
      previewImage(state.files.find(entry => entry.id === id), page, $('img', item.target));
    }
  }, {rootMargin:'150px'});
  document.querySelectorAll('.order-page').forEach(el => observer.observe(el));
  document.querySelectorAll('.order-page button').forEach(button => button.addEventListener('click', () => {
    if (state.busy) return;
    observer.disconnect();
    const i = Number(button.closest('.order-page').dataset.page);
    const act = button.dataset.action;
    if (act === 'plus') state.pages.splice(i+1,0,{...state.pages[i]});
    else if (act === 'x') state.pages.splice(i,1);
    else move(state.pages, i, act === 'back' ? -1 : 1);
    renderOrder();
    $(`.order-page[data-page="${Math.min(i, state.pages.length-1)}"] button:not(:disabled)`)?.focus();
  }));
}

const editActions = {
  edit:[['edit-text','Edit existing text'],['text','Add text'],['stamp','Rubber stamp'],['image','Add image'],['shape','Rectangle'],
    ['ellipse','Ellipse'],['drawn','Freehand drawing'],['note','Note']],
  forms:[['text','Text field'],['checkbox','Checkbox'],['choice','Dropdown'],['listbox','List box']],
  sign:[['text','Type signature'],['drawn','Draw signature'],['image','Upload signature']],
  redact:[['area','Mark redaction']], crop:[['area','Select crop']],
};

function renderControls() {
  if (state.tool.id === 'workflow') {
    let saved;
    try { saved = JSON.parse(localStorage.getItem('paperwork-workflow') || 'null'); } catch { /* Start empty if storage is unavailable. */ }
    state.steps = Array.isArray(saved) ? saved.filter(step => workflows.some(([id]) => id === step)).slice(0,8) : ['compress'];
    $('#controls').innerHTML = `<div class="workflow-add">${field({key:'step',label:'Choose a step',choices:workflows})}<button class="button secondary" type="button" id="add-step">Add step</button></div><div id="step-list"></div>`;
    $('#add-step').addEventListener('click', () => {
      if (state.steps.length >= 8) { message('A workflow supports up to eight steps.', true); return; }
      state.steps.push($('#option-step').value);
      renderSteps();
    });
    renderSteps();
  }
  if (!state.tool.canvas) return;
  const actions = editActions[state.tool.id];
  const options = actions.length > 1 ? field({key:'action',label:'Page action',choices:actions}) : '';
  $('#controls').innerHTML = `${options}<div id="tool-action"></div>
    <button type="button" class="button secondary full" id="place-center" hidden>Place in center of page</button>
    <div id="pending"></div>
    ${state.tool.id === 'forms' ? '<button class="button secondary full" type="button" id="suggest-fields" hidden>Detect text fields</button><div id="existing-fields"></div>' : ''}
    ${state.tool.id === 'sign' ? `<details><summary>Digital certificate</summary>
      ${field({key:'certificate',label:'PKCS#12 certificate',type:'certificate'})}
      ${field({key:'certificate_password',label:'Certificate password',type:'password'})}</details>` : ''}`;
  $('#option-action')?.addEventListener('change', renderAction);
  $('#suggest-fields')?.addEventListener('click', () => {
    const candidates = state.files[0]?.info?.suggestions || [];
    const marks = candidates.filter(candidate => !state.marks.some(mark =>
      mark.page === candidate.page && mark.rect.every((value,i) => value === candidate.rect[i])));
    const added = marks.slice(0,200-state.marks.length);
    state.marks.push(...added);
    drawMarks();
    if (added.length) clearOutput();
    message(added.length ? `Added ${added.length} suggested ${added.length === 1 ? 'field' : 'fields'}. Review before saving.` : 'No new underlined text fields were found.');
  });
  $('#place-center').addEventListener('click', () => {
    if (!state.files[0]?.info) return;
    placeMark([.29,.43,.71,.57]);
  });
  renderAction();
}

function renderSteps() {
  if (state.output) clearOutput();
  const list = $('#step-list');
  list.innerHTML = state.steps.map((step,i) => `<div class="step-row" data-step="${i}"><span>${i + 1}. ${escape(workflows.find(([id]) => id === step)[1])}</span>
    ${actionButton('up','Move step up',i === 0)}${actionButton('down','Move step down',i === state.steps.length-1)}${actionButton('x','Remove step')}</div>`).join('');
  list.querySelectorAll('[data-action]').forEach(button => button.addEventListener('click', () => {
    const index = Number(button.closest('[data-step]').dataset.step);
    const action = button.dataset.action;
    if (action === 'x') state.steps.splice(index, 1);
    else move(state.steps, index, action === 'up' ? -1 : 1);
    renderSteps();
  }));
  try { localStorage.setItem('paperwork-workflow', JSON.stringify(state.steps)); } catch { /* The current workflow still works. */ }
}

function currentAction() {
  return $('#option-action')?.value || editActions[state.tool.id][0][0];
}

function renderAction() {
  const action = currentAction();
  const mode = state.tool.id;
  const form = mode === 'forms';
  const sign = mode === 'sign';
  const body = $('#tool-action');
  const parts = [];
  if (action === 'edit-text') parts.push('<p class="panel-copy">Click text on the page to edit it.</p>');
  if (action === 'stamp') {
    parts.push('<div class="field"><label>Quick stamps</label><div class="stamp-presets">' +
      ['APPROVED', 'CONFIDENTIAL', 'DRAFT', 'PAID', 'URGENT'].map(word =>
        `<button type="button" class="stamp-pill" data-stamp-word="${word}">${word}</button>`).join('') +
      '</div><small>Click a stamp to drop it on the page, or enter custom text below and click the page.</small></div>');
    parts.push(field({key:'mark-text',label:'Custom stamp text',value:'APPROVED',max:40}));
    parts.push(field({key:'mark-color',label:'Stamp ink',type:'color',value:'#B84A62'}));
  }
  if (form || ['text','note'].includes(action)) parts.push(field({key:'mark-text',
    label:form ? 'Field name' : sign ? 'Signature name' : action === 'note' ? 'Note text' : 'Text',max:1000}));
  if (form && ['choice','listbox'].includes(action))
    parts.push(field({key:'choices',label:'Choices',hint:'Separate choices with commas.',max:500}));
  if (action === 'image') parts.push(field({key:'mark-image',label:sign ? 'Signature image' : 'Image',type:'image'}));
  if (action === 'drawn') parts.push('<div class="field"><label for="drawing">Draw with a mouse, stylus, or finger</label><canvas id="drawing" width="400" height="140" aria-label="Drawing pad"></canvas><button type="button" class="button quiet" id="clear-drawing">Clear drawing</button></div>');
  if (!form && ['text','shape','ellipse'].includes(action)) {
    if (action === 'text') {
      parts.push(field({key:'mark-size',label:'Text size (pt)',type:'number',value:sign ? 28 : 16,min:5,max:120}));
      if (!sign) parts.push(field({key:'mark-style',label:'Typeface',choices:[['regular','Sans serif'],['bold','Bold'],['serif','Serif'],['italic','Italic']]}));
    }
    parts.push(field({key:'mark-color',label:'Ink color',type:'color',value:'#2D1E2F'}));
  }
  body.innerHTML = parts.join('');
  $('#place-center').hidden = !state.files[0]?.info || action === 'edit-text' || mode === 'redact' || mode === 'crop';
  if (action === 'drawn') initializeDrawing();
  if (action === 'stamp') {
    body.querySelectorAll('[data-stamp-word]').forEach(btn => btn.addEventListener('click', () => {
      if (!state.files[0]?.info) { message('Upload a PDF first before placing a stamp.', true); return; }
      const input = $('#option-mark-text');
      if (input) input.value = btn.dataset.stampWord;
      placeMark([.28, .38, .66, .51]);
    }));
  }
  if (mode === 'edit') refreshTextLayer();
}

function initializeDrawing() {
  const canvas = $('#drawing');
  const ctx = canvas.getContext('2d');
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  ctx.lineWidth = 4;
  ctx.strokeStyle = '#18362e';
  let drawing = false;
  function point(event) {
    const rect = canvas.getBoundingClientRect();
    return [(event.clientX - rect.left) * canvas.width / rect.width, (event.clientY - rect.top) * canvas.height / rect.height];
  }
  canvas.addEventListener('pointerdown', event => {
    canvas.setPointerCapture(event.pointerId);
    const [x,y] = point(event);
    ctx.beginPath();
    ctx.moveTo(x,y);
    drawing = true;
  });
  canvas.addEventListener('pointermove', event => {
    if (!drawing) return;
    ctx.lineTo(...point(event));
    ctx.stroke();
    canvas.dataset.drawn = 'yes';
  });
  for (const type of ['pointerup','pointercancel']) canvas.addEventListener(type, () => { drawing = false; });
  $('#clear-drawing').addEventListener('click', () => {
    ctx.clearRect(0,0,canvas.width,canvas.height);
    delete canvas.dataset.drawn;
  });
}

function renderFields() {
  const fields = state.files[0].info.fields;
  $('#suggest-fields').hidden = false;
  const holder = $('#existing-fields');
  holder.innerHTML = fields.length ? `<h3>Existing fields</h3>${fields.map(item => {
    const value = state.fills[item.id] ?? item.value;
    const id = `fill-${item.id}`;
    const label = `<label for="${id}">${escape(item.name || 'Field')} <small>(page ${item.page})</small></label>`;
    const checkbox = ['CheckBox','RadioButton'].includes(item.type);
    const input = checkbox
      ? `<input type="checkbox" id="${id}" data-fill="${item.id}" ${value && value !== 'Off' ? 'checked' : ''}>`
      : item.choices.length
        ? `<select id="${id}" data-fill="${item.id}"><option value="">Choose a value</option>${item.choices.map(choice => `<option ${choice === value ? 'selected':''}>${escape(choice)}</option>`).join('')}</select>`
        : `<input id="${id}" type="text" data-fill="${item.id}" value="${escape(value)}">`;
    return `<div class="field${checkbox ? ' check-field' : ''}">${label}${input}</div>`;
  }).join('')}` : '';
  holder.querySelectorAll('[data-fill]').forEach(input => input.addEventListener('input', () => {
    state.fills[input.dataset.fill] = input.type === 'checkbox' ? input.checked : input.value;
    clearOutput();
  }));
}

function renderPreview() {
  const entry = state.files[0];
  if (!entry?.info) return;
  $('#workspace').innerHTML = `<section class="panel preview"><div class="preview-head"><h2>Page preview</h2>${paging(entry.info.pages)}</div>
    <div class="preview-mat"><div class="paper" id="paper"><img alt="Preview of PDF page ${state.page+1}" id="page-image"><div class="overlay" id="overlay"></div>${state.tool.id === 'edit' ? '<div id="text-layer" class="text-layer" role="group" aria-label="Editable text" hidden></div>' : ''}</div></div>
    <p class="preview-tip" id="preview-tip" role="status">${state.tool.id === 'crop' ? 'Drag to select an area to keep. Drag the selection to move it.' :
      state.tool.id === 'redact' ? 'Drag to mark an area for removal. Drag the selection to move it.' : 'Drag any placed element to move it.'}</p></section>`;
  refreshPageImage();
  wirePaging(renderPreview);
  wireMarking($('#paper'));
  $('#place-center').hidden = ['crop','redact'].includes(state.tool.id) || currentAction() === 'edit-text';
  if (state.tool.id === 'edit') refreshTextLayer();
  drawMarks();
}

function refreshPageImage() {
  const image = $('#page-image');
  if (!image) return;
  const edits = state.marks.filter(mark => mark.page === state.page && mark.action === 'edit-text');
  previewImage(state.files[0], state.page, image, edits);
}

async function refreshTextLayer() {
  const paper = $('#paper');
  const layer = $('#text-layer');
  const tip = $('#preview-tip');
  if (!layer) return;
  const enabled = currentAction() === 'edit-text';
  layer.hidden = !enabled;
  paper.classList.toggle('text-mode', enabled);
  if (!enabled) {
    tip.textContent = 'Drag a placed element to move it. Drag the corners of a rectangle or image to resize it.';
    return;
  }
  const job = state, entry = job.files[0], page = job.page;
  const active = () => state === job && layer.isConnected && currentAction() === 'edit-text';
  entry.textPages ||= new Map();
  if (!entry.textPages.has(page)) {
    const data = new FormData();
    data.append('file', entry.file);
    data.append('page', page);
    tip.textContent = 'Reading the text on this page…';
    entry.textPages.set(page, fetch('/api/text', {method:'POST',body:data})
      .then(response => responseData(response, 'json')).catch(error => {
        entry.textPages.delete(page);
        throw error;
      }));
  }
  try {
    const {runs, width} = await entry.textPages.get(page);
    if (!active()) return;
    tip.textContent = runs.length ? 'Click text to edit it. Press Enter to apply or Escape to cancel.' :
      'This page has no editable text. Use Add text to write over a scan.';
    layer.replaceChildren(...runs.map(run => {
      const button = document.createElement('button');
      const [x0,y0,x1,y1] = run.rect;
      button.type = 'button';
      button.className = 'text-hit';
      button.setAttribute('aria-label', `Edit text: ${run.text}`);
      button.style.cssText = `left:${x0*100}%;top:${y0*100}%;width:${(x1-x0)*100}%;height:${(y1-y0)*100}%`;
      button.addEventListener('click', () => editInline(button, run, width, page, paper));
      return button;
    }));
  } catch (error) {
    if (active()) tip.textContent = error.message;
  }
}

function editInline(button, run, pageWidth, page, paper) {
  if (state.busy || !$('#page-image').naturalWidth) return;
  const job = state;
  const match = mark => mark.action === 'edit-text' && mark.page === page && mark.target === run.id;
  const current = job.marks.find(match);
  const before = current?.text ?? run.text;
  if (!current && job.marks.length >= 200) {
    message('This job supports up to 200 page changes.', true);
    return;
  }
  const [x0,y0,x1,y1] = run.rect;
  const width = paper.clientWidth;
  const minWidth = Math.min(180, width);
  const left = Math.min(x0 * width, width - minWidth);
  const input = document.createElement('input');
  input.className = 'inline-text';
  input.type = 'text';
  input.maxLength = 1000;
  input.value = before;
  input.setAttribute('aria-label', 'Edit selected PDF text');
  input.style.left = `${left}px`;
  input.style.top = `${y0 * 100}%`;
  input.style.width = `${Math.min(width - left, Math.max(minWidth, (x1-x0) * width + 18))}px`;
  input.style.height = `${Math.max(24, (y1-y0) * paper.clientHeight)}px`;
  input.style.fontSize = `${Math.max(12, Math.min(run.size * width / pageWidth, 44))}px`;
  if (run.flags & 16) input.style.fontWeight = 'bold';
  if (run.flags & 2) input.style.fontStyle = 'italic';
  button.replaceWith(input);
  let finished = false;
  const finish = (apply, focus) => {
    if (finished) return;
    finished = true;
    job.commitText = null;
    if (state !== job || !input.isConnected) return;
    input.replaceWith(button);
    if (focus) button.focus({preventScroll:true});
    if (!apply || input.value === before) return;
    const i = job.marks.findIndex(match);
    if (i >= 0) job.marks.splice(i,1);
    if (input.value !== run.text) job.marks.push({action:'edit-text',page,target:run.id,text:input.value});
    clearOutput();
    message();
    drawMarks();
    refreshPageImage();
  };
  job.commitText = () => finish(true, false);
  input.addEventListener('blur', job.commitText, {once:true});
  input.addEventListener('keydown', event => {
    if (event.isComposing || !['Enter','Escape'].includes(event.key)) return;
    event.preventDefault();
    finish(event.key === 'Enter', true);
  });
  input.focus({preventScroll:true});
  input.select();
}

function wireMarking(paper) {
  let gesture;
  const position = event => {
    const rect = paper.getBoundingClientRect();
    const clamp = value => Math.min(1,Math.max(0,value));
    return [clamp((event.clientX-rect.left)/rect.width), clamp((event.clientY-rect.top)/rect.height)];
  };
  const rect = (a,b) => [Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[0],b[0]),Math.max(a[1],b[1])];
  const placed = event => event.target.closest('[data-placement]');
  const updateBox = (element, area) => {
    element.style.cssText = placementStyle(area);
  };
  const commit = (mark, area) => {
    if (area.every((value, i) => value === mark.rect[i])) return;
    mark.rect = area;
    clearOutput();
    message();
  };
  const draggedArea = (event, drag) => {
    const [x,y] = position(event);
    const dx = x - drag.start[0], dy = y - drag.start[1];
    return drag.corner ? resizeArea(drag.mark.rect, drag.corner, dx, dy) : offsetArea(drag.mark.rect, dx, dy);
  };
  paper.addEventListener('pointerdown', event => {
    if (gesture || state.busy || !$('#page-image').naturalWidth || event.button !== 0) return;
    let box = placed(event);
    if (!box && currentAction() === 'edit-text') return;
    const corner = event.target.closest('[data-corner]')?.dataset.corner;
    const mark = box && state.marks[Number(box.dataset.placement)];
    if (mark) {
      state.commitText?.();
      box = paper.querySelector(`[data-placement="${state.marks.indexOf(mark)}"]`);
      event.preventDefault();
      $(corner ? `[data-corner="${corner}"]` : '.placement-body', box).focus({preventScroll:true});
      if (!corner) box.classList.add('moving');
    }
    if (state.selectedMark !== mark) {
      $('.placed-mark.selected', paper)?.classList.remove('selected');
      state.selectedMark = mark;
      box?.classList.add('selected');
    }
    gesture = {id:event.pointerId, start:position(event), box, mark, corner};
    paper.setPointerCapture(event.pointerId);
  });
  paper.addEventListener('pointermove', event => {
    if (gesture?.id !== event.pointerId) return;
    if (gesture.mark) updateBox(gesture.box, draggedArea(event, gesture));
    else drawMarks(rect(gesture.start, position(event)));
  });
  const cancel = event => {
    if (gesture?.id !== event.pointerId) return;
    const {box, mark} = gesture;
    gesture = null;
    if (mark) {
      updateBox(box, mark.rect);
      box.classList.remove('moving');
    } else drawMarks();
  };
  paper.addEventListener('pointercancel', cancel);
  paper.addEventListener('lostpointercapture', cancel);
  paper.addEventListener('pointerup', event => {
    if (gesture?.id !== event.pointerId) return;
    const drag = gesture;
    const {box, mark, start} = drag;
    gesture = null;
    if (mark) {
      const area = draggedArea(event, drag);
      updateBox(box, area);
      box.classList.remove('moving');
      commit(mark, area);
      return;
    }
    let area = rect(start,position(event));
    const click = area[2]-area[0] < .01 || area[3]-area[1] < .01;
    if (click) {
      if (['crop','redact'].includes(state.tool.id)) {
        message('Drag to select an area on the page.', true);
        drawMarks();
        return;
      }
      const x = Math.min(start[0], .87), y = Math.min(start[1], .94);
      area = [x,y,Math.min(.995,x + .35),Math.min(.99,y + .085)];
    }
    placeMark(area);
  });
  paper.addEventListener('keydown', event => {
    const box = placed(event);
    if (!box || gesture || state.busy) return;
    if (event.key === 'Delete' || event.key === 'Backspace') {
      event.preventDefault();
      const index = Number(box.dataset.placement);
      const [removed] = state.marks.splice(index, 1);
      if (removed?.asset) {
        state.assets.delete(removed.asset);
        const url = state.previewUrls.get(removed.asset);
        if (url) URL.revokeObjectURL(url);
        state.previewUrls.delete(removed.asset);
      }
      state.selectedMark = null;
      clearOutput();
      drawMarks();
      return;
    }
    const directions = {ArrowLeft:[-1,0], ArrowRight:[1,0], ArrowUp:[0,-1], ArrowDown:[0,1]};
    if (!Object.hasOwn(directions, event.key)) return;
    event.preventDefault();
    const mark = state.marks[Number(box.dataset.placement)];
    const [dx,dy] = directions[event.key];
    const step = event.shiftKey ? 10 : 1;
    const x = dx * step / paper.clientWidth, y = dy * step / paper.clientHeight;
    const corner = event.target.dataset.corner;
    const area = corner ? resizeArea(mark.rect, corner, x, y) : offsetArea(mark.rect, x, y);
    updateBox(box, area);
    commit(mark, area);
  });
}

function offsetArea([x0,y0,x1,y1], dx, dy) {
  const x = Math.max(-x0, Math.min(1-x1, dx));
  const y = Math.max(-y0, Math.min(1-y1, dy));
  return [x0+x, y0+y, x1+x, y1+y];
}

function resizeArea([x0,y0,x1,y1], corner, dx, dy) {
  const minimum = .008;
  const west = corner.endsWith('w'), north = corner.startsWith('n');
  if (west) x0 = Math.max(0, Math.min(x1 - minimum, x0 + dx));
  else x1 = Math.min(1, Math.max(x0 + minimum, x1 + dx));
  if (north) y0 = Math.max(0, Math.min(y1 - minimum, y0 + dy));
  else y1 = Math.min(1, Math.max(y0 + minimum, y1 + dy));
  return [x0,y0,x1,y1];
}

function placementStyle([x0,y0,x1,y1]) {
  return `left:${x0 * 100}%;top:${y0 * 100}%;width:${(x1-x0)*100}%;height:${(y1-y0)*100}%`;
}

const resizeCorners = [['nw','top left'],['ne','top right'],['sw','bottom left'],['se','bottom right']];

function drawMarks(draft) {
  const overlay = $('#overlay');
  if (!overlay) return;
  overlay.innerHTML = state.marks.map((mark, i) => {
    if (mark.page !== state.page || mark.action === 'edit-text') return '';
    const tag = mark.action === 'image' ? 'Image' :
      mark.text || editActions[state.tool.id].find(([id]) => id === mark.action)?.[1] || 'Selection';
    const resizable = ['shape','image'].includes(mark.action);
    const assetUrl = mark.action === 'image' && state.previewUrls.get(mark.asset);
    const handles = resizable ? resizeCorners.map(([corner,label]) =>
      `<button type="button" class="resize-handle" data-corner="${corner}" aria-label="Resize ${escape(tag)}, ${label} corner"></button>`).join('') : '';
    return `<div class="placed-mark${state.selectedMark === mark ? ' selected' : ''}" data-placement="${i}" style="${placementStyle(mark.rect)}">
      <button type="button" class="mark-box placement-body ${state.tool.id}${assetUrl ? ' has-image' : ''}" aria-label="Move ${escape(tag)}">
        ${assetUrl ? `<img alt="" src="${assetUrl}" draggable="false">` : escape(tag)}</button>${handles}</div>`;
  }).join('');
  if (draft) {
    overlay.insertAdjacentHTML('beforeend', `<span class="mark-box ${state.tool.id}" aria-hidden="true" style="${placementStyle(draft)}"></span>`);
    return;
  }
  const pending = $('#pending');
  if (!pending) return;
  pending.innerHTML = state.marks.length ? `<h3>Page changes</h3>${state.marks.map((mark,i) => `<div class="step-row" data-mark="${i}">
    <span>Page ${mark.page+1} · ${escape(mark.text || (mark.action === 'edit-text' ? 'Remove text' : editActions[state.tool.id].find(([id]) => id === mark.action)?.[1]) || 'Selection')}</span>
    ${actionButton('x','Remove change')}</div>`).join('')}` : '';
  pending.querySelectorAll('[data-mark] button').forEach(button => button.addEventListener('click', () => {
    const [removed] = state.marks.splice(Number(button.closest('[data-mark]').dataset.mark), 1);
    if (removed.asset) {
      state.assets.delete(removed.asset);
      const url = state.previewUrls.get(removed.asset);
      if (url) URL.revokeObjectURL(url);
      state.previewUrls.delete(removed.asset);
    }
    if (state.selectedMark === removed) state.selectedMark = null;
    clearOutput();
    drawMarks();
    if (removed.action === 'edit-text' && removed.page === state.page) refreshPageImage();
  }));
}

function createStampBlob(label, color = '#B84A62') {
  const text = (label || 'APPROVED').toUpperCase().slice(0, 28);
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d');
  ctx.font = '800 44px Manrope, "Segoe UI", sans-serif';
  const textWidth = Math.ceil(ctx.measureText(text).width);
  const boxW = Math.max(240, textWidth + 72);
  const boxH = 112;
  canvas.width = boxW + 40;
  canvas.height = boxH + 40;
  ctx.translate(canvas.width / 2, canvas.height / 2);
  ctx.rotate(-0.07);
  ctx.strokeStyle = color;
  ctx.fillStyle = color;
  ctx.globalAlpha = 0.88;
  ctx.lineWidth = 6;
  ctx.beginPath();
  ctx.roundRect(-boxW / 2, -boxH / 2, boxW, boxH, 14);
  ctx.stroke();
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.roundRect(-boxW / 2 + 10, -boxH / 2 + 10, boxW - 20, boxH - 20, 8);
  ctx.stroke();
  ctx.font = '800 44px Manrope, "Segoe UI", sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(text, 0, 2);
  return new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
}

async function placeMark(area) {
  if (state.busy || !state.files[0]?.info) return;
  const job = state;
  drawMarks();
  const get = name => $(`#option-${name}`)?.value;
  const action = currentAction();
  const text = get('mark-text')?.trim();
  const mark = {page:state.page, rect:area, action, text, size:Number(get('mark-size') || 16), style:get('mark-style'),
    color:get('mark-color') || '#2D1E2F', choices:get('choices')};
  if (state.marks.length >= 200) { message('This job supports up to 200 page changes.', true); return; }
  if (state.tool.id !== 'forms' && ['text','note','stamp'].includes(action) && !text) {
    message('Enter text before placing the element.', true);
    return;
  }
  if (['choice','listbox'].includes(action) && !mark.choices?.trim()) { message('Enter choices for this field.', true); return; }
  if (action === 'image' || action === 'drawn' || action === 'stamp') {
    const drawing = $('#drawing');
    const asset = action === 'image' ? $('#option-mark-image')?.files[0] :
      action === 'stamp' ? await createStampBlob(text, mark.color) :
      drawing?.dataset.drawn ? await new Promise(resolve => drawing.toBlob(resolve,'image/png')) : null;
    if (state !== job) return;
    if (!asset) { message(action === 'image' ? 'Choose an image first.' : 'Draw on the pad before placing it.',true); return; }
    if (asset.size > 12 * 1024 * 1024) { message('Use an image below 12 MB.',true); return; }
    if (action === 'stamp') mark.action = 'image';
    mark.asset = `asset-${++serial}`;
    state.assets.set(mark.asset,asset);
    if (mark.action === 'image') state.previewUrls.set(mark.asset, URL.createObjectURL(asset));
  }
  if (state.tool.id === 'crop') state.marks = [mark];
  else state.marks.push(mark);
  state.selectedMark = mark;
  clearOutput();
  message();
  drawMarks();
}

const sampleMarkdown = `# Release Notes — Paperwork v1.2

Create **clean, printable PDFs** directly from Markdown or source code.

## Highlights

- [x] Headings, lists, blockquotes, and pipe tables
- [x] Fenced code blocks with syntax styling
- [ ] Custom document title and theme selection

> Files stay on your computer. Every conversion runs locally.

| Format | Support | Output |
| --- | --- | --- |
| Markdown | Headings, lists, tables | Styled PDF |
| Source code | Line numbers & tokens | Styled PDF |

\`\`\`python
def generate_summary(pages: int) -> str:
    return f"Compiled {pages} pages into PDF."
\`\`\`
`;

const samplePython = `from pathlib import Path

def count_lines(folder: Path, extension: str = ".py") -> dict[str, int]:
    """Count non-empty lines across matching source files."""
    totals: dict[str, int] = {}
    for file in sorted(folder.glob(f"*{extension}")):
        lines = [line for line in file.read_text(encoding="utf-8").splitlines() if line.strip()]
        totals[file.name] = len(lines)
    return totals
`;

async function checkCapabilities() {
  const job = state;
  try {
    capabilitiesPromise ||= fetch('/api/capabilities').then(r => (r.ok ? r.json() : null)).catch(() => null);
    const caps = await capabilitiesPromise;
    if (state !== job || !caps || caps.translation) return;
    $('#controls').insertAdjacentHTML('beforeend',
      '<p class="panel-note">Local translation requires Ollama running with <code>PAPERWORK_TRANSLATION_MODEL</code> set.</p>');
  } catch { /* Capabilities hint is optional. */ }
}

function updateSourceBadge(label) {
  const badge = $('#source-badge');
  if (!badge) return;
  if (label) {
    badge.textContent = label;
    return;
  }
  const editor = $('#source-editor');
  const lines = editor && editor.value ? editor.value.split(/\r\n|\r|\n/).length : 0;
  badge.textContent = editor?.value.trim() ? `${lines} ${lines === 1 ? 'line' : 'lines'}` : 'Ready for Markdown or code';
}

function inlineMarkdownHtml(text) {
  const snippets = [];
  const token = text.replace(/`([^`\n]+)`/g, (_, code) => {
    snippets.push(`<code>${escape(code)}</code>`);
    return `\u0000CODE${snippets.length - 1}\u0000`;
  });
  let out = escape(token)
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, label, url) => /^(https?:\/\/|mailto:|#)/i.test(url) ? `<a href="${escape(url)}" target="_blank" rel="noopener">${label}</a>` : label)
    .replace(/\*\*([^\n*]+?)\*\*|__([^\n_]+?)__/g, (_, a, b) => `<strong>${a || b}</strong>`)
    .replace(/~~([^\n~]+?)~~/g, '<del>$1</del>')
    .replace(/(?<!\*)\*([^\n*]+?)\*(?!\*)|(?<!\w)_([^\n_]+?)_(?!\w)/g, (_, a, b) => `<em>${a || b}</em>`);
  snippets.forEach((snippet, index) => { out = out.replace(`\u0000CODE${index}\u0000`, snippet); });
  return out;
}

function markdownPreviewHtml(source) {
  const lines = source.replace(/\r\n|\r/g, '\n').split('\n');
  const blocks = [];
  for (let i = 0; i < lines.length;) {
    const line = lines[i], trimmed = line.trim();
    if (!trimmed) { i += 1; continue; }
    const fence = trimmed.match(/^(`{3,}|~{3,})\s*([A-Za-z0-9_+.-]*)\s*$/);
    if (fence) {
      const marker = fence[1], lang = fence[2];
      i += 1;
      const body = [];
      while (i < lines.length && !lines[i].trim().startsWith(marker)) { body.push(lines[i]); i += 1; }
      if (i < lines.length) i += 1;
      blocks.push(`<div class="preview-code">${lang ? `<div class="preview-code-head">${escape(lang)}</div>` : ''}<pre><code>${escape(body.join('\n'))}</code></pre></div>`);
      continue;
    }
    const heading = trimmed.match(/^(#{1,6})\s+(.+?)\s*#*$/);
    if (heading) {
      const level = heading[1].length;
      blocks.push(`<h${level}>${inlineMarkdownHtml(heading[2])}</h${level}>`);
      i += 1;
      continue;
    }
    if (/^(?:-\s*){3,}$|^(?:\*\s*){3,}$|^(?:_\s*){3,}$/.test(trimmed)) {
      blocks.push('<hr>');
      i += 1;
      continue;
    }
    if (trimmed.startsWith('>')) {
      const quote = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quote.push(lines[i].replace(/^\s*>\s?/, ''));
        i += 1;
      }
      blocks.push(`<blockquote>${markdownPreviewHtml(quote.join('\n'))}</blockquote>`);
      continue;
    }
    const isSep = row => row.includes('|') && /^\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?$/.test(row.trim());
    if (i + 1 < lines.length && line.includes('|') && isSep(lines[i + 1])) {
      const splitRow = row => row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(cell => cell.trim());
      const headers = splitRow(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) { rows.push(splitRow(lines[i])); i += 1; }
      blocks.push(`<table><thead><tr>${headers.map(h => `<th>${inlineMarkdownHtml(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${headers.map((_, c) => `<td>${inlineMarkdownHtml(r[c] || '')}</td>`).join('')}</tr>`).join('')}</tbody></table>`);
      continue;
    }
    const ul = /^\s*[-*+]\s+(.+)$/.test(line), ol = /^\s*\d+\.\s+(.+)$/.test(line);
    if (ul || ol) {
      const tag = ol ? 'ol' : 'ul';
      const pattern = ol ? /^\s*\d+\.\s+(.+)$/ : /^\s*[-*+]\s+(.+)$/;
      const items = [];
      let m;
      while (i < lines.length && (m = lines[i].match(pattern))) {
        const task = m[1].match(/^\[( |x|X)\]\s+(.*)$/);
        items.push(task ? `<li class="task"><input type="checkbox" disabled${task[1].toLowerCase() === 'x' ? ' checked' : ''}> <span>${inlineMarkdownHtml(task[2])}</span></li>` : `<li>${inlineMarkdownHtml(m[1])}</li>`);
        i += 1;
      }
      blocks.push(`<${tag}>${items.join('')}</${tag}>`);
      continue;
    }
    const para = [];
    while (i < lines.length && lines[i].trim()
        && !/^(?:`{3,}|~{3,}|#{1,6}\s|>)/.test(lines[i].trim())
        && !/^(?:-\s*){3,}$|^(?:\*\s*){3,}$|^(?:_\s*){3,}$/.test(lines[i].trim())
        && !/^\s*(?:[-*+]|\d+\.)\s+/.test(lines[i])
        && !(i + 1 < lines.length && lines[i].includes('|') && isSep(lines[i + 1]))) {
      para.push(lines[i].trim());
      i += 1;
    }
    blocks.push(`<p>${inlineMarkdownHtml(para.join(' '))}</p>`);
  }
  return blocks.join('');
}

function detectPreviewMode(text) {
  const mode = $('#option-mode')?.value || 'auto';
  if (mode === 'markdown' || mode === 'code') return mode;
  const filename = state.files[0]?.file?.name?.toLowerCase() || '';
  if (/\.(md|markdown|mdx)$/.test(filename)) return 'markdown';
  if (filename && codeExtensions.test(filename) && !/\.txt$/.test(filename)) return 'code';
  if (/^#{1,6}\s+\S|^>\s+\S|^\s*[-*+]\s+\S|^```/m.test(text.trimStart())) return 'markdown';
  if (/^(?:def |class |import |from |function |const |let |var |package |#include\b|SELECT\b|<\?php|<!doctype)/m.test(text.trimStart())) return 'code';
  return 'markdown';
}

function updateSourcePreview() {
  const editor = $('#source-editor');
  const preview = $('#source-preview');
  if (!editor || !preview) return;
  const text = editor.value;
  const theme = $('#option-theme')?.value || 'clean';
  const title = $('#option-title')?.value?.trim() || (state.files[0]?.file?.name && detectPreviewMode(text) === 'code' ? state.files[0].file.name : '');
  const showNumbers = ($('#option-line_numbers')?.value || 'yes') !== 'no';
  preview.dataset.theme = theme;
  if (!text.trim()) {
    preview.innerHTML = '<div class="source-preview-empty">Start typing Markdown or code—or drop a file above—to preview your PDF layout.</div>';
    if (!state.files.length || state.sourceDirty) updateSourceBadge();
    return;
  }
  const mode = detectPreviewMode(text);
  const headerHtml = title ? `<div class="preview-doc-title">${escape(title)}</div>` : '';
  if (mode === 'code') {
    const lines = text.replace(/\r\n|\r/g, '\n').split('\n');
    if (lines.length > 1 && lines[lines.length - 1] === '') lines.pop();
    const rows = lines.map((line, index) => `<div class="preview-code-line">${showNumbers ? `<span class="preview-ln">${index + 1}</span>` : ''}<span>${escape(line) || '&nbsp;'}</span></div>`).join('');
    preview.innerHTML = `${headerHtml}<div class="preview-code"><div class="preview-code-head">${lines.length} ${lines.length === 1 ? 'line' : 'lines'}</div><div class="preview-code-body">${rows}</div></div>`;
  } else {
    preview.innerHTML = `${headerHtml}${markdownPreviewHtml(text)}`;
  }
  if (!state.files.length || state.sourceDirty) updateSourceBadge();
}

function renderSourceWorkbench() {
  const area = $('#workspace');
  area.innerHTML = `
    <section class="panel source-workbench" aria-label="Markdown and code workspace">
      <div class="source-head">
        <div class="source-tabs" role="tablist" aria-label="Editor view">
          <button type="button" class="source-tab" data-view="write" role="tab" aria-selected="false">Write</button>
          <button type="button" class="source-tab active" data-view="split" role="tab" aria-selected="true">Split</button>
          <button type="button" class="source-tab" data-view="preview" role="tab" aria-selected="false">Preview</button>
        </div>
        <div class="source-actions">
          <span class="source-badge" id="source-badge">Ready for Markdown or code</span>
          <button type="button" class="button quiet small" id="sample-md">Sample Markdown</button>
          <button type="button" class="button quiet small" id="sample-code">Sample Python</button>
        </div>
      </div>
      <div class="source-body" data-view="split">
        <div class="source-pane">
          <label class="sr-only" for="source-editor">Markdown or source code</label>
          <textarea id="source-editor" spellcheck="false" placeholder="# Project notes&#10;&#10;Write Markdown or paste source code here to convert into a clean PDF…"></textarea>
        </div>
        <div id="source-preview" class="source-preview" data-theme="clean" aria-live="polite"></div>
      </div>
    </section>`;
  const editor = $('#source-editor');
  const body = $('.source-body', area);
  const setView = view => {
    state.sourceView = view;
    body.dataset.view = view;
    area.querySelectorAll('.source-tab').forEach(tab => {
      const selected = tab.dataset.view === view;
      tab.classList.toggle('active', selected);
      tab.setAttribute('aria-selected', String(selected));
    });
  };
  area.querySelectorAll('.source-tab').forEach(tab => tab.addEventListener('click', () => setView(tab.dataset.view)));
  editor.addEventListener('input', () => {
    state.sourceDirty = true;
    clearOutput();
    message();
    updateSourcePreview();
  });
  editor.addEventListener('keydown', event => {
    if (event.key !== 'Tab') return;
    event.preventDefault();
    const start = editor.selectionStart, end = editor.selectionEnd;
    editor.setRangeText('  ', start, end, 'end');
    editor.dispatchEvent(new Event('input'));
  });
  $('#sample-md').addEventListener('click', () => {
    state.files = [];
    $('#files').hidden = true;
    $('#drop').classList.remove('compact');
    editor.value = sampleMarkdown;
    state.sourceDirty = true;
    $('#option-mode').value = 'markdown';
    clearOutput();
    message();
    updateSourcePreview();
  });
  $('#sample-code').addEventListener('click', () => {
    state.files = [];
    $('#files').hidden = true;
    $('#drop').classList.remove('compact');
    editor.value = samplePython;
    state.sourceDirty = true;
    $('#option-mode').value = 'code';
    if (!$('#option-title').value) $('#option-title').value = 'count_lines.py';
    clearOutput();
    message();
    updateSourcePreview();
  });
  updateSourcePreview();
}

async function run(event) {
  event.preventDefault();
  if (state.busy || state.loading) return;
  const job = state;
  job.commitText?.();
  const {tool} = job;
  clearOutput();
  if (job.files.length < tool.min) {
    message(tool.min === 1 ? 'Choose a file to continue.' : `Choose at least ${tool.min} files.`, true);
    return;
  }
  const data = new FormData();
  const options = {};
  for (const spec of tool.fields || []) {
    const control = $(`#option-${spec.key}`);
    if (control.type === 'file') {
      if (control.files[0]) data.append(spec.key, control.files[0]);
    } else options[spec.key] = control.value;
  }
  if (tool.id === 'html-pdf' && !job.files.length && !options.url) { message('Choose an HTML file or enter a web address.', true); return; }
  const editorText = tool.sourceEditor ? ($('#source-editor')?.value || '') : '';
  if (tool.sourceEditor && !job.files.length && !editorText.trim()) {
    message('Choose a file or enter Markdown or code to generate a PDF.', true);
    return;
  }
  if (tool.sourceEditor && (job.sourceDirty || !job.files.length)) {
    options.content = editorText;
    if (job.files[0]?.file?.name) options.filename = job.files[0].file.name;
  }
  if (tool.order) options.order = job.pages.map(item => [job.files.findIndex(entry => entry.id === item.id), item.page]);
  if (tool.canvas) Object.assign(options,{marks:job.marks, fills:job.fills});
  if (tool.id === 'workflow') options.steps = job.steps;
  if (tool.id === 'sign') {
    const certificate = $('#option-certificate').files[0];
    if (certificate) data.append('certificate',certificate);
    options.certificate_password = $('#option-certificate_password').value;
  }
  job.assets.forEach((blob,key) => data.append(key,blob,`${key}.png`));
  if (!(tool.sourceEditor && job.sourceDirty)) {
    job.files.forEach(({file}) => data.append('files',file));
  }
  data.append('options',JSON.stringify(options));
  job.busy = true;
  job.controller = new AbortController();
  const form = $('#job');
  form.setAttribute('aria-busy', 'true');
  const button = $('#run');
  const disabled = [...form.querySelectorAll('button,input,select,textarea')].filter(element => !element.disabled);
  disabled.forEach(element => { element.disabled = true; });
  const label = button.textContent;
  button.innerHTML = '<span class="spinner" aria-hidden="true"></span> Processing…';
  message('Working on your files…');
  try {
    const endpoint = tool.resolveTarget ? tool.resolveTarget(options, job.files) : tool.id;
    data.set('options', JSON.stringify(options));
    const response = await fetch(`/api/process/${endpoint}`,{method:'POST',body:data,signal:job.controller.signal});
    const blob = await responseData(response,'blob');
    if (state !== job) return;
    const name = response.headers.get('Content-Disposition')?.match(/filename="?([^";]+)"?/)?.[1] || 'paperwork-result';
    job.output = {url:URL.createObjectURL(blob), name};
    message();
    const inputSize = !(tool.sourceEditor && job.sourceDirty) ? job.files.reduce((sum, entry) => sum + entry.file.size, 0) : 0;
    const savedPct = inputSize > 0 ? Math.round((1 - blob.size / inputSize) * 100) : 0;
    const sizePill = inputSize > 0 ? `<div class="size-pill${savedPct > 0 ? ' saved' : ''}">${bytes(inputSize)} → ${bytes(blob.size)}${savedPct > 0 ? ` · ${savedPct}% smaller` : ''}</div>` : '';
    $('#output').innerHTML = `<div class="result"><div class="result-status">${icon('check',19)}<strong>Ready to download</strong><span class="result-stamp" aria-hidden="true">READY</span></div>
    <p>${escape(name)} <span>${bytes(blob.size)}</span></p>${sizePill}
    <a class="button secondary full" href="${job.output.url}" download="${escape(name)}">${icon('download',19)} Download result</a></div>`;
    $('#output a').focus();
  } catch (error) {
    if (state === job) message(error.message, true);
  } finally {
    if (state === job) {
      job.busy = false;
      form.removeAttribute('aria-busy');
      disabled.forEach(element => { element.disabled = false; });
      button.textContent = label;
    }
  }
}

document.addEventListener('keydown', event => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault();
    if (cmdDialog.open) cmdDialog.close();
    else openCmd();
    return;
  }
  if (event.key === 'Escape' && document.body.classList.contains('menu-open')) {
    setMenuOpen(false);
    $('#menu').focus();
    return;
  }
  if (event.key === '/' && !event.ctrlKey && !event.metaKey && !event.altKey &&
      !['INPUT','TEXTAREA','SELECT'].includes(document.activeElement?.tagName) && $('#search') && !helpDialog.open && !cmdDialog.open) {
    event.preventDefault();
    $('#search').focus();
  }
});
navigation.addEventListener('click', () => {
  search = '';
  if (document.body.classList.contains('menu-open')) setMenuOpen(false);
});
window.addEventListener('hashchange', render);
render();

(() => {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches || window.matchMedia('(pointer: coarse)').matches) return;
  const selector = '.button.primary, .button.light, .welcome-pill';
  let active = null;
  const reset = () => {
    if (!active) return;
    active.style.transform = '';
    active = null;
  };
  document.addEventListener('pointermove', event => {
    const target = event.target.closest(selector);
    if (active && active !== target) reset();
    if (!target || target.disabled) return;
    active = target;
    const rect = target.getBoundingClientRect();
    const dx = Math.max(-7, Math.min(7, (event.clientX - rect.left - rect.width / 2) * 0.22));
    const dy = Math.max(-5, Math.min(5, (event.clientY - rect.top - rect.height / 2) * 0.22));
    target.style.transform = `translate3d(${dx.toFixed(1)}px, ${dy.toFixed(1)}px, 0)`;
  });
  document.addEventListener('pointerdown', reset);
  window.addEventListener('blur', reset);
})();
