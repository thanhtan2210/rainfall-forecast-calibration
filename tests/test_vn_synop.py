from datetime import datetime, timezone

from rainfall.vn.synop import decode, parse_line, parse_lines

LAO_CAI = ("48803,2026,12,19,12,00,AAXX 19121 48803 12497 81804 10174 20155 30105 40221 52038 69984 888// "
           "333 01018 10216 58046 70008 82894 86696 555 20173=")


def test_ban_tin_day_du():
    r = parse_line(LAO_CAI)
    assert r["wmo"] == "48803" and r["time"] == datetime(2026, 12, 19, 12, tzinfo=timezone.utc)
    assert r["rain_24h"] == 0.8 and r["trace"] is False
    assert (r["temp"], r["dewpoint"], r["slp"]) == (17.4, 15.5, 1022.1)
    assert (r["wind_speed"], r["wind_dir"], r["cloud_okta"]) == (4.0, 180.0, 8)


def _rain(groups):
    return decode(f"AAXX 20121 48806 32498 81103 10126 20050 {groups}=")


def test_mua_0_vet_mua_va_mua_lon():
    assert _rain("333 58051 70000")["rain_24h"] == 0.0
    r = _rain("333 58051 79999")
    assert r["rain_24h"] == 0.0 and r["trace"] is True
    assert _rain("333 71234")["rain_24h"] == 123.4


def test_thieu_nhom_khong_phai_0():
    assert _rain("333 58051 85894")["rain_24h"] is None
    assert _rain("70262 888//")["rain_24h"] is None          # 7wwWW của mục 1 là thời tiết, không phải mưa
    assert _rain("333 58051 7////")["rain_24h"] is None
    assert _rain("333 85894 555 70123")["rain_24h"] is None   # nhóm 7 ngoài mục 333


def test_nil_va_dong_hong():
    assert parse_line("48803,2026,03,20,15,00,AAXX 20154 48803 NIL=") is None
    assert parse_line("abc") is None


def test_nhiet_do_am_va_tram_nui():
    r = decode("AAXX 19121 48802 01295 80000 11013 21021 38484 48567 333 70009=")
    assert r["temp"] == -1.3 and r["dewpoint"] == -2.1 and r["slp"] is None and r["rain_24h"] == 0.9


def test_ban_sua_ghi_de():
    fix = LAO_CAI.replace("70008", "70120")
    rows = parse_lines([LAO_CAI, fix])
    assert len(rows) == 1 and rows[0]["rain_24h"] == 12.0


def test_message_kafka_chi_gui_ban_tin_gan_day():
    from datetime import datetime, timezone

    from rainfall.vn.ingest_ogimet import kafka_messages
    t = lambda d: datetime(2026, 12, d, 12, tzinfo=timezone.utc)  # noqa: E731
    rows = [{"wmo": "48900", "time": t(d), "rain_24h": 1.0} for d in (18, 19, 20)]
    m = kafka_messages(rows, t(19), t(21))
    assert [k for k, _ in m] == ["48900", "48900"]
    assert m[0][1]["time"] == t(19) and m[0][1]["ingest_time"] == t(21) and m[0][1]["source"] == "ogimet"
