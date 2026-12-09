"""Regression tests for the shared monochrome card PDF layout engine."""

import re

from reportlab.lib.units import mm

from utils.bulk_card_pdf import (FONT_BOLD, FONT_MONO, FONT_SERIF, _fit_text,
                                 _register_fonts, _string_width, _wrap_name,
                                 generate_bulk_card_pdf)


def _pages(payload: bytes) -> int:
    return len(re.findall(rb"/Type\s*/Page\b", payload))


def _card(index: int, **overrides) -> dict:
    data = {
        "id": index,
        "user_id": 100 + index,
        "card_type": "debit",
        "card_number": f"4{index:015d}",
        "card_holder_name": f"Card Holder {index}",
        "full_name": f"Card Holder {index}",
        "account_number": f"90{index:08d}",
        "expiry_date": "12/30",
        "status": "active",
        "card_reference": f"CFB-D-{index:06d}",
        "card_token": f"TOKEN-{index:06d}-ABCDEF",
        "design": "classic",
        "is_premium": False,
        "activation_status": "active",
        "pin_set": True,
    }
    data.update(overrides)
    return data


def test_fitted_text_never_exceeds_field_width():
    _register_fonts()
    text = "Alexandria Catherine Montgomery-Wellington the Third"
    for font in (FONT_BOLD, FONT_MONO, FONT_SERIF):
        fitted, size = _fit_text(text, font, 7.2, 24 * mm, min_size=3.0)
        assert _string_width(fitted, font, size) <= 24 * mm + 0.01
        assert fitted.endswith("...") or fitted == text


def test_long_cardholder_name_wraps_within_two_safe_lines():
    _register_fonts()
    lines, size = _wrap_name(
        "A Very Long Cardholder Name That Must Not Overflow Anywhere",
        FONT_BOLD, 36 * mm, max_size=6.4, min_size=4.0)
    assert len(lines) == 2
    for line in lines:
        assert _string_width(line, FONT_BOLD, size) <= 36 * mm + 0.01


def test_single_card_pdf_is_one_printable_page(tmp_path):
    path = tmp_path / "single-card.pdf"
    generate_bulk_card_pdf(
        [_card(1)], str(path), layout="1", cutting_guides=False,
        footer=False, card_scale=1.7)
    payload = path.read_bytes()
    assert payload.startswith(b"%PDF")
    assert _pages(payload) == 1
    assert len(payload) > 20_000


def test_bulk_pdf_page_counts_and_layouts(tmp_path):
    cards = [_card(i) for i in range(1, 10)]
    for layout, expected in (("1", 9), ("2", 5), ("4", 3), ("8", 2)):
        for orientation in ("portrait", "landscape"):
            path = tmp_path / f"bulk-{layout}-{orientation}.pdf"
            generate_bulk_card_pdf(
                cards, str(path), layout=layout, orientation=orientation,
                cutting_guides=True)
            payload = path.read_bytes()
            assert payload.startswith(b"%PDF")
            assert _pages(payload) == expected


def test_pdf_renders_long_values_without_failure(tmp_path):
    path = tmp_path / "long-values.pdf"
    long_name = "A" * 40 + " Very Long Cardholder Name " + "B" * 40
    generate_bulk_card_pdf([
        _card(1, card_holder_name=long_name, full_name=long_name,
              card_number="4000123456789012345",
              card_reference="CFB-D-" + "X" * 60,
              account_number="9" * 40,
              activation_status="pending", pin_set=False),
    ], str(path), layout="1", cutting_guides=False, footer=False)
    payload = path.read_bytes()
    assert payload.startswith(b"%PDF")
    assert _pages(payload) == 1
    assert len(payload) > 20_000
