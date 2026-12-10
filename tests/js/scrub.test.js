// Protects: (d) browsing a large library by holding a key leaves every screen, the audio
// and the backend alone until the wheel stops, and then brings them up to date once.
//
// A scrub that never settled would leave the backglass, the sound and the backend on the
// table the hold started from, so what is asserted is the end of it as much as the middle.

import { test, describe, afterEach } from "node:test";
import assert from "node:assert/strict";

import { loadCore, plain } from "./support/load-core.js";
import { codeFor } from "./support/browser.js";

const stillHeld = [];
afterEach(() => {
  for (const letGo of stillHeld.splice(0)) letGo();
});

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// The repeat curve and the scrub compressed, so a hold costs about half a second. The
// shape is under test - a delay, a long hold, a settle - not the numbers.
async function started({ scrubAware = false } = {}) {
  const { VPinFECore, browser } = loadCore({ windowName: "table" });
  const listeners = {};
  browser.window.addEventListener = (type, fn) => { (listeners[type] ||= []).push(fn); };
  const vpin = new VPinFECore();
  const everyone = [];
  const toSelf = [];
  vpin.call = (method, ...args) => {
    if (method === "send_event") toSelf.push(plain(args[1]));
    if (method === "send_event_all_windows_incself") everyone.push(plain(args[0]));
    if (method === "get_tables") return Promise.resolve("[]");
    if (method === "get_initial_table_index") return Promise.resolve(0);
    if (method === "get_theme_contract") return Promise.resolve(2);
    return Promise.resolve(null);
  };
  vpin.init();
  await browser.WebSocket.instances.at(-1).onopen();
  vpin.isController = () => true;
  vpin.frontendInputEnabled = true;
  vpin.tableData = Array.from({ length: 400 }, () => ({}));
  Object.assign(vpin, { repeatDelayMs: 15, repeatStartMs: 15, repeatFloorMs: 15,
                        scrubAfterMs: 120, scrubSettleMs: 45, scrubAware });
  const selections = [];
  vpin.onSelection((index) => selections.push(index));
  const fire = (type, key, repeat = false) => {
    const event = { key, code: codeFor(key), repeat, target: null, preventDefault() {} };
    return Promise.all((listeners[type] || []).map((fn) => fn(event)));
  };
  stillHeld.push(() => (listeners.blur || []).forEach((fn) => fn()));
  return {
    vpin, browser, everyone, toSelf, selections,
    down: () => fire("keydown", "ArrowRight"),
    up: () => fire("keyup", "ArrowRight"),
  };
}

describe("a long hold", () => {
  test("announces to every window until the scrub starts, then once at the end", async () => {
    const { vpin, everyone, selections, down, up } = await started();

    await down();
    await pause(90);
    const before = everyone.length;
    await pause(360);
    const during = everyone.length;
    const heard = selections.length;
    await up();
    await pause(180);

    assert.ok(before >= 2, "the first steps of a hold are announced as usual");
    assert.equal(during, everyone.length - 1, "nothing is announced while the scrub runs");
    assert.equal(selections.length, heard + 1, "the selection changes once, at the settle");
    const last = everyone.at(-1);
    assert.equal(last.reason, "settle");
    assert.equal(last.index, vpin.getCurrentTableIndex());
    assert.equal(last.moving, false);
    assert.ok(vpin.getCurrentTableIndex() > before, "the wheel kept travelling");
  });

  test("a press while the settle waits settles where the wheel stopped, then steps", async () => {
    const { vpin, everyone, down, up } = await started();

    await down();
    await pause(360);
    await up();
    const stopped = vpin.getCurrentTableIndex();
    vpin.moveTo(stopped + 1, { direction: "next" });
    await pause(180);

    const settles = everyone.filter((message) => message.reason === "settle");
    assert.equal(settles.length, 1);
    assert.equal(settles[0].index, stopped);
    assert.equal(everyone.at(-1).reason, "step");
    assert.equal(everyone.at(-1).index, stopped + 1);
  });

  test("launching right after the release settles first", async () => {
    const { vpin, everyone, down, up } = await started();

    await down();
    await pause(360);
    await up();
    vpin.launchTable(vpin.getCurrentTableIndex());

    assert.equal(everyone.at(-1).reason, "settle", "windows and audio catch up before the launch");
  });

  test("a theme that draws the wheel small has the pictures ahead and behind fetched on a single step", async () => {
    const { vpin, browser } = await started({ scrubAware: true });
    vpin.getThumbnailURL = (index) => `/media/t${index}/wheel?size=256`;
    browser.Image.requested.length = 0;

    vpin.moveTo(5, { direction: "next" });

    const asked = browser.Image.requested;
    assert.ok(asked.includes("/media/t6/wheel?size=256"), "the next card is on its way");
    assert.ok(asked.includes("/media/t19/wheel?size=256"), "so is the one a second further on");
    assert.ok(asked.includes("/media/t2/wheel?size=256"), "and the one behind, for a reversal");
  });

  test("a theme that does not draw the wheel small has nothing fetched for it", async () => {
    const { vpin, browser } = await started();
    vpin.getThumbnailURL = (index) => `/media/t${index}/wheel?size=256`;
    browser.Image.requested.length = 0;

    vpin.moveTo(5, { direction: "next" });

    assert.equal(browser.Image.requested.length, 0);
  });

  test("a hold let go of before the scrub starts settles nothing", async () => {
    const { everyone, down, up } = await started();

    await down();
    await pause(60);
    await up();
    await pause(180);

    assert.ok(everyone.length > 0);
    assert.ok(everyone.every((message) => message.reason !== "settle"));
  });

  test("a theme that draws the wheel hears every step, in its own window alone", async () => {
    const { vpin, everyone, toSelf, down, up } = await started({ scrubAware: true });

    await down();
    await pause(450);
    const announced = everyone.length;
    await up();
    await pause(180);

    const steps = toSelf.filter((message) => message.scrubbing);
    assert.ok(steps.length >= 3, "a step reaches the wheel while the scrub runs");
    assert.ok(steps.every((message) => message.type === "TableIndexUpdate" && message.moving));
    assert.equal(steps.at(-1).index, vpin.getCurrentTableIndex());
    assert.equal(announced, everyone.length - 1, "the other windows still hear only the settle");
  });

  test("a theme that does not hear the steps is sent nothing for them", async () => {
    const { toSelf, down, up } = await started();

    await down();
    await pause(450);
    await up();
    await pause(180);

    assert.equal(toSelf.filter((message) => message.scrubbing).length, 0);
  });

  test("core_scrub off announces every step as it always did", async () => {
    const { vpin, everyone, down, up } = await started();
    vpin._capabilities.core_scrub = false;

    await down();
    await pause(450);
    const during = everyone.length;
    await up();
    await pause(180);

    assert.ok(during > 6, "every step reaches every window");
    assert.ok(everyone.every((message) => message.reason !== "settle"));
  });
});

describe("the marker drawn while the wheel travels", () => {
  const marker = (browser) => browser.document.body.children.filter(
    (one) => one.className === "vpinfe-scrub");

  test("shows the group and the place, on the marked card when there is one, and goes at the settle", async () => {
    const { vpin, browser, down, up } = await started();
    vpin.tableData = vpin.tableData.map((_, i) => ({ group: String.fromCharCode(65 + (i % 26)) }));
    browser.document._query['[data-vpin-scrub="anchor"]'] = {
      getBoundingClientRect: () => ({ left: 100, top: 300, width: 200, height: 100 }),
    };

    await down();
    await pause(360);

    assert.equal(marker(browser).length, 1, "one marker, however many steps");
    const [shown] = marker(browser);
    const at = vpin.getCurrentTableIndex();
    assert.equal(shown.children[0].textContent, String.fromCharCode(65 + (at % 26)));
    assert.match(shown.children[1].textContent, /^\d+ of 400$/);
    assert.match(shown.attributes.style, /--vpinfe-scrub-x: 200px; --vpinfe-scrub-y: 350px/);

    await up();
    await pause(180);
    assert.equal(marker(browser).length, 0, "it goes once the wheel has settled");
  });

  test("it carries the turn of a rotated playfield, so it faces the player", async () => {
    const { vpin, browser, down, up } = await started();
    vpin.layout = { cabinet: true, uprightRotation: 270, surface: "portrait" };

    await down();
    await pause(360);

    assert.equal(marker(browser)[0].attributes["data-upright"], "270");
    await up();
    await pause(180);
  });

  test("with no marked card it is left to the middle of the window", async () => {
    const { browser, down, up } = await started();

    await down();
    await pause(360);
    assert.equal(marker(browser).length, 1);
    assert.equal(marker(browser)[0].attributes.style, "");
    await up();
    await pause(180);
  });

  test("a part turned off is left out of the box, and with both off nothing is drawn", async () => {
    const { vpin, browser, down, up } = await started();
    vpin.tableData = vpin.tableData.map((_, i) => ({ group: String.fromCharCode(65 + (i % 26)) }));

    vpin._capabilities.core_scrub_letter = false;
    await down();
    await pause(360);
    const [alone] = marker(browser);
    assert.equal(alone.children[0].textContent, "", "no letter");
    assert.match(alone.children[1].textContent, /of 400$/);
    await up();
    await pause(180);

    vpin._capabilities.core_scrub_place = false;
    await down();
    await pause(360);
    assert.equal(marker(browser).length, 0);
    await up();
    await pause(180);
  });
});

describe("a theme that takes a part of the marker into its own page", () => {
  const marker = (browser) => browser.document.body.children.filter(
    (one) => one.className === "vpinfe-scrub");

  // An element of the theme's, as the page would hold it: text and attributes core writes.
  function slot() {
    const element = { textContent: "", attributes: {} };
    element.setAttribute = (name, value) => { element.attributes[name] = value; };
    element.removeAttribute = (name) => { delete element.attributes[name]; };
    return element;
  }

  async function withSlots(names) {
    const run = await started();
    run.vpin.tableData = run.vpin.tableData.map((_, i) => ({ group: String.fromCharCode(65 + (i % 26)) }));
    const slots = {};
    for (const name of names) {
      slots[name] = slot();
      run.browser.document._query[`[data-vpin-scrub="${name}"]`] = slots[name];
    }
    return { ...run, slots };
  }

  test("has the letter, with its value, and the place written into its elements, and emptied at the settle", async () => {
    const { vpin, browser, slots, down, up } = await withSlots(["letter", "place"]);

    await down();
    await pause(360);

    const at = vpin.getCurrentTableIndex();
    const letter = String.fromCharCode(65 + (at % 26));
    assert.equal(slots.letter.textContent, letter);
    assert.equal(slots.letter.attributes["data-value"], letter);
    assert.match(slots.place.textContent, /^\d+ of 400$/);
    assert.equal(marker(browser).length, 0, "core's own box is not drawn");

    await up();
    await pause(180);
    assert.equal(slots.letter.textContent, "");
    assert.equal(slots.letter.attributes["data-value"], undefined);
    assert.equal(slots.place.textContent, "");
  });

  test("takes one part and leaves the other in core's box", async () => {
    const { vpin, browser, slots, down, up } = await withSlots(["place"]);

    await down();
    await pause(360);

    assert.match(slots.place.textContent, /^\d+ of 400$/);
    const [box] = marker(browser);
    assert.equal(box.children[0].textContent, String.fromCharCode(65 + (vpin.getCurrentTableIndex() % 26)));
    assert.equal(box.children[1].textContent, "", "the place is not drawn twice");
    await up();
    await pause(180);
  });

  test("leaves a marked element alone when its capability is off", async () => {
    const { vpin, slots, down, up } = await withSlots(["letter"]);
    vpin._capabilities.core_scrub_letter = false;

    await down();
    await pause(360);

    assert.equal(slots.letter.textContent, "");
    assert.equal(slots.letter.attributes["data-value"], undefined);
    await up();
    await pause(180);
  });
});
