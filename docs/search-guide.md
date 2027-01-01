# Search guide

How `jlc_search` reads a query, filters specs, matches packages, sorts and finds alternatives. [llms.txt](https://pcbparts.dev/llms.txt) lists the arguments, limits and reply fields.

## Queries

A query like `100nF 25V X7R 0402` becomes filters: the capacitance, a voltage rating of at least 25V, the dielectric and the package. Words that aren't values or package names search the part text.

### Values and units

- `u`, `µ` and `μ` all mean micro, and `Ω` is optional: `2.2µF`, `10 kΩ`, `4u7` (4.7uF, or 4.7uH for inductors), `6V3` (6.3V).
- Resistance prefixes keep their case: `10M` and `10Meg` are megaohms, `10m` and `10 milliohm` are milliohms.
- Decimal commas work with one or two decimal digits (`2,2k`, `3,3V`, `4,7uF`, `2,54mm`). Three-digit groups are thousands (`1,000uF`).
- `-3,3V` keeps its sign. Package `1005` is metric for `0402`.
- `220p` means 220pF beside a capacitor word, a dielectric (C0G, X7R and so on) or a voltage, and pins in connector queries or layouts such as `2x20p`. Alone, as in `560p`, it means pins, and `parsed.detected.semantic` says so.
- Comparisons keep their operator: `Iq < 10uA`, `Vf < 0.3V`. A sign before a bare value applies to the part's main rating (`10uF capacitor < 25V` is a voltage rating under 25V).

A value has at most 4 significant digits before a one-letter unit (`1000R`, `4R75`). A longer run such as `9774025151R` is a part number. A part number is searched on its own, so in `9774025151R M2.5 spacer` the `M2.5` is listed in `parsed.detected.not_searched` (`strict=true` keeps every word). Excluding a part number is an error.

### Which spec a value goes to

A value filters the spec that the part type lists:

- `5V relay` is the coil voltage, `3.3V LDO` the exact output, `12V buck converter` an output covering 12V, and `3.3V level shifter` a supply range covering 3.3V.
- `12V to 5V regulator` and `24V input 3.3V output buck` set both sides. `Vin 24V` or `from 24V` sets only the input.
- Under 1mA in an LDO or DC-DC query is the quiescent current (`LDO 3.3V 1uA`). "Low Iq" sets no limit, so give a number.
- `4.2V LiPo charger` requires a charging IC with a 4.2V setpoint. Protection queries don't.
- `6A peak` (motor drivers and other parts that list it) filters `Peak Current >= 6A`. A written comparison wins: `peak current under 6A` filters `< 6A`.
- Ohms on MOSFETs, load switches or inductors are a maximum RDS(on) or DCR. On ferrite beads and common mode filters they are the impedance.
- In a MOSFET query, a voltage beside `logic level`, `GPIO` or `MCU` (up to 5V) or `gate` or `Vgs` (up to 20V) is the gate drive, and parts listing RDS(on) at or below it rank first. `logic level mosfet 30V` still means Vds >= 30V.
- `0.2pF ESD` is a maximum junction capacitance, and `5V ESD diode` a minimum stand-off voltage.
- Memory sizes are minimums: `ESP32-S3 module 16MB flash 8MB PSRAM`, `microcontroller 128KB flash`.

### Fuses

A fuse current is the exact rating and the voltage a minimum. `resettable fuse`, `PPTC`, `PTC fuse`, `polyswitch` and `polyfuse` mean resettable fuses, where the current is the hold current. `at least 2A` or `>=2A` sets a minimum. If no stocked part has the exact rating (and `strict` is off), higher ratings are listed, lowest first, and `relaxed.widened_filters` says so. A plain `fuse` query in a package that holds only resettable fuses, such as 1812, searches those.

### Connectors

- Pin count and pitch filter where the connector type lists them (`JST PH 2 pin` is 2 pins at 2.0mm). A series name (PH, SH, XH) only ranks matching parts first, because many connectors don't list one.
- `qwiic`, `STEMMA QT` and `easyC` mean 4-pin 1.0mm JST SH, and `Grove` 4-pin 2.0mm. Footprint names such as `JST_SH4_RA` work too.
- Female headers take a hole layout such as `2x20`.
- A query has one pitch, so in `pin header 2.54mm 5mm` the 5mm isn't searched. Name what it measures: `insulation height 5mm`, `mating pin length 6mm` or `tail length 3mm`, with `at least`, `under` or a sign to compare.
- `SMA`, `SMB` and `SMC` are coax connectors beside connector words, and diode packages otherwise.

### Other words

- **LED colours:** `green` includes Emerald Green and Yellow Green, `warm white` is one shade, `red green LED` is one part with both, and `bicolor` is any two-colour part.
- **Library and price:** `basic`, `preferred` and `no fee` set the library, and `cheapest` sorts by price. The `library_type` and `sort_by` arguments win over query words.
- **BOM wording:** `USB C` and `USBC` mean Type-C, `red LED 0603 diode` searches LEDs, and `respack` is a resistor network. A CAD footprint name such as `R_0603_1608Metric` is left out if it would empty the search.

## When part of a query can't be used

The reply says what happened:

| Field | Meaning |
|-------|---------|
| `parsed`, `filters_applied` | What was read from the query, and every filter that ran |
| `parsed.adjusted_filters` | Values moved to another spec or left out, package fallbacks, part types outside the category given |
| `relaxed` | Words or parsed filters left out to get results |
| `ignored_filters` | Filters not applied, or on specs few of these parts list |
| `unlisted` | Parts a range filter dropped only because they list no value |

With `subcategory_name` or `spec_filters`, unmatched words aren't left out: the reply is empty and `hint` names them. A subcategory outside the category given is an error.

`strict=true` turns relaxing off. Every word and requirement stays, and an unsupported constraint is an error.

## Spec filters

`spec_filters` takes a list of `{"name", "op", "value"}`:

```json
[{"name": "Vgs(th)", "op": "<", "value": "2V"}, {"name": "Id", "op": ">=", "value": "5A"}]
```

Operators are `=`, `>=`, `<=`, `>` and `<`. Names ignore case. A value without a unit is in the base unit (V, A, ohms, F, H, Hz, W, mm or bytes). `jlc_search_help(subcategory="MOSFETs")` lists every spec a subcategory can filter or sort on, with real values.

| Part type | Short names |
|-----------|-------------|
| MOSFETs | `Vgs(th)`, `Vds`, `Id`, `Rds(on)` |
| Diodes, BJTs | `Vr`, `If`, `Vf`, `Vceo`, `Ic` |
| Regulators | `Vout`, `Iout`, `Iq` (`Quiescent Current`), `Noise` |
| ICs | `Supply Voltage` (also a level shifter's VCCA/VCCB) |
| Passives | `Capacitance`, `Resistance`, `Inductance`, `Voltage`, `Tolerance`, `Power`, `DCR`, `Isat` |
| Crystals, filters | `Frequency`, `Load Capacitance`, `Frequency - Center` |
| RF inductors | `Frequency - Self Resonant`, `Q @ Frequency` |
| ESD/TVS | `Junction Capacitance`, `Reverse Stand-Off Voltage (Vrwm)` |
| Others | `Isolation Voltage`, `Operating Temperature` (°C) |

- **Ranges** such as a "2.7V~5.5V" supply: `=` includes the value, `>=` reaches it, `<=` goes down to it. So for temperature, `<= -40` is rated down to -40°C and `>= 85` up to 85°C. In a query, `-40°C` means rated down to it and `105C` up to it.
- **Range ratings** use the upper end for maxima (`4.5V~37V` is 37V) and the largest deviation for tolerances (`-20%~+80%` is 80%).
- **Dual-rail** `±12V` outputs match only a `±12V` filter. A negative `Vout` compares signed outputs.
- **Several listed values** (a multi-band filter): one must pass, and a `>=` and `<=` pair must hold for the same one.
- **Frequency:** `=` allows 5% on `Frequency` but 1% on `Frequency - Center`. Use `>=` and `<=` for a band. `Impedance @ Frequency` with `@` compares at that frequency.
- **Counts and pitch:** `6`, `6P` and `6Pin` match alike, as do `2.54` and `2.54mm`.
- **Several `=` on one spec** match any of the values, except `Supply Voltage` and `Vin`, where a part must cover them all.
- **LDO noise** is in Vrms. "0.003%Vout" is converted at a fixed part's output voltage. Adjustable parts' percentages, peak-to-peak and nV/√Hz figures count as unlisted.
- **Dropout at a load:** `{"name": "Dropout", "op": "<=", "value": "0.3V@500mA"}` uses each LDO's figure at or above 500mA, or scales up a lower-current figure, and shows it in `dropout_at_load`.
- **Battery holders:** "battery holder" searches every subcategory that files them. AA, AAA, C, D and coin or button cell become a `Battery Size` filter. Other sizes, such as 18650, are search words.

## Part types

Hundreds of plain names map to JLCPCB subcategories, among them:

| Category | Names |
|----------|-------|
| Capacitors | `mlcc`, `electrolytic`, `tantalum`, `polymer capacitor` |
| Resistors, inductors | `resistor`, `current sense resistor`, `resistor network`, `inductor`, `ferrite bead` |
| Diodes, protection | `diode`, `schottky`, `zener`, `tvs`, `esd diode`, `varistor`, `gas discharge tube` |
| Semiconductors, power | `mosfet`, `nmos`, `pmos`, `ldo`, `buck`, `boost`, `dc-dc`, `gate driver`, `motor driver`, `efuse` |
| Timing, filters | `crystal`, `oscillator`, `tcxo`, `saw filter`, `ceramic filter` |
| Connectors | `usb-c`, `pin header`, `jst`, `terminal block`, `qwiic`, `3.5mm jack` |
| LEDs, modules | `led`, `rgb led`, `ws2812`, `neopixel`, `4g module`, `nb-iot module` |
| Other | `mcu`, `relay`, `level shifter`, `can transceiver`, `usb pd`, `fuel gauge`, `shield can` |

- `inductor`, `relay`, `diode` and `motor driver` each search several subcategories.
- A value alone (`470uF 25V`) searches ceramic chip capacitors first, then the other kinds.
- `X2 capacitor 275VAC 100nF` searches safety capacitors by class and AC voltage.
- `varistor 14mm 275VAC` filters disc size, and AC rating or varistor voltage.
- JLCPCB's catalog has no supercapacitors; use Mouser or DigiKey.

## Packages

- A package includes its other spellings: `SOT-23` includes `SOT-23-3` and `SOT-23-3L`, and `0603` includes metric `1608`.
- A bare family covers every body size and maker spelling: `QFN-32` matches VQFN, WQFN and UQFN, `TQFP-44` matches LQFP, and `SOIC-8` matches SOP-8 and SO-8.
- A full package such as `QFN-24-EP(4x4)` keeps its body size and exposed pad. If no catalog package has that body, the family is matched and `parsed.adjusted_filters` says so (not with `strict=true`).
- `packages=["0402", "0603"]`, or `in 0402 or 0603` in the query, matches either.

## Sorting, paging and facets

- `sort_by` is `stock` (default, most first), `price` (cheapest first) or `spec`, and `sort_order` changes the direction. Basic and preferred parts and part-number matches still come first, except that a spec sort goes ahead of the library tier.
- To sort by a spec, give `sort_spec`: `jlc_search(query="n-channel mosfet SOT-23", sort_spec="RDS(on)@4.5V")`. Query words work too: `lowest Iq`, `highest Isat`, `smallest DCR`, `most flash`.
- RDS(on), dropout and Vf are listed at different test conditions. Name one (`Dropout@500mA`, `Vf@1A`) or let the search's filters give it; otherwise `sort.note` says the figures were compared as listed.
- Parts that don't list the spec come last. Catalog figures can be mistyped or measured differently (Isat, multi-diode current), so check datasheets.
- `limit` is 20 by default, up to 100, and `offset` pages. `counts_complete=false` means the counts are partial.
- `facets=true` adds manufacturer, package and library-type counts over all matches. They are exact only when `complete=true`.

## Alternatives

`jlc_find_alternatives(lcsc=...)` takes an LCSC code. For a manufacturer part number, call `jlc_get_part(mpn=...)` first.

For 120+ subcategories with compatibility rules:

1. The primary value and required specs must match, including physical and functional identity such as connector series and contacts, transistor polarity, or a module's chip. ESP32 modules need at least the original's flash and PSRAM.
2. Ratings are the same or better, at the same test condition where one is listed. An unreadable rating goes in `specs_unparseable` for you to check.
3. Candidates missing a required match, or with ratings that can't be compared (inductor Isat, DCR and thermal current, multi-diode current), are listed in `unverified_alternatives`.
4. Regulators must cover the original's input and output ranges. A single input rating proves only the maximum. Pinout and external parts always need checking.
5. Basic and preferred parts rank first, then passives and crystals in the original's package. `same_package=true` keeps only that package. Each list holds 10 parts by default, up to 50.

Other part types get `similar_parts` for manual comparison. RF parts are ordered by how much of the original's band each covers (`frequency_coverage`). The rest list the original's package and family first (`likely_drop_in`).

A passing check means the listings are compatible, not that the part drops in: compare datasheets, pinouts and `package_warning`.

- Makers' footprints for one connector series often differ. For a board already made, `land_compatible=true` compares EasyEDA footprints and lists parts that fit as drawn first.
- `board_quantity` and `placements_per_board` turn `comparison.savings` into an order total. It assumes a rounded $3 Economic loading fee per extended type and isn't a quote.

## Empty searches and data age

- `why_empty` suggests library, package or stock changes that would give results. It doesn't prove a part is suitable.
- Search reads a daily snapshot. `jlc_get_part(mpn=...)` finding nothing doesn't mean JLCPCB lacks the part: its `next_call` is a live check.
