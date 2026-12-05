# PCB Parts

PCB Parts helps you pick electronic components while you design a circuit board. It finds parts and checks their stock, prices and lifecycle at JLCPCB, Mouser and DigiKey, and adds design data to help choose and wire them.

No account, API key or sign-in. Every tool is read-only.

## What it can do

- Search over 650,000 in-stock JLCPCB parts with parametric filters (value, package, voltage rating, current), from a catalog refreshed daily.
- Check a bill of materials of up to 50 parts at once: stock, quantity price breaks and JLCPCB assembly library type.
- Show one part's specifications, datasheet link, pinout and footprint availability, with a live JLCPCB stock check on request.
- Find alternative parts with the same function and package.
- Look up parts at Mouser and DigiKey for stock and prices, and report lifecycle status (active, not recommended for new designs, last time buy, obsolete).
- Recommend sensors by what they measure, their interface (I2C, SPI, UART) and the platforms with driver support (Arduino, ESPHome, MicroPython, Zephyr).
- Search over 470 open-source reference boards by the chips they use, and show how a real board wires a chip: decoupling, crystals, pull-ups and power.
- Give PCB design rules with cited sources for USB, power supplies, protection, interfaces and RF layout.
- Fetch KiCad symbol and footprint files for a part.

## Example prompts

- Find JLCPCB basic-library 10uF 0805 capacitors rated 16V or more.
- Check stock and prices for this BOM: C2040, C6186, C7593.
- Find alternatives to the AMS1117-3.3 (C6186) in SOT-223.
- Recommend an I2C CO2 sensor with ESPHome support.
- How should I route D+/D- and place ESD protection for a USB-C connector?

## Limits

JLCPCB stock and prices come from a daily snapshot unless you ask for a live check. Mouser and DigiKey lookups share daily limits across all users and can be unavailable until the limits reset. Design rules and reference boards are guidance: check a part's datasheet before ordering.

PCB Parts is an independent project, not affiliated with or endorsed by JLCPCB, Mouser, DigiKey or the other sources it uses.

## Links

- Website: https://pcbparts.dev
- Full tool reference: https://pcbparts.dev/llms.txt
- Source and issues: https://github.com/Averyy/pcbparts-mcp
- Privacy: https://pcbparts.dev/privacy.html
- Terms: https://pcbparts.dev/terms.html
