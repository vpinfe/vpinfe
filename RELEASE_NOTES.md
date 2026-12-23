## VPinFE Release Notes

### New in 3.1

### What's New
- **Frontend** - A tap of Back on the game wheel opens your collections, with All Games first. Select goes into one, and Back returns to where you were. The other screens dim while the collections are up.
- **Frontend** - Open On, in Settings and on All Games, can start VPinFE on the collections.
- **Manager** - All Games works like any other collection: it has its own Wheel picture and description, can be moved or taken off the cabinet, and sets its own Page By.
- **Frontend** - An Open Pinball Device board, such as a Pinscape Pico, now works the wheel and menus, on Linux, Mac and Windows. Its buttons come bound already, and you can change them in Settings > Input.
- **Manager** - The Visual Pinball Input page can set Open Pinball Device buttons.
- **Manager** - Media comes from the sources listed on Settings > Library > Media, in the order you drag them into. Each game takes a file from the first source that has it, and each source has a switch and a Fill Them Now button.
- **Manager** - VPXMedia, a source of wheels, logos, flyers, sounds and more, comes with VPinFE and turns on when you enter its key in Setup or on its page. Choose on VPXMedia lists your tables to the site, and a sync, by hand or on a schedule, takes only what you choose there.
- **Manager** - Media Folders reads folders you already have, in the Popper, PinballX or PinballY layout or plain files named for the game. Your folders are never changed.
- **Manager** - Update on a game and Update All take the newer files Updates for Your Games lists, and Undo on the finished job in Jobs puts everything back.

### Changes you may notice
- **Frontend** - A tap of Back on the game wheel no longer does nothing. Holding Back, or Quit in the menu, still leaves VPinFE.
- **Manager** - The Remote's Collections button is now called Collection Menu, and its Back goes up like the cabinet's.
- **Frontend** - An install that already has a settings file gets the board's bindings added once, so a board's flippers start moving the wheel. A button you already use for something else is left alone.
- **Frontend** - On a portrait playfield, the table's Playfield picture on the loading screen is no longer sideways, and a theme's turned loading file is centred.
- **Frontend** - Like DOF, the board is handed to Visual Pinball while a table plays, so its buttons do nothing in VPinFE until the table exits.
- **Manager** - VPinFE no longer replaces downloaded media on its own. When VPinMediaDB has a newer version of a file, it is listed under Updates for Your Games on Discovery, and you choose whether to take it. The Update Downloaded Media setting is gone.
- **Manager** - VPinMediaDB is now an extension that comes with VPinFE and is on from the first run. It sits in the media source order like any other source, and building metadata fills media from every source in that order.
- **Manager** - Download Media for New Games is now Get Media for New Games, and it asks every source in order.
- **Manager** - VPinFE works beside other tools that fill the same folders. It never replaces or removes a file another tool put there.
