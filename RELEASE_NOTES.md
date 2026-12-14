## VPinFE Release Notes

### New in beta.6

#### Highlights
- **Manager** - Visual Pinball 10.9 table profiles: Table Settings shows a table's Profile and File, and Create Profile File and Delete Profile File manage the table's own.
- **Manager** - Keep, download or delete a game's pictures, and have old ones cleared out for you.
- **Manager** - Tables that name DMD, music or PUP folders in their script get them: VPinFE reads the script, carries it on import, and adds the folders. (#134)
- **Frontend** - On a Mac, full screen is clean when a table starts and closes: the frontend now uses the WebKit that comes with macOS. (#138)
- **Core** - Choose what VPinFE does at start and when the frontend quits, including running in the background. (#139)

#### New
- **Manager** - Record Media can have Visual Pinball 10.9 draw each screen itself, so a recording matches how the table plays on the device. Pick it with Record With in Settings > Hardware > Recording or in the Record Media dialog; Screen Recording stays the default.
- **Core** - VPinFE reads game pads itself, so every button after the standard 17 (Share, Capture and the rest) can be mapped, and the Manager hears pads with no frontend window open. (#138)
- **Core** - On a Mac, `[browser] engine = chromium` goes back to Chrome.
- **Manager** - A game's panel has a Pictures section, and Library > Pictures lists every game's pictures.
- **Manager** - Settings > Library > Automatic can delete pictures after a month to a year, and keep the last few per game. Both are off.
- **Manager** - The Overview says "N pictures from this play" and opens that game's Pictures.
- **Manager** - Add a DMD folder to a table from its panel.
- **Manager** - Jobs shows what each job ran on and what it did to each thing. Pick a job to see its panel: how it went, what failed and why, what needs you, and where to open each game, table or device. Needs You is a new outcome, and a job waiting on you counts on the badge.
- **Core** - A job and an extension's job can say what it ran on and what it did to each thing (`add_target` and `add_item`), and the jobs API carries it.
- **Manager** - A command can ask whether a table has a tag: `{tag:Name}` becomes yes or no, whatever the case, so a script can check it.
- **Manager** - A table bundle's PinMAME data files are placed where PinMAME reads them, and replacing one keeps a copy in Backups.
- **Manager** - An import's report lists the DMD and music folders it could not settle under Needs Review.

#### Improved
- **Manager** - Every table has its own rating and tags, whether its game has one table or several, and adding or removing a table moves nothing. A table you have not rated shows the game's rating, and the game's tags show beside the table's own.
- **Manager** - A PUP pack or music added as a folder keeps its folder, so it plays.
- **Manager** - New score view pictures and videos are named (ScoreView), as Visual Pinball's own frontend names that screen. Files named (DMD) still show.
- **Manager** - Record Media files the playfield by the view Visual Pinball plays the table in (Cabinet, Desktop or Full Single Screen), can record the Full Single Screen video as well as its picture, and saves a black picture as the score view of a table whose score view is switched off.
- **Manager** - Rebuilding metadata skips a table whose .info can't be saved, carries on, and lists it at the end. (#142)
- **Manager** - Send with Settings gives a mobile device on Visual Pinball 10.9 or later its settings files as they are, and its Profile Name picks the one it reads; older devices still get the mobile copy in place of theirs. The device's page shows its Visual Pinball version and Profile Name. (#144)
- **Extensions** - Library Importer 1.1.0 imports the DMD, music and PUP folders a table's script names. (#134)
- **Core** - On Windows and Linux, starting VPinFE again opens the running copy instead of a second one.
- **Manager** - The Input page warns, live, when Take Picture is bound to a key the table also pauses on, and its Live Input line no longer moves the page.

#### Fixed
- **Core** - Mac: Take Picture works with two screens, and a picture is kept even if the table closes during the grab.
- **Manager** - New pictures appear in Library > Pictures and a game's Pictures section without a page refresh.
- **Core** - A 2.x library's release ids move onto their tables, so media downloads for them. (#141)
- **Extensions** - VPinPlay 1.0.1 sends a table's release id again, where 1.0.0 sent it empty and cleared the stored one. It needs beta.6. (#143)
- **Manager** - A launcher whose Settings File is a folder is refused with a message, and Create Settings File repairs it.
- **Core** - VPinFE follows screens being docked and undocked, on every system, with no restart.
- **Core** - The playfield always opens: if its screen is gone, it opens on the main one.
- **Core** - Linux: Record Media works when VPinFE starts beside Hyprland, as on VPinOS.
- **Core** - With no Chrome installed, first run Setup says so and keeps running. (#140)
- **Core** - The debug log no longer fills with "No value for" lines. (#147)
- **Core** - Windows: a file on another drive is refused cleanly instead of failing the request.
- **Core** - A new install no longer answers every API request with an error.

#### For theme and API authors
- **Extensions** - A game's description carries `discovered_vps_id`, and list columns can use the key `vps_base`.
- **Extensions** - `ctx.games.script_reads_of` answers a table's ROM, names and folders from its script alone.
- **Core** - The table API's `flexdmd.declared` lists the DMD names a script gives.
- **Core** - New API for a game's pictures, `GET /pictures`, `POST /pictures/archive` and `/pictures/delete`.
- **Core** - New `GET /api/v1/devices/{id}/vpx` returns a mobile device's version and Profile Name, and the send plan reports how the device's profile compares to yours.
- **Core** - New `POST /api/v1/launchers/{id}/config/profile-file` and `.../profile-file/delete`.

### New in beta.5

#### Highlights
- **Core** - A table starts playing as soon as it opens, on Windows, Mac and Linux, with no paused start and no key press from you. Experimental Table Focus is gone, because it is always on now. (#103)
- **Core** - Windows: the Loading Screen and Launch Audio you choose play while a table starts, as they already do on Mac and Linux. (#103)
- **Core** - Windows: VPinFE's screens stay up while a table runs, so they are still there, and ready for your buttons, the moment the table closes. (#107)
- **Core** - Mac: a table that still starts paused is un-paused by VPinFE, with no key press from you. (#103)

#### Improved
- **Core** - Mac: Visual Pinball's windows are set to full screen when you set up Visual Pinball, and a choice you already made is left alone. (#114)
- **Core** - GNOME: when the add-on that hands the table the keyboard isn't working, the Overview says so and offers the fix. (#103)
- **Manager** - Displays shows launchers that use other screens than VPinFE as one notice, "Visual Pinball is using other screens", with one Match VPinFE button for all of them.
- **Manager** - Reloading a launcher's page keeps you on the section you were in, and Set on the Launcher's Page opens the right section. (#121)

#### Fixed
- **Manager** - Choosing a Loading Screen or Launch Audio saves again, instead of saying Could not save that. (#110)
- **Manager** - A Generic launcher, for an app with no settings file, can be added again. (#127)
- **Frontend** - A notice no longer stays on your screens after a table closes. They say "VPinFE is quitting" or "This device is rebooting" only when that is happening. (#113)
- **Core** - The Pinball Primer tutorial opens again for a table that came from a 2.x library. (#109)
- **Core** - Linux x64: the DOF library loads again on systems with an older glibc, down to 2.38. (#111)

### New in beta.4

#### Highlights
- **Core** - VPinFE for Mac is signed and notarized, so it opens without the Open Anyway steps.
- **Core** - The Mac app updates itself from the Devices page, as Windows and Linux already did, and says why when it can't.
- **Core** - Experimental Table Focus hands a starting table the keyboard, so it doesn't start paused. Off by default. (#103)
- **Core** - Visual Pinball 10.9 is supported: VPinFE reads the version of the launcher you set up and edits its settings in that version's own folder, so a 10.9 launcher and a 10.8 one each keep their own.
- **Frontend** - Choose what plays while a table starts: its own loading video, its loading picture, its playfield picture, the theme's, or a spinner. (#105)
- **Extensions** - Extensions have their own page of official extensions, can add actions to a page's + and to a game's or table's menu, can list the dependencies they need, and update from their own repository.

#### New
- **Frontend** - Videos, sound and animations stop while a table runs, and pick up again when it closes.
- **Core** - Experimental Table Focus works on Windows, macOS, Linux and, through a small add-on, GNOME. (#103, #107)
- **Extensions** - System > Extensions lists the official extensions, and asks before an unofficial one is turned on.
- **Extensions** - An extension can add an action to the + of a page and to a game's or table's menu, and show Links and Help in its panel.
- **Extensions** - An extension can keep media of a kind VPinFE has no slot for.
- **Extensions** - An extension is updated from its own repository, including one you added by hand.
- **Extensions** - An extension can list the dependencies it needs. VPinFE shows them before you turn it on and fetches them with Get Its Dependencies, then starts it without a restart.
- **Manager** - Set a Visual Pinball table's buttons with a controller as well as a keyboard: press the button on the controller and it is saved as you press.
- **Manager** - Import a Library appears in the + of Games and Tables.

#### Improved
- **Manager** - Replace is offered beside Add on a table's panel when the file is the game's shared one.
- **Manager** - The Overview says when Visual Pinball logging is off, and Turn On Logging fixes it.
- **Manager** - Rows alternate in the folder chooser.
- **Manager** - Import a Library asks for a folder only where the source uses one, and calls it Importing From.
- **Manager** - Importing from PinUp Popper reads Popper's own media folders and keeps media VPinFE has no slot for. (#104)
- **Core** - Tables start full screen on a Mac, so the Dock and menu bar stay hidden.
- **Core** - Signed Mac downloads are named like the unsigned ones.
- **Extensions** - Only the Library Importer comes with VPinFE; VPinPlay is added from the Extension List.

#### Fixed
- **Core** - Windows: a table that starts paused is brought to the front and starts playing, with no key press sent, and the screen grab is chosen once at startup.
- **Core** - Windows: Get FFmpeg unpacks the pinned build.
- **Core** - Windows: Visual Pinball makes a launcher's settings file in under a second, and its version box no longer shows.
- **Frontend** - Take Picture and Back keep working from the Remote and the API while a table is running. (#102)
- **Core** - Windows: VPinFE picks the PinMAME library that matches its own 32 or 64 bit, stops retrying one that won't load, and no command window opens.
- **Core** - VPinFE starts when another run still holds its log.
- **Core** - A Windows launcher's Visual Pinball version is read without PowerShell.
- **Core** - Chromium no longer asks macOS for notification permission.

#### Removed
- **Extensions** - VPinPlay no longer comes with VPinFE. If you had it on a beta, add it again from the Extension List under System > Extensions, and your VPinPlay settings are still there.

#### For theme and API authors
- **Core** - Themes gain a Loading Screen capability, and can name their own loading video, picture and sound in `config.json`.
- **Core** - Themes pause their own drawing loops while a game runs; the theme guide has a section.
- **Core** - `PUT /api/v1/launchers/mappings/{table_id}` answers 404 for an id that is not a table's own, where it used to store it and answer 200.

#### For extension authors
- **Extensions** - New: actions in the + of a page and in a game's or table's menu, Links in a panel, and media of a kind VPinFE has no slot for.

### New in beta.3

#### New
- **Frontend** - Full builds now play H.264 video and AAC audio, so more of your media plays without converting it.
- **Core** - Each game's `.info` now follows the latest Visual Pinball's FileLayout.md, changed once on first start.
- **Manager** - Rate tables in half stars: click the last lit star again to flip between half and whole. Collection rules take half stars too.
- **Manager** - A game with several tables can keep each table's own details, rating, tags and plays.
- **Manager** - Choose whose play counts the wheel and sorting use: the game's, the table's or Visual Pinball's own.
- **Manager** - Presets set up your screens for Cabinet or Desktop in one step, with Undo.
- **Manager** - Displays shows your screens laid out as they sit on your desk, and you can drag each part onto the screen you want.
- **Manager** - A table's settings open in a card with Visual Pinball's own areas down the side, and show which values are defaults.
- **Manager** - Choose a Visual Pinball launcher's settings file when you add or copy it. A launcher copied to another device takes its file along.
- **Manager** - Setup has Visual Pinball write its own settings file, so every setting has its label and choices.
- **Manager** - Visual Pinball launchers take Arguments, and show the command that starts a table.
- **Manager** - Add on Games, Tables, Media and Assets, from this device or the VPinFE device.
- **Manager** - Match to VPS… walks through several tables or files at once, and a ROM zip named exactly as its VPS ROM matches on its own.
- **Manager** - Discovery shows when a game you have has an update, and lets you skip it or ignore updates for a table.
- **Manager** - Read a game's rule sheet or readme in its card, and edit a text one in place.
- **Manager** - A `.B2SPro` backglass counts as a backglass, travels with its table and shows in Assets.
- **Manager** - Full DMD pictures and videos are kept and listed, and come in with the PinballX and Popper imports.
- **Manager** - Choose Visual Pinball's names for new flyers and instruction cards in Settings > Library > Media.
- **Manager** - Dropping a `.info` on a game asks how to merge it, and keeps a backup.
- **Frontend** - Holding the wheel is smoother: the other screens catch up when you let go.

#### Improved
- **Manager** - Menus group their actions, with Delete from Disk last in red.
- **Manager** - The Collections menu on Games and Tables puts a check beside each collection that holds your selection. Press a check to take it out again, with Undo.
- **Manager** - A file's Source is a row in its Details on Assets and Media, so you can see whether you added it or it came from somewhere else.
- **Manager** - Themes and extensions are Trusted instead of Accepted, and Trust All covers several themes at once.
- **Manager** - Assets and Media keep their place when you pick a file.
- **Manager** - File dialogs open on the game's own folder.
- **Manager** - A device that is asleep or closed shows grey, not red.
- **Manager** - Setup isn't finished is an amber notice on every page.
- **Manager** - The System badge counts a problem once.
- **Manager** - Importing works beside your library, and an import with no room is refused before it starts.
- **Manager** - Hash and Checksum values have a Copy button.
- **Manager** - A rating given in the grid shows at once in the open panel, and Rate games has an Apply button.
- **Manager** - Dialogs line up: one margin, a rule under the title and above the buttons, and the same sizes everywhere. Match to VPS… shows what the game is matched to above the search.
- **Manager** - Smaller touches: Show Updates replaces Show Update Count, help text is shorter, panels share one content width, and the Visual Pinball Input page says keys only.

#### Fixed
- **Frontend** - Rapid wheel taps no longer leave the cards waiting on pictures.
- **Frontend** - A held page button repeats at a pace you can read.
- **Frontend** - On a Mac, starting the frontend no longer stops on a keychain dialog.
- **Manager** - A web page in a game's folder can no longer run as the Manager.
- **Manager** - Upgrading replaces the retired VPinFE Theme List address.
- **Manager** - A rule sheet that is a picture is shown, not linked.
- **Manager** - Files named Full DMD no longer land in the DMD slot.

#### Removed
- **Manager** - Move to Game for a Table INI.
- **Manager** - Add a Setting and Commonly Set per Table. All Settings holds every setting the table can have.

#### For theme and API authors
- **Core** - Ratings are 0 to 10 in Contract 2 and the HTTP API. Contract 1 stays on whole stars, 0 to 5.
- **Core** - A game's `.info` is schema 3, and a table can have its own. The API's `user` fields follow the Plays setting.
- **Core** - Extensions gain `table.picture_taken` and `input.action`, which needs the See Actions permission.
- **Core** - Themes gain `fullDMDImagePath` and `fullDMDVideoPath`.
- **Core** - Themes can set `vpin.mediaSettleMs` and `vpin.pageRepeatMs`, and a long hold ends with one `TableIndexUpdate` with reason `settle`.
- **Core** - New: `POST /api/v1/launchers/{id}/settings-file/received`, `PUT /uploads/{id}/file`, and `set_aside` on `GET /discovery/updates`.

### New in beta.2

#### New
- **Manager** - The Remote, the page you open on a mobile device to drive VPinFE, is redone with three tabs: Wheel to browse and launch, Games to browse the library, Now to control the running table. It can be installed as an app.
- **Manager** - Table Controls: from the Remote, press the running table's own buttons (Start, flippers, Launch Ball, coin door, service keys, Pause).
- **Manager** - Drop files, an archive or a folder onto the library. VPinFE works out where each file goes, asks you when more than one could fit, and writes nothing until you confirm.
- **Manager** - Convert pictures, sounds and videos a device cannot play, as you drop them or all at once from the Media view. Originals are backed up first.
- **Manager** - Support Package: one button gathers system details, screen details and logs, with private details removed, to attach to a bug report.
- **Manager** - The asset picker has an Online tab to find media for a game on VPS and VPinMediaDB.
- **Manager** - The browser's Back and Forward buttons now move between Manager pages, dialogs and setup steps.
- **Manager** - The frontend Menu shows the Manager's address and a QR code, to open it from a mobile device.
- **Manager** - A game's Assets lists a section for each kind of file the library collects, with Add in its heading and a row for each file, so a game can hold several of any kind. ROM files and PUP packs are a row each, with Add, Replace and Remove, and a pack's folder can be removed. A file's card says whether it belongs to the game or to a table, shows the VPS release it is matched to, and can be matched from there.
- **Manager** - The rotation check shows a test card and asks "Is the Playfield Rotated Correctly?" Looks Right then reopens the open windows, so the turn takes effect at once.
- **Manager** - Create Settings File: makes the settings file a Visual Pinball install is missing.
- **Manager** - Setup asks before it changes a screen Visual Pinball already has set. The question comes once, after you confirm the Visual Pinball program, as one dialog, "Change Visual Pinball's screens?", with Leave as Is and Match VPinFE. Screens it leaves unset are filled in without asking, and the Screens step itself shows only VPinFE's screens.
- **Manager** - Setup and What's New offer to tell you about new beta releases.
- **Manager** - Discovery shows maker and year on suggestions, and lists a mod under the table it modifies.
- **Manager** - The Record panel says which screens are asleep and checks again on its own, and can record a table's Full Single Screen view as a picture (ticked off until you tick it, since it launches the table a second time).
- **Frontend** - Show Numbers windows now open in the right place on Sway and Hyprland.

#### Improved
- **Manager** - A table is named by the release it is matched to. A game's default table is chosen from a short list with Automatic first.
- **Manager** - Plainer words: VPS release, Matched and Skip, where it said tied and Leave Out.
- **Manager** - Each problem is said once on the Game tab, and a failure across many games once.
- **Manager** - Won't play counts only the devices that play your library.
- **Manager** - The authenticator is optional on update and is no longer offered on first launch.
- **Manager** - The Input page and Setup explain how mapping works. The Controls step keeps that explanation open, cut to two sentences, and the switch for mapping a device's buttons from another device has a closed "What does this do?" under it. It says the device redirects its buttons, pauses while a table plays, and turns itself off after 2 minutes without a press.
- **Manager** - Setup's playfield screen step lists where each size came from: Your screen reports, Already set in Visual Pinball, I measured it, or Leave Visual Pinball's own size. The one Visual Pinball already holds is picked on arrival, so Next changes nothing. Each question has a picture, and the step says where to change the answers later.
- **Manager** - The playfield screen's slope is called Screen Angle in Setup and on Visual Pinball's Displays page, with Inclination in Visual Pinball as its tooltip. An angle you have not measured shows Not measured, with a hint to use a level app on the screen.
- **Manager** - Setup's card is wider and taller on every step, so steps no longer feel cramped.
- **Frontend** - The main menu's address and QR code section is clearer: the headings read Manager, Remote Control and Join as Player, the Manager addresses show their http:// or https:// start, and the text and QR codes are larger.
- **Manager** - A media file has a panel with an Edit row, and the other files of a kind, which take over if the one above is removed, each get a panel of their own.
- **Manager** - The media card is tidier: no name row, Path cut from the start, the Edit toolbar above the picture, and Open in Media is a button like the others. Used by is a chip, This table, This game or Library default, and a stand-in file says which set or kind it stands in for. A thin line separates the name from Details on the media and Assets cards.
- **Manager** - The Media list shows two tiles to a row, each in its own shape within a 240 by 120 box and centered, with the types you switch off closing the gap. Table Audio and Launch Audio fill the whole box, with a sound icon. Download Missing Media... and Record Media... stay in a strip above the tiles. Audio is now called Table Audio.
- **Manager** - On Discovery, the releases VPS lists that a game does not hold are headed Online, not Available, and a game you hold shows its Have chip beside its name on the Home shelves.
- **Manager** - Smaller touches: the Settings list keeps its place, and a patched table matches the release it came from.

#### Fixed
- **Manager** - Matching a ROM file to its VPS release now keeps the match.
- **Manager** - A fresh install, or one with no screen, no longer gets stuck or floods the log.
- **Manager** - Opening the Remote from its QR code no longer blocks signing in with a code.
- **Manager** - The Remote's tab bar is no longer hidden under Safari's toolbar on a mobile device.
- **Manager** - On macOS the Remote's right flipper no longer presses the left one.
- **Manager** - A Windows device's file paths now read correctly when you pick a source.
- **Manager** - The main menu no longer leaves the previous page showing.
- **Manager** - A long value no longer stretches a game's panel past its edge, and long file names in the table list are cut at the front.
- **Frontend** - Backglass and other display windows no longer flash the wrong game while the frontend starts, and the splash no longer hangs on a video the browser cannot play.

#### Removed
- **Manager** - VPX Patch Scripts support is removed, since the VPX engine no longer needs them: the script fix source, its Tables column and notice, and the `--vpxpatch` option. Take `--vpxpatch` out of any command that passes it. Scripts already beside their tables run as before, and Table Patches (.dif) are unaffected.

#### For theme and API authors
- **Core** - Import stops on a drop with unanswered choices (HTTP 422, `choose_one`), and its report gains `written` and `not_written`.
- **Core** - `GET` and `POST /api/v1/play/controls` list and press the running table's controls.
- **Core** - The Remote's `?screen=` takes `wheel`, `games` or `now`.
- **Core** - A game's files and folders can be renamed, moved or removed, and a folder made, over the API. Each call is asked about first, so what it would change is known before anything is written.

### Summary
VPinFE 3.0 rebuilds and expands the Manager: one place on this device or any other to run
your library, set up your screens and controls, and keep it all backed up. Setup walks a new
install through its first run, or imports tables and settings from another front end. An
install from an earlier version upgrades on its first start and keeps a copy of everything it
rewrites, so read the next section first.

### Before you upgrade
- **Update the earlier install to its latest release first, even if you plan to stay on 3.0.**
  If you go back, only the latest release of the earlier version knows how to put 3.0's
  backups back. Older releases do not look for them.
- The first start rewrites every game's `.info` and moves your collections onto game ids.
  Your settings are read once from `vpinfe.ini` into a new `vpinfe.json` beside it, and the
  ini is left where it is. The original of each `.info` is kept beside it as
  `<name>.info.vpinfe-<timestamp>`, and collections are backed up the same way. Expect a
  burst of writes on the first start and nothing after.
- To undo it, open System > Backups and press Go back, or run `--restore-info`.
  That puts back each game's metadata and your collections. Clean up on the same page
  deletes the copies once you are sure you are staying.
- To take a 3.0 development build back off entirely, `--reset-3x-state` removes the
  settings and collections files 3.0 wrote, the `.info` files it made and every backup it
  kept, so the next start migrates from scratch. Settings you changed under 3.0 are lost,
  and so is any rating or play count on a game 3.0 added. It keeps a copy of your device
  list first, because a mobile device you added manually is the one thing nothing
  re-announces. It refuses while VPinFE is running; `--dry-run` lists what would go, and
  `--config-only` leaves the library alone.
- **Other devices sign in once, with a code.** A browser on another device asks for a
  code and VPinFE shows it on this device, where whoever is there chooses Show or Ignore.
  Settings > Security lists the browsers signed in and ends any of them. This device never
  asks. A change that can run programs or cannot be undone, such as installing an update or
  restoring a backup, asks another device for a second Confirm code, and skips it over a
  VPN, behind a proxy or on HTTPS. An authenticator app set up on the same page can give
  both codes. Themes and extensions that are not included with VPinFE stay off until you accept
  them. Traffic on your network is not encrypted, so away from home connect through a VPN.
  Set Reachable From in Settings to This Device Only to keep other devices out altogether, at
  the cost of the Manager and the Remote working from other devices.

### What's New
- **Manager** - Other devices sign in to VPinFE once, with a code shown on this device
  or with an authenticator app. This device never asks. Settings > Security lists who is
  signed in and signs any of them out, makes tokens for scripts and other programs, and
  names the networks and proxies whose traffic is encrypted. VPinFE can serve HTTPS from a
  certificate you choose.
- **Manager** - A new interface, and the page that opens first. One place for the library,
  media, devices and settings, in grids you can sort, filter and search, with a picture
  beside each name. Column layouts are kept as views of your own. Select a row and its panel
  answers for it; select several and change them together, with one Undo for the lot.
- **Manager** - Overview is the first page: the game last played, what needs you ordered by
  what leaving it costs, the size of the library and the latest jobs. Each check behind a
  row has a switch in Settings > Library > Checks, and Stop Checking on a row turns it off.
  Setup asks the first-run questions as a desktop or as a cabinet. What's New opens once
  after an update and again from About.
- **Manager** - Drop a file, a zip or a folder on the Manager to make a game, or on a game
  to add to it, and read what will happen before anything is written. Long work runs as a
  job, so you can leave the page and read how it went in Jobs.
- **Manager** - A page address opens on the same game with the same part of its panel
  showing, so a game can be bookmarked or sent to someone. The Manager can be set to System,
  Synthwave, Dark or Light.
- **Core** - Every game gets an id, minted once and kept in its `.info`. It survives
  renaming a folder and updating a `.vpx`, which a VPS id does not. Collections hold their
  games by it, so an ordinary table update no longer drops a game out of its collections.
- **Core, Manager** - A game folder can hold several tables. A desktop table and a VR
  table, or a table and a patched variant, are peers: each launches on its own, one is the
  game's default, and any of them can be hidden so it stops being offered. Games lists one
  row per game and Tables one row per `.vpx`.
- **Core, Manager** - Import a library from PinballX, PinballY, PinUP Popper or a plain
  folder of tables. The import shows each page of what it found, asks only what it cannot
  settle, and ends with a summary of exactly what it will do. It runs as a job and keeps a
  report of what needs review afterward. Games are matched to the Virtual Pinball
  Spreadsheet, and several library folders can be kept at once.
- **Manager** - Match a game to the Virtual Pinball Spreadsheet from a picker, see how the
  match was made and go back to the earlier one. Take a game's details from the spreadsheet,
  type your own over any of them, and revert a field with a click. See which tables have a
  newer version on the spreadsheet. VPinFE matches a table to its VPS release by itself when the
  spreadsheet names it exactly, and an unbind you make is kept.
- **Manager** - Add a file to a game by finding it on the Virtual Pinball Spreadsheet. Every
  asset picker has an Online tab that lists what the game has and the other files listed for
  it, with VPinMediaDB's own files first. Pick the file, drop yours, and it is saved as that
  file, so Discovery can tell when a newer one is out. Opening a file's page on the
  spreadsheet picks it too. A game that is not matched yet can be matched from the same tab.
  ROMs, PUP Packs, AltSound, Alt Colors, tables, backglasses and the media kinds all work the
  same way, and Save It As shows whether a file goes to the game or to one table.
- **Manager** - A file picker opens in the folder the last file of its kind came from. Places
  lists it first as Last Used. On the device VPinFE runs on, upload and that
  device's own files are one This Device tab; from another device the tab is On and the
  device's name, so it is clear whose files they are. A drive that is
  unplugged opens at the game's folder and says why.
- **Manager** - Discovery sets your library against every game and release on the Virtual
  Pinball Spreadsheet, and keeps the comparison current on its own. It opens on Home, a set
  of shelves that each answer a question, such as which of your games have a newer version,
  what is new on VPS, what a game of yours still lacks and which games you don't have. Each
  shelf can be switched off and put in order under Settings > Library > Discovery.
- **Manager** - All Games and Releases show the same comparison as grids, each kind of file
  reading Matched, Unmatched or Missing, with search by author, maker or theme. A game in the
  search suggestions shows its maker and year, so two games of one name can be told apart, and a
  mod sits straight after the release it is based on in Available. Ignore a game,
  a release or a missing kind to leave it off Home, mark a game or a release Wanted to put it
  on a shelf, and find both in Marks, each with an Undo.
- **Manager** - A column that answers one question about each row, such as whether a game is
  matched or a ROM is installed, reads the same way on every page. A green tick is in place,
  a question mark is not known yet, amber is something VPinFE needs you to fix, red stops
  play, and grey is a choice you made or a gap that costs nothing. Rows sort from most in
  place to least, and a filter lists each state with how many rows hold it. VPS Match now
  tells Matched from Cleared, a match you took off, from Unmatched, and VPS Entry reads
  Shared where two games are matched to one entry.
- **Manager** - Assets lists every ROM file a game holds, with Add, Replace and Remove, so a
  game keeps more than one ROM file, and a ROM that matches a table says so.
- **Manager** - A video slot marked Won't play names the codec and the device, such as
  Won't play on Den (H.264), and counts only the devices that play this library. A device
  that is only paired, or that plays another library, is left out, and the hover says when
  each device last reported.
- **Manager** - Collections are smart (filled by rules on letter, theme, type, manufacturer,
  year, rating, tags, favorite and played) or hand-picked, ordered and capped as you choose.
  Tags are your own words on games and tables, with rename, merge, color and a clear-out for
  the unused.
- **Manager, Core** - Media has 22 kinds, including instruction cards, toppers and topper
  videos, loading videos, launch audio, rule sheets and logos, and a game's coverage is laid
  out like the machine. Flyers and instruction cards can have several pages. Pictures and
  videos turn a quarter or a half turn with the original kept. Gaps fill from VPinMediaDB,
  from a game's backglass file, from a file of your own, or by recording the table running.
  Remove takes the default-named file (a wheel.png, say) when a game has none of its own,
  and says which tables lose it. A file that a new one replaces, by a drop, an import, a
  download or a recording, is kept in Backups first.
- **Manager** - Assets lists each supporting file a table needs (backglass, settings, script,
  point of view, score view layout, Nixie layout) and what is missing or left over. A table's
  INI, script, point of view or score view layout can be edited there, with a copy kept in Backups each
  time you save. A table's script can be extracted to a `.vbs` to patch. A backglass,
  table INI or score view layout can be moved between a game and its tables, with Undo.
- **Manager** - A table's file can be swapped without losing the table. Replace Table File...,
  and Update... and Use Instead... from Discovery, put another file in its place and keep its
  plays, rating and collections, with the old file kept in Backups and Undo to bring it back.
  Delete from Disk... takes a table's file off the disk the same way, and Backups lists the
  table copies and restores them.
- **Core** - `.dif` patches apply directly, with no external tool. The base file stays on
  disk because the patched table cannot be rebuilt without it, and VPinFE records which base
  and which patch produced the result, so a patched table ends Matched to its release. The
  base is chosen from what was recorded for the folder first, and size only decides where
  nothing was recorded.
- **Manager, Core** - Players: a list of the people who play, each with a name, initials and
  a picture. Say who is up and the next game counts for them. A high score finds its player
  by the initials entered at the machine, a visitor can join as a guest, and each player has
  plays, time and best scores game by game.
- **Manager** - Back and Forward walk the Manager's places. A click in the left menu, a
  Settings page, a Logs view or a Discovery tab is a step; moving between rows or a panel's
  sections is not, so Back goes to the page before and not through every game you arrowed
  past. Discovery's tab is in the address, so a reload keeps it.
- **Manager** - A game's tab says each problem once. A ROM missing from several sets, a
  folder that is away, a table that cannot be played or a base file gone from several patches
  is one notice with the tables named under it, not one per table. A bulk action that fails
  on several items says so once, with the count and the reasons, rather than a message for
  each.
- **Manager** - Launchers run beside each other, each with its own program and settings, and
  can be chosen for a table. Launcher settings can be given to all tables, to one game or
  to one table, and the Manager shows which layer a value comes from.
- **Manager** - Visual Pinball settings follow the program you run. The settings offered, and
  what Enable defaults to, follow the program's build and the renderer plugins in its plugins
  folder (B2S, B2SLegacy, Nixie, ScoreView, PUP), and a setting the build does not have is
  hidden. After an upgrade a notice offers to move the settings the program no longer reads
  to where it reads them now, such as a renamed plugin setting or a DMD box that now lives in
  the backglass file, with an Undo and a Settings Left Behind row in Overview. On build 6267
  and later, Full DMD draws Nixie over B2S for a table whose art carries its own DMD, and
  VPinFE keeps each table's draw order in step with the launcher's. A program that has not
  written its settings file yet offers Create Settings File, which runs it once to make one,
  and says so plainly when that version cannot.
- **Manager, Core** - Devices: installs find each other on your network and show their
  version, what they can do and what their log says. A device can be updated, restarted,
  powered off, or told to close the table it is playing from another device. Several
  mobile devices running VPX Mobile can be added manually and sent tables. A cabinet can play
  a library kept on another device. Windows may ask to let VPinFE through the firewall the
  first time, and a network that filters multicast still takes an address manually.
  Settings > VPinFE > This Device shows the version running and the latest, and a Channel:
  Stable for everyday use, or Beta to be offered beta builds as well.
- **Manager, Core** - Backups: VPinFE keeps a copy before it changes something it cannot
  easily undo, and System > Backups lists, restores or clears them. A backup of your whole
  setup can be taken at any time and carried to another device.
- **Manager** - Settings save as you change them, with a tag on the ones that wait for a
  restart or a reopen. Open Links In, under Manager settings, sends every link to another
  site to one tab you keep using, or to a new tab each time. Metrics shows the processor,
  memory, graphics card and disks of this device, and Logs shows what VPinFE has been doing
  as a stream or as a digest that collapses repeats.
- **Frontend** - Screens are placed by dragging each one onto the part of your cabinet it
  belongs to, including a topper. Any key or controller button can be bound to an action,
  with chords and holds, and a key can take a picture of the screens during play. A Manager
  open on another device can listen for the keys and buttons of the cabinet's own controller
  when you bind one. Buttons are named by number, since a browser reports a number and
  makers letter them differently.
- **Frontend** - The wheel pages by the groups in whatever it is sorted by: the next letter
  under title order, the next year under year order, and a fixed number where every game has
  a value of its own. The Main Menu rates the game on the wheel, chooses who is up and
  records media, and the collection menu narrows the wheel and can save the narrowing as a
  smart collection. A library on a drive or share that is not connected yet is waited for,
  and the wheel fills when it is.
- **Frontend** - The Menu (M, or Button 9 on a controller) shows where the Manager is, as an
  address and a QR code to scan from a mobile device, beside Remote and Join. The codes carry
  the device's IP address where one is usable, which a mobile device can open without help, and the address list shows
  `<name>.local` in place of the plain name where this device answers to it. The codes sit
  further apart so a scan cannot catch its neighbour. A screen never waits for the name: it
  opens on the IP address and swaps the name in when this device answers to it.
- **Frontend** - On Sway, Show Numbers puts each number window on its own screen and opens
  again any window the browser drops while it starts.
- **Manager** - Displays asks "Is the Playfield Rotated Correctly?" in place of
  four arrow buttons. Show Test Card opens a card on the playfield screen with TOP at one edge,
  and Turn Left, Turn Around and Turn Right turn it until TOP is toward the backglass. Looks
  Right ends the check and reopens the open windows so the playfield turns at once, a key or a
  click on the card closes it and the panel asks whether the card faced the right way up, and a
  chip beside the question says how the screen is turned. It sets
  Rotation and Mounting for you. Visual Pinball's launcher page now shows the same card without
  changing anything from it, and a launcher turned differently lists Playfield under Different
  from VPinFE.
- **Frontend** - VPinFE can ask before it quits or powers off the device. It is off by
  default, which is how it has always behaved; turn on Confirm Before Exit. The
  question appears on whatever you used to ask, and every other screen is told what is about
  to happen.
- **Core** - VPinFE is localization ready. Every word it puts on screen comes from a
  translation catalog: the Manager, the cabinet's menus and overlays, the settings, the
  column headers and the messages the API sends back. English is the only language that
  ships and nothing looks any different, but adding another is a JSON file rather than a
  patch. Your library's own words, such as game names and manufacturers, are never
  translated. Titles that are not plain English sort and group as you would expect.
- **Core, Themes** - A theme declares the oldest VPinFE it runs on as `min_vpinfe` in its
  `manifest.json`. Installing one that needs a newer build than yours is refused before
  anything downloads, and the message names the version it wants. Themes install, update
  and take their options from Themes, from sources you can add and order.
- **Core** - What a theme or an overlay throws now reaches `vpinfe.log`, tagged with the
  window it came from. A browser log is not shown anywhere anyone reads on a cabinet, so a theme
  that broke looked like a frontend that had stopped answering the buttons.
- **Manager, Core** - Create Support Package, on About and in the Logs menu, makes a zip to
  attach when you ask for help, in three steps. What Goes In picks the current log, the previous
  log and your settings. Privacy shows what was replaced by kind, such as your user name and the
  device's name, and Hide Table Names and Also Hide add your own words. Inspect Everything lists
  every line to read, with Remove Line, Keep Line and Skip File. Share downloads the zip,
  copies a summary for Discord, opens Discord or a new GitHub issue, and copies the summary as
  Markdown. The zip is made on this device and sent nowhere, and `vpinfe --support-package`
  makes the same one from the command line. About also gains a Displays and Layout section.
- **Core** - An HTTP API at `/api/v1` with a written contract: games and tables, launch,
  media, assets, collections, uploads, VPS search and export, one error format and a
  permission scope on every endpoint. A live event stream at `/api/v1/events` replaces
  asking once a second, and the frontend listens to it for launch state. Documented in
  `docs/`.
- **Core** - Extensions add a feature without changing VPinFE, with a page of their own under
  Extensions in Settings. The Library Importer and VPinPlay, which adds community ratings
  and top lists, are extensions.

### Changes you may notice
These are deliberate. `docs/compatibility-3.0.md` has the full list with the reasoning.

- **Manager** - On a beta release, the last page of Setup and of What's New offers Tell Me
  About New Beta Releases, switched on. An install already on a beta that chose Stable is
  switched to Beta the first time the page is drawn, because a stored Stable cannot be told
  from the default. Turn it off there, or under Settings > VPinFE > This Device.

- **Frontend** - A folder with several `.vpx` files may launch a different one than before.
  VPinFE now picks the file the game's metadata describes; it used to take whatever the
  filesystem listed first, so the metadata you saw could describe a different table than
  the one that started.
- **Core** - Launches from the Remote page and the API count as plays now. Start count, last
  played, runtime and NVRAM score were only ever recorded for wheel launches.
- **Core** - Settings live in `vpinfe.json`, read once from `vpinfe.ini` on the first start.
  A setting's older spelling keeps working, and the comments you wrote in the ini are not
  carried over.
- **Core** - An install is described by the features it has switched on: Library, Frontend,
  Devices and Overview, all on by default.
- **Core** - Media resolves through a precedence chain: `(Wheel) <game file>.png` over
  `(Wheel) <folder>.png` over `wheel.png`, and a `.jpg` counts where the old code only ever
  looked for one exact `.png`. Media you placed manually that was silently ignored now appears.
  Imported media keeps its real extension.
- **Core** - Your own media is protected by hash rather than by claiming it. A file already
  on disk is compared against the MD5 VPinMediaDB publishes; a match is ours, and anything
  else is left alone. `--claim-user-media` does nothing now.
- **Core** - Games whose folders are not all lowercase start reporting the PUP packs,
  colorizations, VNI and altsound they always had. The scan compared folder names exactly,
  so `PUPVideos`, the casing PinUP Popper itself writes, went undetected.
- **Core** - A game's export is one table: the chosen `.vpx`, its companions, `pinmame/`,
  `music/`, colorization and sound folders and the author's readme files. Readme and `.nfo`
  files are recognized on import and travel with the game.
- **Core** - Themes, table media and logos are served from the same port as the Manager,
  8001 by default, and the separate theme server on port 8000 is gone. Another device now
  needs the `games:read` scope to read media and tables. A start whose port is taken, shared
  by two settings or refused by the device stops with a line naming the setting. Settings >
  Network lists Port, Reachable From and Window Port, with the address another device opens.
- **Core** - The command line takes `--game` to name a folder. `--table` still works for a
  script that uses it.
- **Core** - A collection whose filter picked a single digit or symbol as its letter matches
  nothing now, because digits and symbols share the `#` group. Open it and save its filter
  again against `#`.
- **Core** - The log is much quieter at INFO. Routine chatter moved to DEBUG.
- **Frontend** - Page-up moves the wheel backward now, and page-down forward. The keys are
  unchanged; what they mean is. If you prefer the old feel, swap the two bindings.

### Fixes
- **Core** - A fresh or headless install no longer ends on a dead end. The folder picker opens
  at the top of the disk where the account has no Home folder, and a missing browser is one
  warning in the log, not a traceback for every window.
- **Manager** - The source picker reads a Windows device's file paths, with backslashes, drive
  letters and network shares, so the current file is recognized and a table already in the
  game's folder is not offered again.
- **Frontend** - Tables no longer start paused on Windows. VPX pauses whenever its window
  loses focus, and Windows will not let one program hand the foreground to another it
  started, so a table came up paused until you alt-tabbed. The frontend windows now get out
  of the way and come back when you are done.
- **Frontend** - Holding a direction no longer freezes the wheel.
- **Frontend** - Chromium no longer leaves a profile directory behind for every window on
  every launch. On a cabinet where `/tmp` is a tmpfs, that was RAM.
- **Core** - A `.info` is written through a temporary file and renamed into place, so an
  interrupted write cannot leave a truncated one behind.
- **Core** - One unreadable `.info` no longer stops the whole library from loading. That
  game is left out and named in the log, and its file is not touched.
- **Core** - A collection from an earlier version that filters on type keeps its type. It came
  across from `collections.ini` selecting every game.
- **Core** - Remote launch failures are logged instead of failing silently, and a remote
  launch no longer raises on Linux.
- **Manager** - A browser that opened the Remote's QR code no longer lands on the Remote
  every time. Opening the Manager there asks for a code like any other device, and signing in
  makes that browser an Owner.

### For theme and API authors
- **Themes** - The selection surface keeps the names earlier versions published: `get_tables`,
  `launch_table`, `TableIndexUpdate`, `vpin.tableData` and the rest. A row on the wheel is a
  table, because a collection may hold two tables of one game and both are rows.
- **Themes** - Nothing changes unless you opt in. The payload is served in the shape your
  `manifest.json` declares as `contract`, and no declaration means the shape earlier versions served.
  `min_vpinfe` says the oldest VPinFE a theme runs on.
- **Themes** - Core owns the wheel's list and cursor, and the menus run on the same one, so a
  theme can open the collection picker and let core apply the choice and announce it.
  `vpin.enableCorePaging(false)` still hands paging back to you. Core takes the wheel's
  previous and next only from a theme that says it runs on 3.0; a theme that wants core
  navigation without declaring 3.0 sets `navigation.enabled` in its `theme.json`.
- **Themes** - Core's files are served at `/core/` now, against `/themes/` for what a theme
  provides. `/web/` still serves the same files, so an existing theme has nothing to change.
- **Themes** - The paging actions are `page_previous` and `page_next`, not `page_up` and
  `page_down`. A contract 1 theme still receives `joypageup` and `joypagedown`.
- **Themes** - Core serves a theme's files, table media and logos from the HTTP port, so
  `vpin.themeAssetsPort` reports that port, 8001 by default, and not 8000. A theme that reads
  `vpin.endpoints.files` has nothing to change; one that builds a URL on port 8000 itself
  does.
- **Themes** - `vpin.endpoints.player` is `vpin.endpoints.device`, and the window url
  carries `devicePort` rather than `playerPort`. It is the address of the device a game
  launches on, as against `endpoints.library`, which is where the catalog lives. A theme that
  read the old key gets no error, so it is worth checking.
- **Core** - Breaking: `/api/v1/players` is `/api/v1/devices`, its scopes are `devices:read`
  and `devices:write`, and a capability's residency says `device` where it said `player`. A
  device is something a game can be launched on; a player is a person.
- **Core** - Breaking: the endpoints that predate `/api/v1` are removed, not aliased.
  `/api/remote-launch`, `/api/asset-upload/*` and `/api/download-table-vpxz` are gone and
  their replacements live under `/api/v1`.
- **Core** - Breaking: the WS bridge method `update_frontend_dof_for_table` is now
  `notify_table_selected`. It drove DOF and the real DMD both, so the old name was wrong.
- **Core** - The `.info` is reshaped: `VPXFile` becomes `game_files` with one entry per
  `.vpx`, `Medias` becomes `assets`, the `VPinFE` section becomes `vpinfe` with snake_case
  keys, and `Info` gives up `Rom` and `Authors` to the game file that owns them.

### Notes
Back up your library before you upgrade and keep a copy of the earlier version's latest release to hand.

**On a Mac**, Apple has not checked the app yet, so macOS holds the first start for about a
minute and then stops it, which can look like it never finishes. Open System Settings >
Privacy & Security, press Open Anyway beside VPinFE, then sign in. After that it starts in
about a second. If another VPinFE is already running, close it first: macOS opens the app
again once you approve it, and a second copy quietly exits.
