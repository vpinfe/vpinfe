# VPinFE

<img width="1278" height="852" alt="VpinFE_V1-MF-withCredit" src="https://github.com/user-attachments/assets/914dff06-e3de-4096-8bc1-b4586d9802f6" />

VPinFE is much more than a frontend.  It is the center of your virtual pinball experience: it looks after your tables, their media, your collections, your players and your hardware, and it is still a great place to browse your games and start the one you want, on a desktop, a laptop or a full cabinet.

It is open by design.  It follows the community's folder layout, works with the Virtual Pinball Spreadsheet, VPinMediaDB, DOF and the real DMDs, and has room for themes, extensions and your own programs through an HTTP API.  Visual Pinball is the program it starts most often, and a launcher can start any other.

Getting started takes a few minutes.  [Install it](#installing), answer a few questions in [Setup](https://github.com/vpinfe/vpinfe/wiki/Setup) and pick a game.  The Manager, its library and settings pages, opens in your browser for everything after that.

## What it looks after

| It looks after | So you can |
|---|---|
| Your games | Browse them on the wheel and start one from the keyboard, a controller or the flipper buttons.  [The Frontend](https://github.com/vpinfe/vpinfe/wiki/The-Frontend) |
| Your library | Match each game to the Virtual Pinball Spreadsheet, tag games, group them into smart or hand-picked collections, and import a library from another frontend, ROMs and PUP packs included.  Add a table by dropping it on the Manager.  [Games](https://github.com/vpinfe/vpinfe/wiki/Games), [Collections](https://github.com/vpinfe/vpinfe/wiki/Collections), [Importing a Library](https://github.com/vpinfe/vpinfe/wiki/Importing-a-Library), [Adding Tables](https://github.com/vpinfe/vpinfe/wiki/Adding-Tables) |
| Media | Fill the gaps from VPinMediaDB, VPXMedia or folders you already have, in the order you choose, from a game's backglass file, from a file of your own, or by recording the table running.  Newer versions are offered, never forced, and every fill can be undone.  Anything you add yourself is kept, and it sits beside other tools that fill the same folders.  [Filling Media](https://github.com/vpinfe/vpinfe/wiki/Filling-Media) |
| Visual Pinball | Start tables with the launcher you choose, and edit Visual Pinball's settings in the Manager, with a backup you can restore.  [Launchers](https://github.com/vpinfe/vpinfe/wiki/Launchers) |
| Players and scores | Keep a list of the people who play.  Plays and time count for whoever is up, high scores find their player by initials, and a guest can join for a session.  [Players](https://github.com/vpinfe/vpinfe/wiki/Players) |
| Screens and hardware | Show the playfield, backglass, score view and topper, bind any key or controller button, and drive DOF and a real DMD (ZeDMD, Pixelcade or PIN2DMD).  [Screens](https://github.com/vpinfe/vpinfe/wiki/Screens), [Controls](https://github.com/vpinfe/vpinfe/wiki/Controls), [DOF and Real DMD](https://github.com/vpinfe/vpinfe/wiki/DOF-and-Real-DMD) |
| Other devices | Look after every install from one Manager, update or restart another device, send tables to a mobile device, and follow the wheel and start a game from the Remote.  [Several Devices](https://github.com/vpinfe/vpinfe/wiki/Several-Devices), [Playing on a Mobile Device](https://github.com/vpinfe/vpinfe/wiki/Playing-on-a-Mobile-Device), [The Remote](https://github.com/vpinfe/vpinfe/wiki/The-Remote) |

## Start with what you have, grow as far as you like

VPinFE runs on Linux (Intel and ARM), Windows and macOS (Apple silicon).  Most people begin on a device they already own, and one screen, a keyboard and a folder of tables is enough to try everything that matters.

A cabinet is the same install with more switched on, so nothing you start with is a cut-down version of it.  As you add a backglass, a score screen or a topper, VPinFE adds the matching screen, and the flipper buttons, DOF and a real DMD join in the same way.  VPX Mobile plays Visual Pinball tables on a mobile device, and VPinFE keeps the library and sends the tables you choose across your network.  [Why VPinFE](https://github.com/vpinfe/vpinfe/wiki/Why-VPinFE) tells the whole story.

## Built on what the community shares

VPinFE connects to what the hobby already has instead of rebuilding it:

- The [Virtual Pinball Spreadsheet](https://virtualpinballspreadsheet.github.io/) names each game and gives its details and update notices.
- [VPinMediaDB](https://github.com/superhac/vpinmediadb) supplies pictures and videos.
- [VPXMedia](https://media.vpinplay.com) supplies wheels, logos, flyers, sounds and more, once you enter its key.
- Your game folders follow the [VPinball table organization standard](https://github.com/vpinball/vpinball/blob/master/docs/FileLayout.md).  Everything VPinFE knows about a game sits in its folder as ordinary files, with the game's details in a plain JSON `.info` file, so there is no database to export from, and a folder moved to another device arrives with what VPinFE knew about it.
- [vpx-standalone-scripts](https://github.com/jsm174/vpx-standalone-scripts) supply the script fixes that Linux and macOS need, applied to the script a table really runs.
- [libdof-python](https://github.com/vpinfe/libdof-python) drives DOF, and [libdmdutil-python](https://github.com/vpinfe/libdmdutil-python) drives ZeDMD, Pixelcade and PIN2DMD.
- [VPin Play](https://www.vpinplay.com/) shares plays, ratings and scores, and ships with VPinFE as an extension.  Its code is on [GitHub](https://github.com/superhac/vpinplay).

## Build on it

- **Themes** are plain HTML, CSS and JavaScript, so the frontend can look the way you want.  [Making a theme](docs/theme.md)
- **Extensions** add a feature without being part of VPinFE, and the two that ship with it follow the same rules as one you write.  [Extensions](docs/extensions/README.md)
- **The HTTP API** lets your own program read the library and start a game.  [HTTP API](docs/http-api.md)
- **Another language** is a file added to the translation catalog.  English is what ships today.

## See it in action

<img width="1296" height="546" alt="themes" src="https://github.com/user-attachments/assets/57f3ee83-d45f-4bb0-be12-bbbcb69317da" />

[YouTube playlist](https://www.youtube.com/playlist?list=PLMRebAANedgX9YDbl0gte_ZgoYU9VQF8j)

# Installing

The [Installation page](https://github.com/vpinfe/vpinfe/wiki/Installation) has the full version.  This is the short one.

## What you need

- Visual Pinball **10.8.0**, a recent **10.8.1** prerelease, or Visual Pinball **10.9**, which is still in beta.  Builds called 10.8.1 are nightlies, so take a current one.  VPinFE starts the Visual Pinball you already have to play a table, but it does not install it for you.  Get Visual Pinball to start a table on its own first, because a table that will not start there will not start from VPinFE either.
- On Windows, a Visual Pinball install that uses the standalone directory structure.
- Google Chrome, if you take the slim build below.  A Mac does not need it, because the frontend is drawn by the WebKit that comes with macOS.

## Download

Take the release for your platform from [Releases](https://github.com/vpinfe/vpinfe/releases).  Each platform has two builds:

- **Slim** (`slim` in the name) uses the Chrome already on your device.  It is the smaller download, and the one to take.
- **Full** (no `slim` in the name) carries a browser of its own, for a device with no Chrome.

On Arch Linux and its relatives, VPinFE is in the AUR as [vpinfe](https://aur.archlinux.org/packages/vpinfe), maintained by @superrob.  The package adds the desktop entries, so it starts from your application menu.

## Start it

| System | How |
|---|---|
| Linux (Intel and ARM) | Unpack the release, open a terminal in the folder and run `./vpinfe`. |
| Windows | Unpack the release and double-click `vpinfe.bat`.  Always use the batch file, or the windows lose focus. |
| macOS | The zip holds a disk image.  Open it and drag VPinFE to Applications, then open it from there.  The app is signed and notarized, so it opens like any other. |

## First run

The first time VPinFE starts it opens the Manager on Setup.  Setup asks how you play, how it should look, which screen is which on a cabinet, your controls, which Visual Pinball to run, and where your games are.  You can also import a library from a folder or from another frontend.  It takes a few minutes, and you can change every answer later under Settings.

To get back to the Manager, look in the terminal for the address:

```
VPinFE ready to go on http://localhost:8001, and http://192.168.1.50:8001
```

Open it in a browser on the VPinFE device or on any other device on your network.  Another device signs in once, with a code that shows on the VPinFE device, so run VPinFE on a network you trust.

# Where to go next

| You want to | Read |
|---|---|
| Install it, or fix an install that will not start | [Installation](https://github.com/vpinfe/vpinfe/wiki/Installation), [Troubleshooting](https://github.com/vpinfe/vpinfe/wiki/Troubleshooting) |
| Know what each Setup step decides | [Setup](https://github.com/vpinfe/vpinfe/wiki/Setup) |
| Import a library from another frontend | [Importing a Library](https://github.com/vpinfe/vpinfe/wiki/Importing-a-Library) |
| Add a table you downloaded | [Adding Tables](https://github.com/vpinfe/vpinfe/wiki/Adding-Tables) |
| Learn the words VPinFE uses | [Key Concepts](https://github.com/vpinfe/vpinfe/wiki/Key-Concepts) |
| See what 3.0 changed, or move an install across | [What's New in 3.0](https://github.com/vpinfe/vpinfe/wiki/Whats-New-in-3.0), [Upgrading](https://github.com/vpinfe/vpinfe/wiki/Upgrading) |
| Find a setting or a command-line option | [Settings](https://github.com/vpinfe/vpinfe/wiki/Settings), [Command-Line Options](https://github.com/vpinfe/vpinfe/wiki/Command-Line-Options) |
| Find where VPinFE keeps what you set | [File Locations](https://github.com/vpinfe/vpinfe/wiki/File-Locations) |
| Build a theme, an extension or a program that uses the API | [For Theme Authors](https://github.com/vpinfe/vpinfe/wiki/For-Theme-Authors), [For Extension Authors](https://github.com/vpinfe/vpinfe/wiki/For-Extension-Authors), [For Integrators](https://github.com/vpinfe/vpinfe/wiki/For-Integrators) |
| Read the technical docs that live with the code | [Running VPinFE](docs/running.md), [Technical Details](docs/technical-details.md) |

## Questions and feedback

Find us on the VPC Discord in the [vpinfe](https://discord.gg/SFBfA6Te2A) channel, or open an [issue](https://github.com/vpinfe/vpinfe/issues).  [Troubleshooting](https://github.com/vpinfe/vpinfe/wiki/Troubleshooting#before-you-ask-for-help) says what to collect first.

## Acknowledgements

VPinFE was created by **@superhac**, who owns the project.  **@MizterB** is a maintainer.

- A special thanks to **@jsm174** for making VPX available to all these other platforms.  He's also a great mentor.  I learned a tremendous amount working with him on the vpx project and he is the epitome of the VPinball community.
- **@MajorFrenchy** is another great example of what the VPinball community is all about. He jumped in right away and provided invaluable testing and feedback.  And we can't forget his great video on using [VPinFE on the MAC](https://www.youtube.com/watch?v=YD4eZIqHypw)!  He also made the VPinFE logo and splash video!  The favicon is derived from his logo.  Thank you, thank you!!!
- Huge thanks to **@Gonzonia** for all his work on the Mac app bundle. This simply wouldn't have happened without his knowledge and contributions.
- A big high five to @evilwraith for making the ARM build!
- A big thank you to all the hard work and dedication the [VPS Team](https://virtualpinballspreadsheet.github.io/): (**@Dux, @Fraesh and @Studlygoorite**) has put into creating this great table finding resource! And they made it "open" so others can leverage it as they want.
- A big thank you to [Pinball Primer](https://pinballprimer.org/) for creating and sharing such a great rules and tutorial resource for the pinball community.

## License

[MIT](LICENSE).
