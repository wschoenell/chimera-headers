# SPDX-FileCopyrightText: 2015-present William Schoenell <wschoenell@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later
"""Controller that overrides an instrument's FITS metadata with custom keys."""

import datetime
from math import cos, pi, sin

from chimera.core.chimeraobject import ChimeraObject
from chimera.core.exceptions import ChimeraException
from chimera.util.coord import Coord
from chimera.util.image import ImageUtil
from chimera.util.position import airmass

# (feature, card, reading, units key or None, comment), in core's order
WEATHER_CARDS = [
    (
        "WeatherTemperature",
        "ENVTEM",
        "temperature",
        "temperature",
        "Weather station temperature",
    ),
    (
        "WeatherTemperature",
        "ENVDEW",
        "dew_point",
        "dew_point",
        "Weather station dew point",
    ),
    (
        "WeatherHumidity",
        "ENVHUM",
        "humidity",
        "humidity",
        "Weather station relative humidity",
    ),
    ("WeatherWind", "ENVWIN", "wind_speed", "wind_speed", "Weather station wind speed"),
    (
        "WeatherWind",
        "ENVDIR",
        "wind_direction",
        "wind_direction",
        "Weather station wind direction",
    ),
    (
        "WeatherPressure",
        "ENVPRE",
        "pressure",
        "pressure",
        "Weather station air pressure",
    ),
    (
        "WeatherTransparency",
        "ENVSKT",
        "sky_transparency",
        "sky_transparency",
        "Weather station Sky Transparency",
    ),
    (
        "WeatherSafety",
        "ENVSAFE",
        "is_safe_to_open",
        None,
        "Weather station safe to open flag",
    ),
    ("WeatherSeeing", "SEEING", "seeing", "seeing", "Seeing measurement"),
    (
        "WeatherSeeing",
        "SEEINGZ",
        "seeing_at_zenith",
        "seeing_at_zenith",
        "Seeing at zenith",
    ),
    ("WeatherSeeing", "SEEFLUX", "flux", "flux", "Flux from seeing source"),
    ("WeatherSeeing", "SEEAIRM", "airmass", None, "Airmass of seeing source"),
]


def window_origin(window):
    """(left, top) of a "x1:x2,y1:y2" window, 1-based and inclusive like core's."""
    if window is None:
        return 0, 0
    xx, yy = window.split(",")
    x1, x2 = (int(v) for v in xx.strip().split(":"))
    y1, y2 = (int(v) for v in yy.strip().split(":"))
    return min(x1, x2) - 1, min(y1, y2) - 1


def date_obs(value):
    # over the bus a datetime arrives as its ISO string
    if isinstance(value, str):
        value = datetime.datetime.fromisoformat(value)
    return ImageUtil.format_date(value)


class Headers(ChimeraObject):
    # This controller handles a single instrument at a time. If you need more,
    # add more instances of this controller to chimera.config.

    __config__ = {
        "camera": None,
        "dome": None,
        "focuser": None,
        "site": None,
        "telescope": None,
        "weatherstation": None,
    }

    def __init__(self):
        ChimeraObject.__init__(self)
        self.instrument = None

    def __start__(self):
        # Map each instrument type to the metadata function used by get_metadata().
        self._metadata_function = {
            "camera": self.get_metadata_camera,
            "dome": self.get_metadata_dome,
            "focuser": self.get_metadata_focuser,
            "telescope": self.get_metadata_telescope,
            "site": self.get_metadata_site,
            "weatherstation": self.get_metadata_weather_station,
        }
        # Get instrument type and location.
        self.instrument_type, self.instrument_location = self._get_instrument_name()
        self.instrument = self.get_instrument()
        self.log.info(
            f"Overriding {self.instrument_location} instrument metadata methods "
            f"to the ones from {self.get_location()}"
        )
        # Redirect the instrument's get_metadata to this controller.
        self.instrument.set_metadata_method(self.get_location())

    def __stop__(self):
        # the instrument would otherwise keep calling a controller that is gone
        if self.instrument is None:
            return
        try:
            self.instrument.set_metadata_method(None)
        except Exception:
            self.log.exception(
                f"Could not restore {self.instrument_location} default metadata."
            )

    def _get_instrument_name(self):
        """
        This controller handles a single instrument at a time. If you need
        more, add more instances of this controller to chimera.config.

        :return instrument_type: Type of the instrument, e.g. telescope, focuser.
        :return instrument_location: Location of the instrument, e.g. /Telescope/0.
        """
        keys = list(self.__config__.keys())
        config_dict = {k: self[k] for k in keys}
        instrument = [[k, v] for k, v in config_dict.items() if v is not None]

        # There must be exactly one instrument configured.
        if len(instrument) != 1:
            self.log.error(
                f"Number of instruments different of one at {self.get_location()}: "
                f"{instrument}"
            )
            if len(instrument) > 1:
                raise ChimeraException(
                    f"{self.get_location()} controller configuration must have "
                    "only ONE type of instrument!"
                )
            raise ChimeraException(
                f"{self.get_location()} controller configuration must have "
                "at least ONE type of instrument!"
            )
        return instrument[0][0], instrument[0][1]  # type, location

    def get_instrument(self):
        """
        :return: Instrument proxy.
        :raises ChimeraException: when the instrument does not answer.
        """
        proxy = self.get_proxy(self.instrument_location)
        if not proxy.ping():
            raise ChimeraException(
                f"{self.get_location()}: {self.instrument_location} is not reachable"
            )
        return proxy

    def get_metadata(self, request):
        return self._metadata_function[self.instrument_type](request)

    # ---- metadata functions ----

    def get_metadata_camera(self, request):
        """Custom metadata for a camera instrument."""
        extra_header_info = self.instrument.get_extra_header_info()
        physical_size = self.instrument.get_physical_size()
        pixel_size = self.instrument.get_pixel_size()
        md = [
            (
                "DATE-OBS",
                date_obs(
                    extra_header_info.get(
                        "frame_start_time", datetime.datetime.now(datetime.UTC)
                    )
                ),
                "Custom. Date exposure started",
            ),
            ("EXPTIME", float(request["exptime"]), "Custom. exposure time in seconds"),
            ("IMAGETYP", request["type"].strip(), "Custom. Image type"),
            ("SHUTTER", str(request["shutter"]), "Custom. Requested shutter state"),
            (
                "INSTRUME",
                str(self.instrument["camera_model"]),
                "Custom. Name of instrument",
            ),
            ("CCD", str(self.instrument["ccd_model"]), "Custom. CCD Model"),
            ("CCD_DIMX", physical_size[0], "Custom. CCD X Dimension Size"),
            ("CCD_DIMY", physical_size[1], "Custom. CCD Y Dimension Size"),
            ("CCDPXSZX", pixel_size[0], "Custom. CCD X Pixel Size [micrometer]"),
            ("CCDPXSZY", pixel_size[1], "Custom. CCD Y Pixel Size [micrometer]"),
        ]

        if request["window"] is not None:
            md += [
                (
                    "DETSEC",
                    request["window"],
                    "Custom. Detector coodinates of the image",
                )
            ]

        if "frame_temperature" in extra_header_info.keys():
            md += [
                (
                    "CCD-TEMP",
                    extra_header_info["frame_temperature"],
                    "Custom. CCD Temperature at Exposure Start [deg. C]",
                )
            ]

        binning = request["binning"] or "1x1"
        md += [("CCDSUM", binning.replace("x", " "), "Custom. CCD on-chip summing")]

        focal_length = self.instrument["telescope_focal_length"]
        if focal_length is not None:  # without a focal length we cannot store WCS
            # parsed here: the camera's readout-mode helper returns objects the
            # bus cannot carry
            left, top = window_origin(request["window"])
            bin_factor = extra_header_info.get("binning_factor", 1.0)
            pix_w, pix_h = pixel_size

            scale_x = bin_factor * (((180 / pi) / focal_length) * (pix_w * 0.001))
            scale_y = bin_factor * (((180 / pi) / focal_length) * (pix_h * 0.001))

            full_width, full_height = physical_size
            crpix1 = (int(full_width / 2.0) - left) - 1
            crpix2 = (int(full_height / 2.0) - top) - 1
            rotation = self.instrument["rotation"] * pi / 180.0

            # Adding WCS coordinates according to the FITS standard.
            # Quick sheet: http://www.astro.iag.usp.br/~moser/notes/GAi_FITSimgs.html
            md += [
                ("CRPIX1", crpix1, "Custom. coordinate system reference pixel"),
                ("CRPIX2", crpix2, "Custom. coordinate system reference pixel"),
                (
                    "CD1_1",
                    scale_x * cos(rotation),
                    "Custom. transformation matrix element (1,1)",
                ),
                (
                    "CD1_2",
                    -scale_y * sin(rotation),
                    "Custom. transformation matrix element (1,2)",
                ),
                (
                    "CD2_1",
                    scale_x * sin(rotation),
                    "Custom. transformation matrix element (2,1)",
                ),
                (
                    "CD2_2",
                    scale_y * cos(rotation),
                    "Custom. transformation matrix element (2,2)",
                ),
            ]

        return md

    def get_metadata_focuser(self, request):
        """Custom metadata for a focuser instrument."""
        md = [
            ("FOCUSER", str(self.instrument["model"]), "Custom. Focuser Model."),
            (
                "FOCUS",
                self.instrument.get_position(),
                "Custom. Focuser position used for this observation.",
            ),
        ]
        try:
            md += [
                (
                    "FOCUSTEM",
                    self.instrument.get_temperature(),
                    "Custom. Focuser Temperature at Exposure End [deg. C]",
                )
            ]
        except Exception:
            # most focusers have no sensor; over the bus that is not a
            # NotImplementedError any more
            pass
        return md

    def get_metadata_dome(self, request):
        """Custom metadata for a dome instrument."""
        slit = "Open" if self.instrument.is_slit_open() else "Closed"
        md = [
            ("DOME_MDL", str(self.instrument["model"]), "Custom. Dome Model"),
            ("DOME_TYP", str(self.instrument["style"]), "Custom. Dome Type"),
            (
                # live state; instrument["mode"] is only the startup option
                "DOME_TRK",
                str(self.instrument.get_mode()),
                "Custom. Dome Tracking/Standing",
            ),
            ("DOME_SLT", str(slit), "Custom. Dome slit status"),
        ]
        if self.instrument.features("DomeFlap"):
            flap = "Open" if self.instrument.is_flap_open() else "Closed"
            md += [("DOME_FLP", flap, "Custom. Dome flap status")]
        if self.instrument.features("DomeWindScreen"):
            md += [
                (
                    "DOME_WSC",
                    f"{self.instrument.get_wind_screen_alt():.2f}",
                    "Custom. Dome wind screen altitude",
                )
            ]
        return md

    def get_metadata_telescope(self, request):
        """Custom metadata for a telescope instrument."""
        ra, dec = self.instrument.get_position_ra_dec()
        alt, az = self.instrument.get_position_alt_az()
        # the interface promises (ra, dec, epoch), most drivers return (ra, dec)
        target = self.instrument.get_target_ra_dec()
        target_ra, target_dec = target[0], target[1]
        return [
            ("TELESCOP", self.instrument["model"], "Custom. Telescope Model"),
            ("OPTICS", self.instrument["optics"], "Custom. Telescope Optics Type"),
            ("MOUNT", self.instrument["mount"], "Custom. Telescope Mount Type"),
            (
                "APERTURE",
                self.instrument["aperture"],
                "Custom. Telescope aperture [mm]",
            ),
            (
                "F_LENGTH",
                self.instrument["focal_length"],
                "Custom. Telescope focal length [mm]",
            ),
            (
                "F_REDUCT",
                self.instrument["focal_reduction"],
                "Custom. Telescope focal reduction",
            ),
            (
                "RA",
                str(Coord.from_h(ra).to_hms()),
                "Custom. Right ascension of the observed object",
            ),
            (
                "DEC",
                str(Coord.from_d(dec).to_dms()),
                "Custom. Declination of the observed object",
            ),
            ("EQUINOX", 2000.0, "Custom. coordinate epoch"),
            (
                "ALT",
                str(Coord.from_d(alt).to_dms()),
                "Custom. Altitude of the observed object",
            ),
            (
                "AZ",
                str(Coord.from_d(az).to_dms()),
                "Custom. Azimuth of the observed object",
            ),
            ("AIRMASS", airmass(alt), "Custom. Airmass of the observed object"),
            ("WCSAXES", 2, "Custom. wcs dimensionality"),
            ("RADESYS", "ICRS", "Custom. frame of reference"),
            (
                "CRVAL1",
                Coord.from_h(target_ra).deg,
                "Custom. coordinate system value at reference pixel",
            ),
            (
                "CRVAL2",
                Coord.from_d(target_dec).deg,
                "Custom. coordinate system value at reference pixel",
            ),
            ("CTYPE1", "RA---TAN", "Custom. name of the coordinate axis"),
            ("CTYPE2", "DEC--TAN", "Custom. name of the coordinate axis"),
            ("CUNIT1", "deg", "Custom. units of coordinate value"),
            ("CUNIT2", "deg", "Custom. units of coordinate value"),
        ]

    def get_metadata_weather_station(self, request):
        """Custom metadata for a weather station, the same cards as core's."""
        station = self.instrument
        units = station.get_units(None)
        md = [
            ("ENVMOD", str(station["model"]), "Custom. Weather station Model"),
            (
                "ENVDATE",
                station.get_last_measurement_time(),
                "Custom. Weather station measurement date/time",
            ),
        ]
        features = {}
        for feature, card, reading, unit, comment in WEATHER_CARDS:
            if feature not in features:
                features[feature] = station.features(feature)
            if not features[feature]:
                continue
            value = getattr(station, reading)()
            if isinstance(value, float):
                value = round(value, 2)
            prefix = f"[{units[unit]}] " if unit else ""
            md += [(card, value, f"Custom. {prefix}{comment}")]
        return md

    def get_metadata_site(self, request):
        """Custom metadata for the site, from the float accessors the bus can carry."""
        site = self.instrument
        return [
            ("SITE", site["name"], "Custom. Site name (in config)"),
            (
                "LATITUDE",
                str(Coord.from_d(site.latitude_in_degs()).to_dms()),
                "Custom. Site latitude",
            ),
            (
                "LONGITUD",
                str(Coord.from_d(site.longitude_in_degs()).to_dms()),
                "Custom. Site longitude",
            ),
            ("ALTITUDE", f"{site.altitude_in_m():g}", "Custom. Site altitude"),
        ]
