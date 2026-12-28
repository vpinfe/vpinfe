// The overlay mechanism: one registry, one string, one toggle, one handler map.
//
// Three near-identical implementations preceded this, and they had already drifted -
// only two of the three told their iframe anything on open, and the state was three
// booleans for something that is one-of by construction. Every consumer re-derived it,
// so adding a fourth overlay was eleven edits across JavaScript, CSS and Python.
//
// What is asserted here is the shared behavior, once, rather than per overlay: the
// fade class, the frame created once and hidden rather than destroyed, mutual
// exclusion, and which handler receives an action while an overlay is open.

import { test, describe } from "node:test";
import assert from "node:assert/strict";

import { loadCore, newCore } from "./support/load-core.js";
import { codeFor } from "./support/browser.js";

// Dispatch is private and reached by a keypress, so this is the same shape input.test.js
// uses: capture the keydown listener core installs, then feed it an event.
function controller() {
  const { VPinFECore, browser } = loadCore({ windowName: "table" });
  const listeners = {};
  browser.window.addEventListener = (type, fn) => { (listeners[type] ||= []).push(fn); };
  const vpin = new VPinFECore();
  vpin.init();
  vpin.isController = () => true;
  vpin.frontendInputEnabled = true;
  const press = async (key) => {
    const event = { key, code: codeFor(key), repeat: false, target: null, preventDefault() {} };
    await Promise.all((listeners.keydown || []).map(fn => fn(event)));
  };
  return { vpin, press };
}

const OVERLAYS = [["menu", "menu-frame"],
                  ["collectionMenu", "collection-menu-frame"]];

describe("an overlay opens and closes the same way whichever it is", () => {
  for (const [name, frameId] of OVERLAYS) {
    test(`${name} opens, then closes`, async () => {
      const { vpin, browser } = newCore();
      const root = browser.document.getElementById("overlay-root");

      await vpin.toggleOverlay(name);
      assert.equal(vpin.overlay, name);
      assert.ok(root.classList.contains("active"), "faded in");
      const frame = browser.document.getElementById(frameId);
      assert.ok(frame, "the frame was created");
      assert.equal(frame.style.display, "block");

      await vpin.toggleOverlay(name);
      assert.equal(vpin.overlay, null);
      assert.ok(!root.classList.contains("active"), "faded out");
      assert.equal(frame.style.display, "none", "hidden, never destroyed");
    });
  }

  test("a page with no overlay root gets one from core, turned with the playfield", async () => {
    const { vpin, browser } = newCore();
    delete browser.document._byId["overlay-root"];
    vpin.layout = { cabinet: false, uprightRotation: 90, surface: "portrait" };

    await vpin.toggleOverlay("menu");
    const made = browser.document.body.children.find(child => child.id === "overlay-root");
    assert.ok(made, "core made the mount");
    assert.equal(made.attributes["data-upright"], "90");
  });

  test("opening one closes the other", async () => {
    const { vpin } = newCore();

    await vpin.toggleOverlay("menu");
    await vpin.toggleOverlay("collectionMenu");

    // One string cannot hold two names, which is the point: three booleans could.
    assert.equal(vpin.overlay, "collectionMenu");
  });

  test("the frame is created once and reused", async () => {
    const { vpin, browser } = newCore();

    await vpin.toggleOverlay("menu");
    const first = browser.document.getElementById("menu-frame");
    await vpin.toggleOverlay("menu");
    await vpin.toggleOverlay("menu");

    assert.equal(browser.document.getElementById("menu-frame"), first);
  });

  test("the tutorial link is read from a contract 2 entry and from a contract 1 row", () => {
    const { vpin } = newCore();
    const link = "https://pinballprimer.github.io/example.html";
    vpin.tableData = [
      { game: { tutorial: ` ${link} ` } },
      { meta: { Info: { PinballPrimerTut: link } } },
      { game: { tutorial: "" }, meta: { Info: {} } },
    ];

    vpin._currentTableIndex = 0;
    assert.equal(vpin.getCurrentTutorialUrl(), link);
    vpin._currentTableIndex = 1;
    assert.equal(vpin.getCurrentTutorialUrl(), link);
    vpin._currentTableIndex = 2;
    assert.equal(vpin.getCurrentTutorialUrl(), "");
  });

  test("a tutorial with no URL leaves what is open alone", async () => {
    const { vpin } = newCore();
    vpin.getCurrentTutorialUrl = () => "";
    await vpin.toggleOverlay("menu");

    await vpin.toggleOverlay("tutorial");

    assert.equal(vpin.overlay, "menu",
      "prepare returning null must not close what was already up");
  });
});

describe("an overlay is told when it opens and when it closes", () => {
  test("open carries its own name, and the 2.x message rides behind it", async () => {
    const { vpin, browser } = newCore();

    await vpin.toggleOverlay("menu");

    // Fields, not deepEqual: the object is made inside the vm, so its prototype differs
    // from this one and strict deep equality would fail on that alone.
    const posted = browser.document.getElementById("menu-frame").posted;
    assert.equal(posted[0].event, "overlay_open");
    assert.equal(posted[0].overlay, "menu");
    assert.equal(posted.at(-1).event, "menu_open", "what mainmenu.js has always matched on");
  });

  test("a page that loads late is not told before it can listen", async () => {
    const { vpin, browser } = newCore();
    browser.document.holdLoads = true;
    vpin.getCurrentTutorialUrl = () => "https://example.test/primer";

    const opening = vpin.toggleOverlay("tutorial");
    await new Promise((resolve) => setTimeout(resolve, 20));
    const frame = browser.document.getElementById("tutorial-frame");
    assert.deepEqual(frame.posted, [], "nothing is posted to a page that has not loaded");

    frame.listeners.load.forEach((handler) => handler({ type: "load" }));
    await opening;

    assert.equal(frame.posted[0].event, "overlay_open");
    assert.equal(frame.posted.at(-1).event, "tutorial_open");
  });

  test("close carries its own name, and reset state rides behind it", async () => {
    const { vpin, browser } = newCore();
    await vpin.toggleOverlay("menu");
    const frame = browser.document.getElementById("menu-frame");
    frame.posted.length = 0;

    await vpin.toggleOverlay("menu");

    assert.equal(frame.posted[0].event, "overlay_close");
    assert.equal(frame.posted[0].overlay, "menu");
    assert.equal(frame.posted.at(-1).event, "reset state");
  });
});

describe("an open overlay owns every action", () => {
  test("the action reaches the handler the open overlay registered", async () => {
    const { vpin, press } = controller();
    const seen = { menu: [], collectionMenu: [] };
    // Pushed directly: registerOverlayHandler awaits a bridge round trip the stub socket
    // never answers, and what is under test is the routing.
    vpin.overlayHandlers.menu = [(a) => seen.menu.push(a)];
    vpin.overlayHandlers.collectionMenu = [(a) => seen.collectionMenu.push(a)];
    vpin.overlay = "collectionMenu";

    await press("ArrowLeft");

    assert.deepEqual(seen.collectionMenu, ["previous"]);
    assert.deepEqual(seen.menu, [], "a closed overlay hears nothing");
  });

  test("registering against no overlay is refused rather than silently kept", async () => {
    const { vpin } = newCore();

    await vpin.registerOverlayHandler("nosuchoverlay", () => {});

    assert.equal(vpin.overlayHandlers.nosuchoverlay, undefined);
  });
});

// The page inside a menu frame, as far as core reaches into it: a head to put the theme's
// stylesheet in, and a body that holds classes and custom properties.
function menuPage() {
  const styles = {};
  const classes = new Set();
  const props = {};
  const taken = [];
  const body = {
    props,
    taken,
    classList: {
      add: (n) => classes.add(n),
      remove: (n) => { if (classes.delete(n)) taken.push(n); },
      contains: (n) => classes.has(n),
    },
    style: {
      setProperty: (k, v) => { props[k] = v; },
      getPropertyValue: (k) => props[k] || "",
      removeProperty: (k) => { if (k in props) taken.push(k); delete props[k]; },
    },
  };
  return {
    body,
    head: { appendChild: (node) => { styles[node.id] = node; } },
    getElementById: (id) => styles[id] || null,
    createElement: () => ({ id: "", textContent: "", remove() { taken.push(this.id); delete styles[this.id]; } }),
  };
}

// A core on a theme's page whose menus take the theme's stylesheet, and the pictures a
// theme's plates would load.
function themedMenus({ pathname = "/themes/neon/index.html", stylesheet = "/themes/neon/menus.css",
                       pictures = {} } = {}) {
  const { vpin, browser, context } = newCore({ windowName: "table", pathname });
  const make = browser.document.createElement;
  browser.document.createElement = (tag) => {
    const node = make(tag);
    if (tag === "iframe") node.contentDocument = menuPage();
    return node;
  };
  const real = context.fetch;
  context.fetch = async (url, ...rest) => (String(url).endsWith(".css")
    ? { ok: true, text: async () => ".vpinfe-menu { --menu-text: red; }" }
    : real(url, ...rest));
  context.Image = class {
    set src(value) {
      const size = pictures[value];
      setTimeout(() => (size ? Object.assign(this, { naturalWidth: size[0], naturalHeight: size[1] }) && this.onload?.()
        : this.onerror?.()), 1);
    }
  };
  const answers = { get_menu_stylesheet: stylesheet };
  vpin.callInternal = async (method) => answers[method];
  const warnings = [];
  context.console = { ...console, warn: (...args) => { if (String(args[0]).startsWith("[menu look]")) warnings.push(args.join(" ")); } };
  const bodyOf = (frameId) => browser.document.getElementById(frameId).contentDocument.body;
  const settle = () => new Promise((resolve) => setTimeout(resolve, 5));
  return { vpin, browser, answers, warnings, bodyOf, settle };
}

describe("a theme chooses the colors of VPinFE's menus", () => {
  test("only the listed names get through, with one warning for the rest", async () => {
    const { vpin, warnings, bodyOf } = themedMenus();
    await vpin.toggleOverlay("menu");

    vpin.setMenuLook({ "--menu-text": "#d7f3f6", "--menu-selected": "#22c7d6", "--px": "9", "--menu-bogus": "1", color: "red" });

    const props = bodyOf("menu-frame").props;
    assert.equal(props["--menu-text"], "#d7f3f6");
    assert.equal(props["--menu-selected"], "#22c7d6");
    assert.equal(props["--px"], undefined);
    assert.equal(warnings.length, 1);
    assert.match(warnings[0], /--px, --menu-bogus, color/);
  });

  test("a second call replaces the first, and null takes it all back", async () => {
    const { vpin, bodyOf } = themedMenus();
    await vpin.toggleOverlay("menu");

    vpin.setMenuLook({ "--menu-text": "#111111" });
    vpin.setMenuLook({ "--menu-note": "#222222" });
    assert.deepEqual(Object.keys(bodyOf("menu-frame").props), ["--menu-note"]);

    vpin.setMenuLook(null);
    assert.deepEqual(Object.keys(bodyOf("menu-frame").props), []);
  });

  test("it reaches a menu that is built later, as it opens", async () => {
    const { vpin, bodyOf } = themedMenus();
    vpin.setMenuLook({ "--menu-text": "#d7f3f6" });

    await vpin.toggleOverlay("collectionMenu");

    assert.equal(bodyOf("collection-menu-frame").props["--menu-text"], "#d7f3f6");
  });

  test("a relative picture is found from the theme's page, and a data address is left as it is", async () => {
    const { vpin, bodyOf } = themedMenus();
    await vpin.toggleOverlay("menu");

    vpin.setMenuLook({ "--menu-frame": "url(art/frame.webp)", "--menu-button": "url(data:image/png;base64,AAAA)" });

    const props = bodyOf("menu-frame").props;
    assert.equal(props["--menu-frame"], "url(/themes/neon/art/frame.webp)");
    assert.equal(props["--menu-button"], "url(data:image/png;base64,AAAA)");
  });

  test("VPinFE's Look ignores it, and so does a stylesheet of another theme", async () => {
    for (const stylesheet of ["", "/themes/other/menus.css"]) {
      const { vpin, bodyOf } = themedMenus({ stylesheet });
      vpin.setMenuLook({ "--menu-text": "#d7f3f6" });

      await vpin.toggleOverlay("menu");

      assert.ok(!bodyOf("menu-frame").classList.contains("own"), `no look is taken from "${stylesheet}"`);
      assert.deepEqual(Object.keys(bodyOf("menu-frame").props), []);
    }
  });

  test("a plate is a picture over the word once it has loaded, and the word stays if it fails", async () => {
    const { vpin, bodyOf, settle } = themedMenus({ pictures: { "/themes/neon/art/menu.webp": [420, 96] } });
    await vpin.toggleOverlay("menu");

    vpin.setMenuLook({ plates: { menu: "art/menu.webp", collectionMenu: "art/missing.webp", signIn: "x.webp" } });
    await settle();

    const body = bodyOf("menu-frame");
    assert.ok(body.classList.contains("plated"));
    assert.equal(body.props["--menu-plate"], 'url("/themes/neon/art/menu.webp")');
    assert.equal(body.props["--menu-plate-w"], "420");
    assert.equal(body.props["--menu-plate-h"], "96");

    await vpin.toggleOverlay("collectionMenu");
    await settle();
    assert.ok(!bodyOf("collection-menu-frame").classList.contains("plated"), "a picture that does not load leaves the word");
  });

  test("a menu opens with its plate already on, not a frame later", async () => {
    const { vpin, bodyOf } = themedMenus({ pictures: { "/themes/neon/art/menu.webp": [420, 96] } });
    vpin.setMenuLook({ plates: { menu: "art/menu.webp" } });

    await vpin.toggleOverlay("menu");

    assert.ok(bodyOf("menu-frame").classList.contains("plated"), "shown only once the plate is in place");
  });

  test("opening a menu again takes nothing off it while the look has not changed", async () => {
    const { vpin, bodyOf, settle } = themedMenus({ pictures: { "/themes/neon/art/menu.webp": [420, 96] } });
    vpin.setMenuLook({ plates: { menu: "art/menu.webp" } });
    await vpin.toggleOverlay("menu");
    await vpin.toggleOverlay("menu");
    const body = bodyOf("menu-frame");
    body.taken.length = 0;

    await vpin.toggleOverlay("menu");
    await settle();

    assert.ok(body.classList.contains("plated"));
    assert.deepEqual(body.taken, [], "the plate and the stylesheet were never lifted and put back");
  });
});

describe("a theme draws the frame of VPinFE's menus", () => {
  const places = { overlay: "menu", cabinet: false, width: 1080, height: 1920, panel: {}, plate: null, lines: [], view: {}, list: null };

  test("a draw that returns true hides the page's own pictures, and closing the menu says so", async () => {
    const { vpin, browser, bodyOf } = themedMenus();
    const calls = [];
    vpin.registerMenuFrame((given, layer) => { calls.push([given, layer]); return true; });
    await vpin.toggleOverlay("menu");

    assert.equal(vpin.drawMenuFrame("menu", places), true);
    assert.ok(bodyOf("menu-frame").classList.contains("drawn"));
    const layer = browser.document.getElementById("menu-frame-layer");
    assert.equal(layer.style.display, "block");
    assert.equal(calls[0][1], layer, "the theme draws in the layer core keeps");

    await vpin.toggleOverlay("menu");
    assert.equal(calls.at(-1)[0], null);
    assert.ok(!bodyOf("menu-frame").classList.contains("drawn"));
    assert.equal(layer.style.display, "none");
  });

  test("taking the drawing back, or replacing it, tells the function that drew", async () => {
    for (const next of [null, () => true]) {
      const { vpin, bodyOf } = themedMenus();
      const told = [];
      vpin.registerMenuFrame((given) => { told.push(given); return true; });
      await vpin.toggleOverlay("menu");
      vpin.drawMenuFrame("menu", places);
      vpin.registerMenuFrame(next);

      assert.equal(told.at(-1), null);
      if (next === null) assert.ok(!bodyOf("menu-frame").classList.contains("drawn"));
    }
  });

  test("anything but true, or an error, leaves the page with its own pictures", async () => {
    for (const draw of [() => undefined, () => "yes", () => { throw new Error("no canvas"); }]) {
      const { vpin, bodyOf, warnings } = themedMenus();
      vpin.registerMenuFrame(draw);
      await vpin.toggleOverlay("menu");

      assert.equal(vpin.drawMenuFrame("menu", places), false);
      assert.ok(!bodyOf("menu-frame").classList.contains("drawn"));
      if (warnings.length) assert.match(warnings[0], /frame drawing failed/);
    }
  });

  test("VPinFE's Look is never drawn over, and a menu that stops taking the theme's look is told", async () => {
    const off = themedMenus({ stylesheet: "" });
    let called = false;
    off.vpin.registerMenuFrame(() => { called = true; return true; });
    await off.vpin.toggleOverlay("menu");
    assert.equal(off.vpin.drawMenuFrame("menu", places), false);
    assert.equal(called, false);

    const on = themedMenus();
    const told = [];
    on.vpin.registerMenuFrame((given) => { told.push(given); return true; });
    await on.vpin.toggleOverlay("menu");
    on.vpin.drawMenuFrame("menu", places);
    on.answers.get_menu_stylesheet = "";
    await on.vpin.toggleOverlay("menu");
    await on.vpin.toggleOverlay("menu");
    assert.equal(told.at(-1), null);
    assert.ok(!on.bodyOf("menu-frame").classList.contains("drawn"));
  });

  test("the sign-in card's shade moves to the layer while the theme has drawn", async () => {
    const { vpin, browser } = themedMenus();
    vpin.registerMenuFrame(() => true);
    vpin.isController = () => true;
    vpin.frontendInputEnabled = true;
    await vpin.handleEvent({ type: "SignInRequest", request: { id: "r1", address: "a", state: "waiting", code: "", expires_in: 600 } });
    await new Promise((resolve) => setTimeout(resolve, 30));

    vpin.drawMenuFrame("signIn", { ...places, overlay: "signIn" });

    assert.ok(browser.document.getElementById("signin-frame-layer").classList.contains("shaded"));
  });
});

describe("a theme hears that its settings changed", () => {
  function themed(config) {
    const { vpin } = themedMenus();
    vpin.themeConfig = { accent: "#ff0000" };
    vpin.call = async (method) => (method === "get_theme_config" ? config() : undefined);
    const heard = [];
    vpin.eventHandlers.ThemeOptionsChanged = [(message) => heard.push(message.theme)];
    return { vpin, heard };
  }

  test("a change in its own settings replaces what it holds and reaches the theme", async () => {
    const { vpin, heard } = themed(() => ({ accent: "#00ff00" }));

    await vpin.handleEvent({ type: "ThemeOptionsChanged", theme: "neon" });

    assert.equal(vpin.themeConfig.accent, "#00ff00");
    assert.deepEqual(heard, ["neon"]);
  });

  test("the same answer, or a message for another theme, does nothing", async () => {
    const same = themed(() => ({ accent: "#ff0000" }));
    await same.vpin.handleEvent({ type: "ThemeOptionsChanged", theme: "neon" });
    assert.deepEqual(same.heard, []);

    const other = themed(() => ({ accent: "#00ff00" }));
    await other.vpin.handleEvent({ type: "ThemeOptionsChanged", theme: "other" });
    assert.deepEqual(other.heard, []);
    assert.equal(other.vpin.themeConfig.accent, "#ff0000");
  });
});
