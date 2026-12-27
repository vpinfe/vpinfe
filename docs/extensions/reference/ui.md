# `ctx.ui`

What an extension offers a person.  You declare it and core serves it: you hand over fields, a
`rows()` function and a dialog object, and core mounts the routes the Manager reads.  All of it
needs the `ui:mount` capability, and every call here raises `ContractError` without it.  The
sections after this one describe each declaration in full.

A list, section, group, verb or action takes `tier=`, from `common.extensions.contract`: `PLAY`
for what a Remote pass may reach, `LIBRARY` when it says nothing, `PROTECTED` for what changes
the device and so needs a Confirm.  A single act or a `save` that differs from its surface
takes `@tier(...)` over the function.  The manifest's `tiers` must list `protected` where it is
used, and its `play` must name each surface put at `PLAY` (`list:scores`, `action:reset`).  See [Scopes and the gate](scopes.md#scopes-and-the-gate).

## `ctx.ui.settings`

`ctx.ui.settings(fields, *, check=None)`.  Required: `fields`.

Declare the extension's settings: a list of `{"key", "type", "default", "choices"}`, with
`min`, `max` and `unit` on a `number` and `wants` on a `path`.  The types are in the table
under [Fields](actions.md#fields).  Call it once.  See [Settings](settings-and-lists.md#settings).

```python
ctx.ui.settings(
    [{"key": "server", "type": "string", "default": "https://scores.example.com"},
     {"key": "region", "type": "select", "default": "eu",
      "choices": [["eu", "Europe"], ["us", "United States"]]}],
    check=lambda values: None)
```

A person sees the fields on the extension's page.  It raises `ContractError` if you call it
twice, repeat a key, use a type a settings page does not offer, give a secret a default, give a
select or a multi no choices or a default that is not one of them, give a number a default that
is not a number inside its limits, or pass a `check` that is not callable.

## `ctx.ui.settings_defaults`

`ctx.ui.settings_defaults() -> dict[str, str]`.

The declared default of each setting, by key.  `ctx.config.get` already falls back to these;
this is for code that wants the whole set.

```python
defaults = ctx.ui.settings_defaults()
```

It never raises, and is empty before `settings` is called.

## `ctx.ui.list`

`ctx.ui.list(key, rows, *, columns, area, title="", icon="", views=(), status=None,
acts=None, tag="", verbs=(), add=(), detail=None, save=None, tier=LIBRARY)`.  Required:
`key`, `rows`, `columns`, `area`.

Declare a list.  `rows()` returns the rows, each a dict.  See
[Lists](settings-and-lists.md#lists) for columns, views, acts, tag, verbs, add and
the pane (`detail` and `save`).

```python
ctx.ui.list("top", read_top, title="Example Scores", area="community",
            columns=[{"field": "name"}, {"field": "score", "kind": "number"}])
```

A person sees the list in the rail under `area`.  It raises `ContractError` for:

- a missing or unknown area, a missing key or columns, or a repeated key
- `rows` or `status` that is not a function
- `under` on any column but the identifier, or an unknown column kind
- a view on a column the list does not have
- `keys` on a column that is not a game or table, or `keys` other than `vps`, `vpinfe` or, on a game column, `vps_base`
- `name_from` on a column that is not a link, game or table
- `picture` or `icon` on any column but the identifier, or `picture` on a picture column
- more than one `identifier` column, or an `identifier` on a `state`, `chips`, `link` or `picture` column, or a list with no column that can be the row's name
- a `tag` on a list whose identifier is not a game or table
- a ranked view that sorts on anything but number or date columns, or on a list whose
  identifier is not a game or table
- a verb that is not a dict, has no key or a key already used, or carries a key core does not
  read
- a verb with more than one of `run`, `link` and `action`, or none of them
- `danger` or `needs` on a `link`, `danger` on an `action`, or `each` without an `action`
- an `add` that is not a key, or names one twice
- a `detail` or `save` that is not a function, or a `save` with no `detail`

After `register` returns, it also raises when the title matches a core page's title or another
running extension's list in the same area, and when a verb, an act or `add` opens a dialog the
extension never declared.

### Rail icons

A list, a panel, an action or a link wears the icon its `icon` names in the rail, one of these Material icon
names, and the extension icon where it names none.  A name that is not here raises
`ContractError` from `register`, and the error lists the names.

`analytics`, `bar_chart`, `build`, `bolt`, `calendar_month`, `campaign`, `chat`, `cloud`,
`computer`, `dashboard`, `download`, `emoji_events`, `event`, `extension`, `favorite`, `folder`,
`groups`, `history`, `inventory_2`, `leaderboard`, `link`, `list_alt`, `lock`, `map`,
`monitoring`, `music_note`, `notifications`, `person`, `photo_library`, `public`,
`receipt_long`, `rocket_launch`, `schedule`, `sell`, `settings`, `share`, `shopping_cart`,
`speed`, `sports_esports`, `star`, `storage`, `sync`, `timeline`, `trending_up`, `tune`,
`upload`, `videogame_asset`, `visibility`, `wifi`.

The set is `RAIL_ICONS` in `common/extensions/context.py`.

## `ctx.ui.section`

`ctx.ui.section(key, read, *, title="", icon="", save=None, acts=None, fills=None,
tier=LIBRARY)`.
Required: `key`, `read`.

Add an entry of the extension's own to its panel under Settings > Extensions, after Details
and Settings and before Actions.  `read()` answers what a [pane's](settings-and-lists.md#lists)
section does: `facts`, `fields` and `rows`, any of them.  Core draws them as it draws every
other panel.

```python
def read():
    return {"fields": [
        {"key": "boot", "type": "select", "label": ctx.t("section.boot.mode"),
         "value": MACHINE["boot"], "choices": [["play", "Play"], ["desk", "Desktop"]]}]}


def save(values):
    MACHINE.update(values)


ctx.ui.section("boot", read, save=save)
```

With `save(values)` the fields can be changed: each is written as it is set, with the keys that
changed, and core reads the section again to draw what was kept.  It is handed only keys the
section offers now, and it refuses a value by raising, as a pane's `save` does.  Something to
do is an action declared with `section=` this key: it is a line at the top of the section.

`read` may also answer `groups`, each `{"title", "facts", "fields", "rows"}` and drawn under its
title, and `busy`: true while something it shows is changing, which has core ask `read` again
every two seconds while the entry is open.  A fact may carry `act`, `{"key", "label"}`, a button
on its row that is off while the section is busy, and `lines` drawn under its value, each
`{"kind": "link", "text", "to", "job" or "place"}`, `{"kind": "chip", "text", "tier", "reason"}` or
`{"kind": "bar", "value"}` with `value` from 0 to 1, or `{"kind": "text", "text"}` for a
sentence under the value, and any of them may carry an `act` of its own.

A link line's `place` sends a person to a page of the Manager by name, and `of` says which
one: `launchers` (a launcher's `launcher_id` in `of`, or none for the list), `plugins` (that
launcher's Plugins section, `of` required), `backups` (no `of`) and `jobs` (a job's id in `of`, or none
for the list).  An act may answer `{"place", "of"}` in the same words to open one when a
button is pressed.  An extension names a place and never an address of the Manager, so a
place that moves keeps working.  A place that is not one of these, an `of` where the place
holds one thing, or none where it is needed, fails the answer.

A fact of the kind `backups` is the copies the extension keeps of one thing, drawn as the
Backups row of a game or a launcher is: a count and when the newest was taken, opening those
copies with Restore.  `subject` is the key the extension gave those copies in its
[listing](context.md#ctxbackups), empty where it keeps them for the extension as a whole.  It
takes no `value`, `act` or `lines`, and `label` defaults to Backups.  `of` names the thing the copies are of, as
the dialog's title reads it (`Backups of "Visual Pinball 10.9"`); it defaults to the extension's name.  Restore is
off while a table is playing.
An extension that cannot change its files does not offer the fact.  No other pane draws it,
and no other kind takes `subject`.

`acts` maps an act's key to a function, or to `{"action": key}` for a dialog the extension
declares.  A function answers nothing, a message, or `{"message", "caption", "url", "action",
"then"}`: `message` is shown with `caption` under it, `url` is opened in a new tab, `action`
opens that dialog, and `then` is `{"label", "act"}`, one button on the message that does another
of the section's acts, which draws it as a warning.  The section is read again after each act.  Acts are served at
`POST /api/v1/ext/<name>/sections/<key>/acts/<act>`.

`fills` puts core's line that gets what games are missing from the extension's Online sources
at the top of this section instead of in Actions, with `fills` under it as its help line, or
`section.<key>.fills` in the extension's catalog where it is empty.  Only one section may hold
it, and a second raises `ContractError`.

A person sees the entry in the extension's panel, in the order declared, named `title`, else
`section.<key>.title` in the extension's catalog, else its key, as words with no picture: `icon` is
accepted and not drawn, so the names in the panel line up.  `read` is asked
when the entry is opened, and served at `GET /api/v1/ext/<name>/sections/<key>`, changed with
`PUT` at the same address and `{"values": {...}}`, at the section's `tier=`.

It raises `ContractError` without `ui:mount`, for a key that is not lower-case words joined by
underscores or is declared twice, and for a `read` or `save` that is not a function.  After
`register` returns, it also raises when an action names a section the extension never declares.
`--check-extension` says each section it finds and reads it once.

## `ctx.ui.panel`

`ctx.ui.panel(*, area, icon="", title="")`.  Required: `area`.

Put the extension's whole panel in the navigation too, under `area`, as an entry drawn at full
width: Details, Settings, the sections of its own and Actions.  Without it the panel under
Settings > Extensions is its only home.  It can be declared once.

A person sees the entry under `area`, after core's own entries and the extension's lists (and
before About, in System).  It is named `title`, else `panel.title` in the extension's catalog,
else the extension's name, and drawn with `icon`.

It raises `ContractError` without `ui:mount`, for a missing or unknown area, and when called
twice.  After `register` returns, it also raises when the title matches a core page's title or
another running extension's entry in the same area.

## `ctx.ui.panel_group`

`ctx.ui.panel_group(subject, read, *, title="", icon="", section="", save=None, acts=None,
private_ok=False, tier=LIBRARY)`.
Required: `subject`, `read`.

Put a group on a game's panel (`subject` `"game"`) or on one table's (`"table"`).  With no
`section` it is a section of its own, after core's, named `title` and drawn with `icon`, one of
`RAIL_ICONS`.  With a `section`, one of `details`, `play`, `collections` or `guides`, it is drawn
at the end of that section of core's, under a heading of `title`.  `read(who)` answers the group's one section, the same `{"facts", "fields",
"rows"}` a [pane's](settings-and-lists.md#lists) section holds, and core draws it as it draws
the rest of the panel.  Answer None, or a section with nothing in it, and the group is not
drawn.

`who` is `{"game_id", "vps_id", "name"}`, and for a table also `{"table_id", "vps_file_id",
"version"}`.  A game marked Private is never asked about: core does not call `read` or `save`
for it, so the extension is not told the library holds it.  Declare the group `private_ok=True`
and core asks about Private games too, with `private` true or false in `who`; do it for a group
that curates the library and sends nothing out.  A game's group is also drawn on each
of its tables' panels, and a table's group only on a table's.

```python
def notes(who):
    return {"fields": [{"key": "note", "type": "string", "label": ctx.t("group.note"),
                        "value": ctx.config.get(f"note.{who['game_id']}")}]}


def keep(who, values):
    ctx.config.set(f"note.{who['game_id']}", values["note"] or "")


ctx.ui.panel_group("game", notes, section="play", save=keep)
```

With `save(who, values)` the group's fields can be changed: each is written as it is set, with the
keys that changed, and core reads the group again to draw what was kept.  It is handed only keys
the group offers now, and it refuses a value by raising, as a pane's `save` does.  A group
that is read often should be quick: core reads it each time the panel opens, without holding
the panel back.  A group that answers nothing leaves nothing in the panel, and one that raises
or cannot be read draws a single quiet line saying so.

With `acts`, a strip of buttons closes the group: a dict of `{key: function or address}`, or a
function of `who` that answers one.  A function is called with `who` when its button is pressed
and answers what to say, as a list's act does; an address is opened.  Each button's words are
`group.<subject>.act.<act>.label`.  The strip is drawn only while the group is.

The name is `title`, else `group.<subject>.title` in the extension's catalog, else the
extension's name.  The group is served at `GET /api/v1/ext/<name>/groups/game/<game_id>` and
`GET /api/v1/ext/<name>/groups/table/<game_id>/<table_id>`, changed with `PUT` at the same
address and `{"values": {...}}`, and its acts at `POST .../groups/game/<game_id>/acts/<act>`
and `.../groups/table/<game_id>/<table_id>/acts/<act>`.  Reading, `PUT` and the acts need the
group's tier, except that a group at Protected is read with Library and changed only with the
Confirm.

It raises `ContractError` without `ui:mount` or without `games:read` in the manifest's `scopes`,
for a `subject` that is not `game` or `table`, for a `section` or `icon` that is not in the set,
for a `tier` the manifest does not list, for a subject declared twice, for a `read` or
a `save` that is not a function, and for `acts` that are neither a dict nor a function.  `--check-extension` says each group it finds.

## `ctx.ui.verb`

`ctx.ui.verb(subject, key, run, *, label="", one=False, danger=False, private_ok=False,
tier=LIBRARY)`.  Required: `subject`, `key`, `run`.

Add an entry to the menu of the Games grid (`subject` `"game"`) or the Tables grid
(`"table"`).  It is drawn on a row, on a selection and on the panel's header, each time in a
block of this extension's own after core's, under the extension's name.  Bundled extensions'
blocks come first, then the others, each by name.  `run(who)` is called with a list of what
was chosen, each `{"game_id", "vps_id", "name"}` and for a table also `{"table_id",
"vps_file_id", "version"}`, and answers what to say, as an act does: a message, or
`{"message", "url"}` to open an address as well.  A game marked Private is left out of `who`,
and an entry with none left refuses, unless the entry says `private_ok=True`: it is then
offered on Private games too, and each item of `who` carries `private`, true or false.  Say it
only for an entry that sends nothing out of VPinFE, such as one that tidies the library.

```python
def flag(who):
    ids = set((ctx.config.get("flagged") or "").split(",")) - {""}
    ctx.config.set("flagged", ",".join(sorted(ids | {one["game_id"] for one in who})))
    return ctx.t("message.flagged", count=len(who))


ctx.ui.verb("game", "flag", flag)
```

With `one`, the entry takes a single game or table: with several chosen it stays in the menu,
dimmed.  With `danger`, core asks first and draws the entry last in the block, under a rule.
The words are `verb.<subject>.<key>.label`, `.tip` and `.confirm` in the extension's catalog.
A `label` you give is used as written, and the catalog is read for it only when you give
none.  The entry is served at `POST /api/v1/ext/<name>/verbs/game/<verb>` and `.../verbs/table/<verb>` with `{"targets":
[{"game_id", "table_id"}]}`, and needs the verb's `tier=`.

It raises `ContractError` without `ui:mount` or without `games:read` in the manifest's
`scopes`, for a `subject` that is not `game` or `table`, for a key that is not lower-case
words joined by underscores or is declared twice for the subject, and for a `run` that is not
a function.  `--check-extension` says each entry it finds.

## `ctx.ui.needs`

`ctx.ui.needs(kinds, read)`.  Required: `kinds`, `read`.

Ask for a person's attention on Overview, under Needs You, with the rows core's own checks
raise.  `kinds` names each thing you may ask for, and what a click on its row opens: exactly
one of `"list"`, `"section"` or `"action"`, naming something this extension declares, and an
optional `"tone"` of `danger`, `warm` (the default), `accent` or `muted`.  `read` is a function
core calls each time Overview is drawn.  It answers a list of `{"kind", "ids"}` or
`{"kind", "count", "token"}`, one for each kind that has something to ask for now, each kind
at most once.

```python
def waiting():
    return [{"kind": "to_review", "ids": [str(one["id"]) for one in flagged()]}]


ctx.ui.needs({"to_review": {"list": "queue", "tone": "danger"}}, waiting)
```

With `ids` the count is how many there are, and a person who sets the row aside sees it come
back when an id joins that they had not set aside.  With only a `count`, give a `token` (a string,
or a list of them) that changes when the need does, such as the version an update is for: the
row stays away until the token is another.  Without a token the row is set aside against its
kind, and a row for a kind that answers a count of nothing is not drawn.

A person sees the row among core's own, with the extension's name where the count of an item
would be, and Dismiss, Undo and Show Again (under Dismissed) like any other row.  Stop Checking is there
too, worded for the row alone ("Only this row from" the extension): it stops this kind from this
extension, moves the row to Dismissed with Check Again, and survives a restart.  The extension is
still running, and switching it off in Settings stops all of it.  What a dismissal recorded is kept while the extension
is stopped or its `read` fails, and is dropped once it answers without it.  A click on an
`action` opens the dialog over no rows, and Overview is drawn again once it closes.

A kind may also say `"counts": True`, so what it holds adds to the number on the Extensions
entry in the side menu and shows as a chip on the extension's own row, and `"launcher": True`,
so its answer may name `launchers`, the ids of the launchers it is about, and each launcher's
panel shows a line with a button that opens the section the kind names.  Either way the kind
also gives `"skip"` and `"stop"`, functions core calls from the row's menu: `skip(covered, on)`
for Skip This Version or Dismiss and `stop(on)` for Stop Checking, each called with `on` false
to take it back.  Core records nothing for such a row, so the extension is the one place that
knows what was skipped or stopped.  An answer may carry `names`, a list of what the need is
about, such as versions, which every word of the need is given as `names` beside `count`, and a
launcher kind may carry `values`, a dictionary of the text to show beside that launcher's line,
by launcher id.

The words are `need.<kind>.label`, required, given `count` so it can have plural forms, and
`need.<kind>.says`, in the extension's catalog.  A counted kind adds `need.<kind>.chip` (the
chip on its row) and `need.<kind>.names` (its part of the tooltip); a launcher kind adds
`need.<kind>.launcher.label`, `.launcher.line` and `.launcher.button`; `need.<kind>.skip` is
the menu word for skipping, and `need.<kind>.skip.says` the line under the Undo.  A `read` that raises, or answers a kind that
was not declared or a shape that is not a list of kinds with ids or a count, leaves out only
this extension's rows, and Overview says that what extensions ask for could not be read.  The
Manager reads every running extension's rows from `GET /api/v1/extensions/needs` (needs
`instance:read`).

It raises `ContractError` without `ui:mount`, when called twice, for `kinds` that is empty or
not a dict, for a kind that is empty or has a `:`, `/` or a space in it, for a kind that does
not name exactly one of `list`, `section` and `action`, for a `tone` that is not one of the four,
for a `skip` or `stop` that is not a function, for a kind with `counts` or `launcher` and not
both, and for a `read` that is not a function.  The same check as for any declaration refuses a kind that
opens a list, section or action the extension never offers.  `--check-extension` says each kind and
calls `read` once.

## `ctx.ui.kept`

`ctx.ui.kept(key) -> dict | None`.  Required: `key`.

The last good read core keeps of one of this extension's lists: `{"rows": [...],
"read_at": "<UTC time>"}`, or None before the first good read.  Use it to have your list at
start, before core's first read and whether or not the service answers.

```python
kept = ctx.ui.kept("top")
if kept is not None:
    cache.load(kept["rows"], kept["read_at"])
```

It raises nothing beyond the `ui:mount` check.

## `ctx.ui.action`

`ctx.ui.action(key, dialog, *, label="", description="", icon="", section="",
add=(), menu=(), private_ok=False, hidden=False, tier=LIBRARY)`.  Required: `key`, `dialog`.  It raises
`ContractError` for a `tier` the manifest does not list.

Offer a dialog that core shows.  `dialog` is an object with `ask(step)` and, as far as the
action needs them, `check`, `act`, `run` and `progress`.  See
[Actions and dialogs](actions.md#actions-and-dialogs).

```python
class Reset:
    def ask(self, step):
        return {"confirm": ctx.t("action.reset.confirm")}

    def run(self, values):
        return ctx.t("action.reset.done")


ctx.ui.action("reset", Reset())
```

A person sees a line, with `icon` (a play mark where there is none), the action's name and
`description`, and it opens the dialog.  With no `section` it is under Actions, the last entry
of the extension's panel, which is there only while some action is not placed.  With a
`section`, the key of one declared with `ctx.ui.section`, it is a line at the top of that
section instead.  A list can open the same dialog from a button above it, from a verb or from
an act.  It raises `ContractError` for a key that is empty or already used, or a `dialog`
without a callable `ask`, and after `register` returns for a `section` the extension never
declares.

`add` and `menu` offer the action in more places than its own line.  Each takes one name or
several.

- `add=` names the pages whose **+** offers it: `games`, `tables`, `media`, `assets`.  A **+**
  that an extension adds to becomes a menu: VPinFE's own entry first, then a block for each
  extension under its name, bundled ones first.  The dialog opens with nothing chosen, and the
  page is read again once it has run.
- `menu=` names `game`, `table` or both.  The entry is in the menu on a line, on a selection
  and on the panel's header, in the extension's block after its verbs.  It opens the dialog once
  for each game or table chosen, with **Skip** and **Stop** where there are several, and hands
  it that game as [`who`](actions.md#for-a-game) (`table_id` is filled from a table's menu).
  It needs `games:read`, as a verb does.
- A Private game is left out, and the entry is not offered when none is left, unless the action
  says `private_ok=True`.  `private_ok` without `menu` is refused.

`hidden=True` draws no line at all: the dialog opens only from an act of a section, answered
as `{"action": key}`, or a verb of a list.  With `section`, `add` or `menu` it raises
`ContractError`.

The action's own line says where else it is offered, under its description: *Also in Games,
under +, and in a game's menu*.  An unknown page or subject, `private_ok` without `menu`, and
`menu` without `games:read` raise `ContractError`.

```python
ctx.ui.action("import", Import(), add=("games", "tables"))
ctx.ui.action("scores", Scores(), menu="game")
```

## `ctx.ui.link`

`ctx.ui.link(key, url, *, area="", icon="")`.  Required: `key`, `url`.

Link to a page of your own, for an extension that has more than VPinFE draws: a hardware
tool's web page, a service's dashboard.  `url` is an address, or a function that answers one
each time the Manager draws it.  `{host}` in it is filled with the host the Manager was opened
at, so `http://{host}:9090/` reaches a port of the extension's own from a laptop as well as at
the VPinFE device.  Only `http://` and `https://` are drawn.

```python
ctx.ui.link("console", "http://{host}:9090/", area="system")
```

A person sees the link in a menu at the end of the title of the extension's page, in Settings.
With an `area` (`library`, `frontend`, `community` or `system`, as a list's) it is also an
entry in that group of the rail, after core's own and after the extension's lists (and before
About, in System), drawn with `icon` from [Rail icons](#rail-icons) and with a mark that it leaves the Manager.  Every link opens a new tab, with `noopener` and `noreferrer`
whatever the address, so the page it opens cannot reach back into the Manager.  Nothing is drawn
while the extension is stopped, and a function that raises, or answers something that is not a
web address, leaves out only its own link.  The words are `link.<key>.label`, required, and
`link.<key>.tip`, in the extension's catalog.

It raises `ContractError` without `ui:mount`, for a key that is empty or already used, for an
`area` that is not one of the four, and for a `url` that is neither a function nor a web
address.  A function's answer cannot be checked until it is asked, so `--check-extension` asks
it and fails the extension if the answer is not a web address.

Put a page of your own on another site or on a port of its own.  A page served from VPinFE's
address would run as the Manager, so [what core serves](served.md#what-core-serves) answers
anything under `/api/v1/ext/` as a page with no origin of its own.  Anything the page on your
own port changes should sit behind its own sign-in, as VPinFE does not guard a port it did not
open.

## `ctx.ui.account`

`ctx.ui.account(*, read, write=None, acts=None, card=None, read_card=None, available=None,
label="", cards=(), marker="", consent=(), sends_picture=False)`.  Required: `read`.

Say that a player can hold an account with this extension.  Call it once.  See
[Accounts](accounts.md#accounts).

```python
ctx.ui.account(
    read=lambda player_id: {"user_id": "", "claimed": False, "acts": []},
    write=lambda player_id, values: ctx.players.set_account(player_id, values),
    consent=(ctx.t("account.consent.id"),))
```

A person sees the account in each player's panel under Frontend > Players.  It raises
`ContractError` for a second account, a `read` that is not a function, an empty card type, a
marker that is not a plain name, `cards` without `read_card`, or an act that is not a function.
