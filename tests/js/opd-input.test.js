// An Open Pinball Device's buttons: the host reads the board and sends each one as its
// selector going down and up (`HostInput`), and the page does with it what it does with a
// pad button - its actions, its hold, its chords, the repeat while it is down, and a
// Manager's capture.

import { test, describe, afterEach } from "node:test";
import assert from "node:assert/strict";

import { loadCore } from "./support/load-core.js";

const stillHeld = [];
afterEach(() => {
  for (const letGo of stillHeld.splice(0)) letGo();
});

const wait = (ms) => new Promise(resolve => setTimeout(resolve, ms));

function controller({ controlling = true } = {}) {
  const { VPinFECore, browser, context } = loadCore({ windowName: "table" });
  const listeners = {};
  browser.window.addEventListener = (type, fn) => { (listeners[type] ||= []).push(fn); };
  const vpin = new VPinFECore();
  vpin.init();
  vpin.isController = () => controlling;
  vpin.frontendInputEnabled = true;
  // Contract 2 names: a contract 1 theme hears the same press under its old spelling.
  vpin.contract = 2;
  vpin._capabilities && (vpin._capabilities.core_navigation = false);
  stillHeld.push(() => (listeners.blur || []).forEach(fn => fn()));
  const seen = [];
  vpin.inputHandlers.push((action) => { seen.push(action); });
  const reported = [];
  vpin.callInternal = (method, ...args) => {
    if (method === "input_capture") reported.push(args);
    return Promise.resolve({});
  };
  const bind = (bindings) => {
    const maps = context.buildBindingMaps(bindings);
    vpin.opdMap = maps.opd;
    vpin.opdHoldMap = maps.opdHolds;
    vpin.chordBindings = maps.chords;
    vpin.chordMembers = maps.members;
  };
  const host = (token, phase) => vpin.handleEvent({ type: "HostInput", token, phase });
  const tap = async (token) => { await host(token, "down"); await host(token, "up"); };
  const key = async (type, code) => {
    const event = { key: code === "ShiftLeft" ? "Shift" : code, code, repeat: false,
                    target: null, preventDefault() {} };
    await Promise.all((listeners[type] || []).map(fn => fn(event)));
  };
  return { vpin, context, seen, reported, bind, host, tap, key };
}

function quickly(vpin) {
  vpin.repeatDelayMs = 5;
  vpin.repeatStartMs = 5;
  vpin.repeatFloorMs = 5;
  vpin.pageRepeatMs = 5;
}

describe("an Open Pinball Device's bindings", () => {
  test("are sorted by the name after opd:, holds apart", () => {
    const { context } = loadCore({ windowName: "table" });
    const maps = context.buildBindingMaps({
      previous: ["key:ShiftLeft", "opd:left_flipper"],
      back: ["opd:exit"],
      exit: ["opd:exit@hold:1500"],
      menu: ["opd:button:3"],
    });

    assert.deepEqual(JSON.parse(JSON.stringify(maps.opd)),
                     { left_flipper: ["previous"], exit: ["back"], "button:3": ["menu"] });
    assert.deepEqual(JSON.parse(JSON.stringify(maps.opdHolds)),
                     { exit: [{ action: "exit", ms: 1500 }] });
    assert.deepEqual(JSON.parse(JSON.stringify(maps.keys)), { previous: ["shiftleft"] });
  });

  test("a chord can be made of its buttons", () => {
    const { context } = loadCore({ windowName: "table" });
    assert.equal(context.downToken("opd:Left_Flipper"), "opd:left_flipper");
    const chord = context.parseChordBinding("exit", "chord(opd:left_flipper+opd:right_flipper)");
    assert.deepEqual([...chord.members], ["opd:left_flipper", "opd:right_flipper"]);
  });
});

describe("a button the host read", () => {
  test("presses what it is bound to, in the controller window only", async () => {
    const one = controller();
    one.bind({ next: ["opd:right_flipper"] });
    await one.tap("opd:right_flipper");
    assert.deepEqual(one.seen, ["next"]);

    const other = controller({ controlling: false });
    other.bind({ next: ["opd:right_flipper"] });
    await other.tap("opd:right_flipper");
    assert.deepEqual(other.seen, []);
  });

  test("walks the wheel while it is held and stops when let go", async () => {
    const { vpin, seen, bind, host } = controller();
    quickly(vpin);
    bind({ next: ["opd:right_flipper"] });

    await host("opd:right_flipper", "down");
    await wait(60);
    const whileHeld = seen.length;
    await host("opd:right_flipper", "up");
    await wait(30);

    assert.ok(whileHeld > 1, "a held flipper keeps going");
    assert.equal(seen.length, whileHeld);
  });

  test("a button with a hold is its press when let go early and its hold when kept down",
       async () => {
    const { seen, bind, host, tap } = controller();
    bind({ previous: ["opd:exit"], next: ["opd:exit@hold:20"] });

    await tap("opd:exit");
    assert.deepEqual(seen, ["previous"]);

    await host("opd:exit", "down");
    await wait(50);
    await host("opd:exit", "up");
    assert.deepEqual(seen, ["previous", "next"]);
  });

  test("two of them held together fire their chord", async () => {
    const { seen, bind, host } = controller();
    bind({ previous: ["opd:left_flipper"], next: ["opd:right_flipper"],
           page_next: ["chord(opd:left_flipper+opd:right_flipper)"] });

    await host("opd:left_flipper", "down");
    await host("opd:right_flipper", "down");
    await host("opd:right_flipper", "up");
    await host("opd:left_flipper", "up");

    assert.deepEqual(seen, ["previous", "next", "page_next"]);
  });

  test("does nothing while input is held off for a launch", async () => {
    const { vpin, seen, bind, tap } = controller();
    bind({ next: ["opd:right_flipper"] });
    vpin.frontendInputEnabled = false;

    await tap("opd:right_flipper");

    assert.deepEqual(seen, []);
  });

  test("goes to a Manager that is listening, and does nothing here", async () => {
    const { vpin, seen, reported, bind, tap } = controller();
    bind({ next: ["opd:right_flipper"] });
    await vpin.handleEvent({ type: "CaptureArm", armed: true, ttl_ms: 6000 });
    stillHeld.push(() => vpin.handleEvent({ type: "CaptureArm", armed: false }));

    await tap("opd:right_flipper");

    assert.deepEqual(reported, [["opd:right_flipper", "down"], ["opd:right_flipper", "up"]]);
    assert.deepEqual(seen, []);
  });

  test("something that is not a board's selector is ignored", async () => {
    const { seen, bind, tap } = controller();
    bind({ next: ["key:ArrowRight"] });

    await tap("key:ArrowRight");

    assert.deepEqual(seen, []);
  });
});

describe("a board that sends a key as well", () => {
  // A Pinscape with its keyboard and its Open Pinball Device both on sends Left Shift and
  // the left flipper for one press. One press, one step.
  test("the second report of one press is dropped, whichever came first", async () => {
    const keyFirst = controller();
    keyFirst.bind({ previous: ["opd:left_flipper"] });
    await keyFirst.key("keydown", "ShiftLeft");
    await keyFirst.host("opd:left_flipper", "down");
    await keyFirst.key("keyup", "ShiftLeft");
    await keyFirst.host("opd:left_flipper", "up");
    assert.deepEqual(keyFirst.seen, ["previous"]);

    const boardFirst = controller();
    boardFirst.bind({ previous: ["opd:left_flipper"] });
    await boardFirst.host("opd:left_flipper", "down");
    await boardFirst.key("keydown", "ShiftLeft");
    await boardFirst.host("opd:left_flipper", "up");
    await boardFirst.key("keyup", "ShiftLeft");
    assert.deepEqual(boardFirst.seen, ["previous"]);
  });

  test("two presses far enough apart are two", async () => {
    const { seen, bind, key, tap } = controller();
    bind({ previous: ["opd:left_flipper"] });

    await key("keydown", "ShiftLeft");
    await key("keyup", "ShiftLeft");
    await wait(200);
    await tap("opd:left_flipper");

    assert.deepEqual(seen, ["previous", "previous"]);
  });
});
