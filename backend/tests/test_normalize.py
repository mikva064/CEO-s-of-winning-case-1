import datetime as dt

import pytest

from app.importer import normalize as N
from app.models import DisposalKind, Sex, UltrasoundResult


@pytest.mark.parametrize(
    ("raw", "expected", "fixed"),
    [
        (dt.datetime(2022, 6, 7), dt.date(2022, 6, 7), False),
        ("08.06.2022", dt.date(2022, 6, 8), True),
        ("23.04.22", dt.date(2022, 4, 23), True),
        ("14/07/2026", dt.date(2026, 7, 14), True),  # через «/» — всегда день/месяц
        ("2022-05-12", dt.date(2022, 5, 12), True),
        (None, None, False),
    ],
)
def test_parse_date(raw, expected, fixed):
    assert N.parse_date(raw) == (expected, fixed)


def test_parse_date_rejects_garbage():
    with pytest.raises(N.Unparsable):
        N.parse_date("позавчера")
    with pytest.raises(N.Unparsable):
        N.parse_date("31.02.2024")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("KZT146509510", "KZT146509510"),
        ("kzt143738613", "KZT143738613"),
        ("T149966462", "KZT149966462"),
        ("KZ T1 46509510", "KZT146509510"),
    ],
)
def test_normalize_inzh(raw, expected):
    assert N.normalize_inzh(raw)[0] == expected


def test_normalize_inzh_rejects_wrong_format():
    with pytest.raises(N.Unparsable):
        N.normalize_inzh("DE 014 138777999")


def test_parse_float_with_comma():
    assert N.parse_float("24,3") == (24.3, True)
    assert N.parse_float(24.3) == (24.3, False)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("Дойная гр. 1", "Дойное 1"), ("дойн.1", "Дойное 1"), ("Сухостойные", "Сухостой"),
     ("Телки 6-12 мес", "Тёлки 6-12 мес"), ("Тёлки 6-12 мес.", "Тёлки 6-12 мес"), ("Раздой", "Раздой")],
)
def test_normalize_group(raw, expected):
    assert N.normalize_group(raw)[0] == expected


def test_reference_values():
    assert N.normalize_breed("ч/п")[0] == "Чёрно-пёстрая"
    assert N.normalize_breed("голшт.")[0] == "Голштинская"
    assert N.normalize_sex("т") == Sex.female
    assert N.normalize_sex("бычок") == Sex.male
    assert N.normalize_status("продана") == "sold"
    assert N.normalize_status("выбыл") == "disposed"
    assert N.normalize_disposal_kind("выбраковка (продажа)") == DisposalKind.cull
    assert N.normalize_disposal_kind("продажа на племя") == DisposalKind.sale
    assert N.normalize_ultrasound("стельная") == UltrasoundResult.pregnant
    assert N.normalize_vet_result("отр.")[0] == "отрицательно"


def test_bull_resolver():
    resolver = N.BullResolver([(1, "011HO15017", "Bolero"), (2, "KZ-HO-0502", "Қыран")])
    assert resolver.resolve("Bolero 011HO15017").bull_id == 1
    assert resolver.resolve("Bolero (011HO15017)").bull_id == 1
    assert resolver.resolve("011HO15017") == N.BullMatch(1, False)
    assert resolver.resolve("BOLERO") == N.BullMatch(1, True)
    assert resolver.resolve("ҚЫРАН") == N.BullMatch(2, True)
    assert resolver.resolve("Қыран KZ-HO-0502").bull_id == 2
    with pytest.raises(N.Unparsable):
        resolver.resolve("Неизвестный")
