# SPDX-FileCopyrightText: 2015-present William Schoenell <wschoenell@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later
"""Controller that overrides an instrument's FITS metadata with custom keys."""

import datetime
from math import cos, pi, sin

from chimera.core.chimeraobject import ChimeraObject
from chimera.core.exceptions import ChimeraException, ObjectNotFoundException
from chimera.util.coord import Coord
from chimera.util.image import ImageUtil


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
        :return: Instrument proxy, or False if it cannot be reached.
        """
        try:
            p = self.get_proxy(self.instrument_location)
            if not p.ping():
                return False
            return p
        except ObjectNotFoundException:
            return False

    def get_metadata(self, request):
        return self._metadata_function[self.instrument_type](request)

    # ---- metadata functions ----

    def get_metadata_camera(self, request):
        """Custom metadata for a camera instrument."""
        extra_header_info = self.instrument.get_extra_header_info()
        md = [
            (
                "DATE-OBS",
                ImageUtil.format_date(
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
            (
                "CCD_DIMX",
                self.instrument.get_physical_size()[0],
                "Custom. CCD X Dimension Size",
            ),
            (
                "CCD_DIMY",
                self.instrument.get_physical_size()[1],
                "Custom. CCD Y Dimension Size",
            ),
            (
                "CCDPXSZX",
                self.instrument.get_pixel_size()[0],
                "Custom. CCD X Pixel Size [micrometer]",
            ),
            (
                "CCDPXSZY",
                self.instrument.get_pixel_size()[1],
                "Custom. CCD Y Pixel Size [micrometer]",
            ),
        ]

        if "frame_temperature" in extra_header_info.keys():
            md += [
                (
                    "CCD-TEMP",
                    extra_header_info["frame_temperature"],
                    "Custom. CCD Temperature at Exposure Start [deg. C]",
                )
            ]

        focal_length = self.instrument["telescope_focal_length"]
        if focal_length is not None:  # without a focal length we cannot store WCS
            mode, binning, top, left, width, height = (
                self.instrument._get_readout_mode_info(
                    request["binning"], request["window"]
                )
            )
            bin_factor = extra_header_info.get("binning_factor", 1.0)
            pix_w, pix_h = self.instrument.get_pixel_size()

            scale_x = bin_factor * (((180 / pi) / focal_length) * (pix_w * 0.001))
            scale_y = bin_factor * (((180 / pi) / focal_length) * (pix_h * 0.001))

            full_width, full_height = self.instrument.get_physical_size()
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
        return [
            ("FOCUSER", str(self.instrument["model"]), "Custom. Focuser Model."),
            (
                "FOCUS",
                self.instrument.get_position(),
                "Custom. Focuser position used for this observation.",
            ),
        ]

    def get_metadata_dome(self, request):
        """Custom metadata for a dome instrument."""
        slit = "Open" if self.instrument.is_slit_open() else "Closed"
        return [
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

    def get_metadata_telescope(self, request):
        """Custom metadata for a telescope instrument."""
        ra, dec = self.instrument.get_position_ra_dec()
        alt, az = self.instrument.get_position_alt_az()
        target_ra, target_dec, _epoch = self.instrument.get_target_ra_dec()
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
        return []  # FIXME

    def get_metadata_site(self, request):
        return [
            ("SITE", self.instrument["name"], "Custom. Site name (in config)"),
            ("LATITUDE", str(self.instrument["latitude"]), "Custom. Site latitude"),
            ("LONGITUD", str(self.instrument["longitude"]), "Custom. Site longitude"),
            ("ALTITUDE", str(self.instrument["altitude"]), "Custom. Site altitude"),
        ]
