from __future__ import annotations

from .openclaw_native import OpenClawNativeMethod


class OpenClawLosslessMethod(OpenClawNativeMethod):
    method_name = "openclaw_lossless_claw"

