"""Tests for the WRAP trajectory generator."""

from openap import FlightGenerator


def test_cruise_range_in_meters():
    """The last sample should be within one time step of the requested range."""
    dt = 60
    distance = 1_000_000
    cruise = FlightGenerator("B789").cruise(dt=dt, range_cr=distance)

    last = cruise.iloc[-1]
    assert last["s"] <= distance < last["s"] + last["v"] * dt
