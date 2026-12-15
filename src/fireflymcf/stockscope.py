"""The recipe's stock image, for readers that must judge an edit against the image a build
started from rather than the one an earlier op left (2026-11-08).

`recipe` holds `stock_scope(ctx.stock)` around every op's apply and verify. Inside it,
`stock_image(data)` is the compile's stock; outside it, a direct caller's `data` is taken as the
stock. Readers: `donors` (record witnesses, as `witness_scope`/`witness_image`) and
`statusbind.spare_cell_indices` (the stock row count of the display-cell table) and `sramreach`
(the render state and the free cell area, `locate_render_state` and `cell_area`).

A built image used as a compile base is that recipe's stock. A reader that cannot judge such an
image (one whose display-cell table was grown) refuses rather than guess.
"""
from __future__ import annotations

import contextlib
import contextvars

_STOCK_IMAGE: contextvars.ContextVar = contextvars.ContextVar("fireflymcf_stock_image",
                                                              default=None)


@contextlib.contextmanager
def stock_scope(stock: bytes | None):
    """Within the block, `stock_image` returns `stock` (None: each caller's own `data`)."""
    token = _STOCK_IMAGE.set(None if stock is None else bytes(stock))
    try:
        yield
    finally:
        _STOCK_IMAGE.reset(token)


def stock_image(data: bytes) -> bytes:
    """The recipe's stock inside `stock_scope`, else `data` itself."""
    stock = _STOCK_IMAGE.get()
    return bytes(data) if stock is None else stock


# --- the pre-0.14 spare-row rule, for a recipe whose flashed image must still reproduce ----------
#
# Before 0.14 `statusbind.spare_cell_indices` counted only colour fields and `value_slot`s, and
# offered rows a record names through its R29-R32 row-index slots (a level fill's size) as spare:
# on 13.6 all eleven it offered (203, 207, 211-223, 638, 639) are such rows. A project with
# `legacy_spare_rows: true` keeps that rule so an image already on a coach compiles byte for byte;
# every other compile uses the corrected one. `recipe` holds this scope beside `stock_scope`.

_LEGACY_SPARE_ROWS: contextvars.ContextVar = contextvars.ContextVar(
    "fireflymcf_legacy_spare_rows", default=False)


@contextlib.contextmanager
def legacy_spare_rows_scope(on: bool):
    """Within the block, `legacy_spare_rows()` returns `on`."""
    token = _LEGACY_SPARE_ROWS.set(bool(on))
    try:
        yield
    finally:
        _LEGACY_SPARE_ROWS.reset(token)


def legacy_spare_rows() -> bool:
    """True inside a `legacy_spare_rows_scope(True)`: the pre-0.14 spare-row rule."""
    return _LEGACY_SPARE_ROWS.get()
