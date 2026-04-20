from app.agents import extract_year_ranges


def test_extract_year_ranges_supports_hyphen_and_dash_variants():
    ranges = extract_year_ranges(
        "Platform Engineer 2019-2021\nSenior Engineer 2021\u20132024\nAdvisor 2024\u2014Present"
    )

    assert (2019, 2021) in ranges
    assert (2021, 2024) in ranges
    assert any(start == 2024 and end >= 2024 for start, end in ranges)
