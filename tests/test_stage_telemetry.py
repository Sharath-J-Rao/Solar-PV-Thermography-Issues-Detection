from thermoai.telemetry import PhaseTelemetry


class FakeClock:
    def __init__(self):
        self.value = 100.0

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


def test_phase_telemetry_accumulates_segments_and_repeated_progress():
    clock = FakeClock()
    telemetry = PhaseTelemetry(clock)

    telemetry.observe("decode")
    clock.advance(2.0)
    telemetry.observe("decode")  # Same phase must not split the segment.
    clock.advance(3.0)
    telemetry.observe("inference")
    clock.advance(4.0)
    telemetry.observe("decode")
    clock.advance(1.0)

    result = telemetry.finish()
    assert result["current_phase"] is None
    assert result["total_seconds"] == 10.0
    assert result["phases"]["decode"] == {"seconds": 6.0, "segments": 2}
    assert result["phases"]["inference"] == {"seconds": 4.0, "segments": 1}


def test_phase_telemetry_handles_empty_and_finished_instances():
    telemetry = PhaseTelemetry(lambda: 10.0)
    empty = telemetry.finish()
    assert empty["total_seconds"] == 0.0
    assert empty["phases"] == {}
    assert telemetry.observe("ignored") == empty


def test_phase_telemetry_clamps_clock_regression_to_zero():
    clock = FakeClock()
    telemetry = PhaseTelemetry(clock)
    telemetry.observe("decode")
    clock.value -= 5.0
    telemetry.observe("inference")
    result = telemetry.finish()
    assert result["phases"]["decode"]["seconds"] == 0.0
