# PCB Parts MCP: branding and style guide

## Brand

- **Name:** PCB Parts MCP. Short name: PCB Parts.
- **Domain:** pcbparts.dev. **MCP server name:** `pcbparts`.
- **Tagline:** Electronic component search for AI coding tools.
- An independent tool for hardware engineers, makers and hobbyists, not affiliated with JLCPCB, Mouser or DigiKey.

## Design philosophy

The aesthetic is **"you're looking at a PCB."**

- **Authentic, not decorative:** visual elements reference real PCB features (traces, vias, pads, silkscreen, copper pour), not generic tech ornament.
- **Engineering nerdy:** designators, monospaced text and mounting holes. The audience knows what these are.
- **A board under magnification:** give the photographed parts space to move. Use deep solder mask or warm silkscreen as the ground, then bring the eye to one detail in copper.
- **Functional first:** decoration never compromises readability or usability.

## Color palette and themes

[chrome.css](../landing/home/chrome.css) owns the palette. Each `light-dark()` pair follows the active CSS `color-scheme`.

- Light mode is a warm pale sage.
- In dark mode the homepage is solder-mask green through the usage figures, and graphite everywhere else. The `--pcb-hero-*` tokens hold that green, and match the shared values in light mode.
- Keep the photographic sprites and brass details in both schemes.

The usage dashboard has its own dark-only palette in [style.css](../dashboard/src/pcbparts_dashboard/static/style.css).

| Token | Light | Dark | Use |
|---|---|---|---|
| `--pcb-bg` | `#eff3e9` | `#141716` | Page, sticky bar, menu and browser bar |
| `--pcb-surface` | `#f9fbf3` | `#202422` | Legal articles, menus and Connect dialog |
| `--pcb-board` | `#e7eddf` | `#191d1b` | Tools section and the board's midtones |
| `--pcb-glow` | `#fbfdf5` | `#282e2b` | Light on the setup section and guides |
| `--pcb-inset` | `#fdfff9` | `#0e1110` | Command wells |
| `--pcb-rail` | `#c4d8c7` | `#00110dc2` | Channel under the moving parts |
| `--pcb-rail-glint` | `#fffffbb3` | `#ffffff00` | Reflected light on the bevel and channel |
| `--pcb-rail-edge` | `#234c3659` | `#00000000` | Recessed edges of the light channel |
| `--pcb-ink` | `#0c2c20` | `#f2f0e6` | Headings, wordmark, main text, part numbers |
| `--pcb-text` | `#28483a` | `#d5d8d4` | Body copy and descriptions |
| `--pcb-muted` | `#465f51` | `#b1b8b3` | Secondary labels, hints, dates, credits |
| `--pcb-green` | `#0d6440` | `#a1dfb1` | Stock, tool names, links, successful actions |
| `--pcb-code` | `#155632` | `#c5e6cc` | Commands, configuration, server URLs |
| `--pcb-copper` | `#a94703` | `#e8a94f` | Links, part codes, fine outlines, focus rings |
| `--pcb-copper-fill` | `#bf5505` | `#e8a94f` | Primary action fills and display lettering |
| `--pcb-copper-bright` | `#ce6509` | `#e8a94f` | Highlights on large display type only |
| `--pcb-copper-hover` | `#a24102` | `#ffca7c` | Hovered copper actions, moving dial contact |
| `--pcb-on-copper` | `#ffffff` | `#102415` | Text and icons on copper actions |
| `--pcb-tint` | `#f4e5d2` | `#352d1b` | Pinned state and legal summaries |
| `--pcb-wash` | `#dcead9` | `#2a322e` | Copy prompts and selected guides |
| `--pcb-line` | `#557564` | `#808c85` | Input outlines and controls |
| `--pcb-rule` | `#173a2c33` | `#c9d4ce37` | Dividers and internal borders |
| `--pcb-grid` | `#163c2610` | `#a3b3a911` | Background grid and technical drawings |
| `--pcb-shadow` | `#213c2621` | `#0006` | Cast shadows and channel shading |
| `--pcb-hero-bg` | `#eff3e9` | `#0b1a12` | Outer edge of hero and stats |
| `--pcb-hero-surface` | `#f9fbf3` | `#10281c` | Search input and dial contact |
| `--pcb-hero-board` | `#e7eddf` | `#0c2118` | Hero midtones |
| `--pcb-hero-glow` | `#fbfdf5` | `#113725` | Light behind the headline |
| `--pcb-hero-inset` | `#fdfff9` | `#05150e` | Install command and search results |
| `--pcb-hero-text` | `#28483a` | `#c9dacf` | Strapline, package names, usage labels |
| `--pcb-hero-muted` | `#465f51` | `#abc2b2` | Flags, catalog label and dates |
| `--pcb-hero-green` | `#0d6440` | `#9aefac` | Stock, match count, usage accents |
| `--pcb-hero-code` | `#155632` | `#b6f6bd` | Install command and search button text |
| `--pcb-hero-wash` | `#dcead9` | `#1a3d2b` | Search button and component socket |
| `--pcb-hero-line` | `#557564` | `#72987f` | Dial marks, command and search outlines |
| `--pcb-hero-rule` | `#173a2c33` | `#bacfb637` | Demo and usage dividers |
| `--pcb-hero-grid` | `#163c2610` | `#87cda411` | Grid behind the components |

Filled actions use `--copper-finish`, a gradient from `--pcb-copper-fill` through `--pcb-copper` and back, with `--pcb-on-copper` text. In dark mode it resolves to solid copper.

### Theme selection

- The system preference applies without JavaScript and follows live changes until the visitor picks a theme: the sun or moon in the desktop header, or the **Dark mode** switch in the mobile menu.
- The choice is stored as `light` or `dark` in `localStorage` under `pcbparts-theme`, and set as `data-scheme` on the root. `body[data-theme="conveyor"]` belongs to the component arc, not the colour theme.
- Keep the two `theme-color` tags in sync with `--pcb-bg`, together with the script ahead of the stylesheets that restores the choice before paint (`landing/index.html`, `design.html`, `privacy.html`, `terms.html` and `catalog_site/layout.html`). [chrome.js](../landing/home/chrome.js) keeps the switch and Safari bar in sync.
- Mirror palette edits in the `@supports not` block for browsers without `light-dark()`.

## Typography

| Role | Font | Weight |
|---|---|---|
| Display headings (hero, Tools, setup), usage figures | Space Mono | 700 |
| Numbered headings within Tools | Manrope | 650 |
| Body text | IBM Plex Sans | 400, 500, 600 |
| Code, config examples, tool names | JetBrains Mono | 400, 500 |
| Search demo | JetBrains Mono | 400, 500, 600 |
| Navigation and tabs (sentence case) | IBM Plex Sans | 500, 600 |
| Wordmark and main mobile destinations | Space Mono | 700 |

Never use Inter, Roboto, Arial, system fonts or any generic sans-serif for display.

## PCB visual elements

The background artwork is [traces.svg](../landing/home/assets/traces.svg). Match it when adding to it.

| Element | Spec |
|---|---|
| Signal traces | `#1B4D35`, 1.8px, 45° chamfer turns (never 90°), opacity 0.38 |
| Power traces | `#1B4D35`, 4-6px, may run horizontally, opacity 0.22 |
| Differential pairs | Two traces 8px apart, 1.5px, opacity 0.3 |
| Vias | `#CD7F32` ring, r=5, 1.5px, opacity 0.2; drill hole r=2 in the background colour |
| Stitching vias | r=3.5, opacity 0.1, in rows along edges and power rails |
| QFP pads | 8x3 or 3x8px copper rectangles around the IC outline |
| 0805 pads | Pairs of 5x8px copper rectangles |
| Through-hole pads | Copper circles, r=4 |
| Pad fill | `#CD7F32`, opacity 0.1 |
| Silkscreen outlines | `#E8E4D9`, opacity 0.055, with pin 1 dots and IC notches |
| Designators and values | `U1`, `R1`, `10K`, `4K7`, `100n`; Space Mono 5-7px, opacity 0.04 |
| Mounting holes | Ring r=12, 2px, opacity 0.12; dark centre r=6 |
| Fiducials | Circles r=6 and r=2 at top and bottom centre |
| Board edge | 1.5px copper outline, opacity 0.08 |
| Test points | r=7 copper ring |

## UI components

### Navigation

- Every page uses [header.inc](../catalog_site/header.inc), [chrome.css](../landing/home/chrome.css) and [chrome.js](../landing/home/chrome.js).
- The sticky bar is 72px high, with a 46px chip and 20px wordmark, and goes solid after 4px of scroll. The sun or moon sits between the wordmark and the links.
- Guides opens a panel up to 1010px wide: three columns, 40px component drawings, short descriptions. [pages.toml](../catalog_site/pages.toml) supplies the groups and links.
- At 1080px, Tools and GitHub leave the top bar. At 860px the bar is 62px and a Menu button opens a full page of destinations, with expandable guide groups and then the theme switch. Part search stays beside Connect above 530px.
- Choosing a link or leaving the menu closes it. Escape returns focus to the trigger. Phone controls are at least 44px, with visible keyboard focus.
- The copper **Connect to MCP** action opens a dialog on the homepage and links to `/#setup` elsewhere. At 530px and below its face matches the 34px chip, with a 44px touch target.
- Above 620px the dialog shows all four labelled commands and URLs, each with Copy. At 620px and below the visitor picks one at a time.

### Hero and install command

- Above 620px, keep the compact command and component arc together. **Other setups** sits beside the command above 1040px. From 621 to 1040px, **Other setups** and **Tools** sit below it. The demo shows the stock and price dates and four example searches.
- At 620px and below, give headline, strapline, command, arc and search room. Hide both links, the dates and suggestions. Keep Copy at least 44px tall, and flags and URL intact across line breaks.
- The demo's status dot is 7px, glowing green, and copper while a search loads.

### Setup section

- Leave the central reading column clear.
- Above 620px the sprites move in the outer margins, two columns a side above 1240px. At 620px and below they travel in two rows above the heading.
- Keep the stepped `linear(0, .25, .5, .75, 1)` timing on the tracks, and the same easing (`steady`) on the arc, so Safari keeps animating during scroll.
- Respect reduced motion.

### Code blocks and client tabs

- JetBrains Mono in `--pcb-code` on `--pcb-inset`. A copper underline marks the active tab.
- At 620px and below the six tabs stay on one line and scrolling snaps to a tab. Fades and chevrons mark hidden tabs; chevrons scroll without changing the selection.
- Left and Right wrap; Home and End jump to the ends. All instructions stay visible without JavaScript.

### Footer

- Every page uses [footer.inc](../catalog_site/footer.inc) and [chrome.css](../landing/home/chrome.css): brand and credit on the left, the two link groups on the right.
- At a footer width of 760px or less the links sit under the brand. At 520px or less they form three columns. At 620px and below both rows are centred.
- Keep the 15 gold contacts centred and flush with the bottom edge.

## Spacing and shape

- Header and footer: `min(90%, 1260px)`. Tools and setup sections: `min(90%, 1170px)`. Search demo: 900px at most.
- Buttons, tabs and code wells have corners of 8px or less. Only large panels are rounder: the demo terminal and guide menu (13px), the dialog (18px).

## Iconography

Icons are inline line SVGs with a 1.8px stroke and round caps and joins. New art should draw on schematic symbols (resistor zigzag, capacitor plates, IC rectangle), PCB features (traces, vias, pads) or tool metaphors (a magnifying glass made of traces).

## Tone of voice

- Technical and direct, not marketing.
- Assume the reader knows what a QFP-48 is.
- Concise: monospaced type rewards brevity.
- Light engineering humour is welcome ("MADE WITH ELECTRONS").

## Files

- **Social image:** `landing/pcbparts-og.jpg`, 2400x1260 JPEG at quality 90, the homepage hero captured by `scripts/og_image.cjs` (Node with Playwright) from `scripts/preview_site.py`.
- Pages link it as `pcbparts-og.jpg?v=N`. After regenerating it, raise `N` in the four `landing/*.html` pages and `catalog_site/layout.html`.
- Asset names are lowercase and hyphenated.

## Don'ts

- No glass or frosted effects on content (the dialog backdrop's blur is the one exception).
- No gradient orbs or soft blobs: PCBs are geometric.
- No blue: the palette is green, copper and warm white.
- No decoration that doesn't map to a real PCB feature.
