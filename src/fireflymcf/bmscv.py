"""BMS charge voltage: a settable charge-voltage limit and its live status, on a popup page.

The BMS (SA 0x70) takes a charge-voltage setting over RV-C and reports what it holds. Its wire
format is the BMS firmware's own (owner, 2026-12-07; coach-verified the same day):

* **Status** `0x18FF7170` (DGN `0FF71`, from 0x70), after every `0x18FF7070` (about 2 s) and once
  after each command. Little-endian: byte 0 the tag `0x71`; bytes 1-2 the active charge-voltage
  limit (u16, 0.1 V); bytes 3-4 the setting (u16, 0.1 V; 0 = the BMS default, 54.7 V); bytes 5-6
  the charge-current limit (s16, 0.01 A, NEGATIVE while charging is allowed, 0 = stopped); byte 7
  flags (bit 0 set by a command since the last BMS reset, bit 1 battery full).
* **Command** `0x18EF70<SA>` (DGN `0EF70` to 0x70; the panel sends as 0x9F): `43 56 00 00 00 00
  HH LL`, "CV", four zero bytes, the value big-endian in 0.1 V. The BMS acts only on 0 or
  520..570 (52.0-57.0 V) with bytes 2-5 zero, and answers with a status frame whether or not it
  took the value -- so success is the next status's setting equal to what was sent.

That is the shape of the panel's other BMS commands (`battdur`: two tag bytes, four zero bytes, a
big-endian u16 at payload 6-7, sent to `0x18EF709F` by `_emit_start_send`, coach-verified
2026-11-14), so the frame is built by the same sequence.

**The page.** A stepper (- / +, 52.0-57.0 V in 0.1 V steps, stopping at both ends), a Default
button that selects the BMS default (sends 0), and Set, the only control that sends. Below them
the BMS's report: its setting, its active limit, the charge-current limit in whole amps or
"Stopped", and Full. With no status for 10 s (the subscriptions' refresh class 1; the receive
loop then defaults each slot to 0xFFFF, `FUN_0021C374`) every field draws dashes and the buttons
do nothing.

**The buttons send nothing themselves.** Each is a touch region whose group carries one binding
with an EMPTY phase mask, so the sender matches it in no phase (`CONTROL-BEHAVIOR.md` section 3)
and the group exists only so the LCD's phase machine runs for it (section 2: one 16-byte gesture
record per group, `0x20006E6C + 16 * group`, phase byte `+9`). The per-tick routine reads those
phase bytes and acts on the tick a phase becomes 2 (tap released) or 3 (held), so a press of any
length is one step. The inert binding's payload has nonzero bytes 2-5 as well, which the BMS
ignores, should anything ever send it.

**The value is held in the panel**, in fresh SRAM (`scratch`, garbage at power-on, so stamped with
`MAGIC`). It follows the BMS: whenever the reported setting changes (including the first report),
the stepper takes it (clamped onto the grid; 0 stays Default). After Set, if the reported setting
still differs from what was sent `GRACE_S` seconds later, the stepper value turns red; it clears
when they match or the stepper is touched.

**Range enforcement, three places**: the stepper cannot leave 520..570 (or Default); the routine
re-checks the value immediately before it builds the frame and sends nothing unless it is 0 or
520..570; `command_wire` refuses anything else on the Python side.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from . import battdur, guidata, newbutton, optionrow, thumb

STATUS_DGN = 0x0FF71
COMMAND_DGN = 0xEF70                 # to SA 0x70
TAG = b"CV"
DEFAULT = 0                          # "use the BMS default"
DEFAULT_TENTHS = 547                 # what the BMS default is (54.7 V); - / + step from it
MIN, MAX = 520, 570
STATUS_FIELDS = ("limit", "setting", "current", "flags")
STATUS_LAYOUT = {"limit": (2, 1), "setting": (2, 3), "current": (2, 5), "flags": (1, 7)}
# (append_filter mode, payload byte): mode 2 is a u16 little-endian at n, n+1; mode 1 a byte

BUTTONS = ("minus", "plus", "default", "set")
INVALID = 30000                      # wider than every field here: the panel draws dashes
UNSET = 0xFFFF
MAGIC = 0xC5A7
GRACE_S = 3                          # seconds after Set before a mismatch shows
CLOCK_OFFSET = 0x204                 # GuiCodeState+0x204: ms clock (pumpauto.CLOCK_OFFSET)
PHASE_TAP, PHASE_HELD = 2, 3

# scratch: two 8-byte blocks (a built panel's free SRAM is fragmented: v-builds of 2026-12 have
# no free run over 15 bytes). Block A, the values (u16): the stepper, the value sent, the last
# setting seen, the stamp. Block B (u8): the check flag, the second Set went out, each button's
# last phase, this tick's presses (one bit per button), and the stepper's draw parity.
PEND, SENT, LAST, MAGIC_AT = 0, 2, 4, 6
AWAIT, SET_TIME, PREV, EVENTS, PARITY = 0, 1, 2, 6, 7
SCRATCH_BYTES = 8

# state-cell values (each a one-byte display cell; anything unmatched draws the base, dashes)
PEND_NUM, PEND_NUM_RED, PEND_DEFAULT, PEND_DEFAULT_RED = 0, 1, 2, 3
PEND_ALT = 4      # + PEND_ALT: the same number arm again. The stepper flips between the two on
                  # every change of its value, so the panel repaints the whole arm (its fill
                  # too), not only the readout, whose own background covers only the text it
                  # measures: a narrower number would leave a wider one's edge (emulated
                  # 2026-12-07, 55.5 -> 52.0).
SET_NUM, SET_DEFAULT = 0, 1
CUR_NUM, CUR_STOPPED = 0, 1
FULL_NO, FULL_YES = 0, 1
STALE = 0xFF

START_FRAME_ID = battdur.START_FRAME_ID          # 0x18EF70xx LE; the sender ORs in SA 0x9F


class BmsCvError(ValueError):
    """A refusal, with a code."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


# --- the model: what the routine does, in Python ----------------------------------------------

def allowed(value: int) -> bool:
    """A value the BMS accepts: the default (0) or 520..570."""
    return (isinstance(value, int) and not isinstance(value, bool)
            and (value == DEFAULT or MIN <= value <= MAX))


def command_wire(value: int) -> bytes:
    """The 8 payload bytes of the command for `value`. Refuses anything the BMS would not take."""
    if not allowed(value):
        raise BmsCvError("BAD_VALUE", f"charge voltage {value!r} is not 0 (default) or "
                         f"{MIN}..{MAX} tenths of a volt")
    return TAG + b"\x00" * 4 + value.to_bytes(2, "big")


def from_setting(setting: int) -> int:
    """The stepper value for a reported setting: 0 stays Default; anything else clamps onto
    520..570 (the BMS reports only those, but a stepper must never hold another value)."""
    if setting == DEFAULT:
        return DEFAULT
    return min(max(setting, MIN), MAX)


def step(pending: int, delta: int) -> int:
    """`pending` moved one step (`delta` +1 / -1): from Default it steps from 54.7 V; it stops at
    52.0 and 57.0 V; a value off the grid (garbage) clamps."""
    base = DEFAULT_TENTHS if pending == DEFAULT else pending
    return min(max(base + delta, MIN), MAX)


def amps(raw: int) -> int | None:
    """Whole amps for the current field's raw u16 (None: 0, charging stopped). The BMS reports
    the limit negative; the magnitude is shown, rounded half up."""
    if raw == 0:
        return None
    mag = 0x10000 - raw if raw >= 0x8000 else raw
    return (mag + 50) // 100


# --- the inert button groups ------------------------------------------------------------------

STEPPER_DONOR_GROUP = 103            # the stock -300 arrow: `10 00 04 80`
_SECOND_LOOP = 0x80


def inert_binding() -> bytes:
    """A binding no phase matches (mask 0). Its frame would be a CV command with bytes 2-5
    nonzero, which the BMS ignores."""
    return newbutton.binding_raw(COMMAND_DGN, TAG + b"\xff" * 6, gesture_mask=0)


def group_entry(data: bytes, binding_start: int) -> bytes:
    """A plain-tap group entry (1 s hold, no repeats, byte 3 bit 7 clear) over one binding:
    group 103's own bytes with its repeat rates and second-loop bit cleared
    (`levelcontrols.group_entry`'s derivation)."""
    raw = bytearray(guidata.group_table(data)[STEPPER_DONOR_GROUP].raw)
    if bytes(raw[:4]) != bytes.fromhex("10000480"):
        raise BmsCvError("NO_DONOR", f"group {STEPPER_DONOR_GROUP} prefix "
                         f"{bytes(raw[:4]).hex(' ')} is not the stock arrow 10 00 04 80")
    raw[2] = 0
    raw[3] &= ~_SECOND_LOOP & 0xFF
    return optionrow._clone_group_entry(bytes(raw), binding_start, 1)


def add_button_groups(data: bytes) -> tuple[bytes, dict, list]:
    """Four groups for the buttons, each over one inert binding. Returns `(image, {button:
    group}, edits)`; not resealed beyond `optionrow._grow_bindings`."""
    pool = optionrow.stepper_group_pool(data)
    if len(pool) < len(BUTTONS):
        raise BmsCvError("NO_GROUP", f"need {len(BUTTONS)} free group slots, this image has "
                         f"{len(pool)}: {pool}")
    groups = dict(zip(BUTTONS, pool))
    start = len(guidata.binding_table(data))
    writes = [(groups[k], group_entry(data, start + i)) for i, k in enumerate(BUTTONS)]
    try:
        out, edits = optionrow._grow_bindings(data, inert_binding() * len(BUTTONS), writes)
    except optionrow.OptionRowError as e:
        raise BmsCvError("NO_GROUP", str(e)) from e
    return out, groups, edits


# --- the per-tick routine ---------------------------------------------------------------------

@dataclass(frozen=True)
class BmsCvPlan:
    slots: dict                      # {"limit"|"setting"|"current"|"flags": slot address}
    groups: dict                     # {button: group}
    cells: dict                      # {name: display-cell address}
    scratch: int                     # block A
    flags: int                       # block B


CELLS_U8 = ("pend_state", "set_state", "cur_state", "full_state")
CELLS_U16 = ("pend_val", "set_val", "lim_val", "cur_val")


def phase_addr(group: int) -> int:
    return battdur.GESTURE_BASE + battdur.GESTURE_STRIDE * group + battdur.GESTURE_PHASE


class _R:
    """A thin layer over `thumb.Routine` for this routine's few shapes."""

    def __init__(self, pool: dict):
        self.r = thumb.Routine(pool, error=lambda m: BmsCvError("BAD_ROUTINE", m))
        self.n = 0

    def e(self, size, fn):
        self.r.emit(size, fn)

    def lit(self, rt, name):
        self.r.ldr_lit(rt, name)

    def movs(self, rd, v):
        self.e(2, lambda h, s: (thumb.movs_imm(rd, v), f"movs r{rd}, {thumb.imm_text(v)}"))

    def movw(self, rd, v):
        self.e(4, lambda h, s: (thumb.movw(rd, v), f"movw r{rd}, {thumb.imm_text(v)}"))

    def mov(self, rd, rm):
        self.e(2, lambda h, s: (thumb.mov_reg(rd, rm), f"mov r{rd}, r{rm}"))

    def cmpi(self, rn, v):
        self.e(2, lambda h, s: (thumb.cmp_imm8(rn, v), f"cmp r{rn}, {thumb.imm_text(v)}"))

    def cmp(self, rn, rm):
        self.e(2, lambda h, s: (thumb.cmp_reg(rn, rm), f"cmp r{rn}, r{rm}"))

    def ldrh(self, rt, rn, imm=0):
        self.e(2, lambda h, s: (thumb.ldrh_imm(rt, rn, imm), f"ldrh r{rt}, {thumb.mem_text(rn, imm)}"))

    def strh(self, rt, rn, imm=0):
        self.e(2, lambda h, s: (thumb.strh_imm(rt, rn, imm), f"strh r{rt}, {thumb.mem_text(rn, imm)}"))

    def ldrb(self, rt, rn, imm=0):
        self.e(2, lambda h, s: (thumb.ldrb_imm(rt, rn, imm), f"ldrb r{rt}, {thumb.mem_text(rn, imm)}"))

    def strb(self, rt, rn, imm=0):
        self.e(2, lambda h, s: (thumb.strb_imm(rt, rn, imm), f"strb r{rt}, {thumb.mem_text(rn, imm)}"))

    def adds(self, rd, v):
        self.e(2, lambda h, s: (thumb.adds_imm8(rd, v), f"adds r{rd}, {thumb.imm_text(v)}"))

    def subs(self, rd, v):
        self.e(2, lambda h, s: (thumb.subs_imm8(rd, v), f"subs r{rd}, {thumb.imm_text(v)}"))

    def label(self, name):
        self.r.label(name)

    def bcc(self, cond, name):
        self.r.bcc(cond, name)

    def b(self, name):
        self.r.b(name)

    _INV = {"eq": "ne", "ne": "eq", "hs": "lo", "lo": "hs", "hi": "ls", "ls": "hi"}

    def jfar(self, cond, name):
        """`b<cond> name` at any distance: branch over an unconditional `b`."""
        self.n += 1
        skip = f"_skip{self.n}"
        self.r.bcc(self._INV[cond], skip)
        self.r.b(name)
        self.r.label(skip)

    def seconds(self, rd):
        """rd := (GuiCodeState+0x204 ms clock) >> 10, the 1.024 s clock add_pump_auto_off and
        battdur's hold timing use (r4 is GuiCodeState inside the hook)."""
        self.e(4, lambda h, s: (thumb.ldr_imm12(rd, 4, CLOCK_OFFSET),
                                f"ldr.w r{rd}, [r4, {thumb.imm_text(CLOCK_OFFSET)}]"))
        self.e(2, lambda h, s: (thumb.lsrs_imm(rd, rd, 10), f"lsrs r{rd}, r{rd}, #0xa"))

    def clamp_r0(self, tag):
        """r0 := r0 clamped onto MIN..MAX (r1 scratch)."""
        self.movw(1, MIN)
        self.cmp(0, 1)
        self.bcc("hs", f"{tag}_lo_ok")
        self.mov(0, 1)
        self.label(f"{tag}_lo_ok")
        self.movw(1, MAX)
        self.cmp(0, 1)
        self.bcc("ls", f"{tag}_hi_ok")
        self.mov(0, 1)
        self.label(f"{tag}_hi_ok")


def templates() -> bytes:
    """The one 12-byte frame template: the command with a zero value (`_emit_start_send` stores
    the value big-endian at payload 6-7)."""
    return START_FRAME_ID + TAG + b"\x00" * 6


def build(plan: BmsCvPlan, code_load_addr: int, tail_target: int,
          sender_addr: int) -> tuple[bytes, int]:
    """`(blob, entry_offset)`. Per tick: stamp the scratch on first run; record each button's
    press (its phase becoming 2 or 3); with no status (setting slot 0xFFFF) draw dashes and
    stop; otherwise mirror the status into the cells, follow a changed setting into the
    stepper, apply the presses, send on Set, and draw the stepper (red on a mismatch)."""
    pool = {"scratch": plan.scratch, "flags": plan.flags}
    pool.update({f"slot_{k}": plan.slots[k] for k in STATUS_FIELDS})
    pool.update({f"cell_{k}": plan.cells[k] for k in CELLS_U8 + CELLS_U16})
    pool.update({f"phase_{k}": phase_addr(plan.groups[k]) for k in BUTTONS})
    pool["t_cv"] = code_load_addr
    pool["_sender"] = sender_addr
    a = _R(pool)
    from . import routinekit as rk
    rk.emit_prologue(a.r)

    # 1. stamp the scratch
    a.lit(2, "scratch")
    a.ldrh(0, 2, MAGIC_AT)
    a.movw(1, MAGIC)
    a.cmp(0, 1)
    a.bcc("eq", "stamped")
    a.strh(1, 2, MAGIC_AT)
    a.movw(0, UNSET)
    for off in (PEND, SENT, LAST):
        a.strh(0, 2, off)
    a.lit(2, "flags")
    a.movs(0, 0)
    for off in (AWAIT, SET_TIME, PREV, PREV + 1, PREV + 2, PREV + 3, PARITY):
        a.strb(0, 2, off)
    a.label("stamped")

    # 2. presses: a phase that became 2 or 3 this tick
    a.lit(2, "flags")
    a.movs(0, 0)
    a.strb(0, 2, EVENTS)
    for i, k in enumerate(BUTTONS):
        a.lit(0, f"phase_{k}")
        a.ldrb(1, 0)
        a.lit(2, "flags")
        a.ldrb(0, 2, PREV + i)
        a.strb(1, 2, PREV + i)
        a.cmp(1, 0)
        a.bcc("eq", f"np_{k}")
        a.cmpi(1, PHASE_TAP)
        a.bcc("eq", f"ev_{k}")
        a.cmpi(1, PHASE_HELD)
        a.bcc("ne", f"np_{k}")
        a.label(f"ev_{k}")
        a.ldrb(0, 2, EVENTS)
        a.adds(0, 1 << i)
        a.strb(0, 2, EVENTS)
        a.label(f"np_{k}")

    # 3. no status: dashes everywhere, forget the setting (the next report re-seeds the
    # stepper), drop any pending check, ignore the presses
    a.lit(0, "slot_setting")
    a.ldrh(0, 0)
    a.movw(1, UNSET)
    a.cmp(0, 1)
    a.jfar("ne", "live")
    a.movs(0, STALE)
    for k in CELLS_U8:
        a.lit(1, f"cell_{k}")
        a.strb(0, 1)
    a.movw(0, INVALID)
    a.lit(1, "cell_lim_val")
    a.strh(0, 1)
    a.lit(2, "scratch")
    a.movw(0, UNSET)
    a.strh(0, 2, LAST)
    a.lit(2, "flags")
    a.movs(0, 0)
    a.strb(0, 2, AWAIT)
    a.b("done")

    # 4. the setting (r0 = S)
    a.label("live")
    a.lit(1, "cell_set_val")
    a.strh(0, 1)
    a.movs(1, SET_NUM)
    a.cmpi(0, 0)
    a.bcc("ne", "set_num")
    a.movs(1, SET_DEFAULT)
    a.label("set_num")
    a.lit(2, "cell_set_state")
    a.strb(1, 2)
    # a changed setting re-seeds the stepper and settles any check
    a.lit(2, "scratch")
    a.ldrh(1, 2, LAST)
    a.cmp(1, 0)
    a.bcc("eq", "synced")
    a.strh(0, 2, LAST)
    a.cmpi(0, 0)
    a.bcc("eq", "seeded")
    a.clamp_r0("seed")
    a.label("seeded")
    a.strh(0, 2, PEND)
    a.lit(2, "flags")
    a.movs(0, 0)
    a.strb(0, 2, AWAIT)
    a.label("synced")

    # 5. the limit
    a.lit(0, "slot_limit")
    a.ldrh(0, 0)
    a.movw(1, UNSET)
    a.cmp(0, 1)
    a.bcc("ne", "lim_ok")
    a.movw(0, INVALID)
    a.label("lim_ok")
    a.lit(1, "cell_lim_val")
    a.strh(0, 1)

    # 6. the current: dashes / Stopped / |raw| / 100 rounded
    a.lit(0, "slot_current")
    a.ldrh(0, 0)
    a.movs(2, STALE)
    a.movw(1, UNSET)
    a.cmp(0, 1)
    a.bcc("eq", "cur_store")
    a.movs(2, CUR_STOPPED)
    a.cmpi(0, 0)
    a.bcc("eq", "cur_store")
    a.movs(2, CUR_NUM)
    a.movw(1, 0x8000)
    a.cmp(0, 1)
    a.bcc("lo", "cur_pos")
    a.movw(1, 0xFFFF)
    a.e(2, lambda h, s: (thumb.subs_reg(0, 1, 0), "subs r0, r1, r0"))
    a.adds(0, 1)
    a.label("cur_pos")
    a.adds(0, 50)
    a.movs(1, 100)
    a.e(4, lambda h, s: (thumb.udiv(0, 0, 1), "udiv r0, r0, r1"))
    a.lit(1, "cell_cur_val")
    a.strh(0, 1)
    a.label("cur_store")
    a.lit(1, "cell_cur_state")
    a.strb(2, 1)

    # 7. full: flags bit 1
    a.lit(0, "slot_flags")
    a.ldrh(0, 0)
    a.movs(2, STALE)
    a.movw(1, UNSET)
    a.cmp(0, 1)
    a.bcc("eq", "full_store")
    a.e(2, lambda h, s: (thumb.lsrs_imm(0, 0, 1), "lsrs r0, r0, #1"))
    a.movs(2, 1)
    a.e(2, lambda h, s: (thumb.ands_reg(2, 0), "ands r2, r0"))
    a.label("full_store")
    a.lit(1, "cell_full_state")
    a.strb(2, 1)

    # 8. the presses (r2 = block A, r3 = block B)
    a.lit(2, "scratch")
    a.lit(3, "flags")
    for i, (k, delta) in enumerate((("minus", -1), ("plus", 1))):
        a.ldrb(0, 3, EVENTS)
        a.movs(1, 1 << i)
        a.e(2, lambda h, s: (thumb.ands_reg(0, 1), "ands r0, r1"))
        a.jfar("eq", f"no_{k}")
        a.ldrh(0, 2, PEND)
        a.cmpi(0, 0)
        a.bcc("ne", f"{k}_from")
        a.movw(0, DEFAULT_TENTHS)
        a.label(f"{k}_from")
        if delta < 0:
            a.subs(0, 1)
        else:
            a.adds(0, 1)
        a.clamp_r0(k)
        a.strh(0, 2, PEND)
        a.movs(0, 0)
        a.strb(0, 3, AWAIT)
        a.label(f"no_{k}")
    a.ldrb(0, 3, EVENTS)
    a.movs(1, 1 << 2)
    a.e(2, lambda h, s: (thumb.ands_reg(0, 1), "ands r0, r1"))
    a.bcc("eq", "no_default")
    a.movs(0, DEFAULT)
    a.strh(0, 2, PEND)
    a.strb(0, 3, AWAIT)
    a.label("no_default")
    a.ldrb(0, 3, EVENTS)
    a.movs(1, 1 << 3)
    a.e(2, lambda h, s: (thumb.ands_reg(0, 1), "ands r0, r1"))
    a.jfar("eq", "no_set")
    # Set: the last check before the frame is built -- 0, or MIN..MAX, or nothing is sent
    a.movs(0, 1)
    a.strb(0, 3, AWAIT)
    a.seconds(0)
    a.strb(0, 3, SET_TIME)
    a.ldrh(3, 2, PEND)
    a.cmpi(3, 0)
    a.bcc("eq", "set_ok")
    a.movw(1, MIN)
    a.cmp(3, 1)
    a.jfar("lo", "set_refused")
    a.movw(1, MAX)
    a.cmp(3, 1)
    a.jfar("hi", "set_refused")
    a.label("set_ok")
    a.strh(3, 2, SENT)
    battdur._emit_start_send(a.r, "t_cv", "_sender")
    a.b("no_set")
    a.label("set_refused")
    a.lit(3, "flags")
    a.movs(0, 0)
    a.strb(0, 3, AWAIT)
    a.label("no_set")

    # 9. the stepper: red when a sent value has not shown up GRACE_S seconds later
    a.lit(2, "flags")
    a.movs(3, 0)
    a.ldrb(0, 2, AWAIT)
    a.cmpi(0, 0)
    a.bcc("eq", "draw")
    a.lit(0, "slot_setting")
    a.ldrh(0, 0)
    a.lit(1, "scratch")
    a.ldrh(1, 1, SENT)
    a.cmp(0, 1)
    a.bcc("ne", "mismatch")
    a.movs(0, 0)
    a.strb(0, 2, AWAIT)
    a.b("draw")
    a.label("mismatch")
    a.seconds(0)
    a.ldrb(1, 2, SET_TIME)
    a.e(2, lambda h, s: (thumb.subs_reg(0, 0, 1), "subs r0, r0, r1"))
    a.e(2, lambda h, s: (thumb.lsls_imm(0, 0, 24), "lsls r0, r0, #0x18"))
    a.e(2, lambda h, s: (thumb.lsrs_imm(0, 0, 24), "lsrs r0, r0, #0x18"))
    a.cmpi(0, GRACE_S)
    a.bcc("lo", "draw")
    a.movs(3, 1)
    a.label("draw")
    a.lit(2, "scratch")
    a.ldrh(0, 2, PEND)
    a.lit(1, "cell_pend_val")
    a.ldrh(1, 1)
    a.cmp(0, 1)
    a.bcc("eq", "drawn")
    a.lit(1, "flags")                         # a new value: flip the parity
    a.ldrb(2, 1, PARITY)
    a.subs(2, 1)
    a.e(2, lambda h, s: (thumb.lsls_imm(2, 2, 31), "lsls r2, r2, #0x1f"))
    a.e(2, lambda h, s: (thumb.lsrs_imm(2, 2, 31), "lsrs r2, r2, #0x1f"))
    a.strb(2, 1, PARITY)
    a.label("drawn")
    a.lit(1, "cell_pend_val")
    a.strh(0, 1)
    a.cmpi(0, 0)
    a.bcc("ne", "pend_num")
    a.adds(3, PEND_DEFAULT)
    a.b("pend_store")
    a.label("pend_num")
    a.lit(1, "flags")
    a.ldrb(1, 1, PARITY)
    a.e(2, lambda h, s: (thumb.lsls_imm(1, 1, 2), "lsls r1, r1, #2"))
    a.e(2, lambda h, s: (thumb.adds_reg(3, 3, 1), "adds r3, r3, r1"))
    a.label("pend_store")
    a.lit(1, "cell_pend_state")
    a.strb(3, 1)
    a.label("done")
    rk.emit_tail(a.r, tail_target)
    return rk.assemble_tick(a.r, code_load_addr, prefix=templates())


# --- the page ---------------------------------------------------------------------------------
# Below BATTERY SETUP's two duration rows (`battdur.ROW_Y`): the stepper in battdur's columns,
# Default and Set under it, and the status in two columns left of Close (`popuppage.CLOSE`,
# x 570). Each value is a switch whose arms paint their own background first: the panel repaints
# only the selected arm, so a shorter text must cover a longer one's pixels (`enumlabel`).

CAPTION = "Charge Voltage"
ROW_Y = 236                          # the stepper row's top (battdur rows: 104, 170)
BUTTONS_Y = 296                      # Default / Set
STATUS_Y = (360, 404)                # the two status lines
DEFAULT_RECT = (battdur.MINUS_X, BUTTONS_Y, 120, battdur.BTN)
SET_RECT = (battdur.PLUS_X + battdur.BTN - 120, BUTTONS_Y, 120, battdur.BTN)
# (label x, value x, value w). A readout's fill reaches ~50 px left of its pen on the coach
# (`readoutfill`, observed 2026-09-29), so each value starts far enough right of its label that
# a four-character field's fill stops short of the label's text.
STATUS_COLS = ((battdur.LABEL_X, 282, 100), (398, 466, 96))
RED = (0xFF, 0x40, 0x40)
UNIT_GAP = 6


def _fonts():
    from . import levelpage as lp
    return lp.F_VALUE, lp.F_CAPTION


def _field_w(data: bytes, font: int, width: int) -> int:
    from . import metrics
    return width * metrics.font_metrics(data, font).spacing


def _number(data, box, slot, *, width, places, unit, font, rgb, bg, right: bool) -> list[bytes]:
    """A fill of `box` in `bg`, then a readout of display cell `slot` and its unit: right-aligned
    in the box (`right`) or from its left edge."""
    from . import levelpage as lp, pagedraw as pd
    x, y, w, h = box
    vh = lp._cell_h(data, font)
    field = _field_w(data, font, width)
    uw = lp._width(data, font, unit) + 2
    left = x + w - 8 - uw - UNIT_GAP - field if right else x
    if left < x or left + field + UNIT_GAP + uw > x + w:
        raise BmsCvError("NO_ROOM", f"a {width}-character value and {unit!r} do not fit {box}")
    vy = y + (h - vh) // 2
    return ([pd.fill(data, x, y, w, h, bg)]
            + list(pd.readout(data, left, vy, field, vh, value_slot=slot, width=width,
                              places=places, font=font, rgb=rgb, bg=bg, align=3))
            + [lp._left(data, unit, left + field + UNIT_GAP, vy, font=font, rgb=rgb)])


def _text(data, box, text, *, font, rgb, bg, centre: bool) -> list[bytes]:
    from . import levelpage as lp, pagedraw as pd
    x, y, w, h = box
    try:
        return [pd.fill(data, x, y, w, h, bg),
                pd.label(data, text, x, y, w, h, font=font, rgb=rgb,
                         h_align=2 if centre else 1, v_align=2)]
    except pd.PageDrawError as e:
        raise BmsCvError("NO_ROOM", f"{text!r} does not fit {box}: {e}") from e


def arm_sets(data: bytes, slots: dict) -> dict:
    """`{switch: (box, cell slot of its state, [stale arm, arm 0, arm 1, ...])}`, each arm a list
    of absolute records. `slots` maps every cell name to its display-cell index."""
    from . import levelpage as lp
    fv, fc = _fonts()
    pbox = (battdur.PANEL_X, ROW_Y, battdur.PANEL_W, battdur.BTN)
    num = dict(width=4, places=1, unit="V")

    def stat_box(col, line):
        _lx, vx, vw = STATUS_COLS[col]
        return (vx, STATUS_Y[line], vw, lp._cell_h(data, fc) + 4)

    out = {"pend": (pbox, slots["pend_state"], [
        _text(data, pbox, "--", font=fv, rgb=lp.WHITE, bg=lp.CENTRE, centre=True),
        _number(data, pbox, slots["pend_val"], font=fv, rgb=lp.WHITE, bg=lp.CENTRE, right=True,
                **num),
        _number(data, pbox, slots["pend_val"], font=fv, rgb=RED, bg=lp.CENTRE, right=True, **num),
        _text(data, pbox, "Default", font=fv, rgb=lp.WHITE, bg=lp.CENTRE, centre=True),
        _text(data, pbox, "Default", font=fv, rgb=RED, bg=lp.CENTRE, centre=True),
        _number(data, pbox, slots["pend_val"], font=fv, rgb=lp.WHITE, bg=lp.CENTRE, right=True,
                **num),
        _number(data, pbox, slots["pend_val"], font=fv, rgb=RED, bg=lp.CENTRE, right=True, **num)])}
    sb, cb, fb = stat_box(0, 0), stat_box(0, 1), stat_box(1, 1)
    kw = dict(font=fc, bg=lp.BODY)
    out["set"] = (sb, slots["set_state"], [
        _text(data, sb, "--", rgb=lp.WHITE, centre=False, **kw),
        _number(data, sb, slots["set_val"], rgb=lp.WHITE, right=False, **num, **kw),
        _text(data, sb, "Default", rgb=lp.WHITE, centre=False, **kw)])
    out["cur"] = (cb, slots["cur_state"], [
        _text(data, cb, "--", rgb=lp.WHITE, centre=False, **kw),
        _number(data, cb, slots["cur_val"], rgb=lp.WHITE, right=False, width=3, places=0,
                unit="A", **kw),
        _text(data, cb, "Stopped", rgb=lp.WHITE, centre=False, **kw)])
    out["full"] = (fb, slots["full_state"], [
        _text(data, fb, "--", rgb=lp.WHITE, centre=False, **kw),
        _text(data, fb, "No", rgb=lp.WHITE, centre=False, **kw),
        _text(data, fb, "Yes", rgb=lp.WHITE, centre=False, **kw)])
    return out


def static_records(data: bytes, slots: dict, caption: str = CAPTION) -> list[bytes]:
    """The stepper's caption, - and + squares, its centre panel, Default and Set, the status
    labels, and the active limit (a plain readout: its INVALID draws dashes)."""
    from . import levelpage as lp, levelsetup as ls, pagedraw as pd
    fv, fc = _fonts()
    y, btn = ROW_Y, battdur.BTN
    ch = lp._cell_h(data, fc)
    if battdur.LABEL_X + lp._width(data, fc, caption) >= battdur.MINUS_X:
        raise BmsCvError("NO_ROOM", f"caption {caption!r} runs into the - button")
    recs = [pd.fill(data, battdur.MINUS_X, y, btn, btn, lp.MAROON),
            lp._bar(data, battdur.MINUS_X, y, btn, btn),
            pd.fill(data, battdur.PLUS_X, y, btn, btn, lp.MAROON),
            lp._bar(data, battdur.PLUS_X, y, btn, btn),
            lp._bar(data, battdur.PLUS_X, y, btn, btn, upright=True),
            pd.fill(data, battdur.PANEL_X, y, battdur.PANEL_W, btn, lp.CENTRE),
            lp._left(data, caption, battdur.LABEL_X, y + (btn - ch) // 2, font=fc, rgb=lp.WHITE)]
    recs += ls._button(data, DEFAULT_RECT, "Default") + ls._button(data, SET_RECT, "Set")
    for (col, line), text in {(0, 0): "Setting", (1, 0): "Limit", (0, 1): "Charge",
                              (1, 1): "Full"}.items():
        lx, vx, _vw = STATUS_COLS[col]
        if lx + lp._width(data, fc, text) >= vx:
            raise BmsCvError("NO_ROOM", f"status label {text!r} runs into its value")
        recs.append(lp._left(data, text, lx, STATUS_Y[line] + 2, font=fc, rgb=lp.WHITE))
    _lx, vx, vw = STATUS_COLS[1]
    recs += _number(data, (vx, STATUS_Y[0], vw, ch + 4), slots["lim_val"], width=4, places=1,
                    unit="V", font=fc, rgb=lp.WHITE, bg=lp.BODY, right=False)
    return recs


def touch_records(data: bytes, groups: dict) -> list[bytes]:
    from . import pagedraw as pd
    y, btn = ROW_Y, battdur.BTN
    rects = {"minus": (battdur.MINUS_X, y, btn, btn), "plus": (battdur.PLUS_X, y, btn, btn),
             "default": DEFAULT_RECT, "set": SET_RECT}
    return [pd.touch(data, *rects[k], groups[k]) for k in BUTTONS]


def place_switches(data: bytes, slots: dict) -> tuple[bytes, list[bytes], dict]:
    """Append every switch's arms (the stale arm at the band's base, matched 0xFFFF; arm i
    matched i, the band descending as `enumlabel.place` lays it) and author each switch,
    absolute at its box. Returns `(image, switch records, {switch: (arms_base, count)})`."""
    from . import cornermark, switchbuild
    out, recs, bands = data, [], {}
    for name, (box, slot, arms) in arm_sets(data, slots).items():
        objs = [cornermark._object(a) for a in arms]
        n = len(arms) - 1
        out, base = switchbuild.append_arms(out, [objs[0]] + objs[1:][::-1],
                                            [0xFFFF] + list(range(n))[::-1])
        recs.append(switchbuild.author_switch(out, value_slot=slot, arms_base=base,
                                              count=len(objs), at=box[:2]))
        bands[name] = (base, len(objs))
    return out, recs, bands
