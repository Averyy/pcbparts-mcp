"""Maker datasheet links from JLCPCB's listings, for the live client and the scraper. Standard library
only: the scrape workflow installs wafer and nothing else of this package's."""

import re
from typing import Any
from urllib.parse import urlparse

_TI_DATASHEET = re.compile(
    r"^https?://(?:www\.)?ti\.com(?:\.cn)?(?:/cn)?/lit/(?:gpn/([\w.-]+?)/?|ds/(?:symlink/)?([\w.-]+?)\.pdf)(?:[?#].*)?$",
    re.IGNORECASE)


def listed_link(url: Any) -> str:
    """A link as JLCPCB lists it, without surrounding spaces and the backslash its Molex ones end in
    ("..._sd.pdf?inline\\", half of a sample's maker links), which no URL can hold; "" when it isn't text."""
    if not isinstance(url, str):
        return ""
    text = url.strip()
    while True:  # not a regex: one ending in "+$" took 3 s on 20,000 backslashes before another character
        cut = text.rstrip("\\").rstrip()
        if cut[-3:].lower() == "%5c":
            cut = cut[:-3]
        if cut == text:
            return text
        text = cut


def maker_datasheet_link(*urls: str | None) -> str | None:
    """The maker's own datasheet from JLCPCB's listing (dataManualOfficialLink, or a maker link LCSC
    gives as its datasheet). TI's come as ti.com.cn/cn/lit/ds/symlink/x.pdf?ts=.. or ti.com/cn/lit/gpn/x
    and become the stable English ti.com/lit/ds/symlink/x.pdf or ti.com/lit/gpn/x (which redirects to
    the PDF). A gpn isn't turned into a PDF name: LM73100's datasheet is lm7310.pdf. Other links are
    kept as listed (some need their query, Infineon's ?fileId=); LCSC's own aren't maker links."""
    for url in urls:
        url = listed_link(url)  # a listing can hold anything
        if not url.startswith(("https://", "http://")):
            continue
        try:
            host = urlparse(url).netloc.lower()
        except ValueError:  # "Invalid IPv6 URL": not a link to give (it failed the whole part)
            continue
        if not host or "lcsc.com" in host or is_jlcpcb_file(url):  # LCSC's and JLCPCB's copies aren't the maker's
            continue
        if ti := _TI_DATASHEET.match(url):
            if ti.group(1):
                return f"https://www.ti.com/lit/gpn/{ti.group(1).lower()}"
            return f"https://www.ti.com/lit/ds/symlink/{ti.group(2).lower()}.pdf"
        return url
    return None


def item_maker_datasheet(item: dict[str, Any]) -> str | None:
    """A JLCPCB item's maker datasheet (a reply's maker_datasheet): maker_datasheet_link of its
    official link, else of its datasheet link when that is the maker's."""
    return maker_datasheet_link(item.get("dataManualOfficialLink"), item.get("dataManualUrl"))


MAX_STORED_LINK = 300  # the longest of 434 sampled was 130 characters
# A URL is printable ASCII. Anything else isn't stored: half an emoji ("\ud83d" in the listing's JSON)
# can't be written as UTF-8, and would have failed the whole scrape
_PLAIN_URL = re.compile(r"[!-~]+")
# JLCPCB's own copies: its site (C5213's dataManualUrl) and its storage buckets (jlc-prod-smt.oss-...
# .aliyuncs.com), not every Aliyun bucket: M5Stack keeps its own datasheets on one
_JLCPCB_SITE = "jlcpcb.com"


def stored_maker_datasheet(item: dict[str, Any]) -> str | None:
    """The maker datasheet link the scrape keeps for a JLCPCB item: only when JLCPCB has a copy of its
    own too, which can be an old revision (TPS54331 C9865's is from 2008). Without a copy,
    /mcp/datasheet/<lcsc> already redirects to the maker's."""
    copy = item.get("dataManualFileAccessIdUrl")
    if not isinstance(copy, str) or not copy.startswith("https://"):  # as datasheet_pdf_link reads it
        return None
    link = item_maker_datasheet(item)
    return link if link and len(link) <= MAX_STORED_LINK and _PLAIN_URL.fullmatch(link) else None


def _jlcpcb_file(host: str | None) -> bool:
    host = (host or "").lower()
    return (host == _JLCPCB_SITE or host.endswith(f".{_JLCPCB_SITE}")
            or (host.startswith("jlc-") and host.endswith(".aliyuncs.com")))


def is_jlcpcb_file(url: Any) -> bool:
    """A link to one of JLCPCB's own copies (its site or its storage), whatever the port."""
    try:
        return isinstance(url, str) and _jlcpcb_file(urlparse(url).hostname)
    except ValueError:
        return False


def jlcpcb_file_link(item: dict[str, Any]) -> str | None:
    """A listing's datasheet link when it is JLCPCB's own file (C5213's dataManualUrl, an unsigned PDF
    on jlcpcb.com): the redirect's last resort before LCSC for a part without a signed copy."""
    url = listed_link(item.get("dataManualUrl"))
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    # A storage-bucket link is used only unsigned: a signed one (x-oss-expires) stops working within the hour
    signed = any(key in parsed.query.lower() for key in ("x-oss-", "signature", "expires"))
    usable = is_jlcpcb_file(url) and not signed
    return url if url.startswith(("https://", "http://")) and usable and _PLAIN_URL.fullmatch(url) else None
