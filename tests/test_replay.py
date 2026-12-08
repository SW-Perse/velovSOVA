from __future__ import annotations

import pandas as pd

from velov.replay import last_days


def test_last_days_includes_one_extra_observation_for_final_truth() -> None:
    timestamps = pd.date_range("2026-01-01", periods=24 * 10, freq="h", tz="UTC")
    frame = pd.DataFrame({"timestamp": timestamps})

    replay_window = last_days(frame, 7)

    assert len(replay_window) == 24 * 7 + 1
    assert replay_window["timestamp"].max() - replay_window["timestamp"].min() == pd.Timedelta(days=7)
