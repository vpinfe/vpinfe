// Protects: (c) the browser check asked for a WebGPU adapter, which resets the graphics
// process on some systems and loses every WebGL canvas the theme holds.

import { test } from "node:test";
import assert from "node:assert/strict";

import { loadCore } from "./support/load-core.js";

function probe(gpu) {
  const { context } = loadCore();
  context.navigator.gpu = gpu;
  if (!context.performance) context.performance = { now: () => 0 };
  context.window.screen = { width: 1920, height: 1080 };
  return context.probeFeatures();
}

test("the browser check never asks WebGPU for an adapter", async () => {
  let asked = 0;
  const found = await probe({ requestAdapter: async () => { asked += 1; return {}; } });
  assert.equal(asked, 0);
  assert.equal(found.webgpu, null, "a browser that offers WebGPU is not tested");
});

test("a browser without WebGPU says so", async () => {
  const found = await probe(undefined);
  assert.equal(found.webgpu, false);
});
