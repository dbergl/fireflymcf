---
name: build-firmware
description: Use when an RV owner wants to change what their Firefly / Spyder multiplex touch panel (Jayco and similar coaches) shows or does — rename, move, recolour or add a button, change a tap or hold, show a bus value — or asks for an mcf.bin / firmware file to put on a USB stick.
---

# Build a custom Firefly firmware

Turn an owner's description into a flashable `mcf-<name>.bin`, compiled from **their own** stock
`mcf.bin` with the `fireflymcf` CLI. This plugin installs it: at every session start its hook
puts the release matching the plugin's version in the plugin's own data folder and leaves one line
in your context, `fireflymcf X is installed for this plugin: run PATH`. Run that PATH wherever
this skill or a command says `fireflymcf` (`F=PATH` below; `fireflymcf-tankpatch` and
`fireflymcf-g12flash` are beside it). When the line says it did not install, it gives the `pip
install` command to run by hand; do that. Without the line (the hook did not run), install it
from GitHub with `pip install "fireflymcf[full] @ git+https://github.com/dbergl/fireflymcf.git"`
(a release: end the URL `fireflymcf.git@v0.14.0`). Never install it by its bare name: a PyPI
package of that name would not be this project. The panel checks checksums,
not whether the content suits the coach, so a build must be right by construction and described
honestly. One change you can stand behind beats four you guessed at.

**Unofficial, no warranty.** fireflymcf is not affiliated with, endorsed by or supported by
Firefly Integrations, Jayco or any maker, and comes without warranty of any kind. Say so when an
owner asks what they are running.

## What you need first

1. **The owner's stock `mcf.bin` and `cli.bin`**, from Firefly for this coach. Never another
   coach's file or an example. Record `sha256sum mcf.bin`.
2. **The floorplan code and fitted options.** `fireflymcf options mcf.bin` ends with the build's
   floorplan codes (`WD`, `RT`, …). They decide what each page draws. Record them with
   `fireflymcf coach-config mcf.bin -o coach.json --floorplan WD [--option NAME]...`, or from
   a `candump -L` log of the bus with `--capture LOG` (the coach's own settings). Ask; if you
   cannot, render every listed floorplan, change each variant the page draws, and say so.
3. **Whether stock is what the coach runs now.** A build replaces GuiCode and GuiData together, so
   it erases any earlier custom build. If the owner says a recipe is running, compiling it from
   their stock reproduces that build; to compare against the image they flashed, ask for its file.
   Work only from the files the owner points you at: never search the computer for other
   firmware, builds or captures. A file found elsewhere is not known to be this coach's, and the
   owner did not offer it.
4. Each request restated as one line. Anything that reads two ways (which "blue", which button)
   is a question, not a guess.
5. **Whether the project already has user ops** (an `ops/` folder beside the `*.ffproj.json`, or
   `ext_ops` in it): `$F ops --project P.ffproj.json` lists them from their manifests without
   running them. A project with user ops is built with the `write-new-op` skill's rules: read
   every op in full before anything runs it, the risk statement, `--allow-user-ops`.

## Inspect (all read-only)

```bash
F=fireflymcf; M=stock/mcf.bin          # F=the PATH the plugin's hook printed
$F doctor $M                          # build name, sections, interlocks, tank broadcasts
$F pages $M                           # each screen: --root index, --page name, header
$F labels $M --containing "Pump"      # every record with that text, by object index
$F pins $M                            # each G12 output: status cells and consumers
$F bus-map $M --name "Pump"           # what a control sends and shows; no --name: summary
$F patch $M /dev/null --list-colors   # the only colours a recolour can use
$F ops                                # every change the engine can make; `$F ops NAME` for params
$F render $M work/home.png --page home --config coach.json --placements work/home.json
```

`labels`, `pages`, `pins`, `bus-map`, `options`, `doctor`, `ops`, `validate`, `compile` and `verify` take
`--json` when you want to parse the output.
`--page` takes `home electrical lights climate settings options outputs floorplan`, or use
`--root N`. `--page` finds a page by its header text, so on a build that renamed a header use
the `--root` that `pages` printed for stock. The hit map's `placements` list gives each drawn record's `obj_index`, `box`, `label`,
`wtype`. Look at the PNG.

- **Object indices come from the owner's file, under their floorplan.** One caption often lives
  in several objects (floorplan variants, switch arms): HOME's "Water Pump" is object 295 under
  `WD` and 293 with no floorplan. Find every copy with `labels` and decide which to change.
- **An output number needs proof.** Render `--page outputs` (the panel's G12 OUTPUTS list) under
  the owner's floorplan and read `pins`. If the owner's number is named for another load there,
  stop and ask: a wrong channel switches the wrong load. `add_button` and `wire_button` refuse
  a named output (`NAMED_OUTPUT`); pass `allow_named_output` only after the owner confirms.
  The firmware also holds other numbered lists (other modules' diagnostics); an installer's
  number may come from one of those, so ask which module it is on.
- **Every bus number comes from a tool run on the owner's file**, never from memory or the
  RV-C spec: a tank instance, G12 channel, DGN or source address. Builds can differ. For any
  question about a message the panel receives or sends (what it does with it, which control
  sends it, what the panel calls it), run `$F bus-map $M` (a summary; `--name "water pump"`
  for what the panel calls that, `--dgn X` for one DGN, `--json` for all of it) and quote it; its RV-C name is the specification's, not Firefly's. Tank
  instances: `doctor` lists what this file's G12 broadcasts on `1FFB7` TANK_STATUS, and
  `fireflymcf-tankpatch MCF` (report-only without a tank flag) is the tool that silences
  them (op `suppress_tank_status`). Quote that table. Its panel name is the caption the
  panel draws on the gauge each instance feeds, read from the file; the RV-C name is only
  the standard's for the number. Name each tank by its panel name. Where the panel name is
  `-` (no gauge traced), use the RV-C name and tell the owner it is the RV-C
  specification's name, which may not match what Firefly calls that tank. Where the two
  disagree, a panel name lists variants (`GREY / GREY1`), or the owner's floorplan draws
  no such gauge, ask the owner before silencing it.
- **A number or quantity the owner names: search every page before saying it does not
  exist.** Run `labels --containing` on the owner's words across every page `pages` lists,
  hidden diagnostic pages included (PROBE TANK DIAGNOSTICS shows each tank's "ADC Raw Value"),
  and `bus-map --name` on the quantity, and compare the number's size with what each candidate
  holds. A tank "above 62000" is the raw 16-bit ADC count on `0BFC1` (high = empty; the gauge
  reads 0 % from 54000 up, PC.10), not the 0-100 % gauge. Two sessions missed it, and one told
  the owner the condition could never be true.
- **Check the target is the control, not its container.** An object index can be a whole card
  of controls. `recolor` refuses one (`CONTAINER`); other ops may not, so compare the record's
  `box` in the hit map with the control you mean, and diff the render.
- **Map each request to an op** with `$F ops`. `$F ops NAME`'s `verified:` lists the firmwares a
  coach has run it on; `none`, a list without the coach's firmware, or a status of
  built-not-flashed means no coach on this firmware has run it: use it only if the owner agrees
  to be first. An op this coach already runs in its current build carries no new risk; say so
  instead of asking again.

**When no op or combination of ops does it**, say which part of the request is missing and
hand off to the `write-new-op` skill: it checks composition once more, then writes a user op
(a folder of Python the engine gates and the emulator tests) with the owner's agreement. A user op
has no hardware record, so it is never the quiet answer to a request an existing op covers.

**Say up front what cannot be done:** a value the panel never receives (the file holds widgets,
not data); a colour not in `--list-colors`; floorplan option defaults (emitted by code, not
stored); an op that refuses this build (ops written against 13.6 check its bytes). Never work
around a refusal. An `allow_*` parameter is an acknowledgement the owner gives, not a fix.

## Custom artwork (a logo or icon)

The panel draws an icon as a **glyph**: one colour (the control's ink), 16 levels of coverage. The
owner's picture supplies only the shape. `glyph-import` turns PNG, JPEG, SVG, WebP, GIF, BMP or
TIFF into `install_glyph` parameters and compiles them against the file before printing them.

1. **Find the target.** Render the page with `--placements`. An icon is a `wtype` 11 record:
   its `font` is the slot and its `label` the character drawn. `$F glyph-import $M --list` lists
   the 4bpp slots and their cell heights. Logos go in a big cell (13.6: slot 27, 128 px); small
   rail icons in slot 24 (48 px, which needs `--claim-block`).
2. **Import:**
   `$F glyph-import $M logo.png --slot 27 --height 64 --as-op --id logo --out work/logo.json --preview work/logo-preview.png`.
   It trims the art to its ink, shrinks it to fit the cell (`--height`/`--width` to size it to the
   button), centres it vertically, and takes the font's first free character unless `--char` is
   given. **Look at the preview, and show it to the owner**: it is what the panel will draw.
3. **Put it on a control.** Paste the op into the project. Then point an existing icon at it
   with `set_icon` (`slot`, `char`, and `current` when the object holds several icons), or
   make a new button with `add_glyph_button` + `wire_button`. A character that already holds a
   glyph is never overwritten (`GLYPH_OCCUPIED`), so a new logo goes on a free character and
   the control is repointed.

What the picture needs to be:
- **Best: transparent background** (PNG, WebP, SVG). Transparency is the mark; colours are ignored.
- **An opaque image** (JPEG) works when its background is one plain colour: dark marks on a light
  background, or light on dark (`--ink dark|light` overrides the guess).
- **A photo is refused**: no plain background, no mark to find. Ask for the logo file.
- **Thin detail vanishes when small.** At 48 px a wordmark is a smudge; check the preview.

A glyph that is large *and* detailed can exceed what a grown build's GuiData takes
(`RELOCATE_REFUSED`); a smaller `--height` makes a smaller record.

## Generic RV-C buttons and status lights

For a control the owner wants that stock lacks (a thermostat button, a mode readout), build it
from `add_rvc_button`, `add_button_status`, `add_button_states` and `add_enum_label` rather
than a one-off patch.

- **An RV-C command is a fixed payload.** `add_rvc_button` sends it from SA 0x9F at priority 6,
  as a tap, a hold (1-15 s), both, or a `toggle` pair (on and off payloads). The panel cannot
  compute a value, so "set to 72" is a button per value, not a stepper.
- **Light a button from the bus** with `add_button_status` (blue off, cyan on). A `toggle`
  button must be named by a LATER status entry, or compile refuses it (`TOGGLE_UNDRIVEN`).
- **A unit with more than two states** (a mode, a fuel source, a fan speed): an
  `add_rvc_button` `cycle` (one payload per state) and a LATER `add_button_states` entry giving
  each state's match, caption, icon and colour, or compile refuses it (`CYCLE_UNDRIVEN`). Each
  tap sends the state after the one the unit reports. A `display: true` button sends nothing
  and only shows the state.
- **An RV-C temperature as degrees F:** `add_register_readout` with `sub 8167, mul 9, add 7,
  shift 4` and format places 1 (tenths of a degree F).
- **`ge` and `ne` need `valid_max`** on a whole-byte or u16 source (compile refuses them
  without it). An RV-C byte reads 0xFF or 0xFE when not available, which both would read as on;
  set `valid_max` to 0xFA so those read off.
- **Show a value as a word** with `add_enum_label` (a table of values and words).
- **Put static text on a page** (a caption, a heading) with `add_text_label`; `\n` starts a
  second line.
- All five are unverified: compile needs `--allow-unverified` and the owner's agreement to be
  first on the coach.

## Author, validate, compile

```json
{"schema": 1,
 "base_sha256": "<sha256 of the owner's mcf.bin>",
 "build_name": "Jayco B-Van V13 pump-rename",
 "ops": [{"id": "pump", "type": "rename_label",
          "params": {"object": 295, "old": "Water\nPump", "new": "Pump", "align": "center"},
          "note": "owner asked for the short name"}],
 "preview": {}}
```

`fireflymcf schema` prints the file's JSON Schema. `build_name` is what the boot menu lists:
keep the vendor prefix; make it distinct from stock and from earlier builds. **Before choosing
the name and its number, read what the owner already has:** every `build_name` in the
project folder's `*.ffproj.json` files and build sidecars (`build/*.json`, `<build>.json`), and
the `mcf-*.bin` file names beside them; take a number above the highest. When the folder does
not settle it, ask. Two sessions reused a build number the owner already had. Ops apply in order;
`{"ref": "<id>"}` names an earlier op. Every change goes in one project, compiled from stock.
Never patch a patched file.

**Changing a build the coach already runs:** copy that build's project and append the new ops
(a renamed page header goes last: ops before it find the page by its stock name). Never start
from stock alone, which would drop every earlier change.

```bash
$F validate pump.ffproj.json $M --require-verified    # every gate; writes nothing
$F compile  pump.ffproj.json $M -o build/mcf-pump-rename.bin
```

A failure names the op id and an error code (`$F ops NAME` explains it), sometimes with an `offer`.
`compile` refuses a project with an unverified op; add `--allow-unverified` only after the owner
has agreed to be first.

Each op lists the firmware it has been tested on (`$F ops NAME` shows `firmware:`, marking any
that no coach has run). An owner on 14.x has a stock image fireflymcf identifies, and a build for
it uses only the ops that list 14.7. `UNSUPPORTED_FIRMWARE` means "not yet on this firmware": tell
the owner, and never work around it by editing another build's addresses or switching the base
image. `--allow-unverified` is per firmware: it covers an op unverified on the owner's firmware,
not one that is simply unsupported there.

Ops that show live status add a routine that runs on every screen refresh. A project may chain 16;
the 17th refuses with `TICK_CHAIN_FULL`. The panel has no such limit; it is a budget on per-refresh
work. When a build needs more, tell the owner, then add `"tick_chain_limit": N` at the top level of
the project (beside `build_name`), with N the count the error names. Don't raise it in advance.

**Projects from before 0.14** allocated display cells from rows a level fill uses as its size (a
battery fill can draw to the bottom of the screen). From 0.14 those ops grow fresh rows instead,
and the instances that do report unverified. A pre-0.14 project compiles to new bytes. To rebuild
the exact image a coach already runs, add `"legacy_spare_rows": true` at the top level, and say
that build keeps the old rows. Never add it to a new build.

**User ops** (`user:` types) are refused (`USER_OPS`) until `--allow-user-ops` is given, which is
separate from `--allow-unverified`. Before the first build that runs one, give the owner the risk
statement word for word, then pass the flag:

- an op that changes only the panel: "This changes what your panel shows or sends. Worst case the
  panel draws wrongly or a button misbehaves; you can always flash your stock mcf.bin from USB to
  undo it."
- an op that changes the G12, or makes the panel send what the G12 acts on: "This changes your
  G12 configuration, which drives real loads: pumps, slides, heaters, lights. A mistake can switch
  something on or off when you don't expect it. Do you want to go ahead?" Only on a yes:
  `$F op accept P.ffproj.json user:<name> --g12`.

Then verify with the emulator as well: `$F verify NEW.bin $M --config coach.json --emulate
--project P.ffproj.json --allow-user-ops` runs each user op's `emu_test.py` and records the
result in the sidecar. The `write-new-op` skill has the details.

## Verify the whole build, not only your change

```bash
$F verify build/mcf-pump-rename.bin $M --config coach.json   # every page, ~1 min
```

For a change to an earlier build, also run `$F verify NEW.bin PREVIOUS.bin --config coach.json`:
only the new ops' changes may differ (a grown label also moves GuiCode's pointers past it and
its checksum). Every checksum must verify whatever the size.

It lists each section, every differing byte run by region (build name, checksum, GuiData object
N), every object changed or added, and every page whose render changed, with the changed area.
Account for **each** line: a run, object or page an op did not mean to change is a defect, not a
side effect. Exit 1 (a checksum that fails, a byte nothing claims, an unexplained run, a page that will not render, a
build name equal to stock's) means do not hand it over. Also read the compile manifest: each line
is an op checking itself on the finished bytes. A `remove_records` or `move_element` line ends
`; moved N record(s), restyled N, gone N, new N on roots ...: ...`. Those are the records the op
changed although the recipe did not name them (the `.bin.json` sidecar's `shifts` lists each
one). Account for every one: compensate with a `move_element`, or use `move_control`, and pin
the result with `assert_layout`. Look at the changed pages' PNGs
(`$F render`).

## Hand over

The owner's message has **every** slot below, in this order:

1. **File:** path, SHA-256, and the build name the boot menu will show.
2. **Done:** each change in the owner's words. **Not done:** each request left out, and why.
3. **Unverified:** ops no coach has run yet, or "none". **Every user op** is listed here by
   type, version and folder hash (the sidecar's `user_ops`), with what it changes, that the owner
   accepted it after the risk statement, and its emulator result, exactly one of "emulated, not
   flashed", "not emulated: <reason>" or "emulator test FAILED: <reason>".
4. **Replaces:** it replaces everything the panel runs now, including any earlier custom build.
5. **Flash:** FAT32 stick → folder `SpyderConfig` → the build, the stock `mcf.bin` and `cli.bin`
   inside (the loader needs `cli.bin`) → power-cycle the panel → choose the build → touch each
   unit that asks to update → let it finish.
6. **Recover:** power-cycle with the stick in and choose the stock `mcf.bin`.
7. **Check at the coach:** what to look at, and the questions still open.

A later change is a new op in the same project, recompiled from stock.
