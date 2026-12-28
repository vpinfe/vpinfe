// Protects: (d) a theme's intro is not played over by the game's own audio, and a theme that never asks hears the audio as before.

import { test, describe } from "node:test";
import assert from "node:assert/strict";

import { loadCore } from "./support/load-core.js";

function window_() {
  const { VPinFECore } = loadCore({ windowName: "table" });
  const vpin = new VPinFECore();
  vpin.init();
  vpin.enabled = () => true;
  vpin.isController = () => true;
  vpin.getAudioURL = (i) => `game-${i}.mp3`;
  vpin._currentTableIndex = 2;
  const started = [];
  vpin._audio = {
    paused: true, volume: 0, loop: true,
    pause() { this.paused = true; },
    play() { this.paused = false; started.push(this.src); return Promise.resolve(); },
  };
  return { vpin, started };
}

describe("the game's audio under a theme's own sound", () => {
  test("a theme that holds it hears nothing until it lets go, then the selected game plays", () => {
    const { vpin, started } = window_();
    vpin.holdTableAudio("intro");
    vpin.playTableAudio(1);
    vpin.playTableAudio(2);
    assert.deepEqual(started, []);

    vpin._currentTableIndex = 5;
    vpin.releaseTableAudio("intro");
    assert.deepEqual(started, ["game-5.mp3"]);
  });

  test("it plays again only when every reason has let go", () => {
    const { vpin, started } = window_();
    vpin.holdTableAudio("intro");
    vpin.holdTableAudio("picker");
    vpin.releaseTableAudio("intro");
    assert.deepEqual(started, []);
    vpin.releaseTableAudio("picker");
    assert.deepEqual(started, ["game-2.mp3"]);
  });

  test("holding it stops what is already playing", () => {
    const { vpin } = window_();
    vpin.playTableAudio(2);
    assert.equal(vpin._audio.paused, false);
    vpin.holdTableAudio("intro");
    assert.equal(vpin._audio.paused, true);
  });

  test("a theme that never holds it hears the audio as before", () => {
    const { vpin, started } = window_();
    vpin.playTableAudio(3);
    assert.deepEqual(started, ["game-3.mp3"]);
  });
});
