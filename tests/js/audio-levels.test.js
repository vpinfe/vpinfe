// Protects: (b) a theme is told how loud each kind of its sound may be, and the audio core
// plays for it follows the person's levels and mute.

import { test, describe } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import vm from "node:vm";

import { loadCore, plain, REPO_ROOT } from "./support/load-core.js";

const THEME_PAGE = "/themes/My%20Theme/index_table.html";

async function window_({ levels = { media: 0.5, theme: 0.25 } } = {}) {
  const { VPinFECore, browser } = loadCore({ windowName: "table", pathname: THEME_PAGE });
  const vpin = new VPinFECore();
  const set = { levels };
  vpin.callInternal = async (method) => {
    if (method !== "get_audio_levels") return undefined;
    if (!set.levels) throw new Error("Method not allowed");
    return set.levels;
  };
  vpin.enabled = (name) => name === "core_audio";
  vpin.isController = () => true;
  vpin.getAudioURL = () => "http://127.0.0.1:8000/tables/Game/medias/audio.mp3";
  vpin._audioFadeDuration = 0;
  const started = [];
  vpin._audio = {
    paused: true, volume: 0, loop: true,
    pause() { this.paused = true; },
    play() { this.paused = false; started.push(this.src); return Promise.resolve(); },
  };
  const change = async (to) => {
    set.levels = to;
    await vpin.handleEvent({ type: "AudioLevelsChanged" });
  };
  await change(levels);
  const play = async (url) => {
    vpin.playTableAudio(url);
    await Promise.resolve();
  };
  return { vpin, browser, started, change, play, set };
}

const levelsOf = (vpin) => [undefined, "music", "navigation", "animation", "unheard-of"]
  .map((kind) => vpin.themeAudioLevel(kind));

describe("the levels a theme reads", () => {
  test("every kind, no kind and an unknown kind follow the theme level", async () => {
    const { vpin } = await window_();

    assert.deepEqual(plain(levelsOf(vpin)), [0.25, 0.25, 0.25, 0.25, 0.25]);
    assert.equal(vpin.mediaAudioLevel(), 0.5);
  });

  test("both are 0 while muted", async () => {
    const { vpin } = await window_();
    vpin.setAudioMuted(true);

    assert.deepEqual(plain(levelsOf(vpin)), [0, 0, 0, 0, 0]);
    assert.equal(vpin.mediaAudioLevel(), 0);
  });

  test("a backend that cannot answer gives 1", async () => {
    const { vpin } = await window_({ levels: null });

    assert.equal(vpin.themeAudioLevel("music"), 1);
    assert.equal(vpin.mediaAudioLevel(), 1);
  });

  test("a re-read that fails keeps the levels held and the volume playing", async () => {
    const { vpin, change, play } = await window_({ levels: { media: 0.2, theme: 0.2 } });
    await play(0);

    await change(null);

    assert.equal(vpin.mediaAudioLevel(), 0.2);
    assert.equal(vpin.themeAudioLevel("music"), 0.2);
    assert.equal(vpin._audio.volume, 0.8 * 0.2);
  });

  test("the answer asked for last wins", async () => {
    const { vpin } = await window_();
    const answers = [];
    vpin.callInternal = () => new Promise((resolve) => answers.push(resolve));

    const first = vpin.handleEvent({ type: "AudioLevelsChanged" });
    const second = vpin.handleEvent({ type: "AudioLevelsChanged" });
    answers[1]({ media: 0.9, theme: 0.9 });
    answers[0]({ media: 0.1, theme: 0.1 });
    await Promise.all([first, second]);

    assert.equal(vpin.mediaAudioLevel(), 0.9);
  });
});

describe("the audio core plays", () => {
  test("a game's audio plays at the media level under the ceiling", async () => {
    const { vpin, play } = await window_();
    await play(0);

    assert.equal(vpin._audio.volume, 0.8 * 0.5);
  });

  for (const url of [
    "music/track.mp3",
    "/themes/My Theme/music/track.mp3",
    "http://127.0.0.1:8000/themes/My%20Theme/track.mp3",
  ]) {
    test(`${url} is the theme's own and follows the theme level`, async () => {
      const { vpin, play } = await window_();
      await play(url);

      assert.equal(vpin._audio.volume, 0.8 * 0.25);
    });
  }

  test("another theme's folder is not this theme's", async () => {
    const { vpin, play } = await window_();
    await play("/themes/Other/track.mp3");

    assert.equal(vpin._audio.volume, 0.8 * 0.5);
  });

  test("a change moves a playing track without restarting it, down to silence and back", async () => {
    const { vpin, started, change, play } = await window_();
    await play(0);

    await change({ media: 0, theme: 1 });
    assert.equal(vpin._audio.volume, 0);
    assert.equal(vpin._audio.paused, false);

    await change({ media: 1, theme: 1 });
    assert.equal(vpin._audio.volume, 0.8);
    assert.equal(started.length, 1);
  });

  test("a change leaves a fade to a stop running", async () => {
    const { vpin, change, play } = await window_();
    await play(0);
    vpin._audioFadeDuration = 40;
    vpin.stopTableAudio();

    await change({ media: 1, theme: 1 });
    await new Promise((resolve) => setTimeout(resolve, 120));

    assert.equal(vpin._audio.paused, true);
  });

  test("a resume that takes over a fade to a stop still follows a change", async () => {
    const { vpin, browser, change, play } = await window_();
    vpin.init();
    await play(0);
    vpin._audioFadeDuration = 40;
    vpin.stopTableAudio();

    browser.window.__vpinCoreResumeAudio();
    await new Promise((resolve) => setTimeout(resolve, 120));
    await change({ media: 1, theme: 1 });

    assert.equal(vpin._audio.volume, 0.8);
  });

  test("a change during a hold starts nothing", async () => {
    const { vpin, started, change } = await window_();
    vpin.holdTableAudio("intro");

    await change({ media: 1, theme: 1 });

    assert.deepEqual(started, []);
    assert.equal(vpin._audio.paused, true);
  });

  test("launch audio follows the media level, and unmuting brings it back", async () => {
    const { vpin, change } = await window_();
    const sound = { muted: true, volume: 0.5, pause() {} };
    vpin._launchAudio = sound;

    await change({ media: 0.3, theme: 1 });
    vpin.setAudioMuted(false);

    assert.equal(sound.volume, 0.3);
    assert.equal(sound.muted, false);
  });
});

describe("a theme's handler", () => {
  test("reads the new level after a level change and after a mute change", async () => {
    const { vpin, change } = await window_();
    const heard = [];
    vpin.registerEventHandler("AudioLevelsChanged",
      (message) => heard.push([message.type, vpin.themeAudioLevel("navigation")]));

    await change({ media: 1, theme: 0.75 });
    await vpin.handleEvent({ type: "AudioMuteChanged", muted: true });
    await vpin.handleEvent({ type: "AudioMuteChanged", muted: false });

    assert.deepEqual(heard, [
      ["AudioLevelsChanged", 0.75], ["AudioLevelsChanged", 0], ["AudioLevelsChanged", 0.75],
    ]);
  });
});

describe("after a reconnect", () => {
  async function connected(first = {}) {
    const { VPinFECore, browser } = loadCore({ windowName: "table", pathname: THEME_PAGE });
    const vpin = new VPinFECore();
    const bridge = { get_audio_levels: { media: 1, theme: 1 }, get_audio_muted: false,
                     get_tables: "[]", get_theme_config: {}, ...first };
    vpin.call = vpin.callInternal = async (method) => bridge[method];
    const heard = [];
    vpin.registerEventHandler("AudioLevelsChanged",
      () => heard.push([vpin.themeAudioLevel("music"), vpin.mediaAudioLevel()]));
    vpin.init();
    const connect = () => browser.WebSocket.instances.at(-1).onopen();
    await connect();
    return { bridge, heard, connect };
  }

  test("a handler hears a level or a mute that changed, once, and nothing else", async () => {
    const { bridge, heard, connect } = await connected();
    await connect();
    assert.deepEqual(heard, []);

    bridge.get_audio_levels = { media: 0.5, theme: 0.25 };
    await connect();
    bridge.get_audio_muted = true;
    await connect();

    assert.deepEqual(heard, [[0.25, 0.5], [0, 0]]);
  });

  test("the first connect runs no handler", async () => {
    const { heard } = await connected({ get_audio_levels: { media: 0.5, theme: 0.25 },
                                        get_audio_muted: true });

    assert.deepEqual(heard, []);
  });
});

describe("the intro video", () => {
  const PAGE = path.join(REPO_ROOT, "frontend", "static", "splash.html");
  const HTML = readFileSync(PAGE, "utf8");
  const SCRIPT = [...HTML.matchAll(/<script>([\s\S]*?)<\/script>/g)]
    .map((match) => match[1]).join("\n");

  async function splashMuted(answer) {
    const { VPinFECore, context, browser } = loadCore({ windowName: "table" });
    const element = () => ({
      style: {}, muted: true, classList: { add() {}, remove() {} },
      load() {}, async play() {}, addEventListener() {},
    });
    const video = element();
    Object.assign(browser.document._byId, {
      "splash-root": element(), splash: video,
      "splash-source": element(), "splash-image": element(),
    });
    VPinFECore.prototype.call = async (method) => {
      if (method === "get_audio_muted") return answer();
      if (method === "get_theme_windows") return ["table"];
      if (method === "get_tables") return "[]";
      return method === "get_splashscreen_enabled" ? "true" : undefined;
    };

    vm.runInContext(SCRIPT, context, { filename: PAGE });
    await browser.WebSocket.instances.at(-1).onopen();
    await new Promise((resolve) => setTimeout(resolve, 10));
    return video.muted;
  }

  test("is muted until the page knows", () => {
    assert.match(HTML, /<video id="splash"[^>]*\smuted[\s>]/);
  });

  test("stays muted while the frontend is", async () => {
    assert.equal(await splashMuted(() => true), true);
  });

  test("plays with sound when it is not", async () => {
    assert.equal(await splashMuted(() => false), false);
  });

  test("plays with sound when the question fails", async () => {
    assert.equal(await splashMuted(() => { throw new Error("Method not allowed"); }), false);
  });
});
