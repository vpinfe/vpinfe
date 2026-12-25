// The one engine behind VPinFE's own menus: the main menu, the Collection Menu, the
// tutorial and the sign-in screens, and the question that asks before a quit. A page
// names its screens and what each line does; the kit draws them, keeps the cursor and
// answers the mouse. menus.css holds every size and color, so a page never sets either.
(function (global) {
  'use strict';

  const STAR_HALVES = 10;
  const ARROW = '<svg viewBox="0 0 24 24"><path d="M15 4 7 12l8 8"/></svg>';
  const CROSS = '<svg viewBox="0 0 24 24"><path d="M5 5l14 14M19 5 5 19"/></svg>';

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  // The overlay a kind of page is, by the name core knows it as.
  const OVERLAY_OF = { main: 'menu', collection: 'collectionMenu', tutorial: 'tutorial', signin: 'signIn' };

  function create(root, opt) {
    const say = opt.t || ((key, english) => english);
    root.classList.add('vpinfe-menu');
    root.classList.add(opt.kind || 'main');
    const part = (tag, id, className) => {
      const node = el(tag, className);
      node.id = id;
      return node;
    };
    const corner = (id) => {
      const node = part('button', id, 'corner');
      node.type = 'button';
      return node;
    };
    const inside = part('div', 'vm-inside');
    const body0 = part('div', 'vm-body');
    const codes0 = part('div', 'vm-codes');
    codes0.setAttribute('aria-live', 'polite');
    codes0.hidden = true;
    inside.append(body0, codes0);
    const panel0 = part('div', 'vm-panel');
    panel0.append(part('div', 'vm-back0'), part('div', 'vm-frame'), part('div', 'vm-plate'),
      corner('vm-back'), corner('vm-shut'), inside);
    root.replaceChildren(panel0);
    const $ = (id) => root.querySelector('#' + id);
    const panel = $('vm-panel');
    const body = $('vm-body');
    const back = $('vm-back');
    const shut = $('vm-shut');
    back.innerHTML = ARROW;
    shut.innerHTML = CROSS;
    back.setAttribute('aria-label', say('word.back', 'Back'));
    shut.setAttribute('aria-label', say('word.close', 'Close'));
    $('vm-plate').textContent = opt.plate || '';

    const m = {
      root, panel, body, codes: $('vm-codes'),
      spec: { lines: [] }, at: 0, open: null, top0: null, mouseTimer: null,
    };

    const cabinet = () => !!(opt.cabinet && opt.cabinet());
    const rows = () => opt.kind === 'collection' || !cabinet();

    function dress() {
      root.classList.toggle('cabinet', cabinet());
      root.classList.toggle('rows', rows());
      root.classList.toggle('portrait', root.clientWidth < root.clientHeight);
      const has = (name) => !['', 'none'].includes(getComputedStyle(root).getPropertyValue(name).trim());
      root.classList.toggle('framed', has('--menu-frame'));
      root.classList.toggle('art', has('--menu-button-selected'));
    }

    // The first screen sets where the frame's top edge is. A question keeps that edge, so
    // the name and the mouse's way back stay put and the frame ends under it.
    function place() {
      const high = root.clientHeight;
      const room = high * 0.01;
      const first = m.spec.first !== false;
      const alone = opt.kind === 'signin' || opt.kind === 'tutorial';
      panel.style.minHeight = '';
      const line = body.querySelector('.line');
      const spare = (m.spec.spare || 0) * (line ? line.offsetHeight : 0);
      const middle = Math.max(room, (high - panel.offsetHeight - spare) / 2);
      if (first || alone) m.top0 = middle;
      const top = Math.max(room, Math.min(m.top0 === null ? middle : m.top0, high - panel.offsetHeight - room));
      panel.style.top = Math.round(top) + 'px';
    }

    // The longest line sets one size for its list, so no label wraps.
    function fit(ul) {
      ul.style.fontSize = '';
      if (root.classList.contains('rows')) return;
      let k = 1;
      const base = parseFloat(getComputedStyle(ul).fontSize);
      while (k > 0.7 && [...ul.children].some((n) => !n.classList.contains('stars') && n.offsetHeight > base * 2.3)) {
        k -= 0.04;
        ul.style.fontSize = k + 'em';
      }
    }

    // A long request takes the whole screen; its text comes down a little rather than
    // run onto the frame.
    function shrink() {
      body.style.fontSize = '';
      if (opt.kind !== 'signin') return;
      let k = 1;
      while (k > 0.8 && body.scrollHeight > body.clientHeight + 1) {
        k -= 0.02;
        body.style.fontSize = k + 'em';
      }
    }

    let lastPoint = '';
    // Real movement only: a page that appears under a resting mouse gets a pointermove
    // from the browser, and that must not take the cursor from the buttons.
    function moved(event) {
      const point = event.screenX + ',' + event.screenY;
      const did = lastPoint !== '' && point !== lastPoint;
      lastPoint = point;
      return did || event.movementX || event.movementY;
    }
    m.moved = moved;

    // Where the parts sit, for a theme that draws the frame itself. Numbers and flags only:
    // nothing a player reads, and nothing of a sign-in, leaves this page.
    const rect = (node) => {
      const r = node.getBoundingClientRect();
      const n = (v) => Math.round(v * 100) / 100;
      return { x: n(r.left), y: n(r.top), width: n(r.width), height: n(r.height) };
    };
    function measure() {
      const plate = $('vm-plate');
      const view = $('vm-lines');
      const list = root.querySelector('.list');
      return {
        overlay: OVERLAY_OF[opt.kind || 'main'], cabinet: cabinet(),
        width: root.clientWidth, height: root.clientHeight,
        panel: rect(panel),
        plate: plate && plate.textContent ? rect(plate) : null,
        lines: [...root.querySelectorAll('#vm-lines .line')].map((node) => Object.assign(rect(node), {
          selected: node.classList.contains('on'),
          dimmed: !!m.open && !node.classList.contains('open'),
          open: node.classList.contains('open'),
        })),
        view: view ? rect(view) : rect(panel),
        list: list ? rect(list) : null,
      };
    }
    let framing = false;
    function frame() {
      if (framing) return;
      framing = true;
      Promise.resolve().then(() => {
        framing = false;
        if (!root.clientWidth) return;
        const core = window.parent && window.parent.vpin;
        if (!core || typeof core.drawMenuFrame !== 'function') return;
        core.drawMenuFrame(OVERLAY_OF[opt.kind || 'main'], root.classList.contains('closed') ? null : measure());
      });
    }
    m.frame = frame;

    function mark() {
      const spec = m.spec;
      const on = spec.stars ? +(m.at > 0) : m.at;
      root.querySelectorAll('#vm-lines .line').forEach((node, i) => {
        node.classList.toggle('on', i === on && !m.open);
        node.classList.toggle('open', i === m.at && !!m.open);
      });
      const ul = $('vm-lines');
      const current = ul && ul.children[on];
      if (current && ul.scrollHeight > ul.clientHeight) {
        if (current.offsetTop < ul.scrollTop) ul.scrollTop = current.offsetTop;
        else if (current.offsetTop + current.offsetHeight > ul.scrollTop + ul.clientHeight) ul.scrollTop = current.offsetTop + current.offsetHeight - ul.clientHeight;
      }
      const note = $('vm-note');
      if (note && spec.lines[m.at] && !spec.noteFixed) note.textContent = spec.lines[m.at].note || '';
      if (spec.stars) paintStars();
      if (opt.marked) opt.marked(m);
      frame();
    }

    function paintStars() {
      const row = $('vm-row');
      if (!row) return;
      [...row.children].forEach((star, i) => {
        star.className = m.at >= i * 2 + 2 ? 'full' : m.at === i * 2 + 1 ? 'half' : '';
      });
    }

    function drawStars(ul) {
      const [clear, wide] = ul.children;
      clear.classList.add('clear');
      wide.classList.add('stars');
      wide.textContent = '';
      clear.onclick = (e) => { e.stopPropagation(); m.at = 0; m.select(); };
      clear.addEventListener('pointermove', (e) => { if (moved(e) && m.at !== 0) { m.at = 0; mark(); } });
      const row = el('div');
      row.id = 'vm-row';
      for (let i = 1; i < 6; i++) row.append(el('span'));
      wide.append(row);
      const half = (e) => {
        const box = row.children[0].getBoundingClientRect();
        return Math.max(1, Math.min(STAR_HALVES, Math.ceil(((e.clientX - box.left) / box.width) * 2)));
      };
      wide.onclick = (e) => { e.stopPropagation(); m.at = half(e); m.select(); };
      wide.addEventListener('pointermove', (e) => { if (moved(e) && m.at !== half(e)) { m.at = half(e); mark(); } });
    }

    function line(spec, index) {
      const node = el('li', 'line' + (spec.apart ? ' apart' : '') + ('value' in spec ? '' : ' solo'));
      if (spec.id) node.id = spec.id;
      if ('value' in spec && root.classList.contains('rows')) {
        node.append(el('span', '', spec.text), el('b', '', spec.value));
      } else {
        if (spec.tick) node.append(el('span', 'tick', '✓'));
        if (spec.avatar) node.append(avatar(spec.avatar));
        node.append(document.createTextNode(spec.text + ('value' in spec ? ' ' + spec.value : '')));
      }
      node.onclick = (e) => {
        e.stopPropagation();
        m.at = index;
        if (m.open) m.shutList(); else m.select();
      };
      node.addEventListener('pointermove', (e) => {
        if (moved(e) && !m.open && m.at !== index) { m.at = index; mark(); }
      });
      return node;
    }

    // A player's circle: their picture, or the initials where there is none or it will
    // not load.
    function avatar(who) {
      const node = el('span', 'avatar', who.initials || '');
      node.setAttribute('aria-hidden', 'true');
      if (who.picture) {
        const image = document.createElement('img');
        image.alt = '';
        image.draggable = false;
        image.addEventListener('error', () => image.remove());
        image.src = who.picture;
        node.append(image);
      }
      return node;
    }

    // spec: title, lines, first, stars, bar, field, says, count, codes, guide, plate,
    // noBack, noClose, spare (lines the page may gain, so the top edge holds still),
    // digits, does, change (a sign-in code, what a request does, the request itself),
    // note (room for a line of words under the list when no line carries one).
    // A line is { id, text, value, note, apart, tick, avatar, exit }.
    m.draw = function (spec) {
      m.spec = spec;
      dress();
      root.classList.toggle('asks', spec.first === false);
      root.classList.toggle('reading', !!spec.guide);
      if (spec.plate !== undefined) $('vm-plate').textContent = spec.plate;
      body.textContent = '';
      m.open = null;
      const last = spec.lines.length - 1;
      m.at = spec.stars ? Math.max(0, Math.min(STAR_HALVES, m.at)) : Math.max(0, Math.min(m.at, last));
      m.codes.hidden = !spec.codes;
      const out = !!spec.bar || spec.lines.some((l) => l.exit);
      back.hidden = out || spec.first !== false || !!spec.noBack;
      shut.hidden = out || spec.first === false || !!spec.noClose;
      if (spec.title) {
        const title = el('div', '', spec.title);
        title.id = 'vm-title';
        body.append(title);
      }
      if (spec.guide) body.append(spec.guide);
      if (spec.digits) {
        const digits = el('p', '', spec.digits);
        digits.id = 'vm-digits';
        body.append(digits);
      }
      if (spec.does) body.append(el('p', 'does', spec.does));
      if (spec.change) {
        const change = el('pre', '', spec.change);
        change.id = 'vm-change';
        body.append(change);
      }
      (spec.says || []).forEach((words) => body.append(el('p', 'says', words)));
      if (spec.field) body.append(spec.field);
      if (spec.bar) {
        const bar = el('div');
        bar.id = 'vm-bar';
        const fill = el('i');
        fill.id = 'vm-fill';
        bar.append(fill);
        body.append(bar);
      }
      const ul = el('ul');
      ul.id = 'vm-lines';
      ul.addEventListener('scroll', frame);
      spec.lines.forEach((l, i) => ul.append(line(l, i)));
      body.append(ul);
      if (spec.bar || spec.note || spec.lines.some((l) => 'note' in l)) {
        const note = el('p');
        note.id = 'vm-note';
        body.append(note);
      }
      if (spec.count) {
        const row = el('div');
        row.id = 'vm-count';
        spec.count.forEach((words) => row.append(el('span', '', words)));
        body.append(row);
      }
      if (spec.stars) drawStars(ul);
      mark();
      m.relayout(ul);
    };

    m.relayout = function (ul) {
      dress();
      fit(ul || $('vm-lines'));
      shrink();
      place();
      frame();
    };

    m.moveBy = function (d) {
      const n = m.spec.lines.length;
      if (m.open) return m.open.moveBy(d);
      if (m.spec.stars) m.at = Math.max(0, Math.min(STAR_HALVES, m.at + d));
      else if (n) m.at = (m.at + d + n) % n;
      mark();
    };

    m.select = function () {
      if (m.open) return m.open.pick();
      if (opt.select) opt.select(m.at, m.spec.lines[m.at], m.spec);
    };

    // A list of choices that opens under the line the cursor is on. `choose(i)` is called
    // with the chosen position; the list is closed first.
    m.openList = function (labels, start, choose) {
      const row = root.querySelectorAll('#vm-lines .line')[m.at];
      const box = el('div', 'list');
      const all = el('div', 'options');
      const list = { box, all, at: Math.max(0, Math.min(start, labels.length - 1)) };
      const paint = (scroll) => {
        [...all.children].forEach((node, i) => node.classList.toggle('on', i === list.at));
        const node = all.children[list.at];
        if (!scroll || !node) return;
        if (node.offsetTop < all.scrollTop) all.scrollTop = node.offsetTop;
        else if (node.offsetTop + node.offsetHeight > all.scrollTop + all.clientHeight) {
          all.scrollTop = node.offsetTop + node.offsetHeight - all.clientHeight;
        }
      };
      list.moveBy = (d) => {
        list.at = (list.at + d + labels.length) % labels.length;
        paint(true);
      };
      list.jump = (d) => {
        list.at = Math.max(0, Math.min(labels.length - 1, list.at + d));
        paint(true);
      };
      list.pick = () => {
        const at = list.at;
        m.shutList();
        choose(at);
      };
      labels.forEach((words, i) => {
        const node = el('div', 'option', words);
        node.onclick = (e) => { e.stopPropagation(); list.at = i; list.pick(); };
        node.addEventListener('pointermove', (e) => {
          if (moved(e) && list.at !== i) { list.at = i; paint(false); }
        });
        all.append(node);
      });
      box.append(all);
      body.append(box);
      m.open = list;
      all.style.maxHeight = all.firstChild.offsetHeight * 7 + 'px';
      const top = row.offsetTop;
      const below = top + row.offsetHeight;
      const room = body.clientHeight - below;
      box.style.top = (box.offsetHeight > room + body.clientHeight * 0.12 && top > room
        ? top - box.offsetHeight : below) + 'px';
      mark();
      paint(true);
      frame();
    };

    m.mark = mark;
    m.shutList = function () { if (m.open) { m.open.box.remove(); m.open = null; mark(); frame(); } };
    m.setBar = function (percent) {
      const fill = $('vm-fill');
      if (fill) fill.style.width = percent + '%';
    };
    m.setNote = function (words) {
      const note = $('vm-note');
      if (note) note.textContent = words;
    };
    m.el = el;
    m.dress = dress;
    m.hide = function () { root.classList.add('closed'); frame(); };
    m.show = function () { root.classList.remove('closed'); frame(); };
    // Core says the look changed: what is framed or drawn in art is read from the colors again.
    window.addEventListener('message', (event) => {
      if (!event.data || event.data.event !== 'menu_look' || root.classList.contains('closed') || !root.clientWidth) return;
      if (m.spec.lines.length) m.relayout(); else frame();
    });

    // The mouse. A corner button shows for three seconds after a real move and is never
    // beside a Close, Cancel or Ignore line, so each screen has one way out.
    function awake() {
      root.classList.add('mouse');
      clearTimeout(m.mouseTimer);
      m.mouseTimer = setTimeout(() => root.classList.remove('mouse'), 3000);
    }
    document.addEventListener('pointermove', (e) => { if (e.screenX || e.screenY) awake(); });
    document.addEventListener('pointerdown', awake);
    back.onclick = (e) => { e.stopPropagation(); if (opt.back) opt.back(); };
    shut.onclick = (e) => { e.stopPropagation(); if (opt.close) opt.close(); };
    panel.onclick = (e) => { e.stopPropagation(); if (m.open) m.shutList(); };
    document.addEventListener('click', () => {
      if (typeof opt.keepOpen === 'function' ? opt.keepOpen() : opt.keepOpen) return;
      if (m.open) m.shutList(); else if (opt.close) opt.close();
    });
    window.addEventListener('resize', () => { if (m.spec.lines.length) m.relayout(); });
    return m;
  }

  global.VpinMenu = { create, el };
})(window);
