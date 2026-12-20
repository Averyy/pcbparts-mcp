import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from functools import wraps
from typing import Any

from fastmcp import FastMCP
from fastmcp.exceptions import NotFoundError, ToolError, ValidationError
from fastmcp.server.middleware import Middleware
from fastmcp.tools import Tool
from fastmcp.tools.base import ToolResult
from mcp.types import ToolAnnotations

from . import stats
from .db_worker import BOARD_POOL, SENSOR_POOL, run_db
from .search.mpn import LCSC_CODE

logger = logging.getLogger(__name__)

RENAMED = {
    "jlc_search": "component_search",
    "jlc_get_part": "component_details",
    "jlc_get_parts": "component_list",
}
ORIGINALS = {
    **{public: original for original, public in RENAMED.items()},
    **{name: name for name in ("sensor_recommend", "board_search", "board_get", "get_design_rules")},
}
INSTRUCTIONS = (
    "Finds electronic components for PCB design. component_search, component_details and component_list "
    "look up parts in our component catalog, built from a daily snapshot of JLCPCB's parts library. Stock "
    "and prices are as of that snapshot: confirm them with the supplier before ordering. sensor_recommend "
    "picks sensors; board_search and board_get(focus=IC) show how open-source boards wire a chip; "
    "get_design_rules gives rules with sources."
)
DESCRIPTIONS = {
    "jlc_search": (
        "Search our component catalog by plain words, part number or specs. The catalog is built from a "
        "daily snapshot of JLCPCB's parts library (stock >= 10); prices are as of prices_as_of. Matching "
        "sensors and reference boards are listed separately. Check datasheets before choosing."),
    "jlc_get_part": (
        "One part's specs, package, price tiers, datasheet link and EasyEDA footprint availability from our "
        "component catalog (daily snapshot of JLCPCB's parts library), by LCSC code or manufacturer part number. "
        "For several parts use component_list."),
    "jlc_get_parts": (
        "Check a bill of materials: up to 50 parts from our component catalog in one call, with stock and "
        "prices as of the daily snapshot of JLCPCB's parts library. pcba says whether the parts allow Economic "
        "assembly. Find values such as 10k with component_search."),
    "sensor_recommend": (
        "Choose sensor ICs and modules by measurement, bus and driver support. Unknown "
        "measure/protocol/platform returns valid_values. Calculated CO2 is eco2, not co2; compensation "
        "inputs aren't measurements."),
    "board_search": (
        "Find open-source reference boards: component for an IC's wiring, query for a function, tag to "
        "browse. board_get(slug, focus=IC) shows pin-by-pin connections; 2+ boards add component consensus."),
    "board_get": (
        "One reference board's details; focus returns one part's pin neighborhood and cross-board consensus."),
    "get_design_rules": (
        "PCB design rules for power, protection, interfaces, MCUs, layout and EMC. Empty topic lists files; "
        "narrow a topic matching more than three files to get their full text."),
}
ARGUMENT_TEXT = {
    "jlc_search": {
        "subcategory_id": "Subcategory ID, as in a result's subcategory_id.",
        "spec_filters": (
            'Up to 50 {name, op, value}, e.g. {"name":"Iq","op":"<","value":"10uA"}; list/JSON array. Names as in '
            "results' specs; a name that doesn't apply returns suggestions. Unitless uses V, A, ohms, F, H, Hz, W, "
            "mm, bytes. Repeated = on one spec is OR; = on a range means it includes the value."),
    },
}
TITLES = {
    "jlc_search": "Search Components",
    "jlc_get_part": "Get Component Details",
    "jlc_get_parts": "Check a Parts List",
    "sensor_recommend": "Recommend Sensors",
    "board_search": "Search Reference Boards",
    "board_get": "Get Reference Board",
    "get_design_rules": "Get Design Rules",
}
NOT_IN_CATALOG = (
    "The catalog lists parts with at least 10 in stock in the daily snapshot, so this part may still exist: "
    "check the supplier."
)
LEFT_CATALOG = (
    "This part left the catalog on gone_since: its stock fell under 10 or it's no longer listed. Stock is null "
    "(unknown) and last_stock is the last count seen. Check the supplier."
)
NOTE_KEYS = frozenset({"hint", "note", "error", "specs_note", "reason"})
RELATED_LIMIT = 3

_RENAMED = re.compile(r"\b(" + "|".join(sorted(RENAMED, key=len, reverse=True)) + r")\b")
_UNAVAILABLE = re.compile(
    r"\b(?:jlc_(?!search\b|get_parts?\b)\w+|mouser_get_part|digikey_get_part|part_lifecycle|"
    r"cse_search|cse_get_kicad)\b|(?<!['\w])live(?!['\w])")
_ASIDE = re.compile(r"\s*\([^()]*\)")
_PIECE = re.compile(r"(?<=[.;:!?])\s+")


def clean_text(text: str) -> str:
    if _UNAVAILABLE.search(text):
        text = _ASIDE.sub(lambda aside: "" if _UNAVAILABLE.search(aside[0]) else aside[0], text)
        lines = []
        for line in text.split("\n"):
            kept: list[str] = []
            for piece in _PIECE.split(line):
                if not _UNAVAILABLE.search(piece):
                    kept.append(piece)
                elif kept:
                    kept[-1] = re.sub(r"[;:,]$", ".", kept[-1])
            if joined := " ".join(kept).strip():
                lines.append(joined)
        text = "\n".join(lines)
    return _RENAMED.sub(lambda name: RENAMED[name[1]], text)


def clean_reply(value: Any) -> Any:
    if isinstance(value, list):
        return [clean_reply(item) for item in value]
    if not isinstance(value, dict):
        return value
    cleaned = {}
    for key, item in value.items():
        if key == "lifecycle":
            continue
        if key == "next_call" and isinstance(item, dict):
            if item.get("tool") not in RENAMED and item.get("tool") not in ORIGINALS:
                continue
            item = {**item, "tool": RENAMED.get(item["tool"], item["tool"])}
        elif key in NOTE_KEYS and isinstance(item, str):
            if not (item := clean_text(item)):
                continue
        else:
            item = clean_reply(item)
        cleaned[key] = item
    return cleaned


class RenamedTools(Middleware):
    async def on_list_tools(self, context, call_next):
        tools = await call_next(context)
        return [tool.model_copy(update={"name": RENAMED.get(tool.name, tool.name)}) for tool in tools]

    async def on_call_tool(self, context, call_next):
        name = context.message.name
        original = ORIGINALS.get(name, "unknown")
        context = context.copy(message=context.message.model_copy(update={"name": original}))
        try:
            result = await call_next(context)
        except NotFoundError:
            raise NotFoundError(f"Unknown tool: {name!r}") from None
        except (ValidationError, ToolError) as error:
            raise type(error)(clean_text(str(error))) from error.__cause__
        content = result.structured_content
        if not isinstance(content, dict):
            return result
        cleaned = clean_reply(content)
        if cleaned == content:
            return result
        return ToolResult(structured_content=cleaned, meta=result.meta, is_error=result.is_error)


def _component_search(search: Callable[..., Awaitable[dict]], sensor_db: Callable[[], Any],
                      boards_db: Callable[[], Any]) -> Callable[..., Awaitable[dict]]:
    async def related(query: str) -> dict[str, Any]:
        found: dict[str, Any] = {}
        try:
            sensors = await run_db(SENSOR_POOL, lambda: sensor_db().search(query=query, limit=RELATED_LIMIT))
            if sensors.get("total"):
                found["sensors"] = {"total": sensors["total"], "results": [
                    {key: row.get(key) for key in ("name", "manufacturer", "measures", "protocols")}
                    for row in sensors["results"]]}
            boards = await run_db(BOARD_POOL, lambda: boards_db().search(component=query, limit=RELATED_LIMIT))
            if boards.get("total"):
                found["boards"] = {"total": boards["total"], "results": [
                    {key: row.get(key) for key in ("slug", "name", "description")} for row in boards["results"]]}
        except Exception:
            logger.exception("component_search: sensor or board matches failed")
        return found

    @wraps(search)
    async def component_search(**arguments: Any) -> dict:
        reply = await search(**arguments)
        query = arguments.get("query")
        if reply.get("error") or arguments.get("offset") or not query or len(query) > 200:
            return reply
        return {**reply, **await related(query)}

    return component_search


def _component_details(part_from_database: Callable[..., Awaitable[dict | None]],
                       get_part: Callable[..., Awaitable[dict]]) -> Callable[..., Awaitable[dict]]:
    async def jlc_get_part(lcsc: str | None = None, mpn: str | None = None) -> dict:
        """One part from the daily snapshot.

        Args:
            lcsc: LCSC code, e.g. "C82899"; wins over mpn.
            mpn: MPN, e.g. "LM358P"; max 100 characters; also matches packing/separator variants.
        """
        if not lcsc:
            return await get_part(mpn=mpn)
        code = lcsc.strip().upper()
        if LCSC_CODE.fullmatch(code):
            reply = await part_from_database(code, gone=True, need_tiers=False)
            stats.count_lcsc_lookup("jlc_get_part", "snapshot")
            if reply is not None:
                return {**reply, "hint": LEFT_CATALOG} if reply.get("gone") else reply
        return {"error": f"Part {lcsc} not found", "hint": NOT_IN_CATALOG}

    return jlc_get_part


def create_directory_server(
    *, version: str, search: Callable[..., Awaitable[dict]], get_part: Callable[..., Awaitable[dict]],
    part_from_database: Callable[..., Awaitable[dict | None]], get_parts: Callable[..., Awaitable[dict]],
    design_tools: Sequence[Callable[..., Awaitable[dict]]], sensor_db: Callable[[], Any],
    boards_db: Callable[[], Any], middleware: Callable[[FastMCP], Sequence[Middleware]],
) -> FastMCP:
    server = FastMCP(name="pcbparts", version=version, instructions=INSTRUCTIONS, mask_error_details=True)
    handlers = {
        "jlc_search": _component_search(search, sensor_db, boards_db),
        "jlc_get_part": _component_details(part_from_database, get_part),
        "jlc_get_parts": get_parts,
        **{tool.__name__: tool for tool in design_tools},
    }
    for name, handler in handlers.items():
        tool = Tool.from_function(
            handler, name=name, title=TITLES[name], description=DESCRIPTIONS[name],
            annotations=ToolAnnotations(title=TITLES[name], readOnlyHint=True, destructiveHint=False,
                                        idempotentHint=True, openWorldHint=False))
        for argument, text in ARGUMENT_TEXT.get(name, {}).items():
            tool.parameters["properties"][argument]["description"] = text
        server.add_tool(tool)
    server.add_middleware(RenamedTools())
    for item in middleware(server):
        server.add_middleware(item)
    return server


def add_to_app(app: Any, server: FastMCP, path: str, **options: Any) -> None:
    directory = server.http_app(path=path, transport="streamable-http", stateless_http=True, **options)
    app.router.routes.extend(directory.router.routes)
    main_lifespan, directory_lifespan = app.router.lifespan_context, directory.router.lifespan_context

    @asynccontextmanager
    async def lifespan(running):
        async with main_lifespan(running) as state, directory_lifespan(directory):
            yield state

    app.router.lifespan_context = lifespan
