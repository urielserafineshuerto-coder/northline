"""Telemetry summary percentile regressions."""

from northline.telemetry import Telemetry


def test_latency_p99_uses_nearest_rank_for_one_hundred_samples():
    telemetry = Telemetry()
    for milliseconds in range(1, 101):
        telemetry.observe_latency(milliseconds / 1000)

    assert telemetry.latency_p99_ms() == 99
