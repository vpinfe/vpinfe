// The overlay has no core of its own. The parent hands it `__vpinWords` when the frame
// is built; until then, and on an install with no catalog, the English passed here shows.
function t(key, english, params) {
  const words = window.__vpinWords;
  const form = (entry) => entry && typeof entry === 'object'
    ? (Math.abs(Number(params && params.count)) === 1 && entry.one) || entry.other
    : entry;
  const said = form(words && words[key]) || form(english);
  return params ? said.replace(/\{(\w+)(:n)?\}/g, (whole, name, spec) => {
    if (params[name] === undefined) return whole;
    return spec && window.__vpinNumber ? window.__vpinNumber(params[name]) : params[name];
  }) : said;
}

const vpin = () => window.parent.vpin;
const cabinetMode = () => !!(vpin().layout && vpin().layout.cabinet);

let m = null;
let request = null;
let deadline = 0;
let countdown = null;
// One press at a time: the answer is the machine's, and a second press on the same
// request while the first is in flight would be asking twice.
let busy = false;

function minutesLeft() {
  return Math.max(1, Math.ceil((deadline - Date.now()) / 60000));
}

// Who is asking, as the person reading the screen would say it.
function whoIs(shown) {
  return shown.agent
    ? t('frontend.signin.who_agent', '{agent} at {place}', { agent: shown.agent, place: shown.place })
    : t('frontend.signin.who_browser', 'The browser at {place}', { place: shown.place });
}

function lastsLine(shown) {
  const grant = Number(shown.grant) || 0;
  return {
    sign_in: () => t('frontend.signin.lasts_sign_in',
      'Once signed in, that browser stays signed in until it goes unused for {count} days.', { count: grant }),
    confirm: () => t('frontend.signin.lasts_confirm',
      'Once confirmed, that browser can keep making changes until it has gone {count} minutes without one.',
      { count: grant }),
    pair: () => t('frontend.signin.lasts_pair',
      'Once paired, it stays paired until you remove it under Security > Tokens.'),
  }[shown.kind];
}

const goodFor = () => t('frontend.signin.good_for', 'The code works for {count} minutes', { count: minutesLeft() });

// Decline comes first so the default cursor is the safe answer, and Close leaves the ask
// waiting in the Manager. A change too long to read from across the room cannot be
// approved here at all.
function approvalPage(shown) {
  const decline = { id: 'decline', text: t('frontend.approval.decline', 'Decline') };
  const approve = { id: 'approve', text: t('frontend.approval.approve', 'Approve') };
  const close = { id: 'close', text: t('word.close', 'Close'), exit: true };
  const says = [];
  if (shown.long) says.push(t('frontend.approval.too_long', 'Too long to read here - approve it in the Manager'));
  says.push(t('frontend.signin.expires', 'Expires in {count} minutes', { count: minutesLeft() }));
  return {
    title: t('frontend.approval.wants', '“{program}” wants to make a change', { program: shown.program }),
    does: shown.does || '',
    change: shown.body ? `${shown.method} ${shown.path}\n${shown.body}` : `${shown.method} ${shown.path}`,
    says,
    lines: shown.long ? [decline, close] : [decline, approve, close],
  };
}

function codePage(shown) {
  const pairing = shown.kind === 'pair';
  const from = pairing
    ? (shown.name
      ? t('frontend.signin.for_pair',
        'Another VPinFE device named {name} at {place} wants to pair with this device. Type this code there to give it full control of this device.',
        { name: shown.name, place: shown.place })
      : t('frontend.signin.for_pair_unnamed',
        'Another VPinFE device at {place} wants to pair with this device. Type this code there to give it full control of this device.',
        { place: shown.place }))
    : t('frontend.signin.for_change',
      '{who} wants to make a change that needs a Confirm. Type this code there to allow it.', { who: whoIs(shown) });
  return {
    title: pairing ? t('frontend.signin.pair_title', 'Pairing Code') : t('frontend.signin.confirm_title', 'Confirm Code'),
    digits: shown.code,
    says: [from, goodFor(), lastsLine(shown)()],
    lines: [{ id: 'close', text: t('word.close', 'Close'), exit: true }],
  };
}

function signInPage(shown) {
  if (shown.state === 'shown' && shown.code) {
    return {
      title: t('frontend.signin.title', 'Sign-In Code'),
      digits: shown.code,
      says: [
        t('frontend.signin.for_browser', '{who} wants to sign in. Type this code there to let it in.', { who: whoIs(shown) }),
        goodFor(),
        lastsLine(shown)(),
      ],
      lines: [{ id: 'close', text: t('word.close', 'Close'), exit: true }],
    };
  }
  return {
    title: t('frontend.signin.wants', '{who} wants to sign in', { who: whoIs(shown) }),
    lines: [
      { id: 'show', text: t('frontend.signin.show', 'Show') },
      { id: 'ignore', text: t('frontend.signin.ignore', 'Ignore'), exit: true },
    ],
  };
}

const PAGES = { sign_in: signInPage, approval: approvalPage, confirm: codePage, pair: codePage };

function ensureMenu() {
  if (m || !window.VpinMenu || !document.body) return;
  m = window.VpinMenu.create(document.body, {
    t,
    kind: 'signin',
    plate: '',
    cabinet: cabinetMode,
    keepOpen: true,
    select: (_at, line) => press(line.id),
    back: () => press('close'),
    close: () => press('close'),
  });
  m.hide();
}

function render(next, redraw = false) {
  if (!next || !next.id) {
    clear();
    return;
  }
  ensureMenu();
  const same = request && request.id === next.id && request.state === next.state;
  request = next;
  if (!redraw) deadline = Date.now() + (Number(next.expires_in) || 0) * 1000;
  if (!same) m.at = 0;
  m.draw((PAGES[next.kind || 'sign_in'] || signInPage)(next));
  m.show();
  clearInterval(countdown);
  countdown = setInterval(() => { if (request) render(request, true); }, 15000);
}

function clear() {
  clearInterval(countdown);
  countdown = null;
  request = null;
  if (m) m.hide();
}

async function ask(method) {
  if (!request || busy) return null;
  busy = true;
  try {
    return await vpin().callInternal(method, request.id);
  } catch (err) {
    vpin().call('console_out', `Sign-in: ${err.message}`);
    return null;
  } finally {
    busy = false;
  }
}

// Show keeps this open and swaps it for the digits. Ignore and Close end the request,
// and core closes the overlay when the machine says there is none.
async function press(name) {
  if (name === 'show') {
    const revealed = await ask('signin_show');
    if (revealed) render(revealed);
  } else if (name === 'ignore') {
    await ask('signin_ignore');
  } else if (name === 'approve') {
    await ask('approval_approve');
  } else if (name === 'decline') {
    await ask('approval_decline');
  } else if (name === 'close') {
    await ask('signin_dismiss');
  }
}

function handleInput(input) {
  if (!m) return;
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
      press('close');
      break;
  }
}

vpin().registerOverlayHandler('signIn', handleInput);

window.__vpinWordsChanged = () => {
  if (request) render(request, true);
};

window.addEventListener('message', (event) => {
  if (event.source !== window.parent) return;
  const message = event.data;
  if (!message) return;
  if (message.event === 'overlay_open') {
    render(message.context || null);
  } else if (message.event === 'sign_in_state') {
    render(message.request || null);
  } else if (message.event === 'overlay_close' || message.event === 'reset state') {
    clear();
  }
});

ensureMenu();

// Core posts overlay_open once this frame has loaded, but a slow page can still miss it;
// asking for the pending request makes the first draw independent of the race.
vpin().callInternal('signin_pending').then((now) => {
  if (!request && now) render(now);
}).catch(() => {});
