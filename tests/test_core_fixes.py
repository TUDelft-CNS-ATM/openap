"""Targeted regression tests for fuel, thrust, drag, and nav fixes."""

import warnings

import numpy as np
import pytest

from openap import Drag, FuelFlow, Thrust, aero
from openap.extra import nav


class TestFuelFlowFixes:
    """Tests for FuelFlow numerical stability and parameter handling."""

    def test_at_thrust_no_overflow_and_bounded(self):
        ff = FuelFlow("A320")
        n_eng = ff.aircraft["engine"]["number"]
        Tmax = ff.engine["max_thrust"] * n_eng

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            high_vals = [ff.at_thrust(r * Tmax) for r in [5.0, 15.0, 20.0, 100.0]]
            low_val = ff.at_thrust(-10.0 * Tmax)

        assert not caught
        expected_high = ff.func_fuel(1.2) * n_eng
        expected_low = ff.func_fuel(0.03) * n_eng
        for val in high_vals:
            assert np.isfinite(val)
            assert val == pytest.approx(expected_high, rel=1e-9)
        assert np.isfinite(low_val)
        assert low_val == pytest.approx(expected_low, rel=1e-9)

    def test_takeoff_default_alt_and_throttle(self):
        ff = FuelFlow("A320")

        ff_default = ff.takeoff(tas=150)
        ff_none = ff.takeoff(tas=150, alt=None)
        ff_zero = ff.takeoff(tas=150, alt=0)
        assert ff_default == pytest.approx(ff_zero, rel=1e-12)
        assert ff_none == pytest.approx(ff_zero, rel=1e-12)

        Tmax = ff.thrust.takeoff(tas=150, alt=0)
        assert ff.takeoff(tas=150, alt=0, throttle=0.5) == pytest.approx(
            ff.at_thrust(0.5 * Tmax), rel=1e-12
        )
        assert ff.takeoff(tas=150, alt=0, throttle=0.0) == pytest.approx(
            ff.at_thrust(0.0), rel=1e-12
        )
        assert ff.takeoff(tas=150, alt=0, throttle=0.0) > 0.0

    def test_enroute_limit_parameter(self):
        ff = FuelFlow("A320")

        # Steep climb exceeding climb thrust limit
        ff_lim = ff.enroute(mass=66300, tas=280, alt=20000, vs=2000, limit=True)
        ff_unlim = ff.enroute(mass=66300, tas=280, alt=20000, vs=2000, limit=False)
        T_climb = ff.thrust.climb(tas=280, alt=20000, roc=2000)
        assert ff_lim == pytest.approx(ff.at_thrust(T_climb), rel=1e-9)
        assert ff_unlim > ff_lim

        # Steep descent below idle thrust limit
        ff_desc_lim = ff.enroute(mass=66300, tas=250, alt=35000, vs=-2000, limit=True)
        ff_desc_unlim = ff.enroute(
            mass=66300, tas=250, alt=35000, vs=-2000, limit=False
        )
        T_idle = ff.thrust.descent_idle(tas=250, alt=35000)
        assert ff_desc_lim == pytest.approx(ff.at_thrust(T_idle), rel=1e-9)
        assert ff_desc_unlim < ff_desc_lim


class TestThrustFixes:
    """Tests for Thrust altitude Mach and high-altitude clamping."""

    def test_takeoff_and_descent_idle_use_altitude_for_mach(self):
        th = Thrust("A320")
        tas = 250.0
        alt = 35000.0
        mach = aero.tas2mach(tas * aero.kts, alt * aero.ft)
        P = aero.pressure(alt * aero.ft)
        dP = P / aero.p0
        bpr = th.eng_bpr
        G0 = 0.0606 * bpr + 0.6337
        A = -0.4327 * dP**2 + 1.3855 * dP + 0.0472
        Z = 0.9106 * dP**3 - 1.7736 * dP**2 + 1.8697 * dP
        X = 0.1377 * dP**3 - 0.4374 * dP**2 + 1.3003 * dP
        expected = (
            A
            - 0.377 * (1 + bpr) / np.sqrt((1 + 0.82 * bpr) * G0) * Z * mach
            + (0.23 + 0.19 * np.sqrt(bpr)) * X * mach**2
        ) * th.eng_max_thrust * th.eng_number

        assert th.takeoff(tas, alt) == pytest.approx(expected, rel=1e-9)
        assert th.descent_idle(tas, alt) == pytest.approx(0.07 * expected, rel=1e-9)

    def test_climb_nonnegative_high_altitude(self):
        th = Thrust("A320")
        assert th.climb(tas=450, alt=70000, roc=1000) == 0.0
        assert th.climb(tas=450, alt=80000, roc=1000) == 0.0


class TestDragWaveDragVs:
    """Tests for wave drag vertical-speed propagation."""

    def test_wave_drag_passes_vs_to_cl(self):
        drag_wave = Drag("A320", wave_drag=True)
        mass, tas, alt, vs = 65000.0, 480.0, 35000.0, 4000.0

        mach = aero.tas2mach(tas * aero.kts, alt * aero.ft)
        cl_vs, qS = drag_wave._cl(mass, tas, alt, vs=vs)
        cos_sweep = np.cos(np.deg2rad(drag_wave.aircraft["wing"]["sweep"]))
        tc = drag_wave.aircraft["wing"]["t/c"]
        if tc is None:
            tc = 0.12
        mach_crit = (
            0.95 / cos_sweep
            - tc / cos_sweep**2
            - 0.1 * cl_vs / cos_sweep**3
            - 0.108
        )
        dCdw = 20.0 * max(mach - mach_crit, 0.0) ** 4
        cd0 = drag_wave.polar["clean"]["cd0"] + dCdw
        k = drag_wave.polar["clean"]["k"]
        expected = (cd0 + k * cl_vs**2) * qS

        assert drag_wave.clean(mass, tas, alt, vs=vs) == pytest.approx(
            expected, rel=1e-9
        )


class TestNavAirportCache:
    """Tests for nav airport database caching."""

    def test_airport_and_closest_airport_cache(self, monkeypatch):
        calls = 0
        real_read = nav._read_airport

        def counted_read():
            nonlocal calls
            calls += 1
            return real_read()

        monkeypatch.setattr(nav, "airports", None)
        monkeypatch.setattr(nav, "_read_airport", counted_read)

        ap1 = nav.airport("EHAM")
        ap2 = nav.airport("KJFK")
        closest = nav.closest_airport(52.3, 4.76)

        assert ap1 is not None and ap1["icao"] == "EHAM"
        assert ap2 is not None and ap2["icao"] == "KJFK"
        assert closest == "EHAM"
        assert calls == 1
