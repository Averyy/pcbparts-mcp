"""MPN (Manufacturer Part Number) normalization and detection.

This module handles MPN-related logic for search retry when the original query
returns no results. It's separate from query resolvers because MPN normalization
is a fallback behavior, not input transformation.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache


# Keep this expression identical in the build index and lookup predicates. In
# particular, decimal points and +/#/,/: carry ordering-code information.
MPN_KEY_SQL = "REPLACE(REPLACE(REPLACE(REPLACE(UPPER(mpn), '-', ''), ' ', ''), '_', ''), '/', '')"

LCSC_CODE = re.compile(r"C[0-9]+", re.IGNORECASE)  # ASCII digits: \d also matches "C٦١٨٦"

# BOM entries for a part that isn't fitted or isn't chosen yet, compared without
# punctuation or case. Full-text search found JST ...-N-A connectors for "N/A".
_PLACEHOLDER_MPNS = frozenset({
    "", "na", "nc", "nf", "np", "dnp", "dnf", "dni", "dnl", "dns", "nofit", "notfitted",
    "nopop", "notpopulated", "donotpopulate", "donotfit", "notused", "tbd", "tba", "none", "null",
    "npth", "pcbpad", "pcbpads", "barepad", "barepads", "copperpad", "pcbfeature", "pcbhole", "pcbcopper", "nopart",
})
_FEATURE_SIZE = r"m?\d+(?:[.p]\d+)?(?:mm)?"
_NO_PART = re.compile(
    r"\s*(?:none|n/?a|tbd|tba|dnp|dnf|dni|not[ _-]?fitted|not[ _-]?populated|do[ _-]not[ _-](?:populate|fit)|no[ _-]?part)\s*[(,;:].*"
    r"|\s*(?:none|n/a)\s+(?:-|bare|pcb|cable|hole|pads?|copper|contact|feature|fitted|needed|required).*|.*[(,;]\s*no part\s*\)?\s*"
    r"|\s*(?:bare|pcb)[ -](?:pcb[ -])?(?:pads?|feature|hole|copper)\s*[(,;].*"
    r"|\s*tbd[ _].*|.*[ _]tbd\s*"
    rf"|\s*(?:pcb[ _-])?(?:{_FEATURE_SIZE}[ _-])?(?:mount(?:ing)?[ _-]?holes?|tooling[ _-]?holes?|solder[ _-]?jumpers?|fiducials?|npth)"
    rf"(?:[ _-]{_FEATURE_SIZE})*\s*(?:\(.*)?"
    r"|\s*tp[ _-]\d+(?:\.\d+)?[ _-]?mm\s*",
    re.IGNORECASE | re.DOTALL)


_NAMED_PART = re.compile(r"(?!tbd|tba|dnp|dnf|dni|npth)[A-Z]{1,6}\d{2,}[A-Z0-9/-]*", re.IGNORECASE)


def is_placeholder_mpn(mpn: str) -> bool:
    """True for BOM placeholders such as N/A, DNP or TBD, and board features ("none (bare pad)"), which name no part."""
    if re.sub(r"[\W_]", "", mpn.casefold()) in _PLACEHOLDER_MPNS:
        return True
    return bool(_NO_PART.fullmatch(mpn)) and not any(_NAMED_PART.fullmatch(word) for word in re.split(r"[\s,;:()]+", mpn))


# Why a number isn't sent to Mouser or DigiKey (not_sent on mouser_get_part, digikey_get_part and
# part_lifecycle replies): neither can list it, so a request would only spend the shared daily
# limits.
NOT_SENT_REASONS = ("placeholder", "lcsc_code", "value", "length", "not_ascii")
NOT_SENT_HINTS = {
    "placeholder": "is a BOM placeholder (not fitted or not chosen), not a part number",
    "lcsc_code": "is an LCSC code, not a manufacturer part number: jlc_get_part(lcsc=...) gives its MPN",
    "value": "is a component value, not a part number: jlc_search finds parts by value",
    "length": "isn't 3-40 characters, as Mouser and DigiKey part numbers are",
    "not_ascii": "has characters Mouser and DigiKey part numbers don't use",
}

# A plain electrical value, perhaps with a size, dielectric, tolerance or rating: "10k", "4.7uF",
# "1R", "100nF 50V 0603", "4K7 1%". A false "value" means a real part number is never sent, so
# only these are values:
# - a number with a unit, SI-prefixed or not: 100nF, 4.7uF/µF, 22pF, 10uH, 1mH, 3.3mA, 2.2kΩ, 8MHz,
#   16Ω, 100 ohm, 1.5A, 3.3V, 0.25W (a whole number takes only the prefixes each unit is written
#   with, in SI case: 1590MA isn't one; a whole number and a bare unit letter isn't one, below)
# - a resistor code with its multiplier as the decimal point (4k7, 1R5, 2M2, 0R1, 4R75), or after a
#   decimal number (15.8k, 4.75k)
# each with 3 significant digits at most, as the E-series has (E192, the finest, has 3); and a bare
# code, a whole number and a multiplier letter (10k, 47K, 100R, 220R, 1M, 2200R, 1000k), only with 2
# at most: with 3 or more it can't be told from a part number (Hammond's 193M and 158M chokes, its
# 1590K, 1590R and 1590M enclosures). A whole number and one unit letter (1590A, Hammond's
# enclosure; 100V, 220W, 1000F, 47H) is a part number on its own, and counts only beside a value: the
# 50V of "100nF 50V" (_VALUE_RATING). Zeros before and after a number's digits aren't significant
# (1000k has 1, 2200R 2, 0R1 1). A part number has more than a number and a unit ("1N4148", "LM358",
# "0805B103K500NT", "2N7002"), so it never matches the whole pattern.
_VALUE_NUMBER = r"(\d+)(?:\.(\d+))?"
_OHMS = r"(?:Ω|[Oo]hms?|OHMS?)"
_MULTIPLIER = r"(?:[rRkKmM]|[Mm]eg|MEG)"
_BARE_CODE = re.compile(rf"(\d+){_MULTIPLIER}")  # 2 significant digits at most
_VALUE_TOKEN = re.compile(
    rf"(\d+)\.(\d+){_MULTIPLIER}"  # a decimal number and its multiplier
    r"|(\d+)[rRkKmM](\d+)"  # the multiplier as the decimal point
    # a whole number with an SI prefix, each unit with the prefixes it's written with
    rf"|(\d+)(?:[pnuµμm][Ff]|[nuµμm][Hh]|[nuµμm]A|[mk][Vv]|[mk]W|[mkKMG]{_OHMS}|[kKMG]Hz)"
    rf"|(\d+)\.(\d+)\s?(?i:[pnuµμmkg]?(?:f|h|a|v|w|hz)|[mkg]?(?:Ω|ohms?))"  # decimal number with a unit
    rf"|(\d+)\s?{_OHMS}")  # ohms written out
_VALUE_EXTRA = re.compile(r"01005|0201|0402|0603|0805|1206|1210|1812|2010|2512|x[5-8][rstpv]|c0g|np0|y5v|z5u|smd",
                          re.IGNORECASE)
# Beside a value only: a tolerance or a rating, a whole number with a unit ("50V" of "100nF 50V")
_VALUE_RATING = re.compile(rf"(?:±\s?)?{_VALUE_NUMBER}\s?(?:%|(?i:[pnuµμmkg]?(?:f|h|a|v|w|hz)))")
# A unit given apart from its number ("10 k", "100 nF", "16 ohm")
_VALUE_UNITS = r"(?i:[pnuµμmkg]?(?:f|h|a|v|w|hz|Ω|ohms?)|[rkm]|meg|%)"
_VALUE_GAP = re.compile(r"[\s,;/]+")


def _significant(match: re.Match) -> int:
    """How many significant digits a value's number has (its whole and decimal parts; zeros before
    and after left out)."""
    return len("".join(group for group in match.groups() if group).strip("0"))


def _is_value(text: str) -> bool:
    tokens = [t for t in _VALUE_GAP.split(text.strip()) if t]
    # "10 k" or "10 kOhm": a number and its unit given apart
    joined: list[str] = []
    for token in tokens:
        if joined and re.fullmatch(r"(?:±\s?)?\d+(?:\.\d+)?", joined[-1]) and re.fullmatch(_VALUE_UNITS, token):
            joined[-1] += token
        else:
            joined.append(token)
    values = 0
    for token in joined:
        if (match := _BARE_CODE.fullmatch(token)) or (match := _VALUE_TOKEN.fullmatch(token)):
            if _significant(match) > (2 if match.re is _BARE_CODE else 3):
                return False
            values += 1
        elif match := _VALUE_RATING.fullmatch(token):
            if _significant(match) > 3:
                return False
        elif not _VALUE_EXTRA.fullmatch(token):
            return False
    return values > 0


def not_sent_reason(number: str) -> str | None:
    """Why a part number isn't worth a Mouser or DigiKey request (one of NOT_SENT_REASONS), or None
    to send it. Conservative: a real part number is never caught."""
    number = (number or "").strip()
    if is_placeholder_mpn(number):
        return "placeholder"
    if LCSC_CODE.fullmatch(number):
        return "lcsc_code"
    if _is_value(number):
        return "value"
    if not 3 <= len(number) <= 40:
        return "length"
    if not number.isascii():
        return "not_ascii"
    return None


_MAKER_SUFFIX = re.compile(r".+(?:\(([A-Za-z]{2,})\)|[-/_\s]([A-Za-z]{2,}))")
# Lead-free, tin plating and reel codes, which could otherwise spell a maker's initials.
_PACKING_TAGS = frozenset({"lf", "sn", "tr", "pbf", "rl"})


def is_maker_suffixed(part: dict) -> bool:
    """True when the MPN ends in its maker's name or initials, in order from the first letter:
    ICM-42688-P(TOKMAS) is Tokmas's, MCP73831T-2ACI/OT-HXY is HXY's, and TP4054(LX)
    lingxingic's part numbered after another maker's original."""
    suffix = _MAKER_SUFFIX.fullmatch(part.get("model") or "")
    maker = re.sub(r"[^a-z]", "", (part.get("manufacturer") or "").casefold())
    if not suffix:
        return False
    tag = (suffix[1] or suffix[2]).casefold()
    if tag in _PACKING_TAGS or not maker.startswith(tag[0]):
        return False
    letters = iter(maker)
    return all(letter in letters for letter in tag)


def mpn_key(mpn: str) -> str:
    """SQLite-compatible ASCII case folding and separator removal."""
    return mpn.translate(str.maketrans("abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "- _/"))


# JST ends its part numbers in (LF) (lead-free) and (SN) (tin plating). JLCPCB keeps them
# (B2B-PH-K-S(LF)(SN)); DigiKey sometimes drops them (B2B-PH-K-S, 455-1704-ND). Other bracketed
# endings stay significant: (UMW), (TOKMAS) and (XBLW) name another maker's copy, and Hirose's
# (51) or (50) is a different variant.
_JST_FINISH = re.compile(r"(?:\s*\((?:lf|sn)\))+$")


def same_jst_part(listed: str, asked: str, maker: str) -> bool:
    """Whether a JST part's listed number is the one asked once JST's (LF)/(SN) endings are set
    aside, ignoring case and separators as mpn_key does. Always False for other makers, and for a
    number that is nothing but those endings."""
    if "jst" not in (maker or "").casefold().split():
        return False
    core = mpn_key(_JST_FINISH.sub("", (listed or "").strip().casefold()))
    return bool(core) and core == mpn_key(_JST_FINISH.sub("", (asked or "").strip().casefold()))


# matched_by on mouser_get_part / digikey_get_part results: how a result matches the number it
# answers, the first that applies in this order. exact and separators mean what jlc_get_part(mpn=...)'s
# exact and match do; packing here is only JST's (LF)/(SN) endings (same_jst_part), while
# jlc_get_part's packing also covers tape, reel and lead-free suffixes (PACKING_RULES).
MATCHED_BY = ("exact", "separators", "packing", "mouser_pn", "digikey_pn", "prefix", "other")


def _alnum(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def distributor_match(asked: str, mpn: str, maker: str, own_numbers: Iterable[str], own_kind: str) -> str:
    """matched_by for a distributor's result: how its MPN (mpn, by maker) or the distributor's own
    part numbers for it (own_numbers; own_kind names them: "mouser_pn" or "digikey_pn") match the
    number asked.

    exact: the MPN is the number, ignoring case. separators: also ignoring -, space, _ and /
    (mpn_key). packing: a JST part's MPN once its (LF)/(SN) endings are set aside. own_kind: the
    number is the distributor's own part number for it (as mpn_key compares). The match is sure for
    all of these. prefix: its MPN or the distributor's number starts with the number, ignoring case
    and punctuation (Mouser's loose match: LM358P finds LM358PE4), so it's a longer, maybe different
    part number. other: none of these; the distributor returned it for the number by a rule of its
    own (DigiKey's exact matches, or anything Mouser returns for a lone number)."""
    mpn = (mpn or "").strip()
    own = [number for number in own_numbers if number and number.strip()]
    if mpn and mpn.casefold() == asked.strip().casefold():
        return "exact"
    key = mpn_key(asked.upper())
    if mpn and key and mpn_key(mpn.upper()) == key:
        return "separators"
    if mpn and same_jst_part(mpn, asked, maker):
        return "packing"
    if key and any(mpn_key(number.upper()) == key for number in own):
        return own_kind
    start = _alnum(asked)
    if start and any(_alnum(number).startswith(start) for number in [mpn, *own] if number):
        return "prefix"
    return "other"


MPN_MATCH_NAMES = ("full", "same_suffix", "family")


@lru_cache(maxsize=256)
def _match_parts(part_number: str) -> tuple[str, tuple[str, ...]]:
    return mpn_key(part_number), tuple(re.split(r"[-/_\s]+", part_number.upper()))


def mpn_match_rank(mpn: str, part_number: str, manufacturer: str = "") -> int:
    """Rank a full ordering-code prefix, a preserved base/suffix, then family hits.

    Only a digit-ending base permits inserted letters (LM1117IMPX); later
    requested segments must occur whole, preserving voltage/package variants.
    A maker's added suffix is not a full match unless it was requested too;
    it can still preserve the requested base/suffix (same_suffix).
    """
    key, requested = _match_parts(part_number)
    listed_key = mpn_key(mpn or "")
    if listed_key == key or (listed_key.startswith(key) and not is_maker_suffixed(
            {"model": mpn, "manufacturer": manufacturer})):
        return 0
    segments = re.split(r"[-/_\s]+", (mpn or "").upper())
    base = requested[0]
    same_base = segments[0] == base or (
        base[-1:].isdigit() and re.fullmatch(re.escape(base) + r"[A-Z]+", segments[0]) is not None
    )
    if same_base and set(requested[1:]).issubset(segments[1:]):
        return 1
    return 2


@dataclass(frozen=True)
class PackingRule:
    """A vendor's packing codes around an otherwise unchanged device identity.

    `base` is also an indexed lookup prefix; `tail`, when present, preserves
    the value or automotive qualification after an embedded reel code.
    """

    manufacturers: tuple[str, ...]
    pattern: re.Pattern[str]

    def identity(self, match: re.Match[str]) -> str:
        return match['base'] + (match.groupdict().get('tail') or '')


PACKING_RULES = tuple(PackingRule(vendors, re.compile(pattern)) for vendors, pattern in [
    (("Analog Devices",), r"(?P<base>AD[A-Z]*\d[A-Z0-9]*?)(?:REEL7|REEL|RL7|RL|R7)?"),
    (("Analog Devices",), r"(?P<base>LTC?\d[A-Z0-9]*)#(?:TR)?PBF"),
    (("Texas Instruments",), r"(?P<base>[A-Z]+\d[A-Z0-9]*[A-Z]{2})[RT](?P<tail>Q1)?(?:G4|E6)?"),
    (("Texas Instruments",), r"(?P<base>ISO7741FQDWW)[RT]?(?P<tail>Q1)"),
    (("Texas Instruments",), r"(?P<base>[A-Z]+\d[A-Z0-9]*?)(?:G4|E6)?"),
    (("Murata Electronics",), r"(?P<base>(?:GRM|GCM|GRJ|GRT)[A-Z0-9]{14})[DJKL]"),
    (("KEMET",), r"(?P<base>C\d{4}C[A-Z0-9]+RAC)(?:TU|TM|7800|7867)"),
    (("Infineon Technologies",), r"(?P<base>[A-Z]+\d[A-Z0-9]*?)H(?:6327|6433)(?:XTSA1|ATMA1|FTSA1|XTMA1)?"),
    (("Infineon Technologies",), r"(?P<base>[A-Z]+\d[A-Z0-9]*?)(?:XTSA1|ATMA1|FTSA1|XTMA1)?"),
    (("Nexperia", "NXP Semicon"), r"(?P<base>[A-Z]+\d[A-Z0-9]*)(?:,(?:115|118|125|135|215|218|225|235|315))?"),
    (("YAGEO",), r"(?P<base>(?:RC|AC)\d{4}[A-Z]{2}|YC\d{3}[A-Z]{2})(?:07|10|13)(?P<tail>[A-Z0-9]+)"),
    (("Winbond Elec", "Micron Tech"), r"(?P<base>(?:W25|MT\d)[A-Z0-9:]+?)(?:TR)?"),
    (("Microchip Tech",), r"(?P<base>ATSAM[A-Z0-9]+AF)T?"),
    (("Microchip Tech",), r"(?P<base>LAN8710A[A-Z]{3})(?:TR)?(?P<tail>ABC)"),
    (("SMC(Sangdest Microelectronicstronic (Nanjing))",), r"(?P<base>DSS\d+U)(?:TR)?"),
    (("Lattice",), r"(?P<base>ICE40[A-Z0-9]+[CI])(?:TR)?"),
    (("RENESAS",), r"(?P<base>ISL\d+[A-Z]+?)(?:T7A)?"),
    (("OSRAM Opto Semicon",), r"(?P<base>LGL29K[A-Z0-9]+?)(?:Z)?"),
    (("onsemi",), r"(?P<base>MC\d+[A-Z]+?)(?:R2)?(?P<tail>G)"),
    (("Qorvo",), r"(?P<base>RFFC\d+)TR(?:7|13)"),
    (("Vishay Intertech",), r"(?P<base>SMBJ\d+[A-Z0-9]*M3)[IH]"),
    (("Nichicon",), r"(?P<base>URZ[A-Z0-9]+MHD)(?:1TO)?"),
    (("Diodes Incorporated",), r"(?P<base>FL\d+)(?:TR)?(?:ND)?"),
    # Toshiba's lead-free/RoHS and tape codes only (JLCPCB often drops the closing bracket). Ranks
    # and other codes in the same brackets ((GB-TPL,SE, (D4-TP,E) or after a comma (,LXHF, ,L3F)
    # are a different grade or qualification, so they never match.
    (("TOSHIBA",), r"(?P<base>[A-Z0-9]*\d[A-Z0-9]*?)(?:,LF|\((?:TP|TPL|TPR|TE85L),[EF]\)?|\([EF]\)?)?"),
])


# Explicit ordering aliases, never a fuzzy edit or a grade substitution. Values
# name both the catalog ordering code and the manufacturers allowed to supply it.
MPN_ALIASES = {
    mpn_key(source): (target, vendors) for source, target, vendors in [
        ("ABM3B-8.0-10-1UT", "ABM3B-8.000MHZ-10-1-U-T", ("Abracon LLC",)),
        ("AMS1117-33", "AMS1117-3.3", ("Advanced Monolithic Systems",)),
        ("BGS12PN10", "BGS 12PN10 E6327", ("Infineon Technologies",)),
        ("LD1117/3.3v", "LD1117-3.3", ("UMW(Youtai Semiconductor Co., Ltd.)",)),
        ("MS5611-01BA03", "MS561101BA03-50", ("TE Connectivity",)),
        ("MS8607-02BA01", "MS860702BA01-50", ("TE Connectivity",)),
        ("SCD-41", "SCD41-D-R2", ("Sensirion",)),
        ("VL53L0X", "VL53L0CXV0DH/1", ("STMicroelectronics",)),
        ("VL53L1X", "VL53L1CXV0FY/1", ("STMicroelectronics",)),
        ("NRF24L01+", "NRF24L01P-R", ("Nordic Semicon",)),
        # Voltage-unit annotations in the alternatives corpus, preserving 3.3V.
        ("AP2112K-3.3V", "AP2112K-3.3TRG1", ("Diodes Incorporated",)),
        ("AP2127K-3.3V", "AP2127K-3.3TRG1", ("Diodes Incorporated",)),
    ]
}

# These Wurth TVS ordering codes have only a TECH PUBLIC lookalike locally.
# Apply the identity guard to newly extracted alternatives; existing full-input
# lookups retain their behavior. Numeric ordering codes cannot imply any vendor
# in general, so this is deliberately an explicit allowlist.
ALTERNATIVE_MANUFACTURERS = {
    "824032815": ("Wurth Elektronik",),
    "824031815": ("Wurth Elektronik",),
}


def annotated_mpn_candidates(query: str) -> list[str]:
    """Extract explicit alternatives and clearly delimited BOM annotations.

    Short slash suffixes and no-space parentheticals are ordering information,
    e.g. /OT, /I, /VY+, ,118 and (LF)(SN), and stay intact.
    """
    def full_mpn(value: str) -> bool:
        return (len(re.sub(r'[^A-Za-z0-9]', '', value)) >= 6
                and bool(re.search(r'[A-Za-z]', value)) and bool(re.search(r'\d', value)))

    # A parenthetical may explicitly supply a usable alternative even when the
    # parts outside it are absent. Keep that candidate after the primary choices.
    extra = re.findall(r'\bcan (?:also )?use\s+([^()]+)', query, re.I)
    cleaned = re.sub(r'\([^()]*\s[^()]*\)|(?<=\s)\([^()]*\)', '', query)
    cleaned = re.sub(r'\bor (?:similar|equivalent)\b.*', '', cleaned, flags=re.I)
    cleaned = re.sub(r'\s+if\b.*', '', cleaned, flags=re.I)
    pieces = re.split(r'\s+or\s+|;|,(?!\d{1,3}(?:\b|$))(?![^()]*\))', cleaned, flags=re.I)
    candidates = []
    for piece in pieces + extra:
        piece = re.sub(r'^\s*(?:LDO:\s*|can (?:also )?use\s+|SOFNG\s+)', '', piece, flags=re.I)
        piece = re.split(r'\s+(?:OP AMP|EEPROM|IO EXPANDER|LED DRIVER|PIN OUT|preferred|if)\b', piece, flags=re.I)[0]
        piece = re.sub(r'\s+[A-Z]{1,4}\d+$', '', piece.strip(), flags=re.I)
        prefix = re.match(r'^(?:MCU[-_]|ISO[-_]|DUAL-OPTO[-_]|GSG[-_])(.+)$', piece, re.I)
        if prefix and full_mpn(prefix[1]):
            piece = prefix[1]
        # A slash separates alternatives only if both sides are complete MPNs.
        parts = re.split(r'/(?![^/]*\))', piece)
        if len(parts) > 1 and all(full_mpn(p) for p in parts):
            choices = parts
        else:
            choices = [piece]
        for candidate in choices:
            candidate = candidate.strip()
            # Never turn a note fragment, reference or numeric suffix into an
            # FTS query (e.g. "_IPEX", "TBC", or the ",1" in an ordering code).
            alphanumeric = re.sub(r'[^A-Za-z0-9]', '', candidate)
            orderable = (bool(re.search(r'\d', candidate)) and len(alphanumeric) >= 5
                         and (bool(re.search(r'[A-Za-z]', candidate)) or len(alphanumeric) >= 6))
            if orderable and candidate != query and candidate not in candidates:
                candidates.append(candidate)
    return candidates


def part_number_before_note(query: str) -> str | None:
    """The part number a BOM line starts with, when a note follows: "1N5822 (Schottky 3 A 40 V)"."""
    first = re.match(r"\s*([^\s(,;]\S*)\s+\(", query)
    if not first or _PACKAGE_NAME.fullmatch(first[1]) or not_sent_reason(first[1]):
        return None
    return first[1] if first[1] in annotated_mpn_candidates(query) else None


_PACKAGE_NAME = re.compile(
    r"\d+(?:[.x]\d+)*(?:mm)?|(?:SOT|SOD|SOIC|SOP|SO|SSOP|TSSOP|MSOP|TSOP|QFN|DFN|WQFN|VQFN|QFP|LQFP|TQFP|BGA|DIP|PDIP|SIP|TO|DO|SC|LGA|PLCC)"
    r"-?\d+(?:-\d+)*[A-Z]?", re.IGNORECASE)


# =============================================================================
# MPN Suffix Handling
# =============================================================================
# Common packaging/ordering suffixes that distributors add but aren't in BOMs
# These are stripped when searching to improve match rates

# Suffixes to strip from the END of a part number (all uppercase)
MPN_TRAILING_SUFFIXES = [
    "-TR",      # Tape & Reel
    "/TR",      # Tape & Reel (alternate format)
    "-T",       # Tape
    "-CT",      # Cut Tape
    "-ND",      # Digi-Key ordering suffix
    "-DK",      # Digi-Key ordering suffix
    "#PBF",     # Lead-free (Pb-free)
    "-PBF",     # Lead-free
    "#PBFREE",  # Lead-free
    "-PBFREE",  # Lead-free
    "+T",       # Tape (some manufacturers)
    "+TR",      # Tape & Reel (some manufacturers)
]

# Pattern to detect part numbers where "T" is inserted before the variant suffix
# e.g., MCP73831-2ACI/MC -> MCP73831T-2ACI/MC (Microchip tape & reel convention)
# Pattern: letters + numbers + optional letter + "-" + variant
_MPN_INSERT_T_PATTERN = re.compile(
    r'^([A-Z]{2,5}\d{2,5})(-[A-Z0-9/]+)$',
    re.IGNORECASE
)


def normalize_mpn(query: str) -> list[str]:
    """Generate normalized variants of an MPN query for better matching.

    Returns a list of query variants to try, in order of preference:
    1. Original query (always first)
    2. With trailing suffixes stripped
    3. With "T" inserted (for tape & reel variants)

    All variants are returned in consistent case (original case for first,
    uppercase for generated variants).

    Examples:
        "MCP73831-2ACI/MC" -> ["MCP73831-2ACI/MC", "MCP73831T-2ACI/MC"]
        "STM32F103C8T6-TR" -> ["STM32F103C8T6-TR", "STM32F103C8T6"]
        "LM1117-3.3" -> ["LM1117-3.3"] (no changes needed)
    """
    variants = [query]  # Original always first
    seen_upper: set[str] = {query.upper()}  # Track seen variants case-insensitively
    working = query.upper()

    # Strip trailing suffixes
    stripped = working
    for suffix in MPN_TRAILING_SUFFIXES:
        if stripped.endswith(suffix):
            stripped = stripped[:-len(suffix)]
            break  # Only strip one suffix

    if stripped.upper() not in seen_upper:
        variants.append(stripped)
        seen_upper.add(stripped.upper())

    # Try inserting "T" for tape & reel variant (Microchip convention)
    # MCP73831-2ACI/MC -> MCP73831T-2ACI/MC
    match = _MPN_INSERT_T_PATTERN.match(working)
    if match:
        base = match.group(1)
        suffix = match.group(2)
        # Only if base doesn't already end with T
        if not base.endswith('T'):
            with_t = f"{base}T{suffix}"
            if with_t.upper() not in seen_upper:
                variants.append(with_t)
                seen_upper.add(with_t.upper())

    # Also try with stripped version + T insertion
    match = _MPN_INSERT_T_PATTERN.match(stripped)
    if match:
        base = match.group(1)
        suffix = match.group(2)
        if not base.endswith('T'):
            with_t = f"{base}T{suffix}"
            if with_t.upper() not in seen_upper:
                variants.append(with_t)
                seen_upper.add(with_t.upper())

    return variants


def looks_like_mpn(query: str) -> bool:
    """Check if a query looks like a manufacturer part number.

    MPNs typically have:
    - Mix of letters and numbers
    - Often have dashes or slashes
    - Length typically 5-30 characters
    """
    if not query or len(query) < 4 or len(query) > 40:
        return False

    # Must have both letters and numbers
    has_letter = any(c.isalpha() for c in query)
    has_digit = any(c.isdigit() for c in query)

    if not (has_letter and has_digit):
        return False

    # Common MPN patterns
    # Alphanumeric starting with letters (IC style): STM32, MCP73831, etc.
    if re.match(r'^[A-Z]{1,5}\d{2,}', query, re.IGNORECASE):
        return True

    # Digit-starting with letters (diode style): 1N4148, 2N2222, etc.
    if re.match(r'^\d[A-Z]\d{3,}', query, re.IGNORECASE):
        return True

    # Has a dash or slash separator (common in MPNs)
    if '-' in query or '/' in query:
        return True

    return False
