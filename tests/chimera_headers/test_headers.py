# SPDX-FileCopyrightText: 2015-present William Schoenell <wschoenell@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later
"""Headers against core's fake instruments: expose, then read the FITS cards."""

import logging
import random
import threading

import pytest
from astropy.io import fits
from chimera.core.bus import Bus
from chimera.core.manager import Manager
from chimera.core.site import Site
from chimera.instruments.fakecamera import FakeCamera
from chimera.instruments.fakedome import FakeDome
from chimera.instruments.fakefocuser import FakeFocuser
from chimera.instruments.faketelescope import FakeTelescope
from chimera.instruments.fakeweatherstation import FakeWeatherStation

from chimera_headers.controllers.headers import Headers

LOCATIONS = {
    "camera": "/FakeCamera/fake",
    "telescope": "/FakeTelescope/fake",
    "dome": "/FakeDome/fake",
    "focuser": "/FakeFocuser/fake",
    "weatherstation": "/FakeWeatherStation/fake",
    "site": "/Site/0",
}


@pytest.fixture
def chimera_log(caplog):
    # chimera's logger does not propagate to the root logger caplog listens on
    logger = logging.getLogger("chimera")
    logger.addHandler(caplog.handler)
    yield caplog
    logger.removeHandler(caplog.handler)


@pytest.fixture
def manager(chimera_log):
    bus = Bus(f"tcp://127.0.0.1:{random.randint(20000, 60000)}")
    bus_thread = threading.Thread(target=bus.run_forever, daemon=True)
    bus_thread.start()
    assert bus._bus_started.wait(5)
    manager = Manager(bus, site=Site())
    manager.add_class(FakeTelescope, "fake")
    manager.add_class(FakeDome, "fake", config={"telescope": LOCATIONS["telescope"]})
    manager.add_class(FakeFocuser, "fake")
    manager.add_class(FakeWeatherStation, "fake")
    manager.add_class(FakeCamera, "fake", config={"telescope_focal_length": 2000.0})
    yield manager
    manager.shutdown()
    bus.shutdown()
    bus_thread.join(timeout=10)


def override(manager, kind):
    manager.add_class(Headers, kind, config={kind: LOCATIONS[kind]})


def expose(manager, tmp_path, **request):
    camera = manager.get_proxy(LOCATIONS["camera"])
    urls = camera.expose(
        exptime=0.0,
        filename=str(tmp_path / "frame-$DATE-$TIME"),
        wait_dome=False,
        **request,
    )
    return fits.getheader(urls[0].split(",")[0].removeprefix("file://"))


def custom(header):
    return {key for key in header if "Custom." in header.comments[key]}


def assert_no_bus_serialization_errors(log):
    # a value the bus could only carry because everything shared one process
    assert "won't work on remote buses" not in log.text


def test_camera(manager, tmp_path, chimera_log):
    override(manager, "camera")
    header = expose(manager, tmp_path, binning="1x1", window="11:60,21:40")
    assert {"DATE-OBS", "EXPTIME", "CCDSUM", "DETSEC", "CRPIX1", "CD2_2"} <= custom(
        header
    )
    assert header["CCDSUM"] == "1 1"
    assert header["DETSEC"] == "11:60,21:40"
    assert_no_bus_serialization_errors(chimera_log)


def test_telescope_with_two_value_target(manager, tmp_path, chimera_log):
    # FakeTelescope, like most drivers, returns (ra, dec) without an epoch
    override(manager, "telescope")
    telescope = manager.get_proxy(LOCATIONS["telescope"])
    telescope.slew_to_alt_az(60.0, 90.0)
    header = expose(manager, tmp_path)
    assert {"TELESCOP", "RA", "DEC", "AIRMASS", "CRVAL1", "CRVAL2"} <= custom(header)
    assert header["AIRMASS"] == pytest.approx(1.15, abs=0.01)


def test_dome_reports_live_mode_flap_and_wind_screen(manager, tmp_path):
    override(manager, "dome")
    manager.get_proxy(LOCATIONS["dome"]).track()
    header = expose(manager, tmp_path)
    assert {"DOME_MDL", "DOME_TRK", "DOME_SLT", "DOME_FLP", "DOME_WSC"} <= custom(
        header
    )
    assert header["DOME_TRK"] == "Track"


def test_focuser(manager, tmp_path):
    override(manager, "focuser")
    header = expose(manager, tmp_path)
    assert {"FOCUSER", "FOCUS"} <= custom(header)


def test_site_matches_the_core_format(manager, tmp_path, chimera_log):
    core = expose(manager, tmp_path)
    override(manager, "site")
    header = expose(manager, tmp_path)
    assert {"SITE", "LATITUDE", "LONGITUD", "ALTITUDE"} <= custom(header)
    for key in ("SITE", "LATITUDE", "LONGITUD", "ALTITUDE"):
        assert header[key] == core[key], key
    assert_no_bus_serialization_errors(chimera_log)


def test_weather_station_keeps_every_card(manager, tmp_path):
    core = expose(manager, tmp_path)
    override(manager, "weatherstation")
    header = expose(manager, tmp_path)
    weather = {key for key in core if key.startswith(("ENV", "SEE"))}
    assert weather
    assert weather <= custom(header)


def test_removing_the_controller_restores_core_metadata(manager, tmp_path):
    override(manager, "camera")
    manager.remove("/Headers/camera")
    header = expose(manager, tmp_path)
    assert "EXPTIME" in header
    assert not custom(header)


def test_unreachable_instrument_is_named(manager, chimera_log):
    with pytest.raises(Exception):
        manager.add_class(Headers, "lost", config={"camera": "/FakeCamera/lost"})
    assert "/FakeCamera/lost is not reachable" in chimera_log.text
