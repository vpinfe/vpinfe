// The overlay has no core of its own. The parent hands it `__vpinWords` when the frame
// is built; until then the English passed here is what shows.
function t(key, english) {
  const words = window.__vpinWords;
  return (words && words[key]) || english;
}

// A page read from across a room is bigger than one read at a desk.
const ZOOM_CABINET = 1.45;
const ZOOM_DESK = 1.1;
const scrollBar = (thumb) => '::-webkit-scrollbar { width: .9em; } '
  + '::-webkit-scrollbar-track { background: #e5e7eb; } '
  + `::-webkit-scrollbar-thumb { background: ${thumb}; border-radius: 1em; }`;

// The primer's own gold, unless the theme gave the menus a color of its own.
const thumbColor = () => {
  const own = document.body.classList.contains('own');
  return (own && getComputedStyle(document.body).getPropertyValue('--menu-selected').trim()) || '#d9a400';
};

const cabinetMode = () => !!(window.parent.vpin.layout && window.parent.vpin.layout.cabinet);

const frame = document.createElement('iframe');
frame.title = t('frontend.tutorial.plate', 'Pinball Primer');
const guide = document.createElement('div');
guide.id = 'vm-guide';
guide.append(frame);

let m = null;

function closeTutorial() {
  window.parent.vpin.toggleOverlay('tutorial');
}

function scrollBy(share) {
  try {
    const win = frame.contentWindow;
    if (win) win.scrollBy({ top: share * frame.clientHeight, left: 0, behavior: 'auto' });
  } catch (_e) { /* a page that is not ours cannot be scrolled from here */ }
}

function handleInput(input) {
  switch (input) {
    case 'previous': scrollBy(-0.2); break;
    case 'next': scrollBy(0.2); break;
    case 'page_previous': scrollBy(-0.85); break;
    case 'page_next': scrollBy(0.85); break;
    case 'select':
    case 'back':
      closeTutorial();
      break;
  }
}

function dressThePage() {
  try {
    const doc = frame.contentDocument;
    if (!doc || !doc.body) return;
    doc.body.style.zoom = cabinetMode() ? ZOOM_CABINET : ZOOM_DESK;
    const style = doc.createElement('style');
    style.textContent = scrollBar(thumbColor());
    (doc.head || doc.documentElement).append(style);
    // The keys are heard on this window, so a click inside the page hands focus back, and a
    // link in it goes nowhere: it would move the frame off a page that can be scrolled.
    doc.addEventListener('click', (event) => {
      if (event.target && event.target.closest && event.target.closest('a')) event.preventDefault();
      window.focus();
    }, true);
    doc.addEventListener('pointerup', () => window.focus(), true);
  } catch (_e) { /* the page is blank or not ours */ }
}

function ensureMenu() {
  if (m || !window.VpinMenu || !document.body) return;
  m = window.VpinMenu.create(document.body, {
    t: (key, english) => t(key, english),
    kind: 'tutorial',
    plate: t('frontend.tutorial.plate', 'Pinball Primer'),
    cabinet: cabinetMode,
    select: closeTutorial,
    back: closeTutorial,
    close: closeTutorial,
  });
  m.draw({ guide, lines: [{ id: 'close-item', text: t('word.close', 'Close'), exit: true }] });
}

window.__vpinWordsChanged = () => {
  if (!m) return;
  frame.title = t('frontend.tutorial.plate', 'Pinball Primer');
  m.draw({ plate: t('frontend.tutorial.plate', 'Pinball Primer'), guide, lines: [{ id: 'close-item', text: t('word.close', 'Close'), exit: true }] });
};

window.parent.vpin.registerOverlayHandler('tutorial', handleInput);
frame.addEventListener('load', dressThePage);

window.addEventListener('message', (event) => {
  const message = event.data;
  if (!message) return;
  ensureMenu();
  if (message.event === 'tutorial_open') {
    frame.src = message.tutorial_proxy_url || 'about:blank';
  } else if (message.event === 'reset state') {
    frame.src = 'about:blank';
  }
});

ensureMenu();
