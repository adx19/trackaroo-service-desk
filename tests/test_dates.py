"""Date and window resolution against the message date (cases taken from dev threads)."""

from datetime import date, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agent.rules.dates import in_service_range, names_day, resolve_date, resolve_date_ex, resolve_window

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


# ---- address ordinals and time ranges are never dates (new wording, not from the dev threads) ----
@pytest.mark.parametrize(
    "expr",
    [
        "HSR Layout 4th sector se pickup chahiye",
        "Indiranagar 12th main, ghar ke saamne",
        "Jayanagar 9th block, 3rd cross",
        "BTM 2nd stage mein rehta hu",
        "Whitefield phase 2 ko pickup",
        "flat 3rd floor pe hai",
        "27th main road, Sector 6",
        "Vijay nagar 3rd phase mein ghar hai",
        "Brigade Road 1st lane",
        "सेक्टर 7 से पिकअप कर लेना",
        "ब्लॉक 5 के पास वाला घर",
        "subah 9-10 ke beech",
        "6 se 7 baje aa jaunga",
        "शाम ६-७ बजे",
    ],
)
def test_address_ordinals_and_time_ranges_are_not_dates(expr: str) -> None:
    assert resolve_date(expr, WED13) is None


@pytest.mark.parametrize(
    ("expr", "ref", "want"),
    [
        ("kal shaam 5-6 baje", THU14, FRI15),
        ("aaj 4-5 pm", TUE12, TUE12),
        ("Thursday 6 to 7 evening works", MON11, THU14),
        ("गुरुवार शाम ६-७ बजे", MON11, THU14),
        ("Friday ko HSR 2nd sector se pickup", TUE12, FRI15),
        ("22 tareekh ko 4th cross wale ghar se", THU14, date(2027, 1, 22)),
        ("Saturday, Koramangala 6th block, morning", WED13, SAT16),
    ],
)
def test_dates_beside_addresses_and_time_ranges(expr: str, ref: date, want: date) -> None:
    assert resolve_date(expr, ref) == want


@pytest.mark.parametrize(
    ("expr", "want"),
    [
        ("kal shaam 5-6 baje", "evening"),
        ("aaj 4-5 pm", "evening"),
        ("शाम ६-७ बजे", "evening"),
        ("subah 9-10", "morning"),
        ("shaam 7 baje", "evening"),
        ("7 baje", "morning"),
        ("shaam 7am", "morning"),
    ],
)
def test_time_ranges_give_the_window(expr: str, want: str) -> None:
    assert resolve_window(expr) == want


@pytest.mark.parametrize(
    ("expr", "strong"),
    [
        ("Thursday", True),
        ("kal subah", True),
        ("परसों", True),
        ("20 tareekh", True),
        ("21st", True),
        ("16-Jan", True),
        ("Jan 29", True),
        ("21 ko", False),
        ("19 se 26 ko", False),
    ],
)
def test_date_match_strength(expr: str, strong: bool) -> None:
    got, is_strong = resolve_date_ex(expr, WED13)
    assert got is not None and is_strong is strong


@pytest.mark.parametrize(
    ("expr", "d", "want"),
    [
        ("service 24 pe rakh do subah", date(2027, 1, 24), True),
        ("usko 27th kar dijiye", date(2027, 1, 27), True),
        ("सर्विस २६ को रख दो", date(2027, 1, 26), True),
        ("Friday works", date(2027, 1, 22), True),
        ("service 24 pe rakh do subah", date(2027, 1, 25), False),
        ("subah 9-10 baje", date(2027, 2, 9), False),
        ("HSR 4th sector se", date(2027, 2, 4), False),
        ("Friday works", date(2027, 1, 23), False),
    ],
)
def test_phrase_names_the_day(expr: str, d: date, want: bool) -> None:
    assert names_day(expr, d) is want


# ---- Hindi number words 1 to 31, Latin script and Devanagari (new sentences) ----
@pytest.mark.parametrize(
    ("expr", "ref", "want"),
    [
        ("bees ko subah gaadi le aaunga", WED13, date(2027, 1, 20)),
        ("ikkees tareekh ko aa jaunga", WED13, date(2027, 1, 21)),
        ("pachees ko shaam theek rahega", WED13, date(2027, 1, 25)),
        ("satrah ko nahi, unnees ko rakh lo", MON11, date(2027, 1, 19)),
        ("chhabbis ko dopahar", WED13, date(2027, 1, 26)),
        ("do tareekh ko", date(2027, 1, 20), date(2027, 2, 2)),
        ("पच्चीस तारीख को सर्विस", WED13, date(2027, 1, 25)),
        ("इक्कीस को सुबह आऊँगा", WED13, date(2027, 1, 21)),
        ("तेईस को शाम", WED13, date(2027, 1, 23)),
        ("atharah feb", WED13, date(2027, 2, 18)),
    ],
)
def test_number_words_are_dates(expr: str, ref: date, want: date) -> None:
    assert resolve_date(expr, ref) == want


@pytest.mark.parametrize(
    "expr",
    [
        "gaadi ki service kar do",
        "do din mein ready ho jayegi?",
        "ek baar check kar lo",
        "tera number do please",
        "teen ghante lagenge kya",
        "bees hazaar ka bill aaya",
        "पाँच मिनट में पहुँचता हूँ",
        "nau baje tak chhod dunga",
        "chhe se saat baje ke beech",
        "sat sri akal ji",
    ],
)
def test_number_words_that_are_not_dates(expr: str) -> None:
    assert resolve_date(expr, WED13) is None


@pytest.mark.parametrize(
    ("expr", "d", "want"),
    [
        ("pachees pe rakh do", date(2027, 1, 25), True),
        ("उनतीस को", date(2027, 1, 29), True),
        ("bees ko", date(2027, 1, 21), False),
        ("kar do", date(2027, 2, 2), False),
    ],
)
def test_number_word_names_the_day(expr: str, d: date, want: bool) -> None:
    assert names_day(expr, d) is want
