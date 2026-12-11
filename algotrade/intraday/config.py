"""H-BRK-1 configuration: loads config/intraday/breakout_v1.yaml verbatim."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

DEFAULT_PATH = Path("config/intraday/breakout_v1.yaml")


@dataclass(frozen=True)
class BreakoutConfig:
    timeframe_minutes: int = 15
    swing_confirmation_bars: int = 2
    level_max_age_sessions: int = 5
    signal_window: tuple[str, str] = ("09:30", "15:00")
    time_buckets: tuple[tuple[str, str], ...] = (
        ("09:30", "10:30"), ("10:30", "12:30"),
        ("12:30", "14:00"), ("14:00", "15:00"))
    entry: str = "next_bar_open"
    force_exit: str = "15:25"
    horizons_bars: tuple[int, ...] = (1, 2, 4, 8, 16)
    atr_period: int = 14
    b2_ema_period: int = 20
    b2_ema_slope_bars: int = 4
    b3_impulse_min_atr: float = 1.5
    b3_pullback_retrace: tuple[float, float] = (0.20, 0.60)
    b3_displacement_min_atr: float = 0.25
    min_valid_minutes_per_bar: int = 12
    # study conventions (spec §5/§6, not tuned on outcomes)
    notional_inr: float = 100_000.0
    warmup_bars: int = 60
    relvol_lookback_sessions: int = 20
    relvol_min_obs: int = 10
    rearm_bars_inside: int = 4

    @classmethod
    def load(cls, path: Path = DEFAULT_PATH) -> "BreakoutConfig":
        raw = yaml.safe_load(Path(path).read_text())
        return cls(
            timeframe_minutes=int(raw["timeframe_minutes"]),
            swing_confirmation_bars=int(raw["swing_confirmation_bars"]),
            level_max_age_sessions=int(raw["level_max_age_sessions"]),
            signal_window=tuple(raw["signal_window"]),
            time_buckets=tuple(tuple(b) for b in raw["time_buckets"]),
            entry=str(raw["entry"]),
            force_exit=str(raw["force_exit"]),
            horizons_bars=tuple(int(h) for h in raw["horizons_bars"]),
            atr_period=int(raw["atr_period"]),
            b2_ema_period=int(raw["b2_ema_period"]),
            b2_ema_slope_bars=int(raw["b2_ema_slope_bars"]),
            b3_impulse_min_atr=float(raw["b3_impulse_min_atr"]),
            b3_pullback_retrace=tuple(float(x) for x in raw["b3_pullback_retrace"]),
            b3_displacement_min_atr=float(raw["b3_displacement_min_atr"]),
            min_valid_minutes_per_bar=int(raw["min_valid_minutes_per_bar"]),
        )


def bucket_of(hhmm: str, cfg: BreakoutConfig) -> str | None:
    for lo, hi in cfg.time_buckets:
        if lo <= hhmm < hi:
            return f"{lo}-{hi}"
    return None
