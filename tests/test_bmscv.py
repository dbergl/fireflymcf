"""bmscv: the BMS charge-voltage model, and the routine's own bytes run in Unicorn against it.

The routine is executed alone: GuiCode's hook state is a scratch page (`r4`, its ms clock at
+0x204), the host sender a stub that records the frame it is handed, the receive slots, display
cells, scratch and gesture records ordinary SRAM. Every test sets SRAM, runs one tick (entry to
the tail branch), and reads SRAM and the recorded frames back.
"""
import struct

import pytest
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R4, UC_ARM_REG_SP

from fireflymcf import bmscv as cv

# --- the model ---------------------------------------------------------------------------------


def test_only_the_default_and_520_to_570_are_allowed():
    ok = [v for v in range(0x10000) if cv.allowed(v)]
    assert ok == [0] + list(range(520, 571))
    assert not cv.allowed(True) and not cv.allowed(547.0)


def test_command_wire_is_the_spec_frame_and_refuses_everything_else():
    assert cv.command_wire(552) == bytes.fromhex("4356000000000228")     # the spec's 55.2 V
    assert cv.command_wire(0) == bytes.fromhex("4356000000000000")
    for v in (-1, 1, 519, 571, 0xFFFF, 547.5, None):
        with pytest.raises(cv.BmsCvError):
            cv.command_wire(v)


def test_step_stops_at_both_ends_and_leaves_default_from_547():
    assert cv.step(cv.DEFAULT, -1) == 546 and cv.step(cv.DEFAULT, 1) == 548
    assert cv.step(520, -1) == 520 and cv.step(570, 1) == 570
    assert cv.step(0xFFFF, -1) == 570 and cv.step(3, 1) == 520


def test_amps_is_the_rounded_magnitude_and_none_when_stopped():
    assert cv.amps(0) is None
    assert cv.amps(-10500 & 0xFFFF) == 105                  # the spec's example
    assert cv.amps(-149 & 0xFFFF) == 1 and cv.amps(-150 & 0xFFFF) == 2
    assert cv.amps(10500) == 105


def test_the_inert_binding_matches_no_phase_and_its_frame_is_one_the_bms_ignores():
    from fireflymcf import newbutton
    raw = cv.inert_binding()
    assert raw[3] == 0                                      # no phase bit
    payload = newbutton.binding_payload(raw)
    assert payload[:2] == b"CV" and payload[2:6] != b"\0\0\0\0"


# --- the routine in Unicorn --------------------------------------------------------------------

LOAD, TAIL, STUB = 0x00258000, 0x00257F00, 0x00257E00
STATE = 0x2003F000                    # r4: GuiCodeState; the ms clock at +0x204
SENDER = 0x20000100                   # the host API cell holding the sender's address
SLOTS = {k: 0x20008300 + 2 * i for i, k in enumerate(cv.STATUS_FIELDS)}
CELLS = {k: 0x2003B000 + 4 * i for i, k in enumerate(cv.CELLS_U8 + cv.CELLS_U16)}
GROUPS = dict(zip(cv.BUTTONS, (190, 191, 192, 193)))
SCRATCH, FLAGS = 0x2003C000, 0x2003C010
STACK = 0x2003E000


@pytest.fixture(scope="module")
def routine():
    plan = cv.BmsCvPlan(slots=SLOTS, groups=GROUPS, cells=CELLS, scratch=SCRATCH, flags=FLAGS)
    blob, entry = cv.build(plan, LOAD, TAIL, SENDER)
    return blob, LOAD + entry


class Tick:
    """One Unicorn machine with the routine loaded; `run()` executes one tick."""

    def __init__(self, routine):
        blob, self.entry = routine
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.mem_map(0x00250000, 0x10000)
        uc.mem_map(0x20000000, 0x40000)
        uc.mem_write(LOAD, blob)
        uc.mem_write(STUB, struct.pack("<H", 0x4770))                 # bx lr
        uc.mem_write(SENDER, struct.pack("<I", STUB | 1))
        uc.mem_write(TAIL, struct.pack("<H", 0xE7FE))                 # b . (never reached)
        self.frames = []
        uc.hook_add(UC_HOOK_CODE, self._send, begin=STUB, end=STUB)
        self.ms = 100_000

    def _send(self, uc, address, size, _user):
        r0 = uc.reg_read(UC_ARM_REG_R0)
        self.frames.append(bytes(uc.mem_read(r0, 12)))

    def u16(self, addr, value=None):
        if value is None:
            return struct.unpack("<H", self.uc.mem_read(addr, 2))[0]
        self.uc.mem_write(addr, struct.pack("<H", value & 0xFFFF))

    def u8(self, addr, value=None):
        if value is None:
            return self.uc.mem_read(addr, 1)[0]
        self.uc.mem_write(addr, bytes([value & 0xFF]))

    def status(self, *, setting, limit=547, current=-10500, flags=0):
        for k, v in (("setting", setting), ("limit", limit), ("current", current),
                     ("flags", flags)):
            self.u16(SLOTS[k], v)

    def press(self, button, phase=cv.PHASE_TAP):
        self.u8(cv.phase_addr(GROUPS[button]), phase)

    def release_all(self):
        for k in cv.BUTTONS:
            self.u8(cv.phase_addr(GROUPS[k]), 0)

    def run(self, seconds=0.05):
        self.ms += int(seconds * 1000)
        self.uc.mem_write(STATE + cv.CLOCK_OFFSET, struct.pack("<I", self.ms))
        self.uc.reg_write(UC_ARM_REG_R4, STATE)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_PC, self.entry | 1)
        self.uc.emu_start(self.entry | 1, TAIL, count=5000)
        assert self.uc.reg_read(UC_ARM_REG_PC) == TAIL, "the tick did not reach its tail"

    def tap(self, button):
        self.press(button)
        self.run()
        self.release_all()
        self.run()

    @property
    def pending(self):
        return self.u16(SCRATCH + cv.PEND)

    def cell(self, name):
        return (self.u8 if name in cv.CELLS_U8 else self.u16)(CELLS[name])

    def sent(self):
        out = []
        for f in self.frames:
            assert f[:4] == cv.START_FRAME_ID, f.hex()
            out.append(f[4:12])
        return out


@pytest.fixture
def tick(routine):
    t = Tick(routine)
    t.status(setting=0xFFFF, limit=0xFFFF, current=0xFFFF, flags=0xFFFF)
    t.run()
    return t


def test_with_no_status_every_field_is_dashes_and_no_button_sends(tick):
    for k in cv.CELLS_U8:
        assert tick.cell(k) == cv.STALE
    assert tick.cell("lim_val") == cv.INVALID
    for b in cv.BUTTONS:
        tick.tap(b)
    assert tick.sent() == [] and all(tick.cell(k) == cv.STALE for k in cv.CELLS_U8)


def test_the_status_fills_the_cells(tick):
    tick.status(setting=552, limit=554, current=-10500, flags=2)
    tick.run()
    assert (tick.cell("set_state"), tick.cell("set_val")) == (cv.SET_NUM, 552)
    assert tick.cell("lim_val") == 554
    assert (tick.cell("cur_state"), tick.cell("cur_val")) == (cv.CUR_NUM, 105)
    assert tick.cell("full_state") == cv.FULL_YES
    assert tick.pending == 552 and tick.cell("pend_state") in (cv.PEND_NUM,
                                                               cv.PEND_NUM + cv.PEND_ALT)
    tick.status(setting=0, current=0, flags=1)
    tick.run()
    assert tick.cell("set_state") == cv.SET_DEFAULT and tick.cell("cur_state") == cv.CUR_STOPPED
    assert tick.cell("full_state") == cv.FULL_NO
    assert tick.pending == cv.DEFAULT and tick.cell("pend_state") == cv.PEND_DEFAULT


def test_every_current_reads_as_the_model(routine):
    t = Tick(routine)
    for raw in range(0x10000):
        if raw == 0xFFFF:
            continue
        t.status(setting=550, current=raw)
        t.run()
        want = cv.amps(raw)
        if want is None:
            assert t.cell("cur_state") == cv.CUR_STOPPED, raw
        else:
            assert (t.cell("cur_state"), t.cell("cur_val")) == (cv.CUR_NUM, want), raw


def test_the_stepper_follows_the_model_and_stops_at_both_ends(tick):
    tick.status(setting=0)
    tick.run()
    want = cv.DEFAULT
    for button, delta, n in (("minus", -1, 40), ("plus", 1, 70), ("minus", -1, 3)):
        for _ in range(n):
            tick.tap(button)
            want = cv.step(want, delta)
            assert tick.pending == want
    assert tick.pending == 567
    tick.tap("default")
    assert tick.pending == cv.DEFAULT and tick.sent() == []


def test_a_held_press_is_one_step(tick):
    tick.status(setting=550)
    tick.run()
    tick.press("plus", 1)
    tick.run()
    tick.press("plus", cv.PHASE_HELD)
    for _ in range(20):
        tick.run()
    tick.press("plus", 4)
    tick.run()
    tick.release_all()
    tick.run()
    assert tick.pending == 551


def test_set_sends_the_stepper_value_once_big_endian(tick):
    tick.status(setting=552)
    tick.run()
    tick.tap("plus")
    tick.tap("set")
    assert tick.sent() == [cv.command_wire(553)]
    tick.run()
    assert len(tick.sent()) == 1
    tick.tap("default")
    tick.tap("set")
    assert tick.sent()[-1] == cv.command_wire(cv.DEFAULT)


def test_set_sends_only_an_allowed_value_whatever_the_stepper_holds(routine):
    """The routine's own last check, for every value the stepper's cell could hold (SRAM is
    garbage at power-on and the stamp could match by chance): Set sends exactly the model's
    frame for an allowed value and nothing for anything else."""
    t = Tick(routine)
    t.status(setting=550)
    t.run()
    for stored in range(0x10000):
        t.frames.clear()
        t.u16(SCRATCH + cv.LAST, 550)           # no re-seed: the stepper keeps `stored`
        t.u16(SCRATCH + cv.PEND, stored)
        t.u8(FLAGS + cv.PREV + cv.BUTTONS.index("set"), 0)
        t.press("set")
        t.run()
        t.release_all()
        assert t.sent() == ([cv.command_wire(stored)] if cv.allowed(stored) else []), stored


def test_a_rejected_set_turns_the_stepper_red_after_the_grace_and_a_step_clears_it(tick):
    tick.status(setting=550)
    tick.run()
    tick.tap("plus")
    tick.tap("set")                             # the BMS keeps 550
    tick.run(1.0)
    assert tick.cell("pend_state") % cv.PEND_ALT == cv.PEND_NUM
    tick.run(cv.GRACE_S + 1)
    assert tick.cell("pend_state") % cv.PEND_ALT == cv.PEND_NUM_RED
    tick.tap("plus")
    assert tick.cell("pend_state") % cv.PEND_ALT == cv.PEND_NUM


def test_an_accepted_set_never_turns_red(tick):
    tick.status(setting=550)
    tick.run()
    tick.tap("plus")
    tick.tap("set")
    tick.run(1.0)
    tick.status(setting=551, limit=550)         # the ack: new setting, old limit
    tick.run(cv.GRACE_S + 1)
    assert tick.cell("pend_state") % cv.PEND_ALT == cv.PEND_NUM and tick.pending == 551


def test_a_setting_changed_elsewhere_reseeds_the_stepper(tick):
    tick.status(setting=550)
    tick.run()
    tick.tap("plus")
    tick.status(setting=560)
    tick.run()
    assert tick.pending == 560


def test_the_stepper_arm_flips_on_every_new_value(tick):
    tick.status(setting=550)
    tick.run()
    seen = set()
    for _ in range(4):
        tick.tap("plus")
        seen.add(tick.cell("pend_state"))
        tick.run()
        assert tick.cell("pend_state") in seen          # steady between changes
    assert seen == {cv.PEND_NUM, cv.PEND_NUM + cv.PEND_ALT}


def test_garbage_scratch_is_stamped_and_dropped(routine):
    t = Tick(routine)
    for a in range(8):
        t.u8(SCRATCH + a, 0xA5)
        t.u8(FLAGS + a, 0x5A)
    t.status(setting=555)
    t.run()
    assert t.u16(SCRATCH + cv.MAGIC_AT) == cv.MAGIC and t.pending == 555 and t.sent() == []
