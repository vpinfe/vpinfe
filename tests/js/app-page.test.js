// The page a window opens on Linux before it goes to the theme, run from its own script.

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import vm from "node:vm";

import { loadCore, REPO_ROOT } from "./support/load-core.js";

const SOURCE = readFileSync(path.join(REPO_ROOT, "frontend", "theme_routes.py"), "utf8");
// The page is a Python f-string, which writes a brace as two.
const SCRIPT = SOURCE.match(/<script>\s*\n([\s\S]*?)<\/script>/)[1]
  .replaceAll("{{", "{").replaceAll("}}", "}");

test("a remembered game does not hold the page back", async () => {
  const { VPinFECore, context, browser } = loadCore({ windowName: "playfield" });
  const games = [{ id: "a", tables: [{ id: "a1" }] }, { id: "b", tables: [{ id: "b1" }] }];
  const bridge = {
    get_theme_contract: 2, get_theme_windows: ["playfield", "backglass", "scoreview"],
    get_splashscreen_enabled: "false", get_theme_index_page: "/themes/x/index_playfield.html",
    get_initial_table_index: 1, get_theme_assets_port: 8001,
    get_tables: JSON.stringify(games), get_theme_config: {}, get_monitors: [],
  };
  VPinFECore.prototype.call = (method) => Promise.resolve(bridge[method]);
  let opened = "";
  const arrived = new Promise((resolve) => {
    context.window.location.replace = (url) => { opened = url; resolve(true); };
  });

  vm.runInContext(SCRIPT, context, { filename: "app page" });
  browser.WebSocket.instances.at(-1).onopen();
  const inTime = await Promise.race([
    arrived, new Promise((resolve) => setTimeout(() => resolve(false), 1000))]);

  assert.ok(inTime, "still waiting after a second");
  assert.ok(opened.startsWith("/themes/x/index_playfield.html"), opened);
});
