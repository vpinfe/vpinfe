## VPinFE Release Notes

### New in 3.1

### What's New
- **Frontend** - VPinFE reads an Open Pinball Device board, such as a Pinscape Pico, itself on Linux, Mac and Windows, so the board's own buttons drive the wheel with its keyboard and gamepad modes switched off. A button can be bound to any action, with holds and chords, and captured in Settings > Input. A board plugged in while VPinFE runs is found within a couple of seconds. Like DOF, the board is let go before a table launches and taken back once it exits, so the table has it to itself.
- **Frontend** - Board buttons come bound out of the box: the flippers move the wheel, the MagnaSaves page, Start and Launch Ball select, Exit goes back and quits when held, Fire opens the menu and Extra Ball opens collections. An existing install gets these once on its first start, without taking a button already in use.
- **Manager** - The Visual Pinball Input page maps Open Pinball Device buttons as well as keys, and reads and writes them as Visual Pinball's own `OpenPinDev` entries.

### Notes
Open Pinball Device boards are read through the hidapi library that comes with DOF. On Linux VPinFE needs permission to read the board's `/dev/hidraw` node; when it cannot, it says so once in the log with the node and a udev rule that fixes it. VPinOS sets this up already.
