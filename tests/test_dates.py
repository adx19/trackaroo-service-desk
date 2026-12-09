"""Date and window resolution against the message date (cases taken from dev threads)."""

from datetime import date, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agent.rules.dates import in_service_range, resolve_date, resolve_window

MON11, TUE12, WED13, THU14, FRI15, SAT16 = (date(2027, 1, d) for d in (11, 12, 13, 14, 15, 16))


@pytest.mark.parametrize(
    ("expr", "ref", "want"),
    [
        ("this Saturday", WED13, date(2027, 1, 16)),  # D001
        ("Saturday afternoon is fine then", WED13, date(2027, 1, 16)),
        ("20 tareekh ko", THU14, date(2027, 1, 20)),  # D002
        ("Sunday ko free hu, subah 10 baje", FRI15, date(2027, 1, 17)),  # D005
        ("aaj shaam", TUE12, TUE12),  # D013
        ("kal shaam bring karti hu instead", TUE12, WED13),
        ("19 ko shaam ko le aaungi", WED13, date(2027, 1, 19)),  # D014
        ("fri dopahar", MON11, FRI15),  # D022
        ("is friday nahi ho payega next fri same time", TUE12, date(2027, 1, 22)),
        ("21 ko subah", MON11, date(2027, 1, 21)),  # D024
        ("Wednesday 20th afternoon", FRI15, date(2027, 1, 20)),  # D025
        ("Next Monday dopahar ko", THU14, date(2027, 1, 18)),  # D036
        ("tmrw 9am", FRI15, SAT16),  # D038
        ("agle hafte Wednesday ko subah subah", FRI15, date(2027, 1, 20)),  # D044
        ("Thursday around 10am", MON11, THU14),  # D042
        ("this Friday evening", WED13, FRI15),  # D045
        ("Let's do Monday 18th evening then", WED13, date(2027, 1, 18)),  # D052
        ("Monday evening pickup then, after 5", SAT16, date(2027, 1, 18)),  # D055
        ("Wednesday ki jagah Thursday kar dena, same time", TUE12, THU14),  # D057
        ("19 se 26 ko shift kar do, subah", THU14, date(2027, 1, 26)),  # D059
        ("Tuesday nahi, Thursday kar do", MON11, THU14),
        ("Thursday kar do, Tuesday nahi", MON11, THU14),
        ("कल सुबह", FRI15, SAT16),
        ("parso", THU14, SAT16),
        ("5 tareekh", date(2027, 1, 20), date(2027, 2, 5)),
        ("16-Jan", WED13, SAT16),
        ("Jan 29 afternoon", WED13, date(2027, 1, 29)),
    ],
)
def test_resolve_date(expr: str, ref: date, want: date) -> None:
    assert resolve_date(expr, ref) == want


@pytest.mark.parametrize("expr", ["next week kabhi bhi", "jaldi", "", "same time", "service karwani hai"])
def test_no_date(expr: str) -> None:
    assert resolve_date(expr, WED13) is None


@pytest.mark.parametrize(
    ("expr", "want"),
    [
        ("morning would be ideal", "morning"),
        ("subah 10 baje", "morning"),
        ("tmrw 9am", "morning"),
        ("dopahar", "afternoon"),
        ("I'll come around 2", "afternoon"),
        ("2 baje", "afternoon"),
        ("afternoon", "afternoon"),
        ("shaam ko", "evening"),
        ("after 5", "evening"),
        ("6 baje", "evening"),
        ("सुबह", "morning"),
        ("शाम", "evening"),
        ("10 बजे", "morning"),
        ("Venue 1.37 lakh chal gayi", None),
        ("same time", None),
        ("20 tareekh", None),
    ],
)
def test_resolve_window(expr: str, want: str | None) -> None:
    assert resolve_window(expr) == want


def test_service_range() -> None:
    assert in_service_range(date(2027, 1, 12))
    assert in_service_range(date(2027, 2, 6))
    assert not in_service_range(date(2027, 1, 17))  # Sunday
    assert not in_service_range(date(2027, 1, 11))
    assert not in_service_range(date(2027, 3, 1))


DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
refs = st.dates(min_value=date(2027, 1, 1), max_value=date(2027, 2, 28))


@given(refs, st.integers(0, 6))
def test_plain_weekday_is_next_occurrence(ref: date, wd: int) -> None:
    got = resolve_date(DAYS[wd], ref)
    assert got is not None
    assert got.weekday() == wd
    assert ref < got <= ref + timedelta(days=7)


@given(refs, st.integers(0, 6))
def test_next_weekday_is_in_the_following_week(ref: date, wd: int) -> None:
    got = resolve_date(f"next {DAYS[wd]}", ref)
    assert got is not None
    assert got.weekday() == wd
    next_monday = ref + timedelta(days=7 - ref.weekday())
    assert next_monday <= got < next_monday + timedelta(days=7)
