## VPinFE Release Notes

### New in 3.5

### What's New
- **Manager** - Stop After in Settings > Frontend > Behaviors ends attract mode and pauses every playing video and sound after 30 minutes with no press, touch or mouse move, so the screens can turn off. Any of them brings it back. Never turns it off. (#317)
- **Core** - A theme is told when that happens with the `IdleStopChanged` event.

### New in 3.4

### Highlights
- **Manager** - New installs can finish Setup again. A new install starts with one Visual Pinball X launcher instead of two of the same name, and Setup no longer stops at the Visual Pinball step.
- **Manager** - Rotation on the Backglass, Score View and Topper turns a window that is mounted on its side.
- **Manager** - Backups shows a small picture of each kept image, what it is and why it was kept, and sets it beside what is there now.

### What's New
- **Manager** - Rotation on the Backglass, Score View and Topper in Settings > Hardware > Displays turns a window that is mounted on its side, and it applies while the window is open. Take Picture and recording save it the right way up.
- **Manager** - Backups lists each copy with a small picture of the old image, what it is, its game, when and why it was kept. Its panel shows the copy beside what is there now, says when they are the same, and turns Restore off then.
- **Manager** - A game's Media page has a Backups button on each image that opens that image's newest backup.
- **Core** - A theme's Backglass, Score View and Topper pages can follow that turn by marking the element that holds their page `vpinfe-upright`.
- **Core** - The Backups listing gains the media kind and label of a copy, and a new route serves the file a copy was taken from as it is now.

### Fixes
- **Manager** - A new install starts with one Visual Pinball X launcher, so Setup goes past the Visual Pinball step. An install that started with two loses the one nobody changed.
- **Frontend** - Chrome's translate offer no longer covers a frontend window when the system language is not English.

### New in 3.3

### Highlights
- **Manager** - Many new theme configuration options: settings in groups with the rarely used ones under Advanced, a Reset arrow, sliders that change the theme as you drag, a color setting, and settings that show for a cabinet or a desktop layout.
- **Manager** - A theme can offer presets, and you can save your own. Trying one never loses the settings you had, and Undo brings them back.
- **Frontend** - Media Volume and Theme Volume in Presentation set the games and the theme apart.
- **Manager** - Bezel Opening marks the part of the Score View screen your bezel shows, and themes can read it.
- **Manager** - The Logs page shows one line for each entry, with Compact, Comfortable and Digest views.

### What's New
- **Manager** - Play is now the word for starting a game wherever a person starts one, on buttons, messages and the Remote. A launcher's own panel and settings still say Launch.
- **Manager** - A theme's settings can be grouped, with the rarely used ones under Advanced, and the settings page says less.
- **Manager** - A theme setting shows a Reset arrow whenever it differs from the theme's default, whatever kind of setting it is.
- **Manager** - A theme's slider changes the theme while you drag it, on the cabinet and any other screen that is open.
- **Manager** - A theme can offer a color setting, drawn as a row of dots.
- **Manager** - A theme's settings can show only for a cabinet or a desktop layout, and offer a choice as pictures.
- **Manager** - VPinFE asks which way up the playfield screen is when it cannot tell, and Playfield Media on Auto picks the right view for a cabinet or a desktop.
- **Manager** - Bezel Opening on Settings > Hardware > Displays marks the part of the Score View screen your bezel shows, with a frame you move on the real screen. Themes can read it.
- **Manager** - Settings > Hardware > Displays and Setup show Not Checked until you say the playfield is the right way up, and Overview lists it under This Device with Check Rotation.
- **Frontend** - The backglass, score view and topper now go dark while a game plays. Other Screens While Playing on the Behaviors page can keep them showing.
- **Manager** - Mute Frontend Audio moved to Presentation, with Media Volume and Theme Volume under it. A theme can hold a game's sound while its intro plays.
- **Manager** - Check for Updates in Settings turns off the update check, for a VPinFE a package manager keeps up to date. With it off VPinFE does not look for a newer VPinFE and offers no update. (#302)
- **Manager** - Record Media on the Recording page can draw Playfield Standard, Playfield Desktop or Playfield Full Single Screen, each with its own Image and Video ticks.
- **Manager** - The Logs page shows one line for each entry, with Compact, Comfortable and Digest views, and a search that can jump back to an entry in place.
- **Manager** - Backups lists the copies an extension keeps.
- **Core** - Extensions can read and change Visual Pinball's launchers, keep backups and restore them in their own dialog, show a notice, and send a person to a page of the Manager.
- **Core** - The default theme comes with VPinFE, so a first start has a theme to show before it goes online, and theme updates go in at the next start.
- **Core** - A new score map is checked without holding up startup, and VPinFE announces itself on the network in the background.
- **Frontend** - A theme is told which view of the playfield its media is, which windows this start opens, and when the wheel is being tapped quickly.

### Fixes
- **Frontend** - The playfield no longer stays black after a game, and VPinFE answers the playfield window while a table runs. (#273)
- **Frontend** - Command-Q closes every frontend window on a Mac.
- **Frontend** - On a Mac, Command-Tab to another app shows it instead of leaving it behind VPinFE's black windows, and the Manager from the main menu opens in your browser. The app switcher shows VPinFE's icon.
- **Manager** - Record Media on a Linux screen that Hyprland has turned a quarter no longer saves the playfield upside down.
- **Manager** - Playfield Orientation now applies when Record With is Visual Pinball, so a playfield it records is saved with the bottom at the right, or the way you chose, instead of however Visual Pinball drew it.
- **Manager** - A recording Visual Pinball finishes with an empty screen says the screen shows nothing, instead of reporting the table closed.
- **Core** - A table on Visual Pinball 10.9 whose playfield window is titled with the table's file name is now brought forward and given the keyboard like any other.
- **Frontend** - A table's own loading picture and video fill a portrait playfield instead of showing as a small strip. (#286)
- **Frontend** - A video that cannot be played now shows that screen's picture instead of a black screen.
- **Manager** - New games now finish getting their media after VPinFE is closed or the connection drops partway. Download Missing Media finishes games that 3.2 left incomplete. (#316)
- **Manager** - Backups now lists the copies VPinFE keeps of a table's own file when the table is not named like its folder, so Clean Up can remove them.
- **Core** - A settings file that is a symlink is saved through the link instead of being replaced. (#301)
- **Core** - Setup gets past a Visual Pinball X launcher that was switched off.
- **Core** - Plugins added to Visual Pinball's settings folder count as installed.
- **Frontend** - The main menu opens at its final size, and no longer slides open while it fills in.
- **Frontend** - Chrome's translate prompt no longer covers a frontend window.
- **Frontend** - Themes that draw with WebGL no longer fall back to a plain look on some Linux graphics cards.
- **Frontend** - The starter page no longer waits two seconds.

### New in 3.2.1

### Fixes
- **Core** - Fixed VPinMediaDB, VPXMedia and Media Folders not starting on Linux and Windows in 3.2.0.

### New in 3.2

### Highlights
- **Manager** - VPXMedia brings wheels, logos, flyers and sounds. Enter a key, choose the media you want on the site, and a sync fetches your choices.
- **Manager** - Media now comes from sources, and extensions can add more. VPinMediaDB, VPXMedia and Media Folders come with VPinFE, and Download Missing Media… fills the gaps from all of them, with one Undo.
- **Frontend** - Back on the game wheel shows your collections as a wheel, so you can switch collection without opening the menu. (#212)
- **Manager** - Settings has a search box.
- **Manager** - The side menu is simpler, grouped under Library, Frontend, Community and System.
- **Manager** - Many layout and wording tweaks, and a better Manager on a mobile device.

### What's New
- **Manager** - Media Folders reads media you already keep in folders, including PinUP Popper, PinballX and PinballY folders, and never changes them.
- **Manager** - Games you add later get their own VPXMedia line, Add N New Games to VPXMedia.
- **Manager** - Updates for Your Games on Discovery names where each newer file comes from, with Update and Update All.
- **Manager** - Views keep your filters as well as your columns and sort.
- **Manager** - The count, Reload and Add sit in the title row, and a search that matches nothing offers Clear Filters.
- **Manager** - A game's panel opens on the game, with Play in the header and Undo for a change or a Remove.
- **Manager** - Add games in one dialog, with a card for each game in a drop.
- **Manager** - Move a game's PinMAME files to the shared PinMAME Folder and back, with Undo. (#191)
- **Manager** - Double-click a row to give the panel the whole window.
- **Manager** - Remove keeps a copy in Backups and offers Undo.
- **Manager** - All Games works like any other collection.
- **Manager** - Record Media starts from what the device can record, its settings open inside the dialog, and Sound is dimmed where the device cannot record it. (#215)
- **Manager** - A folder VPinFE may not read says so, and the rest of the library still loads.
- **Frontend** - Open On can start VPinFE on the collections.
- **Frontend** - Two Presentation settings choose what the topper, backglass and Score View show while the collections are up.
- **Frontend** - The main, collection, tutorial and sign-in menus share one look, and a theme can restyle them with one stylesheet. (#130)

### Changes you may notice
- **Frontend** - Back on the game wheel used to do nothing. Holding Back, or Quit in the menu, still leaves VPinFE.
- **Manager** - The Remote's Collections button is now Collection Menu, and its Back goes up like the cabinet's.
- **Manager** - VPinFE no longer replaces downloaded media on its own. A newer file from VPinMediaDB is listed under Updates for Your Games, and you choose whether to take it. The Update Downloaded Media setting is gone.
- **Manager** - Download Media for New Games is now Get Media for New Games.
- **Manager** - The backglass and Score View window setting is now Theme Window Bounds, and it moves nothing.
- **Frontend** - A collection with no picture of its own is drawn by its name, so a theme that drew a game's wheel there now draws the name.
- **Manager** - A game's media fill starts without kinds most libraries never use, such as DMDs, Topper and Rule Sheet. A kind you already have a file of stays on.
- **Manager** - Renaming and deleting a view moved to a menu beside the view's name.

### Fixes
- **Core** - The library is read once Setup has added its folder.
- **Manager** - A game's year must be four digits.
- **Manager** - A game folder named for its maker, such as Spooky 2017, finds its VPS entry. (#241)
- **Core** - The real DMD stays closed until the table exits, so Visual Pinball finds its port free. (#248)
- **Core** - A B2S Pro backglass's displays file stays with it when its table is replaced, renamed or deleted. (#216)
- **Frontend** - The tutorial opens on the first try. (#244)
- **Frontend** - The sign-in card faces the player on a turned playfield.
- **Frontend** - On a portrait playfield the Playfield picture on the loading screen is no longer sideways. (#245) Thanks @francisdb.
- **Core** - The VPX Displays page no longer reports a difference that is not there on Sway and Hyprland. (#222)
- **Manager** - A drop that fails says why when it can.
