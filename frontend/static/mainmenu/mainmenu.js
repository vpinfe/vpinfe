// The overlay has no core of its own. The parent hands it `__vpinWords` when the frame
// is built; until then - and on any install with no catalog - the English passed here
// is what shows.
function t(key, english, params) {
  const words = window.__vpinWords;
  const said = (words && words[key]) || english;
  return params ? said.replace(/\{(\w+)(:n)?\}/g, (whole, name, spec) => {
    if (params[name] === undefined) return whole;
    return spec && window.__vpinNumber ? window.__vpinNumber(params[name]) : params[name];
  }) : said;
}

// The shared menu look and its cursor live in /core/menus/menu-kit.js. This file says
// what each page holds and what its lines do.
let m = null;
let page = 'home';
let homeAt = 0;
let currentGameIndex = 0;
let menuConfigLoaded = false;
let hideQuit = false;
let audioMuted = false;
let ratingShown = null;
let ratingTarget = null;
let ratingGameIndex = 0;
let ratingSeq = 0;
let recordOffer = null;
let offerSeq = 0;
let menuOpen = false;
let heldOffer = null;
let recordStarting = false;
let updateAll = false;
let downloadMedia = true;
let buildState = 'idle';
let buildPercent = 0;
let buildNote = '';
let buildBad = false;
let remoteQrLoaded = false;
let joinQrLoaded = false;
let managerQrLoaded = false;
let onHome = true;
// Who is up, as last told to this menu, until the roster itself says the same.
const upNow = new Map();

window.parent.vpin.registerOverlayHandler("menu", handleInput);

window.addEventListener('message', async (event) => {
  const message = event.data;
  if (!message) return;

  if (message.event === 'menu_open') {
    menuOpen = true;
    ensureMenu();
    if (typeof message.table_index === 'number' && Number.isFinite(message.table_index) && message.table_index >= 0) {
      currentGameIndex = Math.floor(message.table_index);
    } else {
      currentGameIndex = resolveCurrentGameIndex();
    }
    upNow.clear();
    startOver();
    await applyMainMenuConfig();
    refreshRatingLabel(currentGameIndex);
    refreshAudioLabel();
    loadRecordOffer();
    return;
  }

  if (message.event === 'reset state') {
    menuOpen = false;
    if (heldOffer) {
      recordOffer = heldOffer.offer;
      heldOffer = null;
    }
    upNow.clear();
    startOver();
    await applyMainMenuConfig();
    refreshRatingLabel(resolveCurrentGameIndex());
    refreshAudioLabel();
    return;
  }

  if (message.vpinfeEvent) {
    const ev = message.vpinfeEvent;
    if (
      (ev.type === 'TableIndexUpdate' || ev.type === 'TableDataChange') &&
      typeof ev.index === 'number' &&
      Number.isFinite(ev.index) &&
      ev.index >= 0
    ) {
      currentGameIndex = Math.floor(ev.index);
      refreshRatingLabel(currentGameIndex);
      loadRecordOffer();
    }
    if (ev.type === 'PlayersChanged') {
      upNow.clear();
      refreshRatingLabel(currentGameIndex);
      if (page === 'home' || page === 'players') redraw();
    }
  }
});

window.addEventListener('DOMContentLoaded', () => {
  ensureMenu();
});

// Core waits for this before it shows the menu the first time, so the codes and labels are in place.
window.vpinMenuReady = new Promise((resolve) => {
  window.addEventListener('load', async () => {
    currentGameIndex = resolveCurrentGameIndex();
    await applyMainMenuConfig();
    await refreshRatingLabel(currentGameIndex);
    await refreshAudioLabel();
    await loadRecordOffer();
    resolve();
  });
});

window.__vpinWordsChanged = () => {
  const plateEl = document.getElementById('vm-plate');
  if (plateEl) plateEl.textContent = t('frontend.mainmenu.plate', 'Menu');
  for (const [id, , key, english] of CARDS) {
    const label = document.querySelector(`#${id} > div`);
    if (label) label.textContent = t(key, english);
  }
  refreshRatingLabel();
  redraw();
};

function ensureMenu() {
  if (m || !window.VpinMenu || !document.body) return;
  m = window.VpinMenu.create(document.body, {
    t,
    kind: 'main',
    plate: t('frontend.mainmenu.plate', 'Menu'),
    cabinet: cabinetMode,
    select: (at, line) => {
      if (page === 'rating') saveRating();
      else if (line && line.go) line.go();
    },
    back: goBack,
    close: closeMenu,
    keepOpen: () => buildState === 'running',
  });
  makeCodes();
  draw();
}

function closeMenu() {
  window.parent.vpin.toggleOverlay('menu');
}

function goBack() {
  if (page === 'home') closeMenu();
  else home();
}

function cabinetMode() {
  return !!(window.parent.vpin && window.parent.vpin.layout && window.parent.vpin.layout.cabinet);
}

// The menu opening again starts on the first page, unless a build is still going,
// which is where a person will want to look.
function startOver() {
  if (buildState === 'ended') buildState = 'idle';
  page = buildState === 'running' ? 'building' : 'home';
  homeAt = 0;
  if (m) m.at = 0;
  draw();
}

// -- the codes for a mobile device, one card each, shown beside the first page ------------

const CARDS = [
  ['manager-qr-panel', 'manager-qr-code', 'frontend.mainmenu.manager', 'Manager'],
  ['remote-qr-panel', 'remote-qr-code', 'frontend.mainmenu.remote', 'Remote Control'],
  ['join-qr-panel', 'join-qr-code', 'frontend.mainmenu.join', 'Join as Player'],
];

function makeCodes() {
  if (!m || document.getElementById('manager-qr-panel')) return;
  for (const [id, codeId, key, english] of CARDS) {
    const card = document.createElement('div');
    card.className = id === 'manager-qr-panel' ? 'code manager' : 'code';
    card.id = id;
    card.hidden = true;
    const label = document.createElement('div');
    label.textContent = t(key, english);
    const code = document.createElement('div');
    code.id = codeId;
    card.append(label, code);
    if (id === 'manager-qr-panel') {
      const address = document.createElement('small');
      address.id = 'manager-address';
      address.className = 'menu-qr-address';
      card.append(address);
    }
    m.codes.append(card);
  }
}

function showCodes() {
  const codes = document.getElementById('vm-codes');
  if (!codes) return;
  const any = CARDS.some(([id]) => !document.getElementById(id).hidden);
  const hide = !(onHome && any);
  if (codes.hidden === hide) return;
  codes.hidden = hide;
  if (m) m.relayout();
}

async function loadRemoteQrPanel() {
  if (remoteQrLoaded) return;

  const panel = document.getElementById('remote-qr-panel');
  const code = document.getElementById('remote-qr-code');
  if (!panel || !code) return;

  try {
    const remoteLink = await window.parent.vpin.call('get_remote_link');
    const rawUrl = remoteLink && typeof remoteLink.url === 'string' ? remoteLink.url.trim() : '';
    const qrSvg = remoteLink && typeof remoteLink.qr_svg === 'string' ? remoteLink.qr_svg.trim() : '';
    if (!rawUrl || !qrSvg) return;

    code.innerHTML = qrSvg;
    panel.hidden = false;
    remoteQrLoaded = true;
    showCodes();
  } catch (_e) {
    code.innerHTML = '';
  }
}

const MANAGER_NAME_POLL_MS = 2000;
let managerNamePolls = 0;

function managerAddressLines(link) {
  const urls = link && Array.isArray(link.urls) ? link.urls : [];
  return urls
    .filter((url) => typeof url === 'string' && !url.toLowerCase().includes('://localhost:'))
    .slice(0, 2);
}

// The device's name can take longer than a page to answer, so the card opens on the IP
// address and swaps the text when the name arrives. The QR code carries the IP address
// either way, so only the text is redrawn.
function watchManagerName(link) {
  if (!link || !link.resolving || managerNamePolls >= 30) return;
  managerNamePolls += 1;
  setTimeout(async () => {
    try {
      const next = await window.parent.vpin.call('get_manager_link');
      const shown = managerAddressLines(next);
      const address = document.getElementById('manager-address');
      if (address && shown.length) {
        address.replaceChildren(...shown.map((text) => {
          const line = document.createElement('div');
          line.textContent = text;
          return line;
        }));
      }
      watchManagerName(next);
    } catch (_e) {
      // The next page open asks again.
    }
  }, MANAGER_NAME_POLL_MS);
}

async function loadManagerQrPanel() {
  if (managerQrLoaded) return;

  const panels = document.getElementById('vm-codes');
  const panel = document.getElementById('manager-qr-panel');
  const code = document.getElementById('manager-qr-code');
  const address = document.getElementById('manager-address');
  if (!panels || !panel || !code || !address) return;

  try {
    const link = await window.parent.vpin.call('get_manager_link');
    const qrSvg = link && typeof link.qr_svg === 'string' ? link.qr_svg.trim() : '';
    const shown = managerAddressLines(link);
    if (!qrSvg || !shown.length) return;

    code.innerHTML = qrSvg;
    address.replaceChildren(...shown.map((text) => {
      const line = document.createElement('div');
      line.textContent = text;
      return line;
    }));
    panel.hidden = false;
    managerQrLoaded = true;
    showCodes();
    watchManagerName(link);
  } catch (_e) {
    code.innerHTML = '';
  }
}

async function loadJoinQrPanel() {
  if (joinQrLoaded) return;

  const panel = document.getElementById('join-qr-panel');
  const code = document.getElementById('join-qr-code');
  if (!panel || !code) return;

  try {
    const joinLink = await window.parent.vpin.call('get_vpinplay_multi_link');
    const rawUrl = joinLink && typeof joinLink.url === 'string' ? joinLink.url.trim() : '';
    const qrSvg = joinLink && typeof joinLink.qr_svg === 'string' ? joinLink.qr_svg.trim() : '';
    if (!rawUrl || !qrSvg) return;

    code.innerHTML = qrSvg;
    panel.hidden = false;
    joinQrLoaded = true;
    showCodes();
  } catch (_e) {
    code.innerHTML = '';
  }
}

async function applyMainMenuConfig() {
  try {
    const config = await window.parent.vpin.call('get_mainmenu_config');
    hideQuit = !!(config && config.hideQuitButton);
  } catch (_e) {
    hideQuit = false;
  }

  menuConfigLoaded = true;
  redraw();
  await Promise.all([loadManagerQrPanel(), loadRemoteQrPanel(), loadJoinQrPanel()]);
}

// -- players: the roster is read from the theme window's own copy, kept live by
// PlayersChanged. Nothing here asks the backend for it. -----------------------------------

function playersRoster() {
  try {
    const held = window.parent.vpin && window.parent.vpin.players;
    return (held && Array.isArray(held.players)) ? held.players : [];
  } catch (_e) {
    return [];
  }
}

function playerToken(player) {
  return (player && (player.initials || player.name))
    || t('frontend.mainmenu.no_name', 'No name');
}

function isUp(player) {
  return upNow.has(player.id) ? upNow.get(player.id) : !!player.up;
}

function asRatingTarget(player) {
  return player ? { id: player.id, owner: !!player.owner, token: playerToken(player), named: !!(player.initials || player.name) } : null;
}

function resolveCurrentGameIndex() {
  try {
    const evalIndex = Number(window.parent.eval('typeof currentGameIndex !== "undefined" ? currentGameIndex : undefined'));
    if (Number.isFinite(evalIndex) && evalIndex >= 0) {
      currentGameIndex = Math.floor(evalIndex);
      return currentGameIndex;
    }
  } catch (_e) {}

  try {
    const evalSelected = Number(window.parent.eval('typeof selectedIndex !== "undefined" ? selectedIndex : undefined'));
    if (Number.isFinite(evalSelected) && evalSelected >= 0) {
      currentGameIndex = Math.floor(evalSelected);
      return currentGameIndex;
    }
  } catch (_e) {}

  try {
    const themeIndex = Number(window.parent.currentGameIndex);
    if (Number.isFinite(themeIndex) && themeIndex >= 0) {
      currentGameIndex = Math.floor(themeIndex);
      return currentGameIndex;
    }
  } catch (_e) {}

  try {
    const parentIndex = Number(window.parent.vpin.getCurrentTableIndex());
    if (Number.isFinite(parentIndex) && parentIndex >= 0) {
      currentGameIndex = Math.floor(parentIndex);
    }
  } catch (_e) {}

  return currentGameIndex;
}

// A rating is 0 to 10, a half star a step, drawn as five stars.
const RATING_HALVES = 10;

function normalizeRating(value) {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return 0;
  return Math.max(0, Math.min(RATING_HALVES, Math.floor(numeric)));
}

function starsText(rating) {
  const held = normalizeRating(rating);
  const full = Math.floor(held / 2);
  const half = held % 2;
  return '★'.repeat(full) + (half ? '½' : '') + '☆'.repeat(5 - full - half);
}

// The rating on the first page is the one for whoever is up, when exactly one of
// several is; otherwise the owner's.
function ratingLabelTarget() {
  const roster = playersRoster();
  if (roster.length <= 1) return null;
  const up = roster.filter(isUp);
  return up.length === 1 ? asRatingTarget(up[0]) : null;
}

async function readRating(target, idx) {
  return target
    ? window.parent.vpin.callInternal('get_player_rating', target.id, idx)
    : window.parent.vpin.callInternal('get_rating_halves', idx);
}

async function refreshRatingLabel(indexHint = null) {
  const requestSeq = ++ratingSeq;
  try {
    let idx = Number(indexHint);
    if (!Number.isFinite(idx) || idx < 0) {
      idx = resolveCurrentGameIndex();
    } else {
      idx = Math.floor(idx);
      currentGameIndex = idx;
    }

    const saved = await readRating(ratingLabelTarget(), idx);
    if (requestSeq !== ratingSeq) return;
    ratingShown = normalizeRating(saved);
  } catch (_e) {
    if (requestSeq !== ratingSeq) return;
    ratingShown = null;
  }
  if (page === 'home') redraw();
}

// -- the pages -------------------------------------------------------------------------

// What a label says without its value, for the lines that print the value beside it.
function label(key, english, params) {
  return t(key, english, params).trim();
}

function onOff(flag) {
  return flag ? t('frontend.mainmenu.on', 'On') : t('frontend.mainmenu.off', 'Off');
}

function homeLines() {
  const roster = playersRoster();
  const lines = [{
    id: 'rating-item',
    text: t('word.rating', 'Rating') + ':',
    value: ratingShown === null ? '' : starsText(ratingShown),
    go: startRatingFlow,
  }];
  if (roster.length > 1) {
    const up = roster.filter(isUp);
    lines.push(up.length <= 1
      ? {
        id: 'player-item',
        text: label('frontend.mainmenu.player_one', 'Player: {name}', { name: '' }),
        value: up.length ? playerToken(up[0]) : '',
        go: () => show('players'),
      }
      : {
        id: 'player-item',
        text: label('frontend.mainmenu.player_many', 'Players: {names}', { names: '' }),
        value: up.map(playerToken).join(', '),
        go: () => show('players'),
      });
  }
  if (recordOffer) {
    lines.push({ id: 'record-item', text: recordOffer.label, go: () => show('record') });
  }
  lines.push({
    id: 'audio-item',
    text: label('frontend.mainmenu.frontend_audio', 'Frontend Audio: {state}', { state: '' }),
    value: onOff(!audioMuted),
    go: toggleAudioMute,
  });
  lines.push({
    id: 'buildmeta-item',
    text: t('frontend.mainmenu.build_metadata', 'Build Metadata'),
    go: () => show('build'),
  });
  if (!cabinetMode()) {
    lines.push({
      id: 'manager-item',
      text: t('frontend.mainmenu.manager', 'Manager'),
      apart: true,
      go: openManager,
    });
  }
  lines.push({
    id: 'shutdown-item',
    text: t('frontend.mainmenu.shutdown', 'Shutdown'),
    apart: !cabinetMode(),
    go: () => show('shutdown'),
  });
  if (!hideQuit) {
    lines.push({ id: 'quit-item', text: t('frontend.mainmenu.quit', 'Quit'), go: () => show('quit') });
  }
  return lines;
}

function avatarOf(player) {
  return { initials: Array.from(String(player.initials || player.name || '').trim())[0] || '', picture: player.picture };
}

function pageSpec() {
  switch (page) {
    case 'record':
      return {
        first: false,
        title: recordOffer ? recordOffer.label : '',
        note: true,
        lines: (recordOffer ? recordOffer.choices : []).map((choice) => ({
          text: choice.label,
          go: () => startRecording(choice),
        })),
      };
    case 'players':
      return {
        first: false,
        title: t('frontend.mainmenu.who_is_up', "Who's Up"),
        lines: playersRoster().map((player) => ({
          id: 'player-row-' + player.id,
          text: playerToken(player),
          tick: isUp(player),
          avatar: avatarOf(player),
          go: () => togglePlayerUp(player),
        })),
      };
    case 'whose':
      return {
        first: false,
        title: t('frontend.mainmenu.rating_whose', 'Whose rating?'),
        lines: playersRoster().map((player) => ({
          text: playerToken(player),
          avatar: avatarOf(player),
          go: () => openRating(asRatingTarget(player)),
        })),
      };
    case 'rating':
      return {
        first: false,
        stars: true,
        title: ratingTarget && ratingTarget.named
          ? t('frontend.mainmenu.rating_for', 'Rating for {name}', { name: ratingTarget.token })
          : t('word.rating', 'Rating'),
        lines: [{ text: t('word.clear', 'Clear') }, { text: '' }],
      };
    case 'build':
      return {
        first: false,
        title: t('frontend.mainmenu.build_metadata', 'Build Metadata'),
        lines: [
          {
            id: 'update-all-item',
            text: t('frontend.mainmenu.rematch', 'Match Every Game Again') + ':',
            value: onOff(updateAll),
            note: t('frontend.mainmenu.rematch.help', 'Matches you picked stay'),
            go: () => { updateAll = !updateAll; redraw(); },
          },
          {
            id: 'download-media-item',
            text: t('frontend.mainmenu.download_media', 'Download Media') + ':',
            value: onOff(downloadMedia),
            note: t('frontend.mainmenu.download_media.help',
                    'Your own media stays'),
            go: () => { downloadMedia = !downloadMedia; redraw(); },
          },
          {
            id: 'start-build-item',
            text: t('frontend.mainmenu.start_build', 'Start Build'),
            note: '',
            go: startBuildMeta,
          },
        ],
      };
    case 'building':
      return {
        first: false,
        title: t('frontend.mainmenu.building_metadata', 'Building Metadata'),
        bar: true,
        lines: buildState === 'running'
          ? []
          : [{ id: 'close-build-item', text: t('word.close', 'Close'), exit: true, go: finishBuild }],
      };
    case 'shutdown':
      return {
        first: false,
        title: t('frontend.mainmenu.shutdown_ask', 'Shut down?'),
        lines: [
          { id: 'confirm-shutdown-item', text: t('frontend.mainmenu.shut_down', 'Shut Down'),
            go: () => leave('system') },
          { id: 'cancel-item', text: t('word.cancel', 'Cancel'), exit: true, go: home },
        ],
      };
    case 'quit':
      return {
        first: false,
        title: t('frontend.mainmenu.quit_ask', 'Quit VPinFE?'),
        lines: [
          { id: 'confirm-quit-item', text: t('frontend.mainmenu.quit', 'Quit'),
            go: () => leave('vpinfe') },
          { id: 'cancel-item', text: t('word.cancel', 'Cancel'), exit: true, go: home },
        ],
      };
    default:
      return { lines: homeLines() };
  }
}

function draw() {
  if (!m) return;
  m.draw(pageSpec());
  onHome = page === 'home';
  if (page === 'building') {
    m.setBar(buildPercent);
    paintNote();
  }
  showCodes();
}

// New facts about what is already on screen: the line under the cursor stays under it.
function redraw() {
  if (!m) return;
  const now = m.spec.lines[m.at];
  const id = now && now.id;
  const keep = m.at;
  draw();
  const again = id ? m.spec.lines.findIndex((line) => line.id === id) : -1;
  if (m.spec.stars) m.at = keep;   // the stars are the half steps, not the two lines under them
  else m.at = again >= 0 ? again : Math.min(keep, Math.max(0, m.spec.lines.length - 1));
  m.mark();
}

function show(next) {
  if (page === 'home' && m) homeAt = m.at;
  page = next;
  if (m) m.at = 0;
  draw();
}

function home() {
  page = 'home';
  if (m) m.at = homeAt;
  draw();
}

// -- rating --------------------------------------------------------------------------------

// With several up there is no single player to rate for without asking.
function startRatingFlow() {
  const roster = playersRoster();
  if (roster.length <= 1) {
    openRating(null);
    return;
  }
  const up = roster.filter(isUp);
  if (up.length === 1) {
    openRating(asRatingTarget(up[0]));
    return;
  }
  show('whose');
}

async function openRating(target) {
  ratingTarget = target;
  ratingGameIndex = resolveCurrentGameIndex();
  let halves = 0;
  try {
    halves = normalizeRating(await readRating(target, ratingGameIndex));
  } catch (_e) {
    halves = 0;
  }
  if (page === 'home' && m) homeAt = m.at;
  page = 'rating';
  if (m) m.at = halves;
  draw();
}

async function saveRating() {
  const halves = normalizeRating(m ? m.at : 0);
  try {
    if (ratingTarget && !ratingTarget.owner) {
      await window.parent.vpin.callInternal(
        'set_player_rating', ratingTarget.id, ratingGameIndex, halves);
    } else {
      await window.parent.vpin.callInternal('set_rating_halves', ratingGameIndex, halves);
    }
    window.parent.vpin.sendMessageToAllWindowsIncSelf({
      type: 'TableDataChange',
      index: ratingGameIndex,
    });
    await refreshRatingLabel(ratingGameIndex);
  } catch (_e) {}
  ratingTarget = null;
  home();
}

// -- who is up -----------------------------------------------------------------------------

// A line toggles a player, live. Someone is always up, so the last one stays. A refusal
// (the id is stale) leaves the line as it was.
async function togglePlayerUp(player) {
  if (!player || !player.id) return;
  const wantUp = !isUp(player);
  if (!wantUp && playersRoster().filter(isUp).length <= 1) return;
  try {
    await window.parent.vpin.callInternal('set_player_up', player.id, wantUp);
  } catch (_e) {
    return;
  }
  upNow.set(player.id, wantUp);
  refreshRatingLabel(currentGameIndex);
  redraw();
}

// -- recording -----------------------------------------------------------------------------

// Hidden where this device records nothing for the game; its label says whether the
// game lacks anything, and its choices are the ones that would do something.
async function loadRecordOffer() {
  const asked = ++offerSeq;
  let offer = null;
  try {
    offer = await window.parent.vpin.callInternal('recording_offer', currentGameIndex);
  } catch (_e) {
    offer = null;
  }
  if (asked !== offerSeq) return;
  const next = offer && offer.label && Array.isArray(offer.choices) && offer.choices.length
    ? offer : null;
  // An answer that adds or takes away the row waits for the menu to close; the open menu keeps its size.
  if (menuOpen && page === 'home' && !!next !== !!recordOffer) {
    heldOffer = { offer: next };
    return;
  }
  heldOffer = null;
  recordOffer = next;
  if (page === 'home') redraw();
  else if (page === 'record' && !recordOffer) home();
}

async function startRecording(choice) {
  if (recordStarting || !choice || !choice.existing) return;
  recordStarting = true;
  try {
    await window.parent.vpin.callInternal('record_media', currentGameIndex, choice.existing);
  } catch (err) {
    if (m) m.setNote((err && err.message) || '');
    recordStarting = false;
    return;
  }
  recordStarting = false;
  home();
  closeMenu();
}

// -- audio ---------------------------------------------------------------------------------

async function refreshAudioLabel() {
  try {
    const muted = await window.parent.vpin.call('get_audio_muted');
    audioMuted = !!muted;
  } catch (_e) {
    audioMuted = false;
  }
  if (page === 'home') redraw();
}

async function toggleAudioMute() {
  const nextMuted = !audioMuted;
  try {
    const savedMuted = await window.parent.vpin.call('set_audio_muted', nextMuted);
    audioMuted = !!savedMuted;
  } catch (_e) {
    audioMuted = nextMuted;
  }

  if (window.parent.vpin && typeof window.parent.vpin.setAudioMuted === 'function') {
    window.parent.vpin.setAudioMuted(audioMuted);
  }
  redraw();
}

// -- building metadata ---------------------------------------------------------------------

function paintNote() {
  const note = document.getElementById('vm-note');
  if (!note) return;
  note.textContent = buildNote;
  note.className = buildBad ? 'bad' : '';
}

function startBuildMeta() {
  buildState = 'running';
  buildPercent = 0;
  buildBad = false;
  buildNote = t('frontend.mainmenu.starting', 'Starting…');
  page = 'building';
  if (m) m.at = 0;
  draw();
  window.parent.vpin.call('build_metadata', downloadMedia, updateAll);
}

function finishBuild() {
  buildState = 'idle';
  home();
}

// The page's Close line appears once the build is over.
function endBuildPage() {
  if (m && page === 'building') {
    draw();
  } else {
    const fill = document.getElementById('vm-fill');
    if (fill) fill.style.width = `${buildPercent}%`;
    paintNote();
  }
}

window.receiveEvent = function(event) {
  if (event.type === 'buildmeta_progress') {
    buildPercent = event.total > 0 ? Math.round((event.current / event.total) * 100) : 0;
    buildNote = t('frontend.mainmenu.progress', '{message} - {percent}%',
                  { message: event.message, percent: buildPercent });
    const fill = document.getElementById('vm-fill');
    if (fill) fill.style.width = `${buildPercent}%`;
    paintNote();
  } else if (event.type === 'buildmeta_complete') {
    buildPercent = 100;
    const missed = event.result && event.result.not_found;
    buildNote = missed
      ? t('frontend.mainmenu.done_with_misses', 'Done. {count:n} could not be matched or read.',
          { count: missed })
      : t('word.done', 'Done');
    buildBad = false;
    buildState = 'ended';
    endBuildPage();
  } else if (event.type === 'buildmeta_error') {
    buildNote = event.error;
    buildBad = true;
    buildState = 'ended';
    endBuildPage();
  }
};

// -- the way out of the frontend -----------------------------------------------------------

// The page that asked is the question, so core is told it was asked.
async function leave(scope) {
  let going = false;
  if (scope === 'system') {
    going = await window.parent.vpin.requestLifecycle('system', 'stop', '', true);
  } else {
    going = await window.parent.vpin.requestLifecycle('vpinfe', 'stop', '', true);
  }
  if (!going) home();
}

function openManager() {
  window.open(`${window.location.origin}/manager`, '_blank', 'noopener');
  closeMenu();
}

// -- input ---------------------------------------------------------------------------------

function handleInput(input) {
  if (!menuConfigLoaded || !m) return;
  if (buildState === 'running') {
    if (input === 'back') closeMenu();
    return;
  }
  switch (input) {
    case 'previous':
    case 'page_previous':
      m.moveBy(-1);
      break;
    case 'next':
    case 'page_next':
      m.moveBy(1);
      break;
    case 'select':
      m.select();
      break;
    case 'back':
      if (m.open) m.shutList();
      else goBack();
      break;
  }
}
