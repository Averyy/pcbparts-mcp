import argparse
import hashlib
import json
import re
import shutil
import sqlite3
import tomllib
from contextlib import closing
from datetime import date
from html import escape
from pathlib import Path
from string import Template

from pcbparts_mcp.catalog_files import unpack_tiers
from pcbparts_mcp.catalog_web import history_days
from pcbparts_mcp.config import DEFAULT_MIN_STOCK

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "catalog_site"
PAGES = tomllib.loads((SOURCE / "pages.toml").read_text(encoding="utf-8"))
GROUPS = {
    "controllers": "Boards & controllers",
    "sensors": "Home sensors",
    "analog": "Analog & drivers",
}
LANDING_PAGES = ("index.html", "design.html", "privacy.html", "terms.html")
SHARED_ASSETS = re.compile(r"/home/((?:home|chrome)\.(?:css|js))(?:\?v=\w+)?")
CHROME_BLOCKS = (
    re.compile(r'<header class="site-header">.*?</header>', re.DOTALL),
    re.compile(r'<footer class="site-footer">.*?</footer>', re.DOTALL),
)
BOARDS = tomllib.loads((SOURCE / "boards.toml").read_text(encoding="utf-8"))
SENSORS = tomllib.loads((SOURCE / "sensors.toml").read_text(encoding="utf-8"))
for key, sensor in SENSORS.items():
    order_codes = [code for _, code, _ in sensor["variants"]]
    PAGES[key].update(
        part=sensor["name"],
        lead=escape(sensor["lead"]),
        codes=order_codes,
        supply=order_codes[0],
        styles=["sensors"],
        scripts=["ui", "sensors"],
    )
ADDITIONAL = (
    "C2913205",
    "C2913204",
    "C2913198",
    "C2913199",
    "C2913197",
    "C2913200",
    "C2863388",
    "C179396",
    "C14663",
)


def price_breaks(tiers):
    kept = []
    for quantity, price in tiers:
        if not kept or price != kept[-1][1]:
            kept.append((quantity, price))
    return kept


def read_catalog(path, codes):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        meta = dict(db.execute("SELECT key, value FROM metadata"))
        total = db.execute(
            "SELECT count(*) FROM components WHERE stock>=?", (DEFAULT_MIN_STOCK,)
        ).fetchone()[0]
        if not total or not meta.get("scraped_at"):
            raise ValueError("Incomplete catalog")
        tiers_at = (
            meta.get("price_tiers_scraped_at")
            if meta.get("price_tiers_loaded") == "1"
            else None
        )
        prices = meta.get("prices_as_of")
        parts = {}
        for code in codes:
            row = db.execute(
                "SELECT lcsc,mpn,manufacturer,package,stock,price,library_type,pcba_type FROM components WHERE lcsc=?",
                (code,),
            ).fetchone()
            if not row:
                continue
            tiers = (
                db.execute(
                    "SELECT tiers FROM price_tiers WHERE lcsc=?", (code,)
                ).fetchone()
                if tiers_at
                else None
            )
            parts[code] = dict(
                row,
                preferred=row["library_type"] == "p",
                tiers=price_breaks(unpack_tiers(tiers[0])) if tiers else [],
            )
        return {
            "date": meta["scraped_at"][:10],
            "pricesDate": prices[:10] if prices else None,
            "tiersDate": tiers_at[:10] if tiers_at else None,
            "observedAt": meta["scraped_at"],
            "pricesAt": prices,
            "tiersAt": tiers_at,
            "total": total,
            "parts": parts,
        }


def histories(catalog, observations):
    tracked = {}
    listings = {
        code: {"lcsc": code, "mpn": mpn, "days": []}
        for item in SENSORS.values()
        for mpn, code, _ in item["variants"]
    }
    for code, base in (listings | observations).items():
        current = catalog["parts"].get(code)
        if current and current["mpn"] != base["mpn"]:
            print(
                f"::warning title=Catalog guide::Withholding quote for {code} after part number change"
            )
            del catalog["parts"][code]
            tracked[code] = dict(base, stock=None, price=None, tiers=[], days=[])
            continue
        info = current or dict(base, stock=None, price=None, tiers=[])
        price_date = catalog["pricesDate"]
        if catalog["pricesAt"] == catalog["tiersAt"] and not info.get("tiers"):
            price_date = None
        days = history_days(
            code,
            catalog["date"],
            info["stock"],
            info["price"],
            price_date,
            fallback=base["days"],
        )
        tracked[code] = dict(info, days=days)
    return tracked


def pretty(stamp):
    return (
        date.fromisoformat(stamp).strftime("%b %d, %Y").replace(" 0", " ")
        if stamp
        else "unavailable"
    )


def variant_rows(catalog, values):
    variants = [
        p
        for p in catalog["parts"].values()
        if re.fullmatch(r"ESP32-S3-WROOM-1-N\d+(?:R\d+)?", p["mpn"])
    ]
    rows = []
    for part in sorted(variants, key=lambda p: -p["stock"]):
        code, name = part["lcsc"], part["mpn"]
        selected = code == PAGES["component"]["supply"]
        current = ' aria-current="true"' if selected else ""
        if not selected:
            name = f'<a href="/parts/?q={name}">{name} ↗</a>'
        price = next(
            (
                f"${price:.4f}"
                for minimum, price in reversed(part["tiers"])
                if minimum <= 100
            ),
            "—",
        )
        cells = (name, code, values[code + ".stock"], values[code + ".price"], price)
        rows.append(
            f"<tr{current}>" + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>"
        )
    return (
        "\n".join(rows)
        or '<tr><td colspan="5">No family variants listed in the current catalog.</td></tr>'
    )


def page_path(page):
    return "/parts/" + (page["slug"] + "/" if page["slug"] else "")


def template(name):
    return Template((SOURCE / name).read_text(encoding="utf-8"))


def breadcrumbs(name, page, url):
    base = "https://pcbparts.dev"
    trail = [("PCB Parts MCP", "/"), ("JLCPCB parts search", "/parts/")]
    if name == "suppliers":
        trail[-1] = ("Mouser and DigiKey MCP", url)
    elif name != "search":
        trail.append((page["part"], url))
    return json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": i, "name": label, "item": base + href}
                for i, (label, href) in enumerate(trail, 1)
            ],
        },
        ensure_ascii=False,
    )


def assets_for(page):
    styles = ["shell"]
    scripts = []
    if "supply" in page:
        styles.append("component")
        scripts.extend(["catalog", "history-" + page["slug"], "stock-chart", "supply"])
    styles.extend(page["styles"])
    if "part" in page:
        styles.append("component-theme")
    scripts.extend(page["scripts"])
    variant = []
    if len(page.get("codes", [])) > 1:
        code_list = " ".join(page["codes"])
        resolver = (SOURCE / "assets/variant.js").read_text(encoding="utf-8")
        variant = [f'<script data-codes="{code_list}">{resolver}</script>']
    return "\n    ".join(
        variant
        + [
            f'<link rel="stylesheet" href="/parts/assets/{name}.css">'
            for name in styles
        ]
        + [f'<script defer src="/parts/assets/{name}.js"></script>' for name in scripts]
    )


def search_references(catalog):
    lookup = []
    for key, page in PAGES.items():
        if "part" not in page:
            continue
        terms = [page["slug"], page["part"], *page.get("search_terms", [])]
        codes = [code for code in page["codes"] if code in catalog["parts"]]
        entry = {
            "icon": key,
            "title": page.get("label", page["part"]),
            "url": page_path(page),
            "hint": page["hint"],
            "codes": codes,
        }
        if key in SENSORS:
            variants = SENSORS[key]["variants"]
            if len(variants) > 1:
                for model, (mpn, code, _) in zip(
                    page["part"].split(" / "), variants, strict=True
                ):
                    lookup.append(
                        dict(
                            entry,
                            title=model,
                            terms=list(
                                dict.fromkeys([model, mpn, mpn.removesuffix("-P")])
                            ),
                            url=f"{page_path(page)}?part={code}",
                            codes=[code] if code in codes else [],
                        )
                    )
            else:
                terms.append(variants[0][0])
                entry["listing"] = variants[0][0]
        lookup.append(dict(entry, terms=list(dict.fromkeys(terms))))
    return json.dumps(lookup, ensure_ascii=False, separators=(",", ":"))


def reference_links(mobile=False):
    groups = []
    for group, heading in GROUPS.items():
        links = []
        for name, page in PAGES.items():
            if page.get("group") != group:
                continue
            title = escape(page.get("label", page["part"]))
            title = (
                f'<svg aria-hidden="true" viewBox="0 0 64 64"><use href="/parts/assets/parts.svg#{name}"/></svg>'
                f"<span>{title}<small>{escape(page['hint'])}</small></span>"
            )
            links.append(f'<a href="{page_path(page)}">{title}</a>')
        if mobile:
            groups.append(f'<details name="guides"><summary>{escape(heading)}</summary>{"".join(links)}</details>')
        else:
            groups.append(f"<section><strong>{escape(heading)}</strong>{''.join(links)}</section>")
    return "\n".join(groups)


def chrome():
    header = template("header.inc").substitute(guides=reference_links(), menu=reference_links(mobile=True))
    footer = template("footer.inc").substitute()
    return header.strip(), footer.strip()


def shared_asset_version(name, landing=ROOT / "landing"):
    data = (landing / "home" / name).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()[:12]


def stamp_shared_assets(html, landing=ROOT / "landing"):
    return SHARED_ASSETS.sub(lambda m: f"/home/{m[1]}?v={shared_asset_version(m[1], landing)}", html)


def write_chrome(landing=ROOT / "landing"):
    for name in LANDING_PAGES:
        path = landing / name
        html = path.read_text(encoding="utf-8")
        for pattern, block in zip(CHROME_BLOCKS, chrome()):
            html, count = pattern.subn(lambda match: block, html, count=1)
            if count != 1:
                raise ValueError(f"{path} has no {pattern.pattern.split('>')[0]}> block")
        path.write_text(stamp_shared_assets(html, landing), encoding="utf-8", newline="")
    layout = SOURCE / "layout.html"
    layout.write_text(stamp_shared_assets(layout.read_text(encoding="utf-8"), landing), encoding="utf-8", newline="")


def board_page(name, page, observations):
    board = BOARDS[name]
    columns = {}
    labels = {}
    initial = board["interfaces"][0][2][0]
    for side in ("left", "right"):
        buttons = []
        for label, role, kind, note in board[side]:
            alias = label.lower()
            while alias in labels:
                alias += "-2"
            labels[alias] = (label, role, note)
            active = label == initial
            styling = "strap" if kind == "boot" else kind
            buttons.append(
                f'<button class="sm-{styling}" data-pin="{alias}" data-role="{escape(role)}" data-note="{escape(note)}" '
                f'tabindex="{0 if active else -1}" aria-pressed="{str(active).lower()}">'
                f"<b>{escape(label)}</b><span>{escape(role)}</span></button>"
            )
        columns[side] = "\n".join(buttons)
    interfaces = []
    for bus, detail, members in board["interfaces"]:
        key = bus.lower().replace("²", "2")
        pins = " ".join(pin.lower() for pin in members)
        if any(pin.lower() not in labels for pin in members):
            raise ValueError(f"Unknown pin on {name} {bus}")
        interfaces.append(
            f'<button data-bus="{key}" data-pins="{pins}" aria-pressed="{str(not interfaces).lower()}">'
            f"<strong>{escape(bus)}</strong><span>{escape(detail)}</span></button>"
        )
    code = page["supply"]
    selected, role, note = labels[initial.lower()]
    alert_title, alert = board["notes"][0]
    return template("pages/board.html").substitute(
        **columns,
        name=name,
        part=escape(page["part"]),
        total=len(labels),
        connector=page["connector"],
        legend="Boot strap" if name == "devkit" else "5 V logic",
        code=code,
        mpn=escape(observations[code]["mpn"]),
        pin=escape(selected),
        role=escape(role),
        note=escape(note),
        interface_note=escape(page["interface_note"]),
        interfaces="".join(interfaces),
        alert_title=escape(alert_title),
        alert=escape(alert),
        notes="".join(
            f"<section><h2>{escape(title)}</h2><p>{escape(body)}</p></section>"
            for title, body in board["notes"][1:]
        ),
        sources=source_links(board),
    )


def source_links(item):
    return "".join(
        f'<a href="{escape(url)}">{escape(label)} ↗</a>'
        for label, url in item["sources"]
    )


def sensor_page(name, page):
    sensor = SENSORS[name]
    bus = sensor["bus"]
    anchor = {
        "I²C": "i2c",
        "UART": "uart",
        "1-Wire": "one-wire",
        "GPIO": "gpio10" if name == "dht11" else "gpio4",
    }[bus]
    variants = sensor["variants"]
    mpn, lcsc, note = variants[0]
    options = "".join(
        f'<option value="{code}" data-note="{escape(description)}">{escape(number)}</option>'
        for number, code, description in variants
    )
    variant_buttons = ""
    listing = f"<strong>{escape(mpn)}</strong>"
    if len(variants) > 1:
        listing = f'<select id="order-code" aria-label="Catalog order code">{options}</select>'
        variant_buttons = (
            '<div class="variant-choices" role="group" aria-label="Sensor model">'
            + "".join(
                f'<button data-model="{code}" aria-pressed="{str(lcsc == code).lower()}">{escape(number)}</button>'
                for number, code, _ in variants
            )
            + "</div>"
        )
    controls = ""
    if addresses := page.get("addresses"):
        jumpers = page["jumpers"]
        controls = (
            '<div class="jumper"><label class="addresses">I²C address<select aria-label="I²C address">'
            + "".join(
                f'<option data-jumper="{escape(jumper)}">{addr}</option>'
                for addr, jumper in zip(addresses, jumpers, strict=True)
            )
            + f'</select></label><span aria-live="polite">{escape(jumpers[0])}</span></div>'
        )
    if headers := sensor.get("headers"):
        for header in headers:
            if not all(end in header for _, end, _ in sensor["wires"]):
                raise ValueError(f"Missing {name} header pin")
        controls = "".join(
            f'<ol class="header-order" aria-label="{escape(number)} pin order" data-header="{code}"{"" if code == lcsc else " hidden"}>'
            + "".join(
                f'<li data-contact="{escape(label)}"><b>{pin}</b>{escape(label)}</li>'
                for pin, label in enumerate(header, start=1)
            )
            + "</ol>"
            for header, (number, code, _) in zip(headers, variants, strict=True)
        )
    if addresses:
        controls += template("drawings/jumper.inc").substitute(
            jumper="ADDR" if name == "bme280" else "AD0"
        )
    if (SOURCE / f"drawings/{name}.inc").is_file():
        controls += template(f"drawings/{name}.inc").template
    yaml = escape(sensor["yaml"].rstrip(), quote=False)
    yaml = re.sub(r'("[^"\n]*")', r"<i>\1</i>", yaml)
    if addresses:
        if f"address: {addresses[0]}" not in yaml:
            raise ValueError(f"Unexpected I²C address for {name}")
        yaml = yaml.replace(
            addresses[0], f'<span id="yaml-address">{addresses[0]}</span>'
        )
    yaml = re.sub(r"(?m)^([ -]*)([a-z0-9_]+:)", r"\1<b>\2</b>", yaml)
    yaml = re.sub(r"\b(GPIO\d+)\b", r'<span data-gpio="\1">\1</span>', yaml)
    yaml = re.sub(
        r"(?m)^.*data-gpio=.*$", r'<span class="gpio-line">\g<0></span>', yaml
    )
    if name in ("ds18b20", "bh1750"):
        before, body = yaml.split("<b>sensor:</b>\n")
        yaml = before + '<b>sensor:</b>\n<span id="sensor-config">' + body + "</span>"
    if name == "scd4x":
        yaml = yaml.replace("30s", '<span id="yaml-interval">30s</span>')
    pads = re.findall(
        r'data-pin="([^"]+)"',
        (SOURCE / "pages/supermini.html").read_text(encoding="utf-8"),
    )
    initial = next(
        i for i, (start, _, _) in enumerate(sensor["wires"]) if start.startswith("GPIO")
    )
    wire_rows = [
        f'<button class="wire" data-wire="{index}" '
        f'data-pad="{pads.index(start.lower()) if start != "External 5V" else ""}" data-purpose="{escape(purpose)}" aria-pressed="{str(index == initial).lower()}">'
        f"<span>{escape(start)}</span><i></i><span>{escape(end)}</span></button>"
        for index, (start, end, purpose) in enumerate(sensor["wires"])
    ]
    notes = "".join(
        f"<div><dt>{escape(label)}</dt><dd>{escape(detail)}</dd></div>"
        for label, detail in sensor["notes"]
    )
    illustration = template(f"drawings/{name}.svg").template
    if set(re.findall(r'data-signal="([^"]+)"', illustration)) != {
        end for _, end, _ in sensor["wires"]
    }:
        raise ValueError(f"Signal labels do not match the {name} drawing")
    return template("pages/sensor.html").substitute(
        illustration=illustration.replace(
            "{{materials}}", template("drawings/materials.inc").template
        ),
        module=escape(sensor["module"]),
        bus=escape(bus),
        anchor=anchor,
        choices=variant_buttons,
        note=escape(note),
        wires="".join(wire_rows[2:] if name == "stepper" else wire_rows),
        power='<div class="external"><strong>Separate 5 V supply</strong> · Share ground with the ESP32. Connect the motor to the driver only.'
        + "".join(wire_rows[:2])
        + "</div>"
        if name == "stepper"
        else "",
        purpose=escape(sensor["wires"][initial][2]),
        controls=controls,
        config_note=escape(sensor["config_note"]),
        yaml=yaml,
        entities="".join(
            f"<span>{escape(entity)}</span>" for entity in sensor["entities"]
        ),
        notes=notes,
        sources=source_links(sensor),
        listing=listing,
        lcsc=lcsc,
        bridge=f'<div class="pullup">{escape(page["bridge"])}</div>'
        if "bridge" in page
        else "",
    )


def build(db, history, output):
    observations = json.loads(history.read_bytes())
    references = [page for page in PAGES.values() if "part" in page]
    guides = {}
    for page in references:
        for code in page["codes"]:
            href = page_path(page)
            if len(page["codes"]) > 1:
                href += f"?part={code}"
            label = page.get("label", page["part"]) + (
                " wiring" if page.get("group") == "sensors" else " guide"
            )
            guides[code] = [href, label]
    codes = dict.fromkeys([*observations, *ADDITIONAL, *guides])
    catalog = read_catalog(db, codes)
    charts = histories(catalog, observations)
    guides = {code: link for code, link in guides.items() if code in catalog["parts"]}
    assets = output / "assets"
    shutil.copytree(SOURCE / "assets", assets, dirs_exist_ok=True)
    for file, var, data in (
        ("catalog", "catalog", catalog),
        *(
            (
                "history-" + p["slug"],
                "partHistory",
                {code: charts[code] for code in p["codes"]},
            )
            for p in references
            if p.get("supply")
        ),
    ):
        payload = json.dumps(
            data, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
        (assets / f"{file}.js").write_text(
            f"window.{var}={payload};\n", encoding="utf-8"
        )
    versions = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:12]
        for p in assets.iterdir()
        if p.is_file()
    }
    values = {k: pretty(catalog[k]) for k in ("date", "pricesDate", "tiersDate")}
    values["total"] = f"{catalog['total']:,}"
    values["guides"] = json.dumps(guides, separators=(",", ":"))
    values["references"] = search_references(catalog)
    for code in codes:
        part = catalog["parts"].get(code, {})
        values[code + ".price"] = (
            f"${part['price']:.4f}" if part.get("price") is not None else "—"
        )
        values[code + ".stock"] = (
            f"{part['stock']:,}" if part.get("stock") is not None else "—"
        )
    chart = template("chart.inc")
    layout = template("layout.html")
    intro = template("component-header.inc")
    header, footer = chrome()
    for name, page in PAGES.items():
        url = page_path(page)
        if name in BOARDS:
            source = board_page(name, page, observations)
        elif name in SENSORS:
            source = sensor_page(name, page)
        else:
            source = (SOURCE / "pages" / (name + ".html")).read_text(encoding="utf-8")
        if "marking" in page:
            source = source.replace(
                "{{transistor}}",
                (SOURCE / "transistor.inc").read_text(encoding="utf-8"),
            )
            for field in ("case", "marking", "drawing_title"):
                source = source.replace("{{" + field + "}}", escape(page[field]))
            source = source.replace(
                "{{mark_size}}", "45" if len(page["marking"]) > 4 else "54"
            )
        if "part" in page:
            detail = page.get("detail", "")
            source = source.replace(
                "{{intro}}",
                intro.substitute(
                    part=escape(page["part"]),
                    detail=escape(" " + detail) if detail else "",
                    lead=page["lead"],
                ),
            )
        if code := page.get("supply"):
            supply = (
                (SOURCE / "supply.inc")
                .read_text(encoding="utf-8")
                .replace(
                    "{{chart}}",
                    chart.substitute(
                        stock="{{PART_CODE.stock}}", price="{{PART_CODE.price}}"
                    ),
                )
                .replace("PART_CODE", code)
            )
            tiers = catalog["parts"].get(code, {}).get("tiers", [])
            breaks = "".join(
                f'<button data-qty="{n}">{n:,}+<i></i>${price:.4f}</button>'
                for n, price in tiers
            )
            source = source.replace("{{supply}}", supply.replace("{{breaks}}", breaks))
        if name == "component":
            source = source.replace("{{variants}}", variant_rows(catalog, values))
        if name == "search":
            source = source.replace("{{chart}}", chart.substitute(stock="—", price="—"))
        content = re.sub(r"{{([\w.]+)}}", lambda m: escape(values[m[1]]), source)
        if len(page.get("codes", [])) > 1:
            first = page["codes"][0]
            model = catalog["parts"].get(first, {}).get("mpn") or first
            content = (
                f'<noscript><p class="variant-fallback">Static view for {escape(model)} ({first}). Enable JavaScript to open a different order code.</p></noscript>'
                + content
            )
        html = layout.substitute(
            title=escape(page["title"]),
            url="https://pcbparts.dev" + url,
            description=escape(page["description"]),
            assets=assets_for(page),
            breadcrumbs=breadcrumbs(name, page, url),
            name=name,
            kind="reference" if "part" in page else "tool",
            header=header.replace(f'href="{url}"', f'href="{url}" aria-current="page"'),
            content=content,
            footer=footer,
        )
        html = re.sub(
            r"/parts/assets/([\w.-]+)",
            lambda m: m[0] if m[1].endswith(".woff2") else f"{m[0]}?v={versions[m[1]]}",
            html,
        )
        target = output / page["slug"] / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding="utf-8")
    print(
        f"Built {len(PAGES)} pages for {catalog['date']} with {values['total']} components in {output}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=ROOT / "data/components.db")
    parser.add_argument(
        "--history", type=Path, default=ROOT / "data/part_observations.json"
    )
    parser.add_argument("--output", type=Path, default=ROOT / "output/site/parts")
    parser.add_argument("--chrome", action="store_true", help="write the shared header and footer into landing/")
    args = parser.parse_args()
    if args.chrome:
        write_chrome()
        print("Wrote the shared header, footer and asset versions into " + ", ".join(LANDING_PAGES) + " and layout.html")
    else:
        build(args.db, args.history, args.output)
