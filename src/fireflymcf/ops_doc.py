"""Generator for `docs/RECIPE-OPS.md`: the reference for every recipe op.

The parameter tables come from each op class's `PARAMS` JSON schema and the error codes from
its docstring, so they cannot drift from the code. The one-line purpose, the edit class and
the hardware status are curated in `OP_NOTES` below; `tests/test_ops_doc.py` fails when an op
is registered without a note, and when the committed document differs from this output.

Regenerate (also writes `schema/ffproj.schema.json`, `project_schema`):

    python3 -m fireflymcf.ops_doc
"""
from __future__ import annotations

import inspect
import json
import re
from pathlib import Path

from . import recipe

DOC_PATH = Path("docs/RECIPE-OPS.md")

# Edit classes, in the order the document presents them.
CLASSES = [
    ("same-size", "Same-size edits",
     "Bytes change in place. Nothing moves, so no pointer needs repair. Lowest risk."),
    ("structural", "Structural edits (GuiData relocation)",
     "Records are inserted or replaced and every shifted pointer is repaired by "
     "`relocate.py`. Five gates re-derive each repair from the output."),
    ("guicode", "GuiCode-growing edits (authored ARM code)",
     "A routine is appended to the GuiCode section and chained onto the per-tick hook. "
     "Each routine is byte-identical to a coach-proven form apart from its chain target."),
    ("g12", "G12 section edits",
     "Confined to the G12 section, which the bootloader flashes on its own."),
    ("handle", "Handles (no byte change)",
     "Name something in the stock image for later ops to reference. The image is unchanged."),
]

# name -> (class, purpose, hardware status, where the proof is)
_SHIFT_NOTE = ("The build reports what else it changed on the page (its manifest line ends "
               "`; moved N record(s), restyled N, gone N, new N on roots ...`, and the sidecar "
               "has `shifts`); for a recipe that should refuse "
               "instead, bracket it with `assert_layout` (`snapshot`, then `unchanged_since`).")

OP_NOTES: dict[str, tuple[str, str, str, str]] = {
    "rename_label": ("same-size",
        "Replace a label's text. Same-size by default (padded to the field); a longer text "
        "relocates when `allow_grow` is set.",
        "Flashed. Grown label PC.18.", "`docs/HARDWARE-VERIFIED.md`, `BUS-BASELINE.md` PC.18"),
    "move_element": ("same-size",
        "Set one record's geometry fields (x, y, width, height) inside an object. "
        + _SHIFT_NOTE,
        "Flashed.", "`docs/HARDWARE-VERIFIED.md`"),
    "set_corner_radius": ("same-size",
        "Set a rounded widget's corner radius (its fifth geometry slot); `\"pill\"` sizes it to "
        "half the shorter side. An object shared by several pages changes on all of them.",
        "UNVERIFIED on a coach. Emulator: firefly-emulator draws the pills on HOME "
        "(2026-11-02, a restyled HOME).", "`docs/HARDWARE-VERIFIED.md`"),
    "set_record_color": ("structural",
        "Set one colour field of a record to any mode: dark or white ink on a label (`fillA`), "
        "a coloured box behind it (`fillB`), an inline RGB, a colour-table or palette index. "
        "Same-size between valueless modes; adding a value grows the object.",
        "UNVERIFIED on a coach. Emulator: dark captions and the coloured nav-rail segments "
        "draw (2026-11-02).", "`docs/HARDWARE-VERIFIED.md`"),
    "fill_to_capsule": ("structural",
        "Turn a plain rectangle fill into a rounded capsule of the same colour and box, adding "
        "the radius slot.",
        "UNVERIFIED on a coach. Emulator: HOME's header draws as a capsule (2026-11-02).",
        "`docs/HARDWARE-VERIFIED.md`"),
    "move_attach": ("same-size",
        "Move where a page attaches a child object (its wtype-5 attach record).",
        "Flashed.", "`docs/HARDWARE-VERIFIED.md`"),
    "set_font": ("same-size",
        "Change a record's font slot. The selector is persistent: later records inherit it.",
        "Flashed.", "`docs/HARDWARE-VERIFIED.md`"),
    "set_icon": ("same-size",
        "Repoint an icon record's font slot and/or character; optionally blank the caption.",
        "Flashed (the Starlink button).", "`docs/HARDWARE-VERIFIED.md`"),
    "set_theme": ("same-size",
        "Replace the colour scheme: the six chrome colours GuiCode's theme-init forms at boot "
        "(bg, panel, button, header, rail, active), every GuiData inline field and mode-6 "
        "palette entry that holds them, and optionally the tank wells' colour. Runs after every "
        "op that names a colour by RGB, before a header rename.",
        "Flashed and verified on the reference coach 2026-11-02 (owner): palette change "
        "confirmed. On 14.7, emulated 2026-11-07: no stock role colour on any rail page.",
        "`docs/HARDWARE-VERIFIED.md`; firefly-firmware `docs/BUILD-LOG.md`"),
    "recolor": ("same-size",
        "Repoint a button box's fill index to another colour in the firmware palette. A "
        "`selector` (`move_element`'s wtype/label/nth) names the record when an object holds "
        "more than one mode-7 box. `role` (default `fillA`) picks the colour field: `fillB` "
        "is a label's or readout's background.",
        "Flashed. With a `selector`, or a `role` other than `fillA`, UNVERIFIED (bench check: "
        "the selected field, and only it, repaints).", "`docs/HARDWARE-VERIFIED.md`"),
    "remap_channel": ("same-size",
        "Make a labelled control command a different G12 output channel.",
        "Flashed with `move_display_list` (PC.13-16). The default indicator retarget is "
        "UNVERIFIED.",
        "`BUS-BASELINE.md` PC.13-PC.16; `CompileResult.unverified`"),
    "set_binding_bytes": ("same-size",
        "Rewrite chosen wire payload bytes of a command group's existing bindings, asserting "
        "each old value.",
        "UNVERIFIED. Bench check: the arrows send instance N in both variants (candump).", "`newbutton.binding_payload`"),
    "tank_heater_names": ("same-size",
        "Widen the tank-heater diagnostic-name whitelists so floorplan WD names all four rows. "
        "Trade: SY loses Grey, WT loses Black.",
        "Flashed. PC.18b.", "`GUICODE.md` Finding 35"),
    "remove_option_interlocks": ("same-size",
        "Stop an OPTIONS row writing another row's selector (13.6: Progressive Inverter "
        "and the generator mode). Refuses on 14.7; no-op on 11.23.",
        "Flashed. PC.21 shows the G12 does not re-impose it.",
        "`GUICODE.md` Finding 50, `docs/SETTLED-FINDINGS.md`"),
    "split_hold_region": ("structural",
        "Split a control's touch region into a tap strip and a hold strip, the hold routed "
        "to a screen.",
        "Flashed. PC.22.", "`CONTROL-BEHAVIOR.md` §9, `docs/SETTLED-FINDINGS.md`"),
    "add_button": ("structural",
        "Add a boxed button wired to a G12 pin, on HOME or, with `at`, at a free spot on any "
        "page: status cell bound, command group allocated on the target channel.",
        "Flashed 2026-08-17. On 14.7, emulated 2026-11-09 (HOME, pin 15): the button draws "
        "only once the pin's first status arrives, and a tap sends one `1FEDB` toggle. Under "
        "the emulator's configuration it changes no pixel outside its box; with slot 102 = 1 "
        "the default spot covers the Star Link button and its touch region (reported, "
        "2026-11-09; with the coach's settings naming slot 102 = 1 it refuses). On 14.7 slots "
        "11 (the battery card), 12 and 319 are derived from the options where 14.7's routine "
        "is located (`GUICODE.md` Finding 92); settings that name no generator mode mean none "
        "(2026-11-11): slot 33 is derived 0 and slots 11 and 12 follow (11 = 3 whenever "
        "Lithionics, slot 105, is on, which the routine tests first), so a coach with AGS or "
        "AES must name its mode for those arms to be checked. A 14.7 add_button compile needs `--allow-unverified`, the op being "
        "emulated there, not hardware-verified. The placement "
        "gate checks the arms the coach's settings draw when the build has them, and every arm "
        "of a switch they leave out, one switch at a time (2026-11-09: all 6,336 combinations "
        "at the 13.6 default spot under the reference coach's settings found no overlap the "
        "per-switch check misses). A slot the settings name is taken as stated, a live one too "
        "(the sidecar's `coach` lists those as `pinned`); derived slots (13.6's 37, 6, 7 and 453, "
        "14.7's 33, 11, 12 and 319) are added only on an image that carries their routine byte "
        "for byte; elsewhere a switch they would drive is unnamed until the settings name its "
        "slot. Refuses on 11.23 (`UNSUPPORTED_FIRMWARE`); the image has no button template form, "
        "so with the firmware gate bypassed it refuses `GRAMMAR`.",
        "`docs/HARDWARE-VERIFIED.md`"),
    "add_glyph_button": ("structural",
        "Clone a donor control into a bare button shell on a page, sized w x h, unwired.",
        "Flashed (the Starlink button). Must be followed by `wire_button`. On 14.7, emulated "
        "2026-11-08 (with `wire_button`, donor 214): the clone draws at its place, changing no "
        "pixel outside its records, and a tap sends only the wired output's toggle.",
        "`newbutton.py`, `docs/HARDWARE-VERIFIED.md`"),
    "add_voltage_battery": ("guicode",
        "Clone a stock battery graphic beside another and drive it from a bus voltage: "
        "isolate the clone's colour, gauge-level and value cells onto fresh SRAM, feed "
        "them from a per-tick routine that recolours the body green/red at a threshold "
        "and levels its fill over a voltage window, then reposition the pair and add "
        "the label the donor lacked. Ships as the coach 48V battery beside HOME's "
        "chassis 12V battery (object 902): sourced from `DC_SOURCE_STATUS_1` instance "
        "1, red below 50.4V / green at or above, fill empty at 48.0V to full at "
        "54.8V, labelled 'House'. `live_repaint` retargets the clone's enrolled wt5 "
        "container to watch the live coach cell so number+fill repaint live; "
        "`rescale_donor` repoints the ELECTRICAL coach battery (donor 443) onto the "
        "48V cells so it stops showing always-100%-green.",
        "Flashed and verified 2026-09-12: number, fill and colour update live on HOME and the "
        "compact ELECTRICAL page.",
        "`docs/HARDWARE-VERIFIED.md`"),
    "wire_button": ("structural",
        "Wire a button shell to a G12 pin: status cell, indicator, and its own toggle group.",
        "Flashed (the Starlink button). On 14.7, emulated 2026-11-08: the G12 reporting the "
        "wired output on and off recolours the button in place (status bridge derived from 14.7's "
        "GuiCode).", "`newbutton.py`, `docs/HARDWARE-VERIFIED.md`"),
    "install_glyph": ("structural",
        "Write new artwork into an icon font as a glyph and point one character at it. "
        "Pixels travel in the project as hex rows.",
        "Flashed (the Starlink logo, the timer mark).", "`GUICODE.md` Findings 44, 46"),
    "set_gesture": ("same-size",
        "Convert a control's toggle group to hold-to-toggle: a single command-5 toggle, or "
        "every copy of a variant-selected two-state group (Low Volts, group 129).",
        "Flashed 2026-08-19 (pins 28 and 29) for a single toggle; 2026-10-19 for Low Volts "
        "(group 129) on the compact AES ELECTRICAL page. AGS mode untested.",
        "`gestures.py`, `CONTROL-BEHAVIOR.md`"),
    "pin_filter_instance": ("same-size",
        "Narrow a receive-filter entry from any device to one RV-C instance (one byte).",
        "Flashed (2026-09-04 onward). Motivated by PC.46. `from_instance` (re-pin an entry that "
        "already compares one instance to another) is UNVERIFIED and compiles as unverified. "
        "Bench check: the readouts follow instance N's frames and ignore instance 0's (injected "
        "pair).", "`BUS-BASELINE.md` PC.46"),
    "remove_control": ("same-size",
        "Park a control off the 480 px canvas by rewriting its attach records' y. Bindings "
        "stay.",
        "UNVERIFIED. Never flashed.", "`CompileResult.unverified`"),
    "remove_records": ("structural",
        "Delete chosen records from one object (shrinking it), so a control is gone from the "
        "page, its touch region included. Bindings stay. " + _SHIFT_NOTE,
        "Flashed 2026-10-19: Low Volts removed from the compact AES ELECTRICAL card.",
        "`relocate.replace_object_records`"),
    "reattach_control": ("structural",
        "Move the attach record that places a control into one or more other objects (every "
        "arm of a switched card, by default), keeping the control's object and its drawn "
        "position, so the card's live redraw re-draws the control instead of painting over "
        "it. Asserts every walk draws every record as before, with the same stacking and no new "
        "repaint overlap (`repaintcheck`).",
        "UNVERIFIED. Emulated 2026-11-22 on 13.6: HOME's two root-attached buttons, wiped by the "
        "battery card's re-draw, stay drawn after re-attaching into the card's four arms; every "
        "page renders as before.",
        "`repaintcheck.py`, `pagewalk.py`, `insert.append_record`"),
    "move_control": ("structural",
        "Move a control (its draw, touch and box records) from one object to another: remove "
        "it, put back what the removal moved on the source page, paste it at an absolute "
        "position (a new object under a clone of the destination's first attach), and assert "
        "nothing else moved on either page.",
        "Flashed 2026-10-20: Low Volts moved from the compact AES ELECTRICAL card to the AES "
        "settings page, the gear's compensation found by the op. Not yet flashed: a move whose "
        "pasted labels arrive with a transparent background where the source page never wrote "
        "one (the paste check accepts it, `_paste_restyled`).",
        "`pagewalk.py`, `absrecord.py`, `CONTROL-BEHAVIOR.md` §10"),
    "assert_layout": ("same-size",
        "Check, at its place in the recipe, that chosen records (by walk key, object and record, "
        "or label) sit at given absolute boxes, or that nothing on a page moved since an earlier "
        "snapshot. Changes no bytes.",
        "Check-only: changes no bytes, so there is nothing to run on a coach.", "`pagewalk.py`"),
    "drop_from_master": ("same-size",
        "Remove one channel from a master control (its ON+OFF group pair), so the master no "
        "longer commands that load. Each naming binding gets DGN -> 0xFFFF and phase mask -> 0.",
        "Flashed 2026-09-14: the coach bath light (ch25) no longer follows Light Master.",
        "`mastergroup.py`, `CONTROL-BEHAVIOR.md` §3"),
    "add_low_volts_control": ("structural",
        "Copy the AGS Low Volts arm (title + button, touch id 129) onto any page's object. "
        "Recolour and direction come from `add_aes_low_volts_trigger`'s bridge.",
        "Flashed 2026-10-19 on the AES settings page body (screen 28): arms, disarms and "
        "recolours with that bridge.", "`aescompact.py`, `docs/HARDWARE-VERIFIED.md`"),
    "follow_channel": ("guicode",
        "Watch one G12 output's status and mirror its ON/OFF onto another channel, gated by a "
        "repurposed OPTIONS row.",
        "Flashed 2026-08-31 (the light to pump follower). On 14.7, emulated 2026-11-09 (pin 3 "
        "onto pin 4 at level 200): with the renamed OPTIONS row set by a tap, pin 3 on sends one "
        "`1FEDB` on frame for pin 4 and pin 3 off one off frame; with the row cleared by a "
        "second tap it sends nothing. Refuses on 11.23 (`UNSUPPORTED_FIRMWARE`); the image has "
        "no \"Heat Pump\" OPTIONS row, so with the firmware gate bypassed it refuses "
        "`NO_SUCH_LABEL`.",
        "`followchannel.py`, `BUS-BASELINE.md` PC.45"),
    "add_option_follower": ("guicode",
        "Add a new OPTIONS row (a checkbox on a chosen config selector) that gates a "
        "channel follower.",
        "Flashed 2026-08-31. PC.45 (Pump Link).", "`BUS-BASELINE.md` PC.45"),
    "retarget_inverter_gear": ("same-size",
        "Send the Inverter capsule's gear to INVERTER / CHARGER SETTINGS (2-byte GuiCode edit).",
        "Flashed 2026-09-02.", "`aescompact.py`"),
    "resolve_register": ("handle",
        "Name an existing bus-driven register (a variable-table slot) as a handle for later ops. "
        "Reuse-existing only.",
        "Tooling-verified; image unchanged.",
        "`register.py`"),
    "follow_register": ("guicode",
        "Watch any register for an edge and drive a channel, gated by register conditions.",
        "Routine shared with the flashed follower; no instance has been flashed. A coach check is "
        "warranted for a new watch register. On 14.7, emulated 2026-11-08: the first report a "
        "silent baseline, each later edge one on or off frame while the gate holds, none while "
        "it does not.",
        "`followchannel.py`"),
    "add_register_readout": ("guicode",
        "Show any register as a live number on any page, or feed an existing readout's cell "
        "past a stock decode fence (`cell_slot` + `silence`). The value is "
        "`(max((slot & mask) - sub, 0) * mul + add) >> shift`.",
        "Flashed 2026-09-04 (tier-2 cell) and 2026-09-05 (`cell_slot`). Tier-3 (fresh SRAM) "
        "cells, `sub`, `mul` and an `add` above 255 report unverified per instance. On 14.7, "
        "emulated 2026-11-08 (drawn and `draw` false): each published value repaints the "
        "digits in the readout's box, and a cell poisoned before reset is never drawn; "
        "`cell_slot` feeds the Absorb cell past its fence (cell-level: stock 14.7 draws no "
        "Absorb row) and repaints HOME's Chassis readout, only in its box, on both pages that "
        "draw it. `silence` must name every remaining stock store to the cell that is unfenced, "
        "or whose fence admits a value the routine computes differently.",
        "`readout.py`, `BUS-BASELINE.md` PC.59, PC.60"),
    "swap_aes_electrical": ("structural",
        "Replace the AES ELECTRICAL page body with a compact frame mirroring the AGS one, "
        "and wire a settings sub-page.",
        "Flashed 2026-09-01.", "`aescompact.py`, `docs/HARDWARE-VERIFIED.md`"),
    "add_aes_low_volts_trigger": ("guicode",
        "Add a live, recolouring Low Volts arm indicator to the compact AES frame.",
        "Flashed 2026-09-01.", "`aescompact.py`, `docs/HARDWARE-VERIFIED.md`"),
    "add_pump_auto_off": ("guicode",
        "The Water Pump Auto Off feature: minutes stepper, readout, countdown routine, OFF frame.",
        "Flashed 2026-09-04, and 2026-09-06 with `allow_disable`.",
        "`pumpauto.py`, `BUS-BASELINE.md` PC.59, PC.61"),
    "show_nav_slides_icon": ("same-size",
        "Reveal the nav rail's authored sixth icon and route it to a screen.",
        "Flashed 2026-09-04.", "`navicon.py`"),
    "pin_switch_arm": ("same-size",
        "Pin a type-6 switch to one arm regardless of its value slot (three u16s).",
        "Flashed 2026-09-05. PC.60.", "`switchpin.py`, `BUS-BASELINE.md` PC.60"),
    "fix_variant_gate": ("same-size",
        "Repair a control GuiCode disables every tick from a receive slot (13.6's "
        "`Shore Brkr Size` minus). Mode `selector` changes one GuiData byte.",
        "Flashed 2026-09-07, mode `selector`. PC.62. Other modes unverified.",
        "`GUICODE.md` Finding 68, `BUS-BASELINE.md` PC.62"),
    "add_corner_mark": ("structural",
        "Put a state-gated one-character mark in a corner of an existing button.",
        "Flashed 2026-09-06. PC.61.", "`cornermark.py`, `BUS-BASELINE.md` PC.61"),
    "append_filter": ("structural",
        "Subscribe to a DGN by appending a NEW receive entry (not retargeting one): table grown in "
        "the padding arena, count bumped in the descriptor and GuiCode header +0x20. `refresh` "
        "defaults to 3, which never expires: the slot keeps its last value when the publisher "
        "goes silent. Pass 1 (10 s) or 2 (30 s, stock's thermostat class) for a live status.",
        "Flashed 2026-09-22: var 298 appended for 0x1FEA0, the HOME readout followed injected "
        "values 42 then 7.",
        "`src/fireflymcf/appendfilter.py`, `docs/HARDWARE-VERIFIED.md`"),
    "add_aes_batt_heat": ("structural",
        "Add a \"Batt Heat\" button to the compact AES frame: press-and-hold sends a 60-minute "
        "BMS heater enable, tap sends off (DGN `0x0EF70` to SA `0x70`).",
        "Flashed 2026-09-21. Coach-verified: frames captured on can1, heater engaged.",
        "`aescompact.py`, `docs/HARDWARE-VERIFIED.md`"),
    "add_screen": ("structural",
        "Add a new screen: a screen id stock 13.6 does not use (35) and a root drawn like screen "
        "12's (background, header bar and title, header widgets, nav rail) over an empty navy "
        "page area. The screen switch's band is rebuilt at the top of the object table with one "
        "trampoline per stock screen, so no existing object moves.",
        "Coach-verified 2026-11-14 (owner): screen 35 carried a working popup and every stock "
        "page still drew. Emulated 2026-11-13: every 13.6 screen and an unknown id draw pixel "
        "for pixel as before.",
        "`src/fireflymcf/screenadd.py`; `GUICODE.md` Finding 93 (no GuiCode reader indexes by "
        "screen id; one more nesting level costs 272 bytes of an 8 KB stack with 3 KB free)"),
    "add_popup_page": ("structural",
        "Draw a LEVEL-SETUP-style dialog on a screen `add_screen` added: the taller LEVEL SETUP "
        "box, a centred title, and Close, which carries the nav rail's leaf for the `return_to` "
        "page. With `opener`, a 44x38 gear button on that page opens it, through a free ACTION "
        "leaf retargeted to the new screen.",
        "Coach-verified 2026-11-14 (owner): the gear on the ELECTRICAL Batteries card opens the "
        "dialog and Close returns to ELECTRICAL.",
        "`src/fireflymcf/popuppage.py`; the leaf retarget is `navicon.retarget_action_leaf`, as "
        "the LEVEL SETUP popup's Setup button uses; `GUICODE.md` Finding 93 lists the free leaves"),
    "add_bms_duration": ("structural",
        "Settable BMS durations: two minute steppers (5-60, step 5) in an `add_popup_page` "
        "dialog set how long the Battery Heater and Ignore Alarms holds run. Both live in G12 "
        "config cell `0x72`, which one byte of the G12 boot list now sweeps in place of a "
        "duplicate `0xE8` record. A per-tick routine clamps the cell, feeds the readouts and "
        "sends each button's start frame with the chosen minutes on the tick its hold "
        "registers. The buttons' fixed held-phase bindings are switched off; their tap stops stay.",
        "Coach-verified 2026-11-14 (owner, `BUS-BASELINE.md` PC.71): the G12 sweeps `0x72` and "
        "`0xE8` once each, a hold sends the shown minutes once, a tap sends one stop, a change "
        "mid-run sends nothing, and the setting survives a G12 load and a power cycle. The "
        "image's G12 section must be loaded too (the loader's G12 row), or `0x72` is never "
        "swept.",
        "`src/fireflymcf/battdur.py`; `G12-CODE.md` (the boot list's duplicate `0xE8`); "
        "`CONTROL-BEHAVIOR.md` section 2 (the gesture phase the routine watches)"),
    "add_bms_charge_voltage": ("structural",
        "A settable BMS charge voltage on an `add_popup_page` dialog: a stepper (52.0-57.0 V in "
        "0.1 V steps), Default (the BMS's own 54.7 V, sent as 0) and Set, the only control that "
        "sends (`43 56 00 00 00 00 HH LL` on `0EF70` to SA 0x70), with the BMS's `0FF71` report "
        "below: setting, active limit, charge-current limit (amps or Stopped) and Full. The "
        "buttons' groups each hold one binding with an empty phase mask; a per-tick routine "
        "reads their gesture phases, holds the value, re-checks it is 0 or 520..570 before it "
        "builds the frame, and turns the value red when the BMS's next report does not show "
        "what was sent. With no report for 10 s the fields draw dashes and the buttons do "
        "nothing.",
        "Coach-verified 2026-12-07 (owner): flashed, and the page behaves as designed; Set at "
        "57.0 V sent the command and the BMS reported 57.0 V as its setting and its active "
        "limit. Emulated 2026-12-07 on 13.6 against a simulated BMS "
        "(`emu.peers.ChargeVoltageBms`): only Set sends, the frame carries the stepper's value, "
        "the stepper stops at both ends, a refused value turns red after 3 s, and a silent BMS "
        "gives dashes. The routine's bytes run in Unicorn for every stored value: Set sends "
        "only 0 or 520..570.",
        "`src/fireflymcf/bmscv.py`; `CONTROL-BEHAVIOR.md` sections 2-3 (the gesture phases the "
        "routine reads, the phase mask the inert binding clears)"),
    "add_alt_reboot": ("structural",
        "Add a \"REBOOT APS-500\" button beside CLEAR EEPROM on the ALTERNATOR SYSTEM page: a "
        "3-second hold sends the RV-C `GENERAL_RESET` reboot (`0x17F80`) to the APS-500 at SA "
        "`0x80`; a tap sends nothing.",
        "Coach-verified 2026-10-05: a 3-s hold sends one `GENERAL_RESET` and the APS-500 reboots.",
        "`src/fireflymcf/altreboot.py`; the hold nibble and held-only phase mask were proven "
        "in the hold-to-toggle trial (`docs/CONTROL-BEHAVIOR.md` §8)"),
    "add_aes_batt_heat_status": ("structural",
        "Show live BMS status on the \"Batt Heat\" button: blue/cyan body for the battery heater "
        "off/on, plus a red glyph for the battery's internal heater contactor (status DGN "
        "`0x18FF7070`), received on two APPENDED subscriptions folded per tick into one private "
        "display cell that drives one four-arm switch.",
        "Flashed 2026-09-22: injected 18FF70C0 frames transitioned through every "
        "heater/contactor edge; caption and glyph repaint correctly (the receive half was "
        "proven in an earlier build).",
        "`aescompact.py`, `docs/HARDWARE-VERIFIED.md`"),
    "aes_card_layout": ("structural",
        "Lay the compact AES ELECTRICAL page out as HOME's 2x2 card grid -- Batteries, Inverter, "
        "Auto Engine Start, Water Pump -- with the controls at their stock sizes; pinned to the "
        "compact frame's shape (object 829) and the private AES cluster.",
        "Flashed 2026-10-15; its three draw defects were fixed and verified the same day.",
        "`cardlayout.py`"),
    "add_card_readouts": ("structural",
        "Draw captioned live readouts (caption over a right-justified value and its unit) inside an "
        "aes_card_layout card; each value names a draw:false add_register_readout cell or an "
        "existing display slot. Attached to 829 directly after the card titles.",
        "Flashed 2026-10-15: the readouts are live on the coach. A `parent` resolving to any "
        "object other than 829 is UNVERIFIED and compiles as unverified (a ref resolving to "
        "829 is verified); it is refused when the paste moves any "
        "other record or a caption would inherit a value slot (LAYOUT_REFUSED).",
        "`cardreadouts.py`, `readout.py`"),
    "add_temperature_readout": ("guicode",
        "Show a received RV-C temperature in the unit the Temp Units row selects, as CLIMATE "
        "does: a per-tick routine converts it into a signed cell (tenths of a degree C, or "
        "whole degrees F, by display cell 9), drawn under CLIMATE's own Celsius/Fahrenheit "
        "directive switch with an optional `°C`/`°F` label; no reading draws dashes.",
        "Coach-verified 2026-11-12 (owner): a battery temperature on the ELECTRICAL "
        "Batteries card from `1FE94`. Emulated the same day in both units: sub-zero readings "
        "carry their sign, and no data or a stale filter draws dashes.",
        "`tempreadout.py`"),
    "add_enum_label": ("structural",
        "Show a received value as text from a table (1-16 entries plus a default for stale and "
        "unlisted values) on any page: a per-tick statusfold routine maps the masked, shifted "
        "slot to an index cell, drawn by one enrolled wtype-6 switch of boxed wtype-11 labels "
        "(optionally on a fill) after a blank 0xFFFF default arm at its base, attached under "
        "`parent`. A preview without slot values (Studio, `render`) draws that blank arm.",
        "UNVERIFIED. Bench check: every value, a non-key value and stale, with no residue "
        "between a long word and a short one (photo per state). Emulated 2026-11-08 on 13.6 "
        "and 14.7: with no `background` the arms draw over each other. On 14.7, emulated "
        "2026-11-08 with a background: each value draws its text in the box, stale and "
        "unlisted values the default.", "`enumlabel.py`, `statusfold.py`"),
    "add_text_label": ("structural",
        "Draw static text on any page: one boxed wtype-11 label (latin-1, a '\\n' for more lines "
        "at the font's cell pitch), optionally on a fill and inside a 1 px section frame, "
        "absolute at x, y in a new object "
        "attached under `parent`, ended by a restore record that hands back the font, align and "
        "colours the page walk carried in; refused if anything else on the page would change.",
        "UNVERIFIED. Bench check: the text draws in its box, font and colour on the page, a "
        "two-line label spaces its lines by the font's cell, and every other control on the "
        "page draws as before, its text in its own font, and a `frame` draws as the stock "
        "section frames do, its edge masked behind a title's fill (photo against stock). On "
        "14.7, emulated 2026-11-08: every glyph drawn in its box, full-coverage ink white, no "
        "pixel outside the box changed on any rail page.",
        "`enumlabel.py`, `pagedraw.py`"),
    "add_rvc_button": ("structural",
        "Add a button that sends fixed RV-C frames on one DGN, on any page: a tap (mask 0x06, "
        "prefix `10 00 00 00`), a hold of 1-15 s (0x04, the alt-reboot shape) or both (Batt "
        "Heat's group-17 clone), or a toggle (prefix `11 80 00 00`, variant 0 on and 1 off, "
        "driven by a later add_button_status), or a cycle of 2-16 payloads (prefix `1N 80 00 "
        "00`, N = states - 1, variant k sends payload k, driven by a later add_button_states), "
        "or a display tile (no group, no touch region: sends nothing), its Batt Heat body (box, capsule, caption, optional glyph, "
        "touch on a fresh group) pasted as a new object attached under `parent`, refused if a "
        "touch region would overlap or anything else on the page would change.",
        "UNVERIFIED. Bench check: each button sends exactly its frame(s) from 9F at priority 6, once per press; a toggle sends on while its status reads off and off while it reads on; a cycle sends the state after the reported one (candump at each reported state, photo). "
        "On 14.7, emulated 2026-11-08: a 3 s hold on the first hold-safe group sends one frame "
        "after the threshold and a short tap none; a tap button sends once per press; the same "
        "hold forced onto GuiCode-driven group 136 is refused by the finish gate, and with the "
        "gate stubbed neither a tap nor a hold on it sends. A driven group is excluded as a "
        "conservative superset, not because every hold on one is dead: a hold on driven group "
        "129 works on the coach (2026-10-19).", "`rvcbutton.py`, `enumlabel.py`"),
    "add_button_status": ("structural",
        "Light one or many buttons (add_rvc_button or a preset) from receive slots: one per-tick "
        "statusfold routine tests each entry's masked, shifted slot (bit, eq, ne or ge; stale or "
        "above valid_max reads off) into its own fresh cell, and each button's static body "
        "becomes one enrolled two-arm wtype-6 switch over whole-button arms (blue off, cyan on); "
        "a toggle button's variant is set to the lit state each tick; refused if anything else on the page would change.",
        "UNVERIFIED. Bench check: every compare (bit, eq, ne, ge), plus stale and 0xFF reading "
        "off (photo per state). On 14.7, emulated 2026-11-08 (eq on a toggle): the reported value "
        "flips the cell and the toggle group's variant, the button redraws in its box only, and "
        "a tap sends the opposite command.", "`statelights.py`, `statusfold.py`"),
    "add_button_states": ("structural",
        "Show which of N states a unit reports on a button and, on a cycle button, make a tap "
        "send the next one: one per-tick statusfold routine tries each entry's states (each a "
        "masked, shifted slot equal to a value or within a range; stale never matches) in "
        "check order into its own fresh cell (unknown = N; + N+1 while `lit_when` fails), and "
        "sets a cycle's variant to the state after it; each button's static body becomes one "
        "enrolled wtype-6 switch over whole-button arms, each with its state's caption, glyph "
        "and colour; refused if anything else on the page would change in any arm.",
        "UNVERIFIED. Emulated 2026-11-05: each tap sends the state after the reported one, the "
        "unknown state's with no report, and each state draws its own arm. Bench check: candump "
        "at each reported state, photo per state. On 14.7, emulated 2026-11-08 (a two-state "
        "cycle): each reported state draws its arm in the button's box only and sets the "
        "variant to the next state, which a tap sends; stale draws the unknown state.",
        "`statelights.py`, `statusfold.py`"),
    "add_aes_bms_button_status": ("structural",
        "Light a BMS command button (an add_aes_batt_heat instance) from one bit of the 0x18FF7070 "
        "field the heater status already receives: blue while clear, cyan while set. One-source "
        "bitcombine fold into a fresh cell, one two-arm whole-button switch.",
        "Flashed 2026-10-15 (Ignore Alarms): the button draws; its bit status and whether the "
        "BMS honours the command are not yet coach-checked.",
        "`aescompact.py`"),
    "add_batt_heat_battery_glyph": ("structural",
        "Show the battery heater contactor on the House battery icons: a white wavy-lines glyph "
        "in the bottom-right corner while the contactor is closed, with the voltage number raised "
        "11 px in every state. Each battery becomes one switch on the Batt Heat state cell over "
        "four whole-battery arms.",
        "Flashed 2026-09-26 (glyph verified); style `outline` verified 2026-10-10.",
        "`src/fireflymcf/battglyph.py`"),
    "add_level_page": ("structural",
        "Redraw screen 29 (the SLIDES/AWNINGS page the nav rail's slide icon reaches) as a LEVEL "
        "page: a top-down van with a tile per wheel, pitch and roll, a LEVEL banner and blocks "
        "needed/carried. Live, it appends 14 record-gated `0x0FFB0` subscriptions, 20 fresh "
        "display cells and one per-tick routine; `preview` draws the example state statically. "
        "`levelpage.recipe_ops` emits it with its title rename and arrow glyph.",
        "Flashed 2026-09-27: live page, orientation, blocks stepper and NO SENSOR verified; on "
        "DGN `0x1EFBF` since 2026-09-28. Zero Level is unverified.",
        "`src/fireflymcf/levelpage.py`, `levelfeed.py`, `docs/LEVELING-PAGE.md`"),
    "suppress_tank_status": ("g12",
        "Stop the G12 broadcasting `1FFB7` TANK_STATUS for chosen tank instances (2-byte "
        "NOPs in the G12 rule program).",
        "Flashed 2026-09-07. PC.62.", "`docs/TANK-PATCHER.md`, `BUS-BASELINE.md` PC.62"),
}


def _error_codes(cls) -> list[tuple[str, str]]:
    """Parse the `Error codes:` section of an op docstring into (code, text) pairs. A line may
    name several codes that share one meaning (`A, B — text`); each gets its own pair."""
    doc = inspect.getdoc(cls) or ""
    m = re.search(r"Error codes?:\n(.*?)(?:\n\n|\Z)", doc, re.S)
    if not m:
        return []
    out: list[tuple[str, str]] = []
    last: list[int] = []
    for line in m.group(1).splitlines():
        s = line.strip()
        if not s:
            continue
        mm = re.match(r"([A-Z][A-Z0-9_]+(?:,\s*[A-Z][A-Z0-9_]+)*)\s*[—–-]+\s*(.*)", s)
        if mm:
            last = []
            for code in re.split(r",\s*", mm.group(1)):
                last.append(len(out))
                out.append((code, mm.group(2).strip()))
        elif out:
            for i in last:
                out[i] = (out[i][0], (out[i][1] + " " + s).strip())
    return out


def _grouped(errs: list[tuple[str, str]]) -> list[tuple[list[str], str]]:
    """Consecutive codes that share one meaning, as one entry (the docstring's `A, B — text`)."""
    out: list[tuple[list[str], str]] = []
    for code, text in errs:
        if out and out[-1][1] == text:
            out[-1][0].append(code)
        else:
            out.append(([code], text))
    return out


def _type_text(schema: dict) -> str:
    t = schema.get("type")
    if isinstance(t, list):
        t = "|".join(t)
    if "enum" in schema:
        t = (t or "") + " " + "{" + ", ".join(json.dumps(v) for v in schema["enum"]) + "}"
    if "anyOf" in schema or "oneOf" in schema:
        alts = schema.get("anyOf") or schema.get("oneOf")
        t = " or ".join(_type_text(a) for a in alts)
    return (t or "any").strip()


def _cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _params_table(cls) -> list[str]:
    props = cls.PARAMS.get("properties", {})
    required = set(cls.PARAMS.get("required", []))
    if not props:
        return ["No parameters."]
    lines = ["| parameter | type | required | default | meaning |", "|---|---|---|---|---|"]
    for name, sch in props.items():
        default = json.dumps(sch["default"]) if "default" in sch else ""
        lines.append("| `%s` | %s | %s | %s | %s |" % (
            name, _cell(_type_text(sch)), "yes" if name in required else "",
            _cell(default), _cell(sch.get("description", ""))))
    return lines


def _firmware_cell(e: dict) -> str:
    """`13.6` where the op is verified on a coach, `14.7 (unverified)` where it may compile but
    no coach has run it; `(emulated)` is information only and never verifies."""
    parts = []
    for fw in e["firmwares"]:
        notes = [] if fw in e["verified_on"] else ["unverified"]
        if fw in e["emulated_on"]:
            notes.append("emulated")
        parts.append(fw + (" (%s)" % ", ".join(notes) if notes else ""))
    return ", ".join(parts)


# The codes a whole-image gate refuses a build with after every op has run (`recipe._finish`):
# they name no op. `tests/test_ops_doc.py` pins this to the gates `recipe.py` holds.
GATE_CODES: dict[str, str] = {
    "STRUCTURAL_GATE": "a structural check of the finished image failed: the GuiData record "
                       "boundaries or geometry, an unclaimed differing byte run, a stale "
                       "GuiCode-to-GuiData pointer, a pointer into the LCD firmware stranded by "
                       "an insertion, a reused stock display cell, a changed reserved group, or "
                       "a reused group GuiCode drives by number "
                       "(`newbutton.guicode_selected_groups`).",
    "CAPABILITY_GATE": "the (channel, command) pairs the image can send differ from stock by "
                       "other than the ops declared.",
    "NOT_SEALED": "the image is not sealed after verify.",
    "HOOK_REFUSED": "an op's verify found that the per-tick hook or its chain no longer proves "
                    "out (another op may have rewritten it).",
    "VARIANT_SETTER_UNKNOWN": "the build reuses a command group (moves its binding slice), and "
                              "which groups GuiCode drives by number is not known on this image: "
                              "the variant-setter cell does not locate, the LCD does not prove "
                              "it holds the ungated variant writer (`lcdgroups.host_writer`), "
                              "or a use of it does not resolve to a constant group "
                              "(`newbutton.guicode_selected_groups`). A build that reuses no "
                              "group passes.",
}


def entries(registry: dict | None = None) -> list[dict]:
    """Every op as data, in the document's order: what `fireflymcf ops` prints.

    `verified` is the class default of `hardware_verified`; some ops narrow it per instance
    (a parameter that selects an unflashed path), so the compile manifest has the last word."""
    registry = registry if registry is not None else recipe.REGISTRY
    missing = sorted(set(registry) - set(OP_NOTES))
    if missing:
        raise KeyError("ops without an OP_NOTES entry: %s" % missing)
    order = {c[0]: i for i, c in enumerate(CLASSES)}
    out = []
    for n in sorted(registry, key=lambda n: (order[OP_NOTES[n][0]], n)):
        klass, purpose, status, proof = OP_NOTES[n]
        cls = registry[n]
        out.append({"name": n, "class": klass, "purpose": purpose, "status": status,
                    "proof": proof, "verified": bool(getattr(cls, "hardware_verified", True)),
                    "firmwares": sorted(cls.firmwares),
                    # Verified means `Op.is_verified(fw)`: an op whose class default is
                    # unverified is verified on no firmware, whatever `verified_on` says.
                    "verified_on": (sorted(cls.verified_on)
                                    if getattr(cls, "hardware_verified", True) else []),
                    "emulated_on": sorted(cls.emulated_on),
                    "params": cls.PARAMS,
                    "errors": [{"code": c, "meaning": t} for c, t in _error_codes(cls)]})
    return out


def render(registry: dict | None = None) -> str:
    registry = registry if registry is not None else recipe.REGISTRY
    ops = entries(registry)
    out: list[str] = []
    out.append("# Recipe ops — reference")
    out.append("")
    out.append("Generated by `python3 -m fireflymcf.ops_doc` from `recipe_ops.py`. "
               "Do not hand-edit; `tests/test_ops_doc.py` pins it.")
    out.append("")
    out.append("A project file (`*.ffproj.json`) is an ordered list of ops. `fireflymcf compile` "
               "applies them to the stock image named by `base_sha256`, reseals, runs the gates and "
               "writes `mcf-*.bin`. `docs/AGENT-GUIDE.md` is the procedure; this file is the op "
               "vocabulary.")
    out.append("")
    out.append("```json")
    out.append(json.dumps({"schema": recipe.SCHEMA, "base_sha256": "<sha256 of the stock mcf.bin>",
                           "build_name": "Jayco B-Van V13 my build",
                           "ops": [{"id": "pump-name", "type": "rename_label",
                                    "params": {"object": 4, "old": "Water Pump",
                                               "new": "Pump"},
                                    "enabled": True, "note": "why this change was made"}],
                           "preview": {}}, indent=2))
    out.append("```")
    out.append("")
    out.append("`id` must be unique; later ops reference earlier ones as `{\"ref\": \"<id>\"}` "
               "where a parameter says so. `enabled: false` keeps an op in the file without "
               "applying it. `note` is free text and never affects the bytes. Object indices "
               "are build-specific: find them on the owner's own firmware with `pages`, "
               "`labels` and `render`, never from another build.")
    out.append("")
    out.append("**Hardware status** says whether the op's mechanism has run on the reference coach "
               "(Jayco B-Van, firmware 13.6). \"Verified\" is the op's default: `no` means "
               "the compile manifest lists it under `unverified` and the build needs a coach check "
               "with stock on the stick; some ops narrow it by parameter. **Firmware** lists the "
               "firmware each op may compile on (`11.23`, `13.6`, `14.7`); compile refuses it on any "
               "other with `UNSUPPORTED_FIRMWARE`. A firmware marked `(unverified)` has not run "
               "the op on a coach, and `--allow-unverified` applies per firmware; `(emulated)` is "
               "information only and never verifies. `fireflymcf ops` prints this reference from "
               "the installed package.")
    out.append("")
    out.append("**Whole-image gates** run after every op and name no op. They refuse a build "
               "with these codes; an op's own verify that hits a locator's coded refusal "
               "surfaces under that locator's code instead.")
    out.append("")
    for code, text in GATE_CODES.items():
        out.append("- `%s` — %s" % (code, text))
    out.append("")
    out.append("## Summary")
    out.append("")
    out.append("| op | class | purpose | hardware status | verified | Firmware |")
    out.append("|---|---|---|---|---|---|")
    for e in ops:
        out.append("| [`%s`](#%s) | %s | %s | %s | %s | %s |" % (
            e["name"], e["name"], e["class"], _cell(e["purpose"]), _cell(e["status"]),
            "yes" if e["verified"] else "**no**", _firmware_cell(e)))
    out.append("")
    names = [e["name"] for e in ops]
    for key, title, blurb in CLASSES:
        members = [n for n in names if OP_NOTES[n][0] == key]
        if not members:
            continue
        out.append("## %s" % title)
        out.append("")
        out.append(blurb)
        out.append("")
        for n in members:
            cls = registry[n]
            klass, purpose, status, proof = OP_NOTES[n]
            out.append("### %s" % n)
            out.append("")
            out.append(purpose)
            out.append("")
            out.append("- **Hardware status:** %s" % status)
            out.append("- **Proof:** %s" % proof)
            out.append("- **Implementation:** `recipe_ops.%s`" % cls.__name__)
            out.append("")
            out.extend(_params_table(cls))
            errs = _error_codes(cls)
            if errs:
                out.append("")
                out.append("Error codes:")
                out.append("")
                for codes, text in _grouped(errs):
                    out.append("- %s — %s" % (", ".join("`%s`" % c for c in codes), text))
            out.append("")
    return "\n".join(out).rstrip() + "\n"


SCHEMA_PATH = Path("schema/ffproj.schema.json")


def project_schema(registry: dict | None = None) -> dict:
    """JSON Schema (draft 2020-12) for a `*.ffproj.json` project, one branch per op type
    with that op's own `PARAMS`. Written to `schema/ffproj.schema.json`; `fireflymcf schema`
    prints it. Unknown params are refused here as the engine refuses them."""
    registry = registry if registry is not None else recipe.REGISTRY
    branches = []
    for e in entries(registry):
        params = dict(e["params"])
        params.setdefault("properties", {})
        params = {"type": "object", "additionalProperties": False, **params}
        branches.append({
            "if": {"properties": {"type": {"const": e["name"]}}},
            "then": {"properties": {"params": params}},
        })
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://github.com/dbergl/fireflymcf/schema/ffproj.schema.json",
        "title": "fireflymcf project (*.ffproj.json)",
        "description": "An ordered list of recipe ops compiled against one stock mcf.bin. "
                       "Generated by `python3 -m fireflymcf.ops_doc`; `fireflymcf ops NAME` "
                       "describes each op.",
        "type": "object",
        "required": ["schema", "base_sha256", "build_name", "ops"],
        "additionalProperties": False,
        "properties": {
            "schema": {"const": recipe.SCHEMA},
            "base_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$",
                            "description": "sha256 of the owner's stock mcf.bin"},
            "build_name": {"type": "string", "minLength": 1,
                           "description": "the name the boot menu lists; distinct from stock"},
            "ops": {"type": "array", "items": {"$ref": "#/$defs/op"}},
            "preview": {"type": "object",
                        "description": "render-only state; never build input"},
            "ext_ops": {"type": "array", "items": {"type": "string", "minLength": 1},
                        "description": "user-op folders outside <project dir>/ops/, relative "
                                       "to the project file"},
            "user_op_acceptance": {"type": "object",
                                   "description": "the owner's acceptance of each user op"},
            "user_op_sources": {"type": "object",
                                "description": "where each installed user op came from: "
                                               "{type: {source, folder_sha256}}"},
            "tick_chain_limit": {"type": "integer", "minimum": 1,
                                 "description": "how many authored per-tick routines the "
                                                "project may chain (default 16); raise it only "
                                                "when compile refuses with TICK_CHAIN_FULL"},
            "legacy_spare_rows": {"type": "boolean",
                                  "description": "keep the pre-0.14 spare display-cell rows so "
                                                 "an image built before 0.14 compiles byte for "
                                                 "byte; new projects leave it unset"},
        },
        "$defs": {"op": {
            "type": "object",
            "required": ["id", "type", "params"],
            "additionalProperties": False,
            "properties": {
                "id": {"type": "string", "minLength": 1,
                       "description": "unique; later ops reference it as {\"ref\": id}"},
                "type": {"anyOf": [
                    {"enum": [e["name"] for e in entries(registry)]},
                    {"type": "string", "pattern": "^user:.+",
                     "description": "a user op loaded from an op folder; its params are "
                                    "its own"}]},
                "params": {"type": "object"},
                "enabled": {"type": "boolean", "default": True},
                "note": {"type": "string", "description": "free text; never affects bytes"},
            },
            "allOf": branches,
        }},
    }


def main() -> int:
    DOC_PATH.write_text(render(), encoding="utf-8")
    print("wrote %s" % DOC_PATH)
    SCHEMA_PATH.parent.mkdir(exist_ok=True)
    SCHEMA_PATH.write_text(json.dumps(project_schema(), indent=2) + "\n", encoding="utf-8")
    print("wrote %s" % SCHEMA_PATH)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

