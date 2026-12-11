# SPDX-FileCopyrightText: 2015-present William Schoenell <wschoenell@gmail.com>
# SPDX-License-Identifier: GPL-2.0-or-later
"""The small parsers the overrides use instead of objects the bus cannot carry."""

from chimera_headers.controllers.headers import date_obs, window_origin


def test_date_obs_accepts_the_string_the_bus_delivers():
    assert date_obs("2026-12-11T10:00:00.500000") == "2026-12-11T10:00:00.500000"


def test_window_origin_is_zero_based():
    assert window_origin(None) == (0, 0)
    assert window_origin("11:60, 21:40") == (10, 20)
    assert window_origin("60:11,40:21") == (10, 20)
