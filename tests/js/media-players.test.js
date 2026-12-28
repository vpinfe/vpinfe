// Protects: (c) a player a window replaces must be released, so a run of presses cannot use
// up the card's hardware decoders.

import { test, describe } from "node:test";
import assert from "node:assert/strict";

import { newCore, fixture } from "./support/load-core.js";
import { codeFor } from "./support/browser.js";

// Four games that each have a playfield video and a picture.
const ROWS = Array.from({ length: 4 }, (_, n) => {
  const base = structuredClone(fixture("theme_payload.json").contract1[0]);
  const folder = `/library/Game ${n}`;
  base.fullPathTable = folder;
  base.TableImagePath = `${folder}/medias/table.png`;
  base.TableVideoPath = `${folder}/medias/table.mp4`;
  base.meta.VPXFile.id = `game-${n}`;
  base.tableDirName = `Game ${n}`;
  return base;
});

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** A playfield window whose players are recorded: what was made, and what was let go. */
async function playfield({ noPicture = [], mediaSettleMs = 0 } = {}) {
  const { vpin, browser } = newCore({ windowName: "playfield" });
  const listeners = {};
  browser.window.addEventListener = (type, fn) => { (listeners[type] ||= []).push(fn); };
  vpin.call = (method) => Promise.resolve(method === "get_tables" ? "[]" : null);
  vpin.init();
  await browser.WebSocket.instances.at(-1).onopen();

  const made = [];
  const makeElement = browser.document.createElement;
  browser.document.createElement = (tag) => {
    const node = makeElement(tag);
    node.released = false;
    node.pause = () => { node.paused = true; };
    node.load = () => { node.released = node.paused && !node.attributes.src; };
    node.removeAttribute = (name) => { delete node.attributes[name]; };
    if (tag === "video") made.push(node);
    return node;
  };

  const stage = { children: [], getAttribute: () => "playfield",
    replaceChildren(...kids) { this.children = kids; } };
  browser.document._queryAll["[data-vpin-media]"] = [stage];
  vpin.tableData = ROWS.map((row, n) => {
    if (!noPicture.includes(n)) return row;
    const bare = structuredClone(row);
    delete bare.TableImagePath;
    return bare;
  });
  vpin.themeAssetsPort = 8000;
  vpin.mediaPriorities = { ...vpin.mediaPriorities, playfield: "video" };
  vpin.mediaSettleMs = mediaSettleMs;

    const step = (index) => vpin.handleEvent({ type: "TableIndexUpdate", index });
  // The page's first game; the tests are about the presses after it.
  await step(0);
  made.length = 0;
  return { vpin, stage, made, step, listeners };
}

describe("a window's video players", () => {
  test("a game with a video goes straight to its video, with no picture first", async () => {
    const { stage, made, step } = await playfield();

    await step(1);

    assert.equal(made.length, 1);
    assert.equal(stage.children.length, 1);
    assert.equal(stage.children[0], made[0]);
    assert.equal(stage.children[0].tag, "video");
  });

  test("a player that is replaced is let go, not left for the garbage collector", async () => {
    const { stage, made, step } = await playfield();
    const first = stage.children[0];
    first.attributes.src = first.src;

    await step(1);

    assert.equal(made.length, 1);
    assert.equal(first.released, true, "paused, its source cleared, told to load nothing");
    assert.equal(made[0].released, false, "the one on show is still playing");
  });

  test("a run of presses leaves one player alive at a time", async () => {
    const { stage, made, step } = await playfield();
    for (const node of [stage.children[0]]) node.attributes.src = node.src;
    let most = 0;

    for (let tap = 1; tap <= 40; tap++) {
      await step(tap % ROWS.length);
      for (const node of made) if (node.attributes.src === undefined) node.attributes.src = node.src;
      const alive = [stage.children[0], ...made].filter((node, at, all) =>
        node && node.tag === "video" && !node.released && all.indexOf(node) === at).length;
      most = Math.max(most, alive);
    }

    assert.ok(made.length >= 39, "every press that changes the game makes its player");
    assert.equal(most, 1, "the one before it was let go before the next was shown");
  });

  test("a press inside a run waits for the run to pause, and the pause starts one player", async () => {
    const { stage, made, step } = await playfield({ mediaSettleMs: 40 });

    for (let tap = 1; tap <= 6; tap++) {
      await step(tap % ROWS.length);
      await pause(10);
    }
    await pause(100);

    assert.equal(made.length, 1);
    assert.equal(stage.children[0], made[0]);
  });

  test("a held key does not draw the window while the wheel scrubs", async () => {
    const { vpin, stage, step, listeners } = await playfield();
    Object.assign(vpin, { repeatDelayMs: 15, repeatStartMs: 15, repeatFloorMs: 15,
                          scrubAfterMs: 20, scrubSettleMs: 400 });
    vpin.isController = () => true;
    vpin.frontendInputEnabled = true;
    const key = (type) => Promise.all((listeners[type] || []).map((fn) =>
      fn({ key: "ArrowRight", code: codeFor("ArrowRight"), repeat: false, target: null, preventDefault() {} })));

    await step(1);
    await key("keydown");
    await pause(15);
    const shown = stage.children[0];
    await pause(120);
    const drawn = stage.children[0];
    await key("keyup");
    await pause(500);

    assert.equal(drawn, shown, "the window keeps what it had until the wheel settles");
  });
});
