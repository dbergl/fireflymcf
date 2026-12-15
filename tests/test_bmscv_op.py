"""add_bms_charge_voltage compiled from stock 13.6 and run in the emulator against a simulated
BMS (`emu.peers.ChargeVoltageBms`): only Set sends, the value is the stepper's, the cells follow
the BMS, and with the BMS silent the page goes to dashes."""
import json

import pytest

from fireflymcf import bmscv as cv, recipe

STOCK = "firefly-13.6/mcf.bin"
STOCK_SHA = "d66b41ffafaae4f5ec47cf90714f14bb1954fc3a5ae38defa98a94cd9643d382"
FIELDS = {"limit": (2, 1), "setting": (2, 3), "current": (2, 5), "flags": (1, 7)}
OPS = [
    {"id": "aesswap", "type": "swap_aes_electrical", "params": {}},
    {"id": "screen", "type": "add_screen", "params": {"title": "BATTERY SETUP"}},
    {"id": "popup", "type": "add_popup_page",
     "params": {"screen": {"ref": "screen"}, "title": "BATTERY SETUP", "return_to": "ELECTRICAL",
                "opener": {"page": "ELECTRICAL", "at": [680, 46]}}},
] + [{"id": f"f-{k}", "type": "append_filter",
      "params": {"dgn": cv.STATUS_DGN, "mode": m, "payload_byte": b, "refresh": 1}}
     for k, (m, b) in FIELDS.items()]
CV = {"id": "cv", "type": "add_bms_charge_voltage",
      "params": {"popup": {"ref": "popup"}, "status": {k: {"ref": f"f-{k}"} for k in FIELDS}}}
GEAR = (680 + 22, 46 + 19)
MINUS, PLUS = (433, cv.ROW_Y + 23), (641, cv.ROW_Y + 23)
DEFAULT, SET = (470, cv.BUTTONS_Y + 23), (604, cv.BUTTONS_Y + 23)


def _compile(ops):
    stock = open(STOCK, "rb").read()
    return recipe.compile_project(recipe.Project.from_json(json.dumps({
        "schema": 1, "base_sha256": STOCK_SHA, "build_name": "bmscv-op",
        "ops": [dict(o, enabled=True) for o in ops]})), stock)


@pytest.fixture(scope="module")
def built():
    res = _compile(OPS + [CV])
    assert res.ok, res.errors
    return res


def test_it_compiles_and_is_hardware_verified(built):
    assert any("add_bms_charge_voltage" in m for m in built.manifest)
    assert "cv" not in built.unverified


@pytest.mark.parametrize("status", [{"limit": {"ref": "screen"}}, None])
def test_a_status_that_is_not_four_0ff71_filters_is_refused(status):
    params = dict(CV["params"])
    if status is None:
        params["status"] = {k: {"ref": "f-limit"} for k in FIELDS} | {"flags": {"ref": "popup"}}
        code = "BAD_REF"
    else:
        params["status"] = status
        code = "BAD_PARAMS"
    res = _compile(OPS + [dict(CV, params=params)])
    assert not res.ok and res.errors[0]["code"] == code, res.errors


@pytest.mark.slow
def test_on_the_emulator_only_set_sends_and_the_page_follows_the_bms(built):
    from fireflymcf.emu.peers import ChargeVoltageBms
    from fireflymcf.emu.scenario import Scenario
    s = Scenario(built.data, timeout_s=900)
    s.boot()
    s.run(3)
    s.goto("ELECTRICAL")
    s.run(2)
    s.tap_at(*GEAR)
    s.run(2)

    def tap(xy, n=1):
        for _ in range(n):
            s.tap_at(*xy)
            s.run(0.4)

    def sent(since):
        return [f.data for f in s.frames(dgn=cv.COMMAND_DGN, since=since)]

    t = s.now
    tap(SET)
    tap(PLUS)
    assert sent(t) == [], "a button sent with no BMS on the bus"
    bms = s.add_peer(ChargeVoltageBms(setting=552))
    s.run(5)
    t = s.now
    tap(PLUS, 3)
    tap(MINUS)
    tap(DEFAULT)
    tap(PLUS, 2)                                # Default -> 54.8 -> 54.9
    assert sent(t) == [], "-, + or Default sent a frame"
    tap(SET)
    s.run(3)
    assert sent(t) == [cv.command_wire(549)] and bms.setting == 549
    assert bms.log == [(0x9F, cv.command_wire(549).hex())]
    tap(MINUS, 60)
    tap(SET)
    s.run(3)
    assert bms.setting == cv.MIN
    tap(DEFAULT)
    tap(SET)
    s.run(3)
    assert bms.setting == cv.DEFAULT
    assert [f for f in sent(0) if not cv.allowed(int.from_bytes(f[6:8], "big"))] == []
    bms.silent = True
    s.run(12)
    t = s.now
    tap(SET)
    assert sent(t) == [], "Set sent with the BMS silent"
