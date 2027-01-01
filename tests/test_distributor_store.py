"""0.10.0: Mouser/DigiKey answers and lifecycle readings
(60 days from 0.10.4, nrnd and last-time-buy 30, obsolete a year) in one SQLite store on the cache volume,
and the lifecycle wording normalised. No network; fake clocks."""

import datetime

import pytest

from pcbparts_mcp.config import (
    DISTRIBUTOR_DAY_SPENT_TTL, LIFECYCLE_NOT_LISTED_TTL, LIFECYCLE_OBSOLETE_TTL, LIFECYCLE_TTL,
    LIFECYCLE_UNKNOWN_TTL, LIFECYCLE_WINDING_DOWN_TTL,
)
from pcbparts_mcp.distributor_store import _PRUNE_LIFECYCLE, DistributorStore
from pcbparts_mcp.lifecycle import (
    MOUSER_NOT_STATED, NOT_LISTED_MAKER_KEY, Reading, digikey_status, last_buy_date, maker_key, makers_match,
    mouser_status,
)

NOW = datetime.datetime(2026, 11, 18, 12, tzinfo=datetime.timezone.utc).timestamp()
DAY = 86400


class Clock:
    def __init__(self, now: float = NOW):
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(clock):
    store = DistributorStore(clock=clock)
    yield store
    store.close()


def reading(mpn="LM358P", maker="Texas Instruments", source="mouser", status="active", raw=MOUSER_NOT_STATED,
            observed_at=NOW, found=True):
    return Reading(mpn, maker, source, status, raw, observed_at, found)


def listing(mpn, stock):
    return {"mfr_part_number": mpn, "part_number": f"595-{mpn}", "stock": stock}


# Every kind of kept answer for LM358P and its lifetime, decided 2027-01-01: (results, found, days)
ANSWER_KINDS = {
    "stocked": ([listing("LM358P", 0), listing("LM358P", 100)], True, 7),
    "low": ([listing("LM358P", 99)], True, 3),
    "variant_stocked": ([listing("LM358P", 5), listing("LM358PE4", 9000)], True, 3),
    "loose_match_only": ([listing("LM358PE4", 9000)], True, 7),
    "miss": ([], False, 30),
    "miss_with_others": ([listing("XYZ-1", 9000)], False, 7),
}
# Every kind of lifecycle reading and its lifetime: (status, found, seconds); found=False is "not listed"
READING_KINDS = [("active", True, LIFECYCLE_TTL), ("nrnd", True, LIFECYCLE_WINDING_DOWN_TTL),
                 ("last_time_buy", True, LIFECYCLE_WINDING_DOWN_TTL),
                 ("obsolete", True, LIFECYCLE_OBSOLETE_TTL), ("unknown", True, LIFECYCLE_UNKNOWN_TTL),
                 ("unknown", False, LIFECYCLE_NOT_LISTED_TTL)]
READING_IDS = ["active", "nrnd", "ltb", "obsolete", "unknown", "not_listed"]


def test_lifetimes_as_decided():
    """Decided 2026-11-20: an active reading 60 days, nrnd and last-time-buy 30 (the ones that move
    on), an obsolete one a year (a part doesn't come back from obsolete); unknown and not listed 90
    days as decided 2026-11-19. Answers: ANSWER_KINDS."""
    assert (LIFECYCLE_TTL, LIFECYCLE_WINDING_DOWN_TTL, LIFECYCLE_OBSOLETE_TTL) == (60 * DAY, 30 * DAY, 365 * DAY)
    assert (LIFECYCLE_UNKNOWN_TTL, LIFECYCLE_NOT_LISTED_TTL) == (90 * DAY, 90 * DAY)


class TestSchema:
    def test_small_columns_before_the_answer_and_age_indexes(self, store):
        """prune() scans by source and time: the large answer column comes last, so the scan
        doesn't read its overflow pages, and each delete is a range on an index."""
        columns = [row[1] for row in store._conn.execute("PRAGMA table_info(answers)")]
        assert columns == ["source", "key", "found", "fetched_at", "answer"]
        columns = [row[1] for row in store._conn.execute("PRAGMA table_info(lifecycle)")]
        assert columns.index("observed_at") < columns.index("mpn") < columns.index("raw")
        indexes = {row[1] for row in store._conn.execute("SELECT * FROM sqlite_master WHERE type = 'index'")}
        assert {"answers_age", "lifecycle_age"} <= indexes
        plan = " ".join(str(row) for row in store._conn.execute(
            "EXPLAIN QUERY PLAN DELETE FROM answers WHERE source = 'mouser' AND found = 1 AND fetched_at <= 5"))
        assert "answers_age" in plan
        plan = " ".join(str(row) for row in store._conn.execute("EXPLAIN QUERY PLAN " + _PRUNE_LIFECYCLE,
                                                                 (5, 10, 1, 2, 3, 4, 5)))
        assert "lifecycle_age" in plan

    def test_prune_keeps_each_kind_for_its_lifetime(self, store, clock):
        """Each kind of row stays through prune() until nothing may use it and goes then: an answer
        30 days (used that long once the day is spent), an obsolete reading longer than the others."""
        lifetimes = {}
        for source in ("mouser", "digikey"):
            for kind, (results, found, _) in ANSWER_KINDS.items():
                store.put_answer(source, kind, {"results": results}, found)
                lifetimes[(source, kind)] = DISTRIBUTOR_DAY_SPENT_TTL
        for i, (status, found, ttl) in enumerate(READING_KINDS):
            store.put_readings([reading(mpn=f"P{i}", maker="TI" if found else "", status=status, raw=None, found=found)])
            lifetimes[f"P{i}"] = ttl

        def kept():
            answers = set(store._conn.execute("SELECT source, key FROM answers").fetchall())
            return answers | {row[0] for row in store._conn.execute("SELECT mpn FROM lifecycle")}

        assert len(set(lifetimes.values())) >= 2  # the obsolete year, beside 3 and 90 days
        for ttl in sorted(set(lifetimes.values())):
            clock.now = NOW + ttl - 1
            store.prune()
            assert kept() == {kind for kind, lifetime in lifetimes.items() if lifetime >= ttl}, ttl
            clock.now = NOW + ttl
            store.prune()
            assert kept() == {kind for kind, lifetime in lifetimes.items() if lifetime > ttl}, ttl
        assert kept() == set()


class TestAnswers:
    @pytest.mark.parametrize("source", ["mouser", "digikey"])
    @pytest.mark.parametrize("kind", ANSWER_KINDS)
    def test_kept_for_its_lifetime(self, store, clock, source, kind):
        """Each kind of answer is used until its lifetime ends, the same at both distributors, with the
        time it was fetched, and up to 30 days while the distributor's day is spent."""
        results, found, days = ANSWER_KINDS[kind]
        answer = {"results": results}
        store.put_answer(source, "LM358P", answer, found)
        clock.advance(days * DAY - 1)
        store.prune()
        assert store.get_answer(source, "LM358P") == (answer, NOW)
        clock.advance(1)
        assert store.get_answer(source, "LM358P") is None
        clock.now = NOW + 30 * DAY - 1
        store.prune()
        assert store.get_answer(source, "LM358P", day_spent=True) == (answer, NOW)
        clock.advance(1)
        assert store.get_answer(source, "LM358P", day_spent=True) is None

    def test_sources_are_kept_apart(self, store):
        store.put_answer("mouser", "X1", {"m": 1}, True)
        assert store.get_answer("digikey", "X1") is None

    def test_survive_a_restart(self, tmp_path, clock):
        path = tmp_path / "cache" / "distributor.db"
        first = DistributorStore(path, clock=clock)
        assert first.persistent
        first.put_answer("mouser", "LM358P", {"results": []}, False)
        first.put_readings([reading()])
        first.close()
        again = DistributorStore(path, clock=clock)
        try:
            assert again.get_answer("mouser", "LM358P") == ({"results": []}, NOW)
            assert [r.status for r in again.readings("LM358P")] == ["active"]
            assert again.counts() == {"answers": 1, "lifecycle": 1, "kept_across_restarts": True}
        finally:
            again.close()

    def test_unusable_path_keeps_answers_in_memory(self, tmp_path, clock, caplog):
        blocker = tmp_path / "a-file"
        blocker.write_text("not a directory", encoding="utf-8")
        store = DistributorStore(blocker / "distributor.db", clock=clock)
        try:
            assert not store.persistent and "memory only" in caplog.text
            store.put_answer("mouser", "A1", {"ok": 1}, True)
            assert store.get_answer("mouser", "A1") == ({"ok": 1}, NOW)
            assert store.counts()["kept_across_restarts"] is False
        finally:
            store.close()

    def test_closed_store_reads_nothing_and_never_raises(self, clock):
        store = DistributorStore(clock=clock)
        store.close()
        assert store.get_answer("mouser", "A1") is None and store.readings("A1") == []
        assert store.put_answer("mouser", "A1", {}, True) is False
        store.prune()


class TestReadings:
    @pytest.mark.parametrize("status, found, ttl", READING_KINDS, ids=READING_IDS)
    def test_kept_for_its_lifetime(self, store, clock, status, found, ttl):
        """Each reading is used, and kept by prune(), until its lifetime ends (READING_KINDS).
        observed_at stays when it was fetched, however old."""
        store.put_readings([reading(maker="TI" if found else "", status=status, raw=None, found=found)])
        clock.advance(ttl - 1)
        assert [(r.status, r.found, r.observed_at) for r in store.readings("LM358P")] == [(status, found, NOW)]
        store.prune()
        assert len(store.readings("LM358P")) == 1
        clock.advance(1)
        assert store.readings("LM358P") == []
        store.prune()
        assert store._conn.execute("SELECT COUNT(*) FROM lifecycle").fetchone()[0] == 0

    def test_obsolete_outlives_the_others_90_days(self, store, clock):
        """A part doesn't come back from obsolete: at 90 days the other readings are gone and the
        obsolete one is still used (and kept by prune) until a year."""
        store.put_readings([reading(status="obsolete", raw="Obsolete"),
                            reading(maker="Texas Instruments Inc.", source="digikey", status="active", raw="Active")])
        clock.advance(LIFECYCLE_TTL)
        store.prune()
        assert [(r.source, r.status, r.observed_at) for r in store.readings("LM358P")] == [("mouser", "obsolete", NOW)]
        clock.advance(LIFECYCLE_OBSOLETE_TTL - LIFECYCLE_TTL - 1)
        store.prune()
        assert [r.status for r in store.readings("LM358P")] == ["obsolete"]
        clock.advance(1)
        assert store.readings("LM358P") == []
        store.prune()
        assert store._conn.execute("SELECT COUNT(*) FROM lifecycle").fetchone()[0] == 0

    def test_found_by_mpn_key_whatever_the_spelling(self, store):
        store.put_readings([reading(mpn="AMS1117-3.3")])
        assert len(store.readings("ams1117 3.3")) == 1
        assert store.readings("AMS1117-33") == []  # the decimal point is part of the number

    def test_one_per_maker_and_source_newest_wins(self, store, clock):
        store.put_readings([reading(status="active")])
        clock.advance(10)
        store.put_readings([reading(status="nrnd", raw="Not Recommended for New Designs", observed_at=clock())])
        store.put_readings([reading(maker="Texas Instruments Inc.", source="digikey", status="obsolete", raw="Obsolete")])
        got = sorted((r.source, r.status) for r in store.readings("LM358P"))
        assert got == [("digikey", "obsolete"), ("mouser", "nrnd")]

    def test_not_listed_is_the_spellings_own(self, store):
        """DigiKey matches the spelling asked: a miss for LM358-P was found by mpn_key and answered
        LM358P not_found for as long as the miss was kept."""
        store.put_not_listed("LM358-P", "digikey")
        assert [(r.found, r.source) for r in store.readings(" lm358-p")] == [(False, "digikey")]
        assert store.readings("LM358P") == [] and store.readings("LM358 P") == []
        store.put_not_listed("LM358P", "digikey")  # each spelling its own row
        assert len(store.readings("LM358P")) == len(store.readings("LM358-P")) == 1
        store.put_readings([reading(source="digikey")])  # a listing drops every spelling's miss
        assert [r.found for r in store.readings("LM358-P")] == [True]

    def test_a_reading_replaces_not_listed_from_that_source_only(self, store):
        store.put_not_listed("X1", "mouser")
        store.put_not_listed("X1", "digikey")
        store.put_readings([reading(mpn="X1")])
        assert sorted((r.source, r.found) for r in store.readings("X1")) == [("digikey", False), ("mouser", True)]
        store.put_not_listed("X1", "mouser")  # a later "not listed" keeps the part's reading
        assert sorted((r.source, r.found) for r in store.readings("X1")) == [("digikey", False), ("mouser", False),
                                                                              ("mouser", True)]

    def test_also_filed_under_the_number_asked(self, store):
        store.put_readings([reading(mpn="B2B-PH-K-S", maker="JST", source="digikey", status="active", raw="Active")],
                           also_as="B2B-PH-K-S(LF)(SN)")
        assert [r.mpn for r in store.readings("B2B-PH-K-S(LF)(SN)")] == ["B2B-PH-K-S"]
        assert len(store.readings("B2B-PH-K-S")) == 1

    def test_prune_drops_expired_rows(self, store, clock):
        store.put_answer("mouser", "OLD", {}, False)
        store.put_readings([reading(mpn="OLD", status="unknown", raw="Discontinued")])
        store.put_readings([reading(mpn="KEEP", status="obsolete", raw="Obsolete")])
        clock.advance(LIFECYCLE_UNKNOWN_TTL)
        store.prune()
        assert store.counts()["answers"] == 0
        assert store._conn.execute("SELECT mpn FROM lifecycle").fetchall() == [("KEEP",)]


class TestStatuses:
    @pytest.mark.parametrize("raw, status, wording", [
        (None, "active", MOUSER_NOT_STATED),  # Mouser leaves normal active parts blank
        ("", "active", MOUSER_NOT_STATED),
        ("New Product", "active", "New Product"),
        ("New at Mouser", "active", "New at Mouser"),
        ("Not Recommended for New Designs", "nrnd", "Not Recommended for New Designs"),
        ("End of Life", "last_time_buy", "End of Life"),
        ("Obsolete", "obsolete", "Obsolete"),
        ("Discontinued", "unknown", "Discontinued"),  # IsDiscontinued: Mouser's own stocking
        ("Something new", "unknown", "Something new"),
    ])
    def test_mouser(self, raw, status, wording):
        assert mouser_status(raw) == (status, wording)

    @pytest.mark.parametrize("text, discontinued, end_of_life, status, wording", [
        ("Active", False, False, "active", "Active"),
        ("Not For New Designs", False, False, "nrnd", "Not For New Designs"),
        ("Last Time Buy", False, False, "last_time_buy", "Last Time Buy"),
        ("Obsolete", False, False, "obsolete", "Obsolete"),
        ("Discontinued at Digi-Key", True, False, "unknown", "Discontinued at Digi-Key"),
        ("Preliminary", False, False, "unknown", "Preliminary"),
        ("Active", False, True, "last_time_buy", "Active (end of life)"),
        ("Active", True, False, "unknown", "Active (discontinued at DigiKey)"),
        ("Obsolete", True, True, "obsolete", "Obsolete (discontinued at DigiKey)"),
        (None, False, False, "unknown", "Unknown"),
    ])
    def test_digikey(self, text, discontinued, end_of_life, status, wording):
        assert digikey_status(text, discontinued, end_of_life) == (status, wording)

    @pytest.mark.parametrize("value, date", [
        ("2027-03-31T00:00:00Z", "2027-03-31"), ("2027-03-31", "2027-03-31"), ("0001-01-01T00:00:00", None),
        (None, None), ("soon", None), (20270331, None),
    ])
    def test_last_buy_date(self, value, date):
        assert last_buy_date(value) == date


SAME_MAKERS = [
    ("Texas Instruments", "Texas Instruments Inc."),
    ("TI", "Texas Instruments"),
    ("Microchip Tech", "Microchip Technology"),
    ("NXP Semicon", "NXP USA Inc."),
    ("NXP Semicon", "NXP Semiconductors"),
    ("Diodes Incorporated", "Diodes Inc"),
    ("TDK Corporation", "TDK"),
    ("Wurth Elektronik", "Würth Elektronik"),
    ("UMW(Youtai Semiconductor Co., Ltd.)", "UMW"),
    ("ST(Semtech)", "Semtech"),
    ("Alpha & Omega Semicon", "Alpha & Omega Semiconductor Inc."),
    # JLCPCB's names for whole families against Mouser's and DigiKey's (review 2026-11-18)
    ("Vishay Intertech", "Vishay / Siliconix"),
    ("Vishay Intertech", "Vishay / Dale"),
    ("Vishay Intertech", "Vishay Siliconix"),
    ("Vishay Intertech", "Vishay General Semiconductor - Diodes Division"),
    ("Vishay Dale", "Vishay Intertech"),  # the alias
    ("OSRAM Opto Semicon", "ams OSRAM"),
    ("OSRAM Opto Semicon", "ams-OSRAM USA INC."),
    ("AMS", "ams OSRAM"),  # JLCPCB's "AMS" (AS5047P), though the alias "ams" is Advanced Monolithic Systems
    ("NCC(Nippon Chemi-Con)", "United Chemi-Con"),
    ("Seiko Epson", "EPSON"),
    ("Seiko Epson", "Epson Timing"),
    ("Infineon/Cypress Semicon", "Infineon Technologies"),
    ("Infineon/Cypress Semicon", "Cypress Semiconductor"),
    ("Infineon Technologies", "Cypress Semiconductor"),
    ("SKYWORKS/SILICON LABS", "Silicon Labs"),
    ("SKYWORKS/SILICON LABS", "Skyworks Solutions, Inc."),
    ("GigaDevice Semicon Beijing", "GigaDevice Semiconductor (HK) Limited"),
    ("Analog Devices Inc./Maxim Integrated", "Maxim Integrated"),
    ("HRS(Hirose)", "Hirose Connector"),
    ("ST Microelectronics", "STMicroelectronics"),
    ("ST Micro", "STMicroelectronics"),
    ("ON Semiconductor", "onsemi"),
    # Review 2026-11-18: JLCPCB's "Seiko" is Seiko Instruments; "HK" (HK32 MCUs) is a maker, not a region
    ("Seiko", "Seiko Instruments"),
    ("Seiko", "Seiko Instruments Inc."),
    ("HK", "HK Ltd"),
    ("hk32", "HK"),  # the alias resolves to JLCPCB's "HK"
]
DIFFERENT_MAKERS = [
    ("ST(Semtech)", "STMicroelectronics"),  # a short name must be whole
    ("ST(Semtech)", "ST Microelectronics"),  # an abbreviation before a full name isn't a prefix
    ("ST(Semtech)", "ST"),  # the alias ST is STMicroelectronics
    ("UMW(Youtai Semiconductor Co., Ltd.)", "Texas Instruments"),
    ("Silicon Labs", "Silicon Storage Technology"),
    ("onsemi", "Nexperia"),
    ("Analogix", "Analog Devices"),
    ("Skyworks Solutions", "Silicon Labs"),  # only JLCPCB's combined name is both
    ("Seiko Epson", "Seiko Instruments"),
    ("Vishay Intertech", "Diodes Incorporated"),
    ("HRS(Hirose)", "HRS Electronics"),
    ("OSRAM Opto Semicon", "Advanced Monolithic Systems"),
    ("Seiko", "Seiko Epson"),  # JLCPCB lists Epson as "Seiko Epson" and Seiko Instruments as "Seiko"
    ("Seiko", "EPSON"),
    ("Seiko", "Epson Timing"),
    ("HK", "GigaDevice Semiconductor (HK) Limited"),  # a region inside another maker's name
    ("HK", "HKR(Hong Kong Resistors)"),
]


class TestMakers:
    @pytest.mark.parametrize("a, b", SAME_MAKERS, ids=[f"same{i}" for i in range(len(SAME_MAKERS))])
    def test_same_maker(self, a, b):
        assert makers_match(a, b) and makers_match(b, a)

    @pytest.mark.parametrize("a, b", DIFFERENT_MAKERS, ids=[f"diff{i}" for i in range(len(DIFFERENT_MAKERS))])
    def test_different_makers(self, a, b):
        assert not makers_match(a, b) and not makers_match(b, a)

    def test_also_as_keeps_the_numbers_own_listing(self, store):
        """DigiKey lists a JST part both bare and with (LF)(SN): filing the bare one's reading under
        the number asked mustn't replace that number's own (they can differ)."""
        asked = "B2B-PH-K-S(LF)(SN)"
        store.put_readings([reading(mpn=asked, maker="JST", source="digikey", status="active", raw="Active"),
                            reading(mpn="B2B-PH-K-S", maker="JST", source="digikey", status="obsolete", raw="Obsolete")],
                           also_as=asked)
        assert [(r.mpn, r.status) for r in store.readings(asked)] == [(asked, "active")]
        assert [r.status for r in store.readings("B2B-PH-K-S")] == ["obsolete"]
        store.put_readings([reading(mpn="B2B-PH-K-S", maker="JST", source="digikey", status="obsolete", raw="Obsolete")],
                           also_as="455-1704-ND")  # nothing of its own there: filed under it too
        assert [r.status for r in store.readings("455-1704-ND")] == ["obsolete"]

    def test_one_key_per_maker(self):
        assert maker_key("Texas Instruments Inc.") == maker_key("texas instruments") == "texas instruments"

    def test_a_maker_name_never_has_an_empty_or_not_listed_key(self):
        """JLCPCB's maker "HK" was all region words, so its key was "", which it shared with the "not
        listed" rows (a reading without a maker has it too). JLCPCB's "--" (no letters or digits) was
        "" too."""
        assert maker_key("HK") == maker_key("HK Ltd") == maker_key("hk32") == "hk"
        assert maker_key("--") == "#--" and maker_key("Seiko") == "seiko instruments"
        assert maker_key("GigaDevice Semicon Beijing") == "gigadevice semicon"  # regions still left out
        for name in ("HK", "--", "Ltd", "Asia", "华为", "ß", "*", "Seiko", "Seiko Epson", "NXP USA Inc."):
            assert maker_key(name) not in ("", NOT_LISTED_MAKER_KEY), name
        assert maker_key("") == maker_key("  ") == maker_key(None) == ""

    def test_jlcpcbs_ams_is_keyed_as_ams_osram(self):
        """The key follows what JLCPCB means by "AMS" (ams OSRAM), not its alias; the matching
        still takes "AMS" as either maker."""
        assert maker_key("AMS") == maker_key("ams OSRAM") == maker_key("ams-OSRAM USA INC.") == "ams osram"
        assert maker_key("Advanced Monolithic Systems") == "advanced monolithic systems"
        assert makers_match("AMS", "ams OSRAM") and makers_match("AMS", "Advanced Monolithic Systems")

    @pytest.mark.parametrize("catalog,company,alias_company", [
        ("Samsung", "Samsung Semiconductor", "Samsung Electro-Mechanics"),
        ("FUJITSU", "Fujitsu Components", "RAMXEED/FUJITSU"),
        ("SEMTECH", "Semtech Corporation", "ST(Semtech)"),
        ("GD", "GD (HER rectifiers)", "GigaDevice Semicon Beijing"),
    ], ids=["samsung", "fujitsu", "semtech", "gd"])
    def test_jlcpcbs_short_names_keep_their_own_key(self, catalog, company, alias_company):
        """JLCPCB's short maker names are keyed as the company its catalog means, never merged with
        the company their search alias names (two makers' readings of one number would share a key)."""
        assert maker_key(catalog) == maker_key(company)
        assert maker_key(catalog) != maker_key(alias_company)

    @pytest.mark.parametrize("maker", ["HK", ""], ids=["hk", "none"])
    def test_not_listed_never_replaces_a_reading(self, store, maker):
        """A "not listed" row and a reading by a maker whose key was "" (HK's, or a reading without
        a maker) shared one row, so a later "not listed" overwrote the reading."""
        store.put_readings([reading(mpn="HK32F103VET6", maker=maker, status="obsolete", raw="Obsolete")])
        store.put_not_listed("HK32F103VET6", "mouser")
        assert sorted((r.found, r.status) for r in store.readings("HK32F103VET6")) == [
            (False, "unknown"), (True, "obsolete")]
        store.put_readings([reading(mpn="HK32F103VET6", maker=maker, status="obsolete", raw="Obsolete")])
        assert [r.found for r in store.readings("HK32F103VET6")] == [True]  # the reading drops "not listed"
