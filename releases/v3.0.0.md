## VPinFE Release Notes

### New in 3.0

VPinFE 3.0 is our biggest release yet. It has a new Manager, games that can hold several tables, backups, devices that find each other, and much more. If you are coming from 2.x, read Before you upgrade first.

### Highlights
- **Manager** - A new Manager: one place on this device or any other to run your library, set up your screens and controls, and keep it all backed up. Setup walks a new install through its first run.
- **Manager** - Import a library from PinballX, PinballY, PinUP Popper or a plain folder of tables, or drop files, zips and folders on the Manager and read what will happen before anything is written.
- **Core** - A game can hold several tables, each launching on its own, and every game has an id that survives renaming a folder or updating a `.vpx`, so collections keep their games.
- **Manager** - Discovery sets your library against everything on the Virtual Pinball Spreadsheet: which of your games have a newer version, what is new, what a game still lacks.
- **Manager** - Twenty-two media kinds, filled from VPinMediaDB, from your files, or by recording the table running.
- **Core** - Backups: VPinFE keeps a copy before it changes something it cannot easily undo, and System > Backups restores it.
- **Core** - Visual Pinball 10.8 and 10.9, with 10.9's table profiles, and a table that starts playing the moment it opens on Windows, Mac and Linux.
- **Manager, Core** - Devices find each other on your network: update them, restart them, send them tables, or play a library kept on another. Other devices sign in once with a code.
- **Frontend** - On a Mac the frontend uses the WebKit that comes with macOS, and the app is signed and notarized.
- **Core** - An HTTP API with a written contract, extensions, and every word on screen in a translation catalog.

### Before you upgrade
- **Update the earlier install to its latest release first, even if you plan to stay on 3.0.** If you go back, only the latest release of the earlier version knows how to put 3.0's backups back. Older releases do not look for them.
- The first start rewrites every game's `.info` and moves your collections onto game ids. Your settings are read once from `vpinfe.ini` into a new `vpinfe.json` beside it, and the ini is left where it is. The original of each `.info` is kept beside it as `<name>.info.vpinfe-<timestamp>`, and collections are backed up the same way. Expect a burst of writes on the first start and nothing after.
- To undo it, open System > Backups and press Go back, or run `--restore-info`. That puts back each game's metadata and your collections. Clean up on the same page deletes the copies once you are sure you are staying.
- **Other devices sign in once, with a code.** A browser on another device asks for a code and VPinFE shows it on this device, where whoever is there chooses Show or Ignore. Settings > Security lists the browsers signed in and ends any of them. This device never asks. A change that can run programs or cannot be undone, such as installing an update or restoring a backup, asks another device for a second Confirm code, and skips it over a VPN, behind a proxy or on HTTPS. An authenticator app set up on the same page can give both codes. Themes and extensions that are not included with VPinFE stay off until you accept them. Traffic on your network is not encrypted, so away from home connect through a VPN. Set Reachable From in Settings to This Device Only to keep other devices out altogether, at the cost of the Manager and the Remote working from other devices.
- Back up your library first and keep a copy of the earlier version's latest release to hand.

### What's New

#### The Manager
- **Manager** - A new interface, and the page that opens first. One place for the library, media, devices and settings, in grids you can sort, filter and search, with an image beside each name. Column layouts are kept as views of your own. Select a row and its panel answers for it; select several and change them together, with one Undo for the lot.
- **Manager** - Overview is the first page: the game last played, what needs you ordered by what leaving it costs, the size of the library and the latest jobs. Each check has a switch in Settings > Library > Checks. Setup asks the first-run questions as a desktop or as a cabinet, and What's New opens once after an update and again from About.
- **Manager** - A page address opens the same game with the same part of its panel showing, so a game can be bookmarked or sent to someone. Back and Forward walk the Manager's places. The Manager can be set to System, Synthwave, Dark or Light.
- **Manager** - A game's tab says each problem once, with the tables named under it, and a bulk action that fails on several items says so once with the count and the reasons.
- **Manager** - A column that answers one question about each row reads the same way on every page: a green tick is in place, a question mark is not known yet, amber is something VPinFE needs you to fix, red stops play, and grey is a choice you made or a gap that costs nothing. Filters list each state with how many rows hold it.
- **Manager** - The Remote, the page opened on a mobile device to drive VPinFE, has three tabs: Wheel to browse and launch, Games to browse the library, and Now to control the running table, including pressing the table's own buttons.
- **Manager** - Settings save as you change them, with a tag on the ones that wait for a restart. Metrics shows the processor, memory, graphics card and disks of this device, and Logs shows what VPinFE has been doing as a stream or as a digest that collapses repeats.

#### Getting a library in
- **Manager, Core** - Import a library from PinballX, PinballY, PinUP Popper or a plain folder of tables. The import shows each page of what it found, asks only what it cannot settle, ends with a summary of exactly what it will do, runs as a job and keeps a report of what needs review. Games are matched to the Virtual Pinball Spreadsheet, and several library folders can be kept at once.
- **Manager** - Drop a file, a zip or a folder on the Manager to make a game, or on a game to add to it. VPinFE works out where each file goes, asks when more than one place could fit, and writes nothing until you confirm. Long work runs as a job, so you can leave the page and read how it went in Jobs.
- **Manager** - Images, sounds and videos a device cannot play can be converted as they are dropped or all at once from Media, with the originals backed up first.
- **Frontend** - A library on a drive or share that is not connected yet is waited for, and the wheel fills when it is.

#### Games, tables and launchers
- **Core** - Every game gets an id, minted once and kept in its `.info`. It survives renaming a folder and updating a `.vpx`, which a VPS id does not. Collections hold their games by it, so an ordinary table update no longer drops a game out of its collections.
- **Core, Manager** - A game folder can hold several tables. A desktop table and a VR table, or a table and a patched variant, are peers: each launches on its own, each has its own details, rating, tags and plays, one is the game's default, and any of them can be hidden. Games lists one row per game and Tables one row per `.vpx`.
- **Manager** - A table's file can be swapped without losing the table: Replace Table File, Update and Use Instead keep its plays, rating and collections, with the old file kept in Backups and an Undo. Delete from Disk takes a table's file off the disk the same way.
- **Manager** - Launchers run beside each other, each with its own program and settings, and can be chosen for a game or a table. A game can name a launcher for files that are not a `.vpx`. Launcher settings can be given to all tables, to one game or to one table, and the Manager shows which layer a value comes from.
- **Manager** - A Generic launcher has a Files It Plays list, so a type such as `.fpt` can be played as a table by the launcher that lists it.
- **Core** - `.dif` patches apply directly, with no external tool, and VPinFE records which base and which patch produced the result, so a patched table ends Matched to its release.
- **Manager** - Collections are smart (filled by rules on letter, theme, type, manufacturer, year, rating, tags, favorite and played) or hand-picked. Tags are your own words, with rename, merge and color. Ratings take half stars.
- **Manager, Core** - Players: a list of the people who play, each with a name, initials and a picture. Say who is up and the next game counts for them, and a high score finds its player by the initials entered at the machine.

#### Media and files
- **Manager, Core** - Media has 22 kinds, including instruction cards, toppers, loading videos, launch audio, rule sheets and logos, and a game's coverage is laid out like the machine. Images and videos turn a quarter or a half turn with the original kept. Gaps fill from VPinMediaDB, from a game's backglass file, from a file of your own, or by recording the table running.
- **Manager** - Record Media can have Visual Pinball 10.9 draw each screen itself, so a recording matches how the table plays on the device. Each table is recorded for 30 seconds at the screen's own size, and What to Record picks Image or Video for each screen. A playfield is filed under the view the table plays in, and a table whose score view is switched off gets a black picture for it.
- **Manager** - Change Kind files a media file under another kind from its menu or by dragging it to another slot, with Undo, and asks once when the kind already has a file.
- **Manager** - Score View Shows chooses what a device's score view window plays: Score View, Full DMD, Real DMD or Nothing. Record Media saves a score view as Score View unless Save As under Recording says Full DMD or Real DMD.
- **Manager** - Assets lists each supporting file a table needs (backglass, settings, script, point of view, score view layout) and what is missing or left over. A table's INI, script, point of view or score view layout can be edited there, with a copy kept in Backups each time you save. A game can hold more than one ROM file.
- **Manager** - Tables that name DMD, music or PUP folders in their script get them: VPinFE reads the script, carries it on import, and adds the folders.
- **Manager** - A PinMAME Folder on Library Folders: tables that do not carry their own `pinmame/roms` read one shared folder, so ROMs, scores and settings live in one place every device playing the library can reach. Nothing is moved or copied, and when the folder cannot be reached a table says it cannot tell instead of Missing ROM.
- **Manager, Core** - Backups: VPinFE keeps a copy before it changes something it cannot easily undo, and System > Backups lists, restores or clears them. A backup of your whole setup can be taken at any time and carried to another device.
- **Manager** - A game's panel has a Pictures section and Library > Pictures lists every game's pictures, with automatic clean-up off by default.

#### Your library and VPS
- **Manager** - Match a game to the Virtual Pinball Spreadsheet from a picker, see how the match was made, and go back to the earlier one. Take a game's details from the spreadsheet, type your own over any of them, and revert a field with a click. VPinFE matches a table to its VPS release by itself when the spreadsheet names it exactly, and an unbind you make is kept.
- **Manager** - Discovery sets your library against every game and release on the spreadsheet and keeps the comparison current on its own. It opens on Home, a set of shelves that each answer a question, such as which of your games have a newer version, what is new on VPS, what a game of yours still lacks and which games you don't have. Ignore and Wanted marks keep an item off Home or on a shelf of its own.
- **Manager** - Every asset picker has an Online tab that lists what the game has and the other files listed for it, with VPinMediaDB's own files first. A file added from it is saved as that file, so Discovery can tell when a newer one is out.

#### Visual Pinball
- **Core** - Visual Pinball 10.8 and 10.9 are supported. The settings offered follow the program you run and the renderer plugins it has, and a setting the build does not have is hidden.
- **Manager** - 10.9's table profiles: Table Settings shows a table's Profile and File, and Create Profile File and Delete Profile File manage the table's own. A table's settings open in a card with Visual Pinball's own areas down the side, and show which values are defaults.
- **Manager** - After an upgrade a notice offers to move settings the program no longer reads to where it reads them now, with an Undo. A program that has not written its settings file yet offers Create Settings File.
- **Core** - A table starts playing as soon as it opens, on Windows, Mac and Linux, with no paused start and no key press. The loading screen and launch audio you choose play while it starts.
- **Manager** - Displays shows your screens laid out as they sit on the desk, and presets set them up for a cabinet or a desktop in one step. The rotation check shows a card with TOP at one edge and asks whether the playfield is turned correctly, then sets Rotation and Mounting for you.
- **Manager** - Setup asks before it changes a screen Visual Pinball already has set.

#### Devices
- **Manager, Core** - Installs find each other on your network and show their version, what they can do and what their log says. A device can be updated, restarted, powered off, or told to close the table it is playing. A cabinet can play a library kept on another device. Mobile devices running VPX Mobile can be added and sent tables.
- **Manager** - Settings > VPinFE > This Device shows the version running and the latest, with a Channel of Stable for everyday use or Beta to be offered beta builds as well.
- **Manager** - Create Support Package, on About and in the Logs menu, makes a zip to attach when you ask for help, with every line open to review before it is shared. It is made on this device and sent nowhere.

#### The frontend
- **Frontend** - Screens are placed by dragging each one onto the part of your cabinet it belongs to, including a topper.
- **Frontend** - Any key or controller button can be bound to an action, with chords and holds, and a key can take a picture of the screens during play. VPinFE reads game pads itself, so every button can be mapped, and a Manager open on another device can listen for the device's own controller while you bind one.
- **Frontend** - The wheel pages by the groups in whatever it is sorted by. The Main Menu rates the game on the wheel, chooses who is up and records media, and the Menu shows where the Manager is as an address and a QR code to scan from a mobile device.
- **Frontend** - While the wheel travels on a long hold it shows the letter, year or rating it is passing and its place in the list, and a theme can restyle it or turn it off. Everything core draws turns with a rotated playfield: menus, the quit question, the hold ring and the loading screen.
- **Frontend** - Tables in the Frontend lists each game once or every table of every game, so a second version of a machine with its own media is on the wheel. One per Game is the default.
- **Frontend** - Playfield Media offers Standard, Full Single Screen and Desktop, with Playfield Desktop and Playfield FSS Video as kinds of their own.
- **Frontend** - Videos, sound and animations stop while a table runs and pick up again when it closes.
- **Frontend** - VPinFE can ask before it quits or powers off the device. It is off by default.
- **Core** - Choose what VPinFE does at start and when the frontend quits, including running in the background.
- **Frontend** - On a Mac the frontend uses the WebKit that comes with macOS, so full screen is clean when a table starts and closes, and the Mac app is signed and notarized and updates itself from the Devices page. `[browser] engine = chromium` goes back to Chrome.

#### For everyone
- **Core** - VPinFE is localization ready. Every word it puts on screen comes from a translation catalog, so adding a language is a JSON file rather than a patch. English is the only language that ships.
- **Core** - Extensions add a feature without changing VPinFE, with a page of their own under Extensions in Settings. The Library Importer and VPinPlay are extensions, and VPinPlay is added from the Extension List.
- **Core** - An HTTP API at `/api/v1` with a written contract, and a live event stream at `/api/v1/events`. Documented in `docs/`.

### Changes you may notice
These are deliberate. `docs/compatibility-3.0.md` has the full list with the reasoning.

- **Frontend** - A folder with several `.vpx` files may launch a different one than before. VPinFE now picks the file the game's metadata describes.
- **Core** - Launches from the Remote page and the API count as plays now.
- **Core** - Settings live in `vpinfe.json`, read once from `vpinfe.ini` on the first start. A setting's older spelling keeps working, and the comments you wrote in the ini are not carried over.
- **Core** - Media resolves through a precedence chain: `(Wheel) <game file>.png` over `(Wheel) <folder>.png` over `wheel.png`, and a `.jpg` counts where the old code only looked for one exact `.png`. Media you placed manually that was silently ignored now appears.
- **Core** - Your own media is protected by hash rather than by claiming it: a file already on disk is compared against the MD5 VPinMediaDB publishes, and anything that does not match is left alone.
- **Core** - Themes, table media and logos are served from the same port as the Manager, and the separate theme server on port 8000 is gone. Another device now needs the `games:read` scope to read media and tables.
- **Core** - The command line takes `--game` to name a folder. `--table` still works.
- **Core** - A collection whose filter picked a single digit or symbol as its letter matches nothing now, because digits and symbols share the `#` group. Open it and save its filter again against `#`.
- **Core** - A library that kept `fss.png` as its playfield now lists the standard playfield as missing, because every device downloads the standard playfield into its own slot. What plays is unchanged.
- **Core** - The log is much quieter at INFO.
- **Frontend** - Page-up moves the wheel backward now, and page-down forward. If you prefer the old feel, swap the two bindings.
- **Manager** - On a beta release, the last page of Setup and of What's New offers Tell Me About New Beta Releases.

### Fixes
- **Frontend** - Tables no longer start paused on Windows, and VPinFE's screens stay up while a table runs so they are ready for your buttons when it closes.
- **Frontend** - Holding a direction no longer freezes the wheel.
- **Frontend** - Chrome no longer leaves a profile directory behind for every window on every launch.
- **Core** - A `.info` is written through a temporary file and renamed into place, so an interrupted write cannot leave a truncated one behind. One unreadable `.info` no longer stops the whole library from loading.
- **Core** - A collection from an earlier version that filters on type keeps its type.
- **Core** - A fresh or headless install no longer ends on a dead end.

### For theme and API authors
`docs/` has the details; these are the changes a theme author has to act on.
- **Themes** - The selection surface keeps the names earlier versions published: `get_tables`, `launch_table`, `TableIndexUpdate`, `vpin.tableData` and the rest. A row on the wheel is a table.
- **Themes** - Nothing changes unless you opt in. The payload is served in the shape your `manifest.json` declares as `contract`, and `min_vpinfe` says the oldest VPinFE a theme runs on. A theme that needs a newer VPinFE is refused before anything downloads.
- **Themes** - Core owns the wheel's list and cursor, and the menus run on the same one. `vpin.enableCorePaging(false)` still hands paging back to you. The paging actions are `page_previous` and `page_next`, and a contract 1 theme still receives `joypageup` and `joypagedown`.
- **Themes** - Core's files are served at `/core/`, and `/web/` still serves the same files. `vpin.themeAssetsPort` reports the HTTP port, not 8000. `vpin.endpoints.player` is now `vpin.endpoints.device`, and the window url carries `devicePort` rather than `playerPort`.
- **Themes** - Themes can declare a loading video, picture and sound, and can ask for full DMD images and videos. The wheel's `core_scrub_marker` is split into `core_scrub_letter` and `core_scrub_place`, `data-vpinfe-scrub-anchor` is now `data-vpin-scrub="anchor"`, and `#overlay-root` sits beside the upright element.
- **Themes** - New: `DesktopImagePath`, `DesktopVideoPath` and `FSSVideoPath`, and the contract 2 payload carries `expanded` when Tables in the Frontend is Every Table. A contract 1 theme keeps one row per game.
- **Core** - New: `dependencies.pinmame` gains `where` and `folder`, and `GET /locations/pinmame-folder` reports the shared PinMAME folder.
- **Core** - Breaking: `/api/v1/players` is `/api/v1/devices`, with scopes `devices:read` and `devices:write`. The endpoints that predate `/api/v1` are removed, not aliased. The WS bridge method `update_frontend_dof_for_table` is now `notify_table_selected`.
- **Core** - Breaking: the `.info` is reshaped: `VPXFile` becomes `game_files` with one entry per `.vpx`, `Medias` becomes `assets`, and the `VPinFE` section becomes `vpinfe` with snake_case keys. Ratings are 0 to 10 in Contract 2 and the HTTP API; Contract 1 stays on whole stars.
- **Extensions** - Extensions can add actions to a page's + and to a game's or table's menu, list the dependencies they need, update from their own repository, and keep media of a kind VPinFE has no slot for.

### Notes
VPinFE supports Visual Pinball 10.8 and 10.9. 10.9 is still in beta. On a Mac, the app is signed and notarized and opens without extra steps. On Windows, the system may ask to let VPinFE through the firewall the first time, so other devices can find it.

An earlier 2.x install on Windows or Linux is offered 3.0 from the app's update page once 3.0 is released. Read Before you upgrade first.
