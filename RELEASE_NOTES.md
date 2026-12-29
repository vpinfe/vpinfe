## VPinFE Release Notes

### New in 3.3

### Fixes
- **Manager** - Record Media on a Linux screen that Hyprland has turned a quarter no longer saves the playfield upside down.
- **Core** - A table on Visual Pinball 10.9 whose playfield window is titled with the table's file name is now brought forward and given the keyboard like any other.
- **Manager** - Playfield Orientation now applies when Record With is Visual Pinball, so a playfield it records is saved with the bottom at the right, or the way you chose, instead of however Visual Pinball drew it.
- **Frontend** - A video that cannot be played now shows that screen's picture instead of a black screen.
- **Manager** - Backups now lists the copies VPinFE keeps of a table's own file when the table is not named like its folder, so Clean Up can remove them.

### What's New
- **Manager** - Play is now the word for starting a game wherever a person starts one, on buttons, messages and the Remote. A launcher's own panel and settings still say Launch.
- **Frontend** - The backglass, score view and topper now go dark while a game plays. Other Screens While Playing on the Behaviors page can keep them showing.
- **Manager** - A theme setting shows a Reset arrow whenever it differs from the theme's default, whatever kind of setting it is.
- **Manager** - A theme's slider changes the theme while you drag it, on the cabinet and any other screen that is open.
- **Manager** - Bezel Opening on Settings > Hardware > Displays marks the part of the Score View screen your bezel shows, with a frame you move on the real screen. Themes can read it.
- **Manager** - New games now finish getting their media after VPinFE is closed or the connection drops partway. Games already left incomplete need Download Missing Media. (#316)
- **Manager** - Check for Updates in Settings turns off the update check, for a VPinFE a package manager keeps up to date. With it off VPinFE does not look for a newer VPinFE and offers no update. (#302)
- **Manager** - A theme's settings can show only for a cabinet or a desktop layout, and offer a choice as pictures.
- **Frontend** - A theme is told which view of the playfield its media is.
- **Frontend** - A theme is told when the wheel is being tapped quickly, three steps or pages less than a fifth of a second apart, so it can show less while that lasts.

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
