from revcad_engine import reference as ref


def test_catalog_contains_all_entries_with_sources():
    text = ref.catalog_text()
    for entry in ref.ENTRIES:
        assert entry.id in text
        assert entry.source in text
    assert "608 8×22×7" in text
    assert "ISO 273" in text
    assert "VESA 100" in text
    assert "19.05·N − 0.85" in text


def test_search_m3_finds_fastener_entries():
    ids = [e["id"] for e in ref.search("винт м3 отверстие")]
    assert ids, "no matches for M3 query"
    assert "screw_clearance" in ids[:3]


def test_search_608_bearing():
    results = ref.search("подшипник 608")
    assert results
    assert results[0]["id"] == "bearings"
    assert results[0]["data"]["608"] == {"id_mm": 8, "od_mm": 22, "width_mm": 7}


def test_search_bearing_designation_only():
    results = ref.search("6203")
    assert results and results[0]["id"] == "bearings"
    assert results[0]["data"]["6203"]["od_mm"] == 40


def test_search_keycap():
    results = ref.search("keycap 2u")
    assert results and results[0]["id"] == "keyboards_mx"
    assert results[0]["data"]["keycap_widths_mm"]["2u"] == 37.25


def test_search_vesa():
    results = ref.search("VESA 100")
    assert results and results[0]["id"] == "vesa"
    assert results[0]["data"]["VESA 100"]["spacing_x_mm"] == 100


def test_search_heat_set_insert():
    results = ref.search("heat-set insert M3")
    assert results
    assert "heat_set_inserts" in [e["id"] for e in results[:2]]


def test_search_russian_aliases():
    assert ref.search("гайка m4")[0]["id"] == "hex_nut_din934"
    assert ref.search("термовставка")[0]["id"] == "heat_set_inserts"
    assert ref.search("малинка")[0]["id"] == "raspberry_pi"
    assert ref.search("вентилятор 120")[0]["id"] == "fans_pc"
    assert ref.search("труба 1/2")[0]["id"] == "pipes_steel"


def test_search_empty_and_unknown():
    assert ref.search("") == []
    assert ref.search("   ") == []
    assert ref.search("qwertyuiop zxcvbnm") == []


def test_search_limit():
    results = ref.search("m3", limit=2)
    assert len(results) <= 2


def test_get_entry():
    e = ref.get("vesa")
    assert e is not None and e["id"] == "vesa"
    assert ref.get("nope") is None
    assert e["source"] == "VESA MIS-D"
