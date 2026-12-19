## VPinFE Release Notes

### New in 3.1

### What's New
- **Frontend** - An Open Pinball Device board, such as a Pinscape Pico, now works the wheel and menus, on Linux, Mac and Windows. Its buttons come bound already, and you can change them in Settings > Input.
- **Manager** - The Visual Pinball Input page can set Open Pinball Device buttons.

### Changes you may notice
- **Frontend** - An install that already has a settings file gets the board's bindings added once, so a board's flippers start moving the wheel. A button you already use for something else is left alone.
- **Frontend** - Like DOF, the board is handed to Visual Pinball while a table plays, so its buttons do nothing in VPinFE until the table exits.
