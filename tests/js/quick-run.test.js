// Protects: (b) a theme tells a person tapping quickly through the wheel from one choosing,
// by `run` on the index message: three presses in a row, steps or pages, each closer than
// 200 ms to the last, never on attract's moves, and never on a message it did not get before.

import { test, describe } from "node:test";
import assert from "node:assert/strict";

import { loadCore, plain } from "./support/load-core.js";

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function started() {
  const { VPinFECore, browser } = loadCore({ windowName: "table" });
  browser.window.addEventListener = () => {};
  const vpin = new VPinFECore();
  const everyone = [];
  vpin.call = (method, ...args) => {
    if (method === "send_event_all_windows_incself") everyone.push(plain(args[0]));
    if (method === "get_tables") return Promise.resolve("[]");
    if (method === "get_initial_table_index") return Promise.resolve(0);
    if (method === "get_theme_contract") return Promise.resolve(2);
    return Promise.resolve(null);
  };
  vpin.init();
  await browser.WebSocket.instances.at(-1).onopen();
  vpin.isController = () => true;
  vpin.tableData = Array.from({ length: 400 }, () => ({}));
  Object.assign(vpin, { runGapMs: 100 });
  return { vpin, everyone };
}

const step = (vpin, at) => vpin.moveTo(at, { direction: "next", reason: "step" });
const page = (vpin, at) => vpin.moveTo(at, { direction: "next", reason: "page" });

describe("a quick run", () => {
  test("starts at the third step that follows the last within the window", async () => {
    const { vpin, everyone } = await started();

    step(vpin, 1); await pause(10);
    step(vpin, 2); await pause(10);
    step(vpin, 3); await pause(10);
    step(vpin, 4);

    assert.deepEqual(everyone.map((m) => m.run === true), [false, false, true, true]);
  });

  test("is not started by slower steps, and a pause ends it", async () => {
    const { vpin, everyone } = await started();

    step(vpin, 1); await pause(150);
    step(vpin, 2); await pause(150);
    step(vpin, 3); await pause(10);
    step(vpin, 4); await pause(10);
    step(vpin, 5); await pause(150);
    step(vpin, 6);

    assert.deepEqual(everyone.map((m) => m.run === true), [false, false, false, false, true, false]);
  });

  test("counts a page like a step, and steps and pages together", async () => {
    const { vpin, everyone } = await started();

    page(vpin, 10); await pause(10);
    step(vpin, 11); await pause(10);
    page(vpin, 21); await pause(150);
    page(vpin, 31); await pause(150);
    page(vpin, 41);

    assert.deepEqual(everyone.map((m) => m.run === true), [false, false, true, false, false]);
  });

  test("leaves attract's moves out", async () => {
    const { vpin, everyone } = await started();

    for (let at = 1; at <= 5; at += 1) vpin.moveTo(at, { direction: "next", source: "attract" });

    assert.ok(everyone.every((m) => !("run" in m)), "attract never reports a run");
  });
});
