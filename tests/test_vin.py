from app.vin import decode_vin, is_vin


def test_is_vin():
    assert is_vin("XTC532000A1234567")
    assert is_vin(" xtc532000a1234567 ")
    assert not is_vin("")
    assert not is_vin("XTC5320")
    assert not is_vin("XTC532000A123456I")  # буква I запрещена в VIN
    assert not is_vin("XTC532000A12345!7")


def test_decode_kamaz_with_model_and_year():
    info = decode_vin("XTC532000A1234567")
    assert info.make == "КАМАЗ"
    assert info.model == "5320"
    assert info.year == 2010


def test_decode_maz():
    info = decode_vin("Y3M544000B1234567")
    assert info.make == "МАЗ"
    assert info.model == "5440"


def test_decode_maz_user_example():
    info = decode_vin("Y3M64220820001202")
    assert info.make == "МАЗ"
    assert info.model == "6422"
    assert info.year == 2002


def test_decode_volvo():
    info = decode_vin("YV2A4B2A9VA272032")
    assert info.make == "Volvo"


def test_decode_gaz():
    info = decode_vin("X96AA0000C1234567")
    assert info.make == "ГАЗ"


def test_decode_unknown_wmi():
    info = decode_vin("1FTFW1E50JFA00001")
    assert info.make == ""
    assert info.model == ""


def test_decode_van_hool_user_example():
    info = decode_vin("YE13B2010AB088394")
    assert info.make == "Van Hool"
    assert info.model == ""
    assert info.year == 2010


def test_decode_invalid_returns_empty():
    info = decode_vin("12345")
    assert info.make == ""
    assert info.model == ""
    assert info.year is None
