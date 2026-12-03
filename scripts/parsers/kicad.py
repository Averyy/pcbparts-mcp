"""KiCad S-expression schematic + PCB file parser.

Supports KiCad 6/7/8/9/10 (all use S-expression format).
Parses .kicad_sch for components/nets and .kicad_pcb for positions/outline/design rules.
Also parses .kicad_pro (JSON) for net classes and design rule constraints.

Net extraction uses the PCB file (pad → net assignments) rather than
tracing schematic wires, which is simpler and more reliable.
"""

from __future__ import annotations

import json
import logging
import math
import re
from pathlib import Path

from parse_boards import (
    Component, Net, Position, BoardOutline, DesignRules, CopperPour,
    normalize_footprint, normalize_value,
    extract_inline_specs, normalize_connector_value, value_from_part_number,
)
from parsers.common import (
    is_junk_ref, is_useful_description, truncate, build_attributes, value_from_properties, value_or_symbol,
    keep_source_specs, unfitted_by_field, is_test_point,
)

log = logging.getLogger(__name__)

# Power symbol library names — symbols from these are supply markers, not components
_POWER_LIBS = {"power", "power_flag"}

# Footprints that are bare copper: excluded from the BOM (nothing to buy) but on the board with their nets.
# TMF8829's JP1, RockBLOCK's JP1-JP9 and ZSWatch's debug-header jumpers are solder jumpers; the Winglet's
# Mini PCIe and ThunderScope's PCIe x4 edges are card-edge fingers; net ties join two nets.
_COPPER_ONLY_FOOTPRINT = re.compile(
    r"Solder_?Jumper|^Jumper_\d|^SJ_|^SMT-JUMPER|Net_?-?Tie|solder-switch|"
    r"(?:PCIe|PCI_?Express|Card_?Edge|Edge_?Card|Gold_?Finger)(?!.*(?:socket|slot|receptacle))", re.IGNORECASE)


# ---------------------------------------------------------------------------
# S-expression tokenizer + parser
# ---------------------------------------------------------------------------

_ESCAPES = {"n": "\n", "r": "\r", "t": "\t"}


def _unescape(quoted: str) -> str:
    """A quoted string's text: KiCad writes a line break in a field as \\n or \\r, which stayed
    in the parts as the two characters (CANberry's DigiKey numbers ended in "\\r")."""
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m[1], m[1]), quoted, flags=re.DOTALL)


def _tokenize(text: str):
    """Yield tokens from KiCad S-expression text.

    Tokens: '(', ')', or string values (quoted or unquoted).
    """
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c in (' ', '\t', '\n', '\r'):
            i += 1
        elif c == '(':
            yield '('
            i += 1
        elif c == ')':
            yield ')'
            i += 1
        elif c == '"':
            # Quoted string — find matching close quote (handle escaped quotes)
            j = i + 1
            while j < n:
                if text[j] == '\\' and j + 1 < n:
                    j += 2
                elif text[j] == '"':
                    break
                else:
                    j += 1
            yield _unescape(text[i + 1:j])
            i = j + 1
        else:
            # Unquoted token — read until whitespace or paren
            j = i
            while j < n and text[j] not in (' ', '\t', '\n', '\r', '(', ')'):
                j += 1
            yield text[i:j]
            i = j


def _parse_sexpr(text: str) -> list:
    """Parse S-expression text into nested lists.

    Each S-expression (a b c) becomes ['a', 'b', 'c'].
    Nested expressions become nested lists.
    """
    tokens = _tokenize(text)
    stack: list[list] = [[]]
    for tok in tokens:
        if tok == '(':
            new: list = []
            stack[-1].append(new)
            stack.append(new)
        elif tok == ')':
            if len(stack) > 1:
                stack.pop()
        else:
            stack[-1].append(tok)
    if len(stack) != 1:
        log.warning("Unbalanced S-expression: stack depth %d (expected 1)", len(stack))
    return stack[0]


# ---------------------------------------------------------------------------
# S-expression query helpers
# ---------------------------------------------------------------------------

def _find(node: list, tag: str) -> list | None:
    """Find first child node with given tag. Returns None if not found."""
    for child in node:
        if isinstance(child, list) and child and child[0] == tag:
            return child
    return None


def _find_all(node: list, tag: str):
    """Yield all child nodes with given tag."""
    for child in node:
        if isinstance(child, list) and child and child[0] == tag:
            yield child


def _get_str(node: list, tag: str, default: str = "") -> str:
    """Get string value of a simple (tag value) child node."""
    child = _find(node, tag)
    if child and len(child) >= 2 and isinstance(child[1], str):
        return child[1]
    return default


def _get_property(node: list, name: str) -> str:
    """Get a KiCad property value by name from a symbol/footprint node."""
    for child in _find_all(node, "property"):
        if len(child) >= 3 and child[1] == name:
            return child[2] if isinstance(child[2], str) else ""
    return ""


# ---------------------------------------------------------------------------
# Schematic parser
# ---------------------------------------------------------------------------

def parse_schematic(sch_path: Path, *, repo_root: Path | None = None,
                    property_aliases: dict | None = None,
                    layout: dict[str, dict] | None = None) -> tuple[list[Component], list[Net]]:
    """Parse a KiCad S-expression schematic file.

    Returns (components, []) — nets come from PCB file.
    Multi-sheet schematics are handled by recursively parsing sub-sheets.
    ``repo_root`` bounds the path traversal check for sub-sheets (defaults to
    sch_path's parent when not given). ``layout`` (from ``layout_parts``) gives the layout's reference and
    footprint for a symbol the schematic leaves unannotated or without a footprint.
    """
    components: list[Component] = []
    seen_uuids: set[str] = set()
    seen_refs: set[str] = set()

    # Read root schematic to get project UUID for instance remapping
    text = sch_path.read_text(encoding="utf-8", errors="replace")
    if "\ufffd" in text:
        log.warning("Replacement characters in %s — possible encoding issue", sch_path.name)
    tree = _parse_sexpr(text)
    root = tree[0] if tree and isinstance(tree[0], list) and tree[0] and tree[0][0] == "kicad_sch" else tree
    root_uuid = _get_str(root, "uuid")

    boundary = (repo_root or sch_path.parent).resolve()
    if layout is not None:
        layout = {**layout, "seen": set(), "pending": []}
    _parse_schematic_recursive(sch_path, components, seen_uuids, seen_refs,
                                root_uuid=root_uuid, inst_path=f"/{root_uuid}",
                                _cached=(root, text), boundary=boundary, property_aliases=property_aliases,
                                legacy_refs=_symbol_instance_refs(root), layout=layout)
    if layout is not None:
        _place_from_layout(layout, components, seen_uuids, seen_refs)

    log.info("Parsed KiCad schematic: %d components", len(components))
    return components, []


def _parse_schematic_recursive(sch_path: Path, components: list[Component],
                                seen_uuids: set[str], seen_refs: set[str], *,
                                root_uuid: str = "", inst_path: str = "",
                                _cached: tuple | None = None,
                                boundary: Path | None = None,
                                property_aliases: dict | None = None,
                                legacy_refs: dict[str, str] | None = None,
                                layout: dict[str, dict] | None = None) -> None:
    """Parse a single .kicad_sch file, recursing into sub-sheets."""
    if _cached:
        root, text = _cached
    else:
        text = sch_path.read_text(encoding="utf-8", errors="replace")
        tree = _parse_sexpr(text)
        root = tree[0] if tree and isinstance(tree[0], list) and tree[0] and tree[0][0] == "kicad_sch" else tree

    if boundary is None:
        boundary = sch_path.parent.resolve()

    # Power symbols and flags are marked (power) in the sheet's library: Olimex's are in its own
    # OLIMEX_Power library, which a library-name check misses.
    power_symbols: set[str] = set()
    # A library symbol with no pins connects to nothing: SmartKnob's BOM-only Z5-Z10 (no_pin:no_pin on
    # bom_only_no_pin and ViewKeepouts3d footprints), screws, logos, frames; dropped unless it names a part
    pinless_symbols: set[str] = set()
    lib_symbols = _find(root, "lib_symbols")
    if lib_symbols:
        for lib_sym in _find_all(lib_symbols, "symbol"):
            if len(lib_sym) >= 2 and any(child == "power" or (isinstance(child, list) and child[:1] == ["power"])
                                         for child in lib_sym[2:]):
                power_symbols.add(lib_sym[1])
            if len(lib_sym) >= 2 and not _has_node(lib_sym, "pin"):
                pinless_symbols.add(lib_sym[1])

    # Parse symbol instances (actual placed components, not lib_symbols)
    for sym in _find_all(root, "symbol"):
        _process_symbol(sym, components, seen_uuids, seen_refs, inst_path=inst_path,
                        property_aliases=property_aliases, power_symbols=power_symbols,
                        legacy_refs=legacy_refs, legacy_path=inst_path.removeprefix(f"/{root_uuid}"),
                        pinless_symbols=pinless_symbols, layout=layout)

    # Recurse into sub-sheets
    for sheet in _find_all(root, "sheet"):
        sheet_file = _get_property(sheet, "Sheetfile") or _get_property(sheet, "Sheet file")
        if not sheet_file:
            sheet_file = _get_str(sheet, "file")
        if sheet_file:
            sub_path = (sch_path.parent / sheet_file).resolve()
            # Path containment check: sub-sheet must stay within the repo root
            if not sub_path.is_relative_to(boundary):
                log.warning("Sub-sheet path traversal blocked: %s", sheet_file)
            elif sub_path.exists() and sub_path != sch_path.resolve():
                sheet_uuid = _get_str(sheet, "uuid")
                sub_inst_path = f"{inst_path}/{sheet_uuid}" if sheet_uuid else inst_path
                _parse_schematic_recursive(sub_path, components, seen_uuids, seen_refs,
                                            root_uuid=root_uuid,
                                            inst_path=sub_inst_path,
                                            boundary=boundary, property_aliases=property_aliases,
                                            legacy_refs=legacy_refs, layout=layout)
            else:
                log.debug("Sub-sheet not found: %s", sub_path)


def _place_from_layout(layout: dict, components: list[Component], seen_uuids: set[str],
                       seen_refs: set[str]) -> None:
    """Symbols the schematic left unannotated or without a footprint, placed on the layout by a footprint
    that no symbol in the schematic links to (the symbol was redrawn after the layout was updated):
    stillpoint's radar chip U1 (no footprint in the schematic, U1 on the layout) and uSMU's inductor "L?"
    (L1 on the layout, the only orphaned inductor footprint with its footprint and value)."""
    seen = layout["seen"]
    orphans = [(path, entry) for path, entry in layout["paths"].items() if path not in seen]
    for sym, kwargs, ref, footprint, value in layout["pending"]:
        resolved = None
        if not ref.endswith("?"):
            name, path = layout["refs"].get(ref, ("", ""))
            if name and path not in seen:
                resolved = (ref, name)
        else:
            stem = ref.rstrip("?")
            matches = [entry for _, entry in orphans
                       if entry[0] not in seen_refs and re.fullmatch(re.escape(stem) + r"\d+", entry[0])
                       and (not footprint or entry[1] == footprint) and (not entry[2] or entry[2] == value)]
            if stem and len(matches) == 1:
                resolved = matches[0][:2]
        if resolved:
            seen_uuids.discard(f"{kwargs['inst_path']}/{_get_str(sym, 'uuid')}")
            _process_symbol(sym, components, seen_uuids, seen_refs, resolved=resolved, **kwargs)
        elif ref.endswith("?"):
            log.warning("Excluding unannotated reference %s (value=%s)", ref, value)


def _symbol_kwargs(scope: dict) -> dict:
    """_process_symbol's keyword arguments, from its local scope, to process a deferred symbol again."""
    return {key: scope[key] for key in ("inst_path", "property_aliases", "power_symbols", "legacy_refs",
                                        "legacy_path", "pinless_symbols", "layout")}


def _has_node(node: list, tag: str) -> bool:
    """Whether a (tag ...) list appears anywhere inside node."""
    return any(isinstance(child, list) and (child[:1] == [tag] or _has_node(child, tag)) for child in node[1:])


def layout_parts(pcb_path: Path) -> dict[str, dict]:
    """The layout's footprints, by schematic symbol path ({"/sheet/symbol": (ref, footprint, value)}) and by
    reference ({ref: (footprint, path)}), for symbols the schematic leaves unannotated or without a footprint."""
    text = pcb_path.read_text(encoding="utf-8", errors="replace")
    tree = _parse_sexpr(text)
    root = tree[0] if tree and isinstance(tree[0], list) and tree[0] and tree[0][0] == "kicad_pcb" else tree
    by_path: dict[str, tuple[str, str, str]] = {}
    by_ref: dict[str, tuple[str, str]] = {}
    for fp in _iter_footprints(root):
        ref = _get_fp_ref(fp)
        name = fp[1] if len(fp) >= 2 and isinstance(fp[1], str) else ""
        if not ref or not name or "?" in ref:
            continue
        path = _get_str(fp, "path")
        value = _get_property(fp, "Value") or next(
            (c[2] for c in _find_all(fp, "fp_text") if len(c) >= 3 and c[1] == "value" and isinstance(c[2], str)), "")
        if path:
            by_path[path] = (ref, name, value)
        by_ref.setdefault(ref, (name, path))
    return {"paths": by_path, "refs": by_ref}


def _symbol_instance_refs(root: list) -> dict[str, str]:
    """KiCad 6's references, kept in the root sheet's (symbol_instances (path "/sheet/symbol"
    (reference "R8") ...)) rather than in each symbol: a sheet placed several times (the 10BASE-T1L
    switch's PHY, 7 times) has one Reference property but a reference per copy here."""
    table = _find(root, "symbol_instances")
    refs: dict[str, str] = {}
    for path_node in _find_all(table, "path") if table else []:
        ref_node = _find(path_node, "reference")
        if len(path_node) >= 2 and ref_node and len(ref_node) >= 2:
            refs[path_node[1]] = ref_node[1]
    return refs


def _resolve_instance_ref(sym: list, inst_path: str) -> str | None:
    """Resolve project-specific reference from (instances) block.

    Sub-sheets reused across projects store per-project refs in:
      (instances (project "name" (path "/root_uuid/sheet_uuid" (reference "R8") ...)))

    Returns the resolved ref, or None if no remapping found.
    """
    instances = _find(sym, "instances")
    if not instances or not inst_path:
        return None

    for proj in _find_all(instances, "project"):
        for path_node in _find_all(proj, "path"):
            if len(path_node) >= 2 and path_node[1] == inst_path:
                ref_node = _find(path_node, "reference")
                if ref_node and len(ref_node) >= 2:
                    return ref_node[1]
    return None


def _process_symbol(sym: list, components: list[Component],
                     seen_uuids: set[str], seen_refs: set[str], *,
                     inst_path: str = "", property_aliases: dict | None = None,
                     power_symbols: set[str] | None = None,
                     legacy_refs: dict[str, str] | None = None, legacy_path: str = "",
                     pinless_symbols: set[str] | None = None, layout: dict | None = None,
                     resolved: tuple[str, str] | None = None) -> None:
    """Process a single (symbol ...) block into a Component. ``resolved`` is the (ref, footprint) the
    layout gives a symbol that the first pass deferred."""
    lib_id = _get_str(sym, "lib_id")

    # Skip power symbols: the power library, or any symbol its sheet marks (power)
    lib_name = lib_id.split(":")[0] if ":" in lib_id else ""
    if (lib_name.lower() in _POWER_LIBS or lib_id in (power_symbols or ())
            or _get_str(sym, "lib_name") in (power_symbols or ())):
        return

    # A pinless symbol connects to nothing (screws, logos, frames); it's kept only as a BOM line with a part
    # number, checked below (PSLab's CR1225 cell, ScaleNode's CM4 module, the LLC converter's fuse clips)
    pinless = (_get_str(sym, "lib_name") or lib_id) in (pinless_symbols or ())

    # Skip DNP
    if _get_str(sym, "dnp") == "yes":
        return

    # Skip not-in-BOM components, except bare copper (solder jumpers, net ties, card-edge fingers): nothing
    # to buy, but on the board with their nets
    if (_get_str(sym, "in_bom") == "no"
            and not _COPPER_ONLY_FOOTPRINT.search(_get_property(sym, "Footprint").split(":")[-1])):
        return

    # A sheet placed several times (OpenESC's four MCU channels, FanPico's fan channels) repeats its
    # symbols' uuids in every copy, each copy with its own references: keyed by uuid alone, only the
    # first copy's parts were kept.
    sym_uuid = _get_str(sym, "uuid")
    uuid = f"{inst_path}/{sym_uuid}"
    if uuid in seen_uuids:
        return
    seen_uuids.add(uuid)
    if layout is not None:
        layout["seen"].add(f"{legacy_path}/{sym_uuid}")

    # Resolve project-specific ref from instances block (KiCad 7+) or the root's symbol_instances
    # (KiCad 6), fall back to property
    ref = (_resolve_instance_ref(sym, inst_path) or (legacy_refs or {}).get(f"{legacy_path}/{sym_uuid}")
           or _get_property(sym, "Reference"))
    # The layout knows the symbol by its path: an unannotated "R?" takes the layout's reference
    placed = (layout or {}).get("paths", {}).get(f"{legacy_path}/{sym_uuid}")
    if resolved:
        ref = resolved[0]
    elif ref and ref.endswith("?") and placed:
        ref = placed[0]

    # Multi-unit components (e.g. resistor arrays) have multiple (symbol ...) blocks
    # with different (unit N) but the same Reference — deduplicate by ref
    if ref and ref in seen_refs:
        return

    # ref already resolved above
    value = _get_property(sym, "Value")
    footprint_raw = _get_property(sym, "Footprint")
    # A symbol with no footprint that the layout places is fitted: PocketSDR's USB-C J2, nRFMicro's crystal X1.
    # Found by its symbol path, or by its reference on a footprint linked to no other symbol.
    if not footprint_raw or not footprint_raw.split(":")[-1].strip():
        by_ref = (layout or {}).get("refs", {}).get(ref)
        if resolved and resolved[1]:
            footprint_raw = resolved[1]
        elif placed and placed[0] == ref:
            footprint_raw = placed[1]
        elif by_ref and not by_ref[1]:
            footprint_raw = by_ref[0]
        elif by_ref and layout is not None and not ref.endswith("?"):
            # Linked to another symbol path: placed here if no symbol in the schematic has that path
            layout["pending"].append((sym, _symbol_kwargs(locals()), ref, "", _get_property(sym, "Value")))
            return
    if ref and ref.endswith("?") and layout is not None and not resolved:
        layout["pending"].append((sym, _symbol_kwargs(locals()), ref, footprint_raw, _get_property(sym, "Value")))
        return
    description = _get_property(sym, "Description")
    # A fitted part with no value ("~") is named by its symbol: Twisted Fields U16 is
    # Isolator:SFH617A-1X007T, the T41 SDR's audio converters PCM1808_module/PCM5102_module,
    # PocketPD's BOOT button SW5 Button_Side_TS24CA, OpenAirScope's RF-match shunts C53/C54 Device:C.
    # DNP and not-in-BOM parts were skipped above; an empty value dropped these with their nets.
    value = value_or_symbol(value, lib_id, footprint_raw)
    # A test point is one whatever signal its value names (uSMU's "+1", "AmpOut1")
    if is_test_point(lib_id, footprint_raw):
        value = "test point"

    # Skip power symbols by ref prefix (#PWR, #FLG)
    if ref.startswith("#"):
        return

    # Skip symbols with no footprint (virtual/power symbols). EasyEDA Pro exports give sheet-frame and
    # shield symbols a library with no footprint name ("ProPrj_Seg-easyedapro:"): Keycard's nine
    # "Sort_Symbol" frames, the Wio LR1121's "RF Shielding", neither on the layout.
    if not footprint_raw or not footprint_raw.split(":")[-1].strip():
        return

    # Skip junk references
    if is_junk_ref(ref, value, footprint_raw, lib_id):
        if "?" in ref:
            log.warning("Excluding unannotated reference %s (value=%s)", ref, value)
        return

    # Track ref to deduplicate multi-unit components
    seen_refs.add(ref)

    # Strip library prefix from footprint: "Resistor_SMD:R_0402_1005Metric" → "R_0402_1005Metric"
    package = footprint_raw.split(":")[-1] if ":" in footprint_raw else footprint_raw
    fp = normalize_footprint(package, ref)

    # Collect custom properties → attributes
    raw_attrs: dict[str, str] = {}
    for prop in _find_all(sym, "property"):
        if len(prop) >= 3 and isinstance(prop[1], str) and isinstance(prop[2], str):
            key = prop[1]
            val = prop[2]
            # Skip standard KiCad properties
            if key in ("Reference", "Value", "Footprint", "Datasheet",
                       "Description", "ki_keywords", "ki_fp_filters",
                       "ki_description", "ki_locked"):
                continue
            if val and val != "~":
                raw_attrs[key] = val

    # A do-not-fit field (KiBoM's DNF "X" on LibreSolar's R59, GSG's DNP "DNP")
    if unfitted_by_field(raw_attrs):
        return

    attrs = build_attributes(raw_attrs, property_aliases, ref)
    if pinless and not any(attrs.get(k) for k in ("mpn", "lcsc", "digikey", "mouser", "manufacturer")):
        return
    value = value_from_properties(value, ref, raw_attrs, attrs, symbol=lib_id)
    placed_value = value

    # Add description if useful
    if description and is_useful_description(description) and "description" not in attrs:
        attrs["description"] = truncate(description, 80)

    # Extract inline specs from value for passives
    ref_prefix = re.match(r"^([A-Z]+)", ref, re.IGNORECASE)
    ref_prefix_str = ref_prefix.group(1).upper() if ref_prefix else ""
    if ref_prefix_str in ("R", "C", "L", "FB"):
        cleaned_val, inline_specs = extract_inline_specs(value)
        for k, v in inline_specs.items():
            if k not in attrs:
                attrs[k] = v
        value = cleaned_val

    val = normalize_value(value, ref)
    keep_source_specs(placed_value, val, ref, attrs)
    val = normalize_connector_value(val, package, ref)
    val = value_from_part_number(val, ref, attrs)

    components.append(Component(
        ref=ref,
        value=val,
        footprint=fp,
        package=package,
        attributes=attrs,
    ))


# ---------------------------------------------------------------------------
# PCB parser
# ---------------------------------------------------------------------------

def parse_pcb(pcb_path: Path, part_names: set[str], components: list[Component] | None = None,
              *, reference_paths: dict[str, str] | None = None
              ) -> tuple[list[Position], BoardOutline | None, DesignRules | None, list[Net], list[CopperPour]]:
    """Parse a KiCad PCB file in a single pass.

    Extracts positions, outline, design rules, nets, copper pours, and
    optionally enriches components with footprint properties (MPN, LCSC,
    DK, etc.) that may not be in the schematic.

    Returns (positions, outline, design_rules, nets, copper_pours).
    """
    text = pcb_path.read_text(encoding="utf-8", errors="replace")
    if "\ufffd" in text:
        log.warning("Replacement characters in %s — possible encoding issue", pcb_path.name)
    tree = _parse_sexpr(text)
    root = tree[0] if tree and isinstance(tree[0], list) and tree[0] and tree[0][0] == "kicad_pcb" else tree

    _align_footprint_refs(root, reference_paths)
    positions = _extract_positions(root, part_names)
    outline = _extract_outline(root)
    design_rules = _extract_design_rules(root)
    nets = _extract_nets(root, part_names)
    copper_pours = _extract_copper_pours(root)

    if components:
        _enrich_from_footprints(root, components)

    log.info("Parsed KiCad PCB: %d positions, outline=%s, %d-layer, %d nets, %d pours",
             len(positions),
             f"{outline.width}x{outline.height}mm" if outline else "none",
             design_rules.layers if design_rules else 0,
             len(nets), len(copper_pours))
    return positions, outline, design_rules, nets, copper_pours


# Keep old API names as thin wrappers for backwards compat
def parse_board(pcb_path: Path, part_names: set[str]
                ) -> tuple[list[Position], BoardOutline | None, DesignRules | None]:
    """Parse PCB for positions/outline/rules only (legacy API)."""
    positions, outline, design_rules, _, _ = parse_pcb(pcb_path, part_names)
    return positions, outline, design_rules


def parse_pcb_nets(pcb_path: Path, part_names: set[str]) -> list[Net]:
    """Extract nets only (legacy API)."""
    _, _, _, nets, _ = parse_pcb(pcb_path, part_names)
    return nets


def enrich_from_pcb(pcb_path: Path, components: list[Component]) -> None:
    """Enrich components from PCB footprints (legacy API)."""
    parse_pcb(pcb_path, {c.ref for c in components}, components)


def _pad_net(pad: list) -> str:
    """The pad's net name, or "" if it has none."""
    net_node = _find(pad, "net")
    if not net_node:
        return ""
    # KiCad <=9: (net 42 "VCC") — index 2 is the name
    # KiCad 10+: (net "VCC")    — index 1 is the name (netcodes removed)
    if len(net_node) >= 3:
        return net_node[2]
    if len(net_node) == 2:
        return net_node[1]
    return ""


def _pin_label(pad_num: str, pinfunc: str, counts: dict[str, int]) -> str:
    """A pin as nets name it: its pin name, "name@pad" when pads share the name, else its pad number."""
    if pinfunc and counts.get(pinfunc, 0) <= 1:
        return pinfunc
    if pinfunc:
        return f"{pinfunc}@{pad_num}"
    return pad_num


# KiCad 9's PCB format; later files (KiCad 10) write a pad's pin name with its pad number appended
# ("GPIO9_15", "~_1" for an unnamed pin), so nets read U1.GPIO9_15 instead of U1.GPIO9.
_KICAD9_PCB_VERSION = 20241229


def _pads_name_with_number(root: list) -> bool:
    """Whether this layout writes pin names with the pad number appended: newer than KiCad 9's format and
    every named pad ending in "_<its number>". Not every KiCad 10 file does (ZSWatch's connector pins are
    plain "Pin_1"), and stripping those made "Pin@1"."""
    version = _get_str(root, "version")
    if not (version.isdigit() and int(version) > _KICAD9_PCB_VERSION):
        return False
    named = [(str(pad[1]), _get_str(pad, "pinfunction")) for fp in _iter_footprints(root)
             for pad in _find_all(fp, "pad") if len(pad) >= 2 and _get_str(pad, "pinfunction")]
    # Only generic "Pin_<n>" names on pad <n> can't tell the two formats apart: keep them whole
    return (bool(named) and all(name.endswith(f"_{num}") for num, name in named)
            and any(not re.fullmatch(r"Pin_\d+", name) for _, name in named))


def _pad_function(pad: list, strip_number: bool = False) -> str:
    """A pad's pin name, without the pad number KiCad 10 appends; "" for an unnamed pin."""
    name = _get_str(pad, "pinfunction")
    if strip_number and len(pad) >= 2 and isinstance(pad[1], str) and name.endswith(f"_{pad[1]}"):
        name = name[:-len(pad[1]) - 1]
        if name == "~":
            name = ""
    return name


def _footprint_net_pins(fp_node: list, strip_number: bool = False) -> list[tuple[str, str, str]]:
    """(pad number, pin label, net name) for each pad on a net."""
    # Pass 1: collect (pad_num, pinfunction, net_name) tuples
    pad_info: list[tuple[str, str, str]] = []
    for pad in _find_all(fp_node, "pad"):
        if len(pad) < 2:
            continue
        net_name = _pad_net(pad)
        if net_name:
            pad_info.append((pad[1], _pad_function(pad, strip_number), net_name))

    # Pass 2: detect duplicate pin labels, disambiguate with @pad_num
    label_counts: dict[str, int] = {}
    for pad_num, pinfunc, _ in pad_info:
        label = pinfunc if pinfunc else pad_num
        label_counts[label] = label_counts.get(label, 0) + 1
    # A pin named like another pad reads as that pad: an Artix-7's mode pin M1 is ball U10, while
    # ball M1 is an unused I/O. Such names get "@pad" too ("M1@U10").
    pad_numbers = {str(p[1]) for p in _find_all(fp_node, "pad") if len(p) >= 2}
    for pad_num, pinfunc, _ in pad_info:
        if pinfunc and pinfunc != pad_num and pinfunc in pad_numbers:
            label_counts[pinfunc] = max(label_counts.get(pinfunc, 0), 2)
    return [(pad_num, _pin_label(pad_num, pinfunc, label_counts), net_name)
            for pad_num, pinfunc, net_name in pad_info]


def _extract_nets(root: list, part_names: set[str]) -> list[Net]:
    """Extract nets from PCB pad→net assignments.

    KiCad PCBs can have multiple internal net IDs mapping to the same net name
    (e.g., after schematic edits). We merge all pins under the same name.
    """
    net_pins: dict[str, set[str]] = {}
    strip_number = _pads_name_with_number(root)

    for fp_node in _iter_footprints(root):
        ref = _get_fp_ref(fp_node)
        if not ref or ref not in part_names:
            continue
        for _, label, net_name in _footprint_net_pins(fp_node, strip_number):
            net_pins.setdefault(net_name, set()).add(f"{ref}.{label}")

    nets: list[Net] = []
    for net_name, pins in net_pins.items():
        if len(pins) >= 2:
            nets.append(Net(name=net_name, pins=sorted(pins)))
    return nets


def _align_footprint_refs(root: list, reference_paths: dict[str, str] | None) -> None:
    """Use stable schematic paths when a legacy layout has stale reference text."""
    if not reference_paths:
        return
    for fp in _iter_footprints(root):
        ref = reference_paths.get(_get_str(fp, "path").upper())
        if not ref:
            continue
        for text in _find_all(fp, "fp_text"):
            if len(text) >= 3 and text[1] == "reference":
                text[2] = ref
        for prop in _find_all(fp, "property"):
            if len(prop) >= 3 and prop[1] == "Reference":
                prop[2] = ref


_NON_COPPER_LAYER = re.compile(r"\.(?:Paste|Mask|SilkS|Adhes|CrtYd|Fab)$", re.IGNORECASE)


def extract_part_pins(pcb_path: Path, part_names: set[str],
                      *, reference_paths: dict[str, str] | None = None
                      ) -> tuple[dict[str, dict[str, str]], dict[str, set[str]]]:
    """Every pin of each part, {ref: {label: pad number}}, labelled as nets label them, and the pins
    wired to another pad on the board, the parts the parser drops included ({ref: {label}}).

    KiCad 6+ marks the pads that come from symbol pins (pintype); a pad without one is mechanical
    (a mounting tab, a shield lug not in the symbol) and isn't a pin. KiCad 5 boards don't say, so
    every numbered pad counts. Unplated holes never do. A pin whose only other pad is a dropped part
    (a pedal's wiring pad for its jack, a test point) has no net in the board data but isn't NC.
    """
    text = pcb_path.read_text(encoding="utf-8", errors="replace")
    tree = _parse_sexpr(text)
    root = tree[0] if tree and isinstance(tree[0], list) and tree[0] and tree[0][0] == "kicad_pcb" else tree
    _align_footprint_refs(root, reference_paths)
    marks_pins = "(pintype " in text  # "~" numbers an unnumbered pad (a fiducial) in KiCad 5
    strip_number = _pads_name_with_number(root)
    # Distinct pads on each net across the whole board (a pad split in pieces counts once)
    net_pads: dict[str, set[tuple[int, str]]] = {}
    for index, fp_node in enumerate(_iter_footprints(root)):
        for pad in _find_all(fp_node, "pad"):
            if len(pad) >= 2 and _pad_net(pad):
                net_pads.setdefault(_pad_net(pad), set()).add((index, str(pad[1])))
    parts: dict[str, dict[str, str]] = {}
    wired: dict[str, set[str]] = {}
    for fp_node in _iter_footprints(root):
        ref = _get_fp_ref(fp_node)
        if not ref or ref not in part_names or ref in parts:
            continue
        net_labels = _footprint_net_pins(fp_node, strip_number)
        wired[ref] = {label for _, label, net in net_labels if len(net_pads.get(net, ())) >= 2}
        on_nets = {pad_num: label for pad_num, label, _ in net_labels}
        others: list[tuple[str, str]] = []
        for pad in _find_all(fp_node, "pad"):
            if len(pad) < 3 or not isinstance(pad[1], str) or pad[1] in ("", "~") or pad[2] == "np_thru_hole":
                continue
            if pad[1] in on_nets or any(pad[1] == n for n, _ in others):
                continue
            if marks_pins and _find(pad, "pintype") is None:
                continue
            # A paste- or mask-only pad (Olimex's "PAST" aperture pads on a QFN) has no copper: no pin. Copper
            # layers can be renamed (Crazyflie's Front_L1), so only known non-copper layers rule a pad out.
            layers = _find(pad, "layers")
            if layers is not None and len(layers) > 1 and all(_NON_COPPER_LAYER.search(str(layer))
                                                               for layer in layers[1:]):
                continue
            others.append((pad[1], _pad_function(pad, strip_number)))
        names = [f for _, f in others] + [label.split("@")[0] for label in on_nets.values()]
        counts = {n: names.count(n) for n in set(names)}
        pins = {label: pad_num for pad_num, label in on_nets.items() if pad_num not in ("", "~")}
        for pad_num, pinfunc in others:
            pins.setdefault(_pin_label(pad_num, pinfunc, counts), pad_num)
        parts[ref] = pins
    return parts, wired


def _extract_copper_pours(root: list) -> list[CopperPour]:
    """Extract copper pour/zone info from KiCad PCB.

    Aggregates zones by net name → unique layer list. Keepout zones
    (copperpour not_allowed) are flagged. Auto-named nets are skipped.
    """
    # net → set of layers, keepout net → set of layers
    pour_layers: dict[str, set[str]] = {}
    keepout_layers: dict[str, set[str]] = {}

    for zone in _find_all(root, "zone"):
        net_name = _get_str(zone, "net_name")
        layer = _get_str(zone, "layer")
        # Multi-layer zones use (layers ...) instead of (layer ...)
        if not layer:
            layers_node = _find(zone, "layers")
            if layers_node:
                layer_list = [s for s in layers_node[1:] if isinstance(s, str)]
            else:
                layer_list = []
        else:
            layer_list = [layer]

        # Check if this is a keepout zone
        keepout_node = _find(zone, "keepout")
        is_keepout = False
        if keepout_node:
            for child in keepout_node[1:]:
                if isinstance(child, list) and len(child) >= 2:
                    if child[0] == "copperpour" and child[1] == "not_allowed":
                        is_keepout = True
                        break

        target = keepout_layers if is_keepout else pour_layers
        for lyr in layer_list:
            if not lyr or not lyr.endswith(".Cu"):
                continue
            target.setdefault(net_name, set()).add(lyr)

    # Build result — skip auto-named nets (Net-(...)) and empty nets for pours
    _AUTO_NET = re.compile(r"^Net-\(")
    pours: list[CopperPour] = []
    for net_name, layers in sorted(pour_layers.items()):
        if not net_name or _AUTO_NET.match(net_name):
            continue
        pours.append(CopperPour(net=net_name, layers=sorted(layers)))
    for net_name, layers in sorted(keepout_layers.items()):
        pours.append(CopperPour(net=net_name or "", layers=sorted(layers), keepout=True))

    return pours


def _enrich_from_footprints(root: list, components: list[Component]) -> None:
    """Fill in component attributes from PCB footprint properties.

    KiCad copies custom properties (MPN, LCSC, DK, etc.) onto PCB footprints.
    If the schematic didn't have a property but the PCB does, fill it in.
    """
    comp_map: dict[str, Component] = {c.ref: c for c in components}

    enriched = 0
    for fp_node in _iter_footprints(root):
        ref = _get_fp_ref(fp_node)
        if not ref or ref not in comp_map:
            continue

        raw_attrs: dict[str, str] = {}
        for prop in _find_all(fp_node, "property"):
            if len(prop) >= 3 and isinstance(prop[1], str) and isinstance(prop[2], str):
                key = prop[1]
                val = prop[2]
                if key in ("Reference", "Value", "Footprint", "Datasheet",
                           "Description", "Sheetfile", "Sheetname",
                           "ki_description", "ki_keywords", "ki_fp_filters"):
                    continue
                if val and val != "~":
                    raw_attrs[key] = val

        if not raw_attrs:
            continue

        pcb_attrs = build_attributes(raw_attrs)
        comp = comp_map[ref]
        for key, val in pcb_attrs.items():
            if key not in comp.attributes:
                comp.attributes[key] = val
                enriched += 1

    if enriched:
        log.info("Enriched %d attributes from PCB footprint properties", enriched)


def _iter_footprints(root: list):
    """Iterate footprint/module nodes (KiCad 4/5 uses 'module', 6+ uses 'footprint')."""
    yield from _find_all(root, "footprint")
    yield from _find_all(root, "module")


def _get_fp_ref(fp_node: list) -> str:
    """Get Reference from a footprint node — handles KiCad 4/5/7/8+ formats.

    KiCad 8+: (property "Reference" "R1" ...)
    KiCad 7:  (fp_text reference "R1" ...)
    KiCad 4/5: (fp_text reference "R1" ...)  (inside module node)
    """
    ref = _get_property(fp_node, "Reference")
    if ref:
        return ref
    # KiCad 4/5/7 format: (fp_text reference "R1" ...)
    for child in _find_all(fp_node, "fp_text"):
        if len(child) >= 3 and child[1] == "reference":
            return child[2] if isinstance(child[2], str) else ""
    return ""


def _extract_positions(root: list, part_names: set[str]) -> list[Position]:
    """Extract component positions from (footprint ...) blocks."""
    positions: list[Position] = []
    seen: set[str] = set()

    for fp_node in _iter_footprints(root):
        ref = _get_fp_ref(fp_node)
        if not ref or ref not in part_names or ref in seen:
            continue
        seen.add(ref)

        at_node = _find(fp_node, "at")
        if not at_node or len(at_node) < 3:
            continue

        try:
            x = float(at_node[1])
            y = float(at_node[2])
            rotation = float(at_node[3]) if len(at_node) > 3 else 0.0
        except (ValueError, IndexError):
            continue

        # Determine component side from footprint layer
        layer = _get_str(fp_node, "layer")
        side = "back" if layer == "B.Cu" else ""

        positions.append(Position(ref=ref, x=round(x, 2), y=round(y, 2),
                                  rotation=rotation, side=side))

    return positions


def _legacy_arc_extent(start: list | None, end: list | None, sweep: float) -> tuple[list[float], list[float]]:
    """Points bounding a KiCad 5 / early-6 arc, written (start centre) (end first point) (angle sweep).

    Read as points on the arc, the centre made a round 45 mm board 45 x 1 mm (thingler smart plug).
    The arc's ends, plus every quadrant point (0/90/180/270 degrees) it sweeps through, bound it.
    """
    if not (start and end and len(start) >= 3 and len(end) >= 3):
        return [], []
    cx, cy = float(start[1]), float(start[2])
    ex, ey = float(end[1]), float(end[2])
    radius = math.hypot(ex - cx, ey - cy)
    first = math.degrees(math.atan2(ey - cy, ex - cx))
    low, high = sorted((first, first + sweep))
    angles = [first, first + sweep]
    angles += [k * 90.0 for k in range(math.ceil(low / 90), math.floor(high / 90) + 1)]
    return ([cx + radius * math.cos(math.radians(a)) for a in angles],
            [cy + radius * math.sin(math.radians(a)) for a in angles])


def _edge_extent(elem: list, kind: str) -> tuple[list[float], list[float], float]:
    """Points bounding one Edge.Cuts graphic (line, rect, arc, circle or poly), in its own coordinates, and a
    circle's radius (its one point is then the centre)."""
    xs: list[float] = []
    ys: list[float] = []
    if kind in ("line", "rect"):
        for pt_tag in ("start", "end"):
            pt = _find(elem, pt_tag)
            if pt and len(pt) >= 3:
                xs.append(float(pt[1]))
                ys.append(float(pt[2]))
    elif kind == "arc":
        angle = _find(elem, "angle")
        if angle and len(angle) >= 2:
            return (*_legacy_arc_extent(_find(elem, "start"), _find(elem, "end"), float(angle[1])), 0.0)
        # KiCad 6+ arcs have start, mid, end points
        for pt_tag in ("start", "mid", "end"):
            pt = _find(elem, pt_tag)
            if pt and len(pt) >= 3:
                xs.append(float(pt[1]))
                ys.append(float(pt[2]))
    elif kind == "circle":
        center = _find(elem, "center")
        end = _find(elem, "end")
        if center and end and len(center) >= 3 and len(end) >= 3:
            cx, cy = float(center[1]), float(center[2])
            ex, ey = float(end[1]), float(end[2])
            return [cx], [cy], ((ex - cx) ** 2 + (ey - cy) ** 2) ** 0.5
    elif kind == "poly":
        pts = _find(elem, "pts")
        if pts:
            for xy in _find_all(pts, "xy"):
                if len(xy) >= 3:
                    xs.append(float(xy[1]))
                    ys.append(float(xy[2]))
    return xs, ys, 0.0


def _extract_outline(root: list) -> BoardOutline | None:
    """Extract board dimensions from Edge.Cuts layer graphics, the board's own and those drawn inside a
    footprint (SparkFun's RedBoard ESP32-P4, Feather nRF7002 and OpenESC draw their outline in one)."""
    xs: list[float] = []
    ys: list[float] = []

    def add(pxs: list[float], pys: list[float], radius: float, at: list | None = None) -> None:
        if at:
            # Footprint graphics are relative to the footprint and unrotated
            fx, fy = float(at[1]), float(at[2])
            theta = math.radians(float(at[3])) if len(at) > 3 else 0.0
            cos, sin = math.cos(theta), math.sin(theta)
            points = [(fx + x * cos + y * sin, fy - x * sin + y * cos) for x, y in zip(pxs, pys)]
        else:
            points = list(zip(pxs, pys))
        for x, y in points:
            xs.extend([x - radius, x + radius])
            ys.extend([y - radius, y + radius])

    for kind in ("line", "rect", "arc", "circle", "poly"):
        for elem in _find_all(root, f"gr_{kind}"):
            if _get_str(elem, "layer") == "Edge.Cuts":
                add(*_edge_extent(elem, kind))
    for fp in _iter_footprints(root):
        at = _find(fp, "at")
        if not at or len(at) < 3:
            continue
        for kind in ("line", "rect", "arc", "circle", "poly"):
            for elem in _find_all(fp, f"fp_{kind}"):
                if _get_str(elem, "layer") == "Edge.Cuts":
                    add(*_edge_extent(elem, kind), at=at)

    if not xs or not ys:
        return None

    width = round(max(xs) - min(xs), 2)
    height = round(max(ys) - min(ys), 2)

    if width <= 0 or height <= 0:
        return None

    return BoardOutline(width=width, height=height)


def _fmt_mm(v: float) -> str:
    """Format a mm value for design rules output."""
    return f"{round(v, 3):g}mm"


def _extract_design_rules(root: list) -> DesignRules | None:
    """Extract design rules from KiCad PCB setup section and net classes.

    Sources (in priority order):
    1. Setup section: trace_min, trace_clearance, via_min_size, via_min_drill (KiCad 5)
    2. Default net_class: clearance, trace_width, via_dia, via_drill (KiCad 5/6)
    3. .kicad_pro enrichment fills remaining gaps (called separately)
    """
    setup = _find(root, "setup")

    # Count copper layers from (layers ...) section
    layers_node = _find(root, "layers")
    layer_count = 0
    if layers_node:
        for child in layers_node:
            if isinstance(child, list) and len(child) >= 3:
                # KiCad 6+ names copper F.Cu, In<n>.Cu, B.Cu, but KiCad 4/5 and imports name them freely
                # ("Top", "GND", "Route2": PocketBeagle, the 16-layer PLC77 Glitcher), so a copper type
                # counts too. KiCad 9 types its User.1-User.9 drawing layers "signal" as well (a 4-layer
                # charger read as 13 layers).
                name = child[1] if isinstance(child[1], str) else ""
                layer_type = child[2] if isinstance(child[2], str) else ""
                if name.endswith(".Cu") or (layer_type in ("signal", "power", "mixed", "jumper")
                                            and not re.fullmatch(r"User\.\d+", name)):
                    layer_count += 1

    if layer_count == 0:
        layer_count = 2  # default

    min_trace = ""
    min_clearance = ""
    min_drill = ""
    min_via = ""

    # Extract from setup section (KiCad 5 stores these directly)
    if setup:
        trace_min = _get_str(setup, "trace_min")
        if trace_min and trace_min != "0":
            try:
                min_trace = _fmt_mm(float(trace_min))
            except ValueError:
                pass

        trace_clr = _get_str(setup, "trace_clearance")
        if trace_clr and trace_clr != "0":
            try:
                min_clearance = _fmt_mm(float(trace_clr))
            except ValueError:
                pass

        via_min_s = _get_str(setup, "via_min_size")
        if via_min_s and via_min_s != "0":
            try:
                min_via = _fmt_mm(float(via_min_s))
            except ValueError:
                pass

        via_min_d = _get_str(setup, "via_min_drill")
        if via_min_d and via_min_d != "0":
            try:
                min_drill = _fmt_mm(float(via_min_d))
            except ValueError:
                pass

    # Fallback: extract from Default net_class (KiCad 5/6 store these in PCB)
    for nc in _find_all(root, "net_class"):
        nc_name = nc[1] if len(nc) > 1 and isinstance(nc[1], str) else ""
        if nc_name != "Default":
            continue

        if not min_trace:
            tw = _get_str(nc, "trace_width")
            if tw and tw != "0":
                try:
                    min_trace = _fmt_mm(float(tw))
                except ValueError:
                    pass

        if not min_clearance:
            clr = _get_str(nc, "clearance")
            if clr and clr != "0":
                try:
                    min_clearance = _fmt_mm(float(clr))
                except ValueError:
                    pass

        if not min_via:
            vd = _get_str(nc, "via_dia")
            if vd and vd != "0":
                try:
                    min_via = _fmt_mm(float(vd))
                except ValueError:
                    pass

        if not min_drill:
            vdr = _get_str(nc, "via_drill")
            if vdr and vdr != "0":
                try:
                    min_drill = _fmt_mm(float(vdr))
                except ValueError:
                    pass
        break

    return DesignRules(
        layers=layer_count,
        min_trace=min_trace,
        min_clearance=min_clearance,
        min_via=min_via,
        min_drill=min_drill,
    )


# ---------------------------------------------------------------------------
# .kicad_pro parser (JSON project file)
# ---------------------------------------------------------------------------

def enrich_from_project(pro_path: Path, design_rules: DesignRules | None,
                         nets: list[Net]) -> DesignRules:
    """Enrich design rules and net classes from .kicad_pro JSON project file.

    The .kicad_pro contains:
    - board.design_settings.rules: min_track_width, min_clearance, min_via, min_drill
    - net_settings.classes: per-class track width, clearance, via size
    - board.design_settings.track_widths: available track width presets
    - board.design_settings.via_dimensions: available via presets
    """
    try:
        pro = json.loads(pro_path.read_text(encoding="utf-8", errors="replace"))
    except (json.JSONDecodeError, OSError) as e:
        log.debug("Could not parse %s: %s", pro_path, e)
        return design_rules or DesignRules()

    dr = design_rules or DesignRules()

    # Extract design rules from board.design_settings.rules
    rules = pro.get("board", {}).get("design_settings", {}).get("rules", {})
    if rules:
        min_track = rules.get("min_track_width")
        if min_track and not dr.min_trace:
            dr.min_trace = _fmt_mm(min_track)
        min_clr = rules.get("min_clearance")
        if min_clr and min_clr > 0 and not dr.min_clearance:
            dr.min_clearance = _fmt_mm(min_clr)
        min_via = rules.get("min_via_diameter")
        if min_via and not dr.min_via:
            dr.min_via = _fmt_mm(min_via)
        min_drill = rules.get("min_through_hole_diameter")
        if min_drill and not dr.min_drill:
            dr.min_drill = _fmt_mm(min_drill)

    # Extract net classes and assign to nets
    net_classes = pro.get("net_settings", {}).get("classes", [])
    if net_classes:
        # Build net_name → class_info mapping
        class_map: dict[str, dict] = {}
        default_cls: dict = {}
        for cls in net_classes:
            cls_name = cls.get("name", "Default")
            if cls_name == "Default":
                default_cls = cls
            for net_name in cls.get("nets", []):
                class_map[net_name] = cls

        # Fallback: use Default net class for missing design rules
        if default_cls:
            if not dr.min_trace:
                tw = default_cls.get("track_width")
                if tw and tw > 0:
                    dr.min_trace = _fmt_mm(tw)
            if not dr.min_clearance:
                clr = default_cls.get("clearance")
                if clr and clr > 0:
                    dr.min_clearance = _fmt_mm(clr)
            if not dr.min_via:
                vd = default_cls.get("via_diameter")
                if vd and vd > 0:
                    dr.min_via = _fmt_mm(vd)
            if not dr.min_drill:
                vdr = default_cls.get("via_drill")
                if vdr and vdr > 0:
                    dr.min_drill = _fmt_mm(vdr)

        # Apply net class info to matching nets
        for net in nets:
            cls_info = class_map.get(net.name)
            if cls_info:
                cls_name = cls_info.get("name", "")
                if cls_name and cls_name != "Default":
                    net.net_class = cls_name
                track = cls_info.get("track_width")
                if track and track > 0:
                    net.trace_width = str(track)

    enriched_count = sum(1 for n in nets if n.net_class)
    if enriched_count:
        log.info("Enriched %d nets with class info from .kicad_pro", enriched_count)

    return dr
