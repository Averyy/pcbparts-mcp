# PCB Parts MCP — Branding & Style Guide

## Brand Identity

**Name:** PCB Parts MCP
**Short name:** PCB Parts
**Domain:** pcbparts.dev
**MCP server name:** `pcbparts`
**Tagline:** Electronic component search for AI coding tools

We are an independent tool for hardware engineers, makers, and hobbyists. Not affiliated with JLCPCB, Mouser, DigiKey, or SamacSys — we provide a unified search layer on top of publicly available parts data.

## Design Philosophy

The aesthetic is **"you're looking at a PCB."** Every visual decision should reinforce the feeling that the interface IS a circuit board. This isn't a tech startup landing page with a green color scheme — it's a living, navigable PCB layout.

**Principles:**
- **Authentic, not decorative** — Visual elements reference real PCB features (traces, vias, pads, silkscreen, copper pour) rather than generic tech ornamentation
- **Engineering nerdy** — Lean into the technical. Component designators, zone labels, monospaced text, mounting holes. The audience knows what these things are and will appreciate the detail
- **A board under magnification** — Give the photographed parts space to move. Use deep solder mask or warm silkscreen as the ground, then bring the eye to a single detail in copper.
- **Functional first** — Every decorative element serves the theme but never compromises readability or usability

## Color palette and themes

[chrome.css](../landing/home/chrome.css) owns the palette. Each `light-dark()` pair follows the active CSS `color-scheme`. Use a warm pale sage in light mode. In dark mode, the homepage uses solder-mask green through the usage figures. The Tools grid starts the graphite background used by the rest of the page, menus, dialogs and catalog. The `--pcb-hero-*` tokens keep that green independent of the shared palette. In light mode they match the corresponding shared values. Keep the photographic sprites and brass details in both schemes.

| Token | Light | Dark | Use |
|---|---|---|---|
| `--pcb-bg` | `#eff3e9` | `#141716` | Page, sticky bar, menu and browser bar |
| `--pcb-surface` | `#f9fbf3` | `#202422` | Legal articles, menus and Connect dialog |
| `--pcb-board` | `#e7eddf` | `#191d1b` | Tools section and the midtones of the board |
| `--pcb-glow` | `#fbfdf5` | `#282e2b` | Light on the setup section and guides |
| `--pcb-inset` | `#fdfff9` | `#0e1110` | Command wells |
| `--pcb-rail` | `#c4d8c7` | `#00110dc2` | Channel under the moving parts |
| `--pcb-rail-glint` | `#fffffbb3` | `#ffffff00` | Reflected light on the bevel and across the channel |
| `--pcb-rail-edge` | `#234c3659` | `#00000000` | Recessed edges of the light channel |
| `--pcb-ink` | `#0c2c20` | `#f2f0e6` | Headings, wordmark, main text and primary part numbers |
| `--pcb-text` | `#28483a` | `#d5d8d4` | Body copy and descriptions |
| `--pcb-muted` | `#465f51` | `#b1b8b3` | Secondary labels, hints, dates and credits |
| `--pcb-green` | `#0d6440` | `#a1dfb1` | Stock, tool names, links and successful actions |
| `--pcb-code` | `#155632` | `#c5e6cc` | Commands, configuration and server URLs |
| `--pcb-copper` | `#a94703` | `#e8a94f` | Links, part codes, fine outlines and focus rings |
| `--pcb-copper-fill` | `#bf5505` | `#e8a94f` | Primary action fills and display lettering |
| `--pcb-copper-bright` | `#ce6509` | `#e8a94f` | Highlights on large display type only |
| `--pcb-copper-hover` | `#a24102` | `#ffca7c` | Hovered copper actions and moving dial contact |
| `--pcb-on-copper` | `#ffffff` | `#102415` | Text and icons on copper actions |
| `--pcb-tint` | `#f4e5d2` | `#352d1b` | Pinned state and legal summaries |
| `--pcb-wash` | `#dcead9` | `#2a322e` | Copy prompts and selected guides |
| `--pcb-line` | `#557564` | `#808c85` | Input outlines and controls |
| `--pcb-rule` | `#173a2c33` | `#c9d4ce37` | Dividers and internal borders |
| `--pcb-grid` | `#163c2610` | `#a3b3a911` | Background grid and technical drawings |
| `--pcb-shadow` | `#213c2621` | `#0006` | Cast shadows and channel shading |
| `--pcb-hero-bg` | `#eff3e9` | `#0b1a12` | Outer edge of the hero and stats |
| `--pcb-hero-surface` | `#f9fbf3` | `#10281c` | Search input and dial contact |
| `--pcb-hero-board` | `#e7eddf` | `#0c2118` | Midtones of the hero |
| `--pcb-hero-glow` | `#fbfdf5` | `#113725` | Light behind the headline |
| `--pcb-hero-inset` | `#fdfff9` | `#05150e` | Install command and search results |
| `--pcb-hero-text` | `#28483a` | `#c9dacf` | Strapline, package names and usage labels |
| `--pcb-hero-muted` | `#465f51` | `#abc2b2` | Flags, catalog label and dates |
| `--pcb-hero-green` | `#0d6440` | `#9aefac` | Stock, match count and usage accents |
| `--pcb-hero-code` | `#155632` | `#b6f6bd` | Install command and search button text |
| `--pcb-hero-wash` | `#dcead9` | `#1a3d2b` | Search button and component socket |
| `--pcb-hero-line` | `#557564` | `#72987f` | Dial marks, command border and search outlines |
| `--pcb-hero-rule` | `#173a2c33` | `#bacfb637` | Demo and usage dividers |
| `--pcb-hero-grid` | `#163c2610` | `#87cda411` | Grid behind the components |

For filled actions, `--copper-finish` grades from `--pcb-copper-fill` to `--pcb-copper` and back. Pair it with `--pcb-on-copper`. Reserve the brighter gradient for the hero and setup headings. These gradients resolve to the original solid copper in dark mode.

### Theme selection

The system preference applies without JavaScript and follows live changes until a visitor chooses a theme. Use the sun or moon in the desktop header or the **Dark mode** switch inside the mobile menu. The choice is stored as `light` or `dark` in `localStorage` under `pcbparts-theme`. The root element uses `data-scheme`. Leave `body[data-theme="conveyor"]` for the component arc.

Keep the two media-qualified `theme-color` tags in sync with `--pcb-bg` and the small script ahead of the stylesheets in `landing/index.html`, `landing/privacy.html`, `landing/terms.html` and `catalog_site/layout.html`. The script restores the choice before paint. [chrome.js](../landing/home/chrome.js) keeps the switch and Safari bar in sync.

For browsers without `light-dark()`, mirror palette edits in the plain-color `@supports not` block. Its dark base applies unless the visitor explicitly selects light or the system prefers light and there is no stored choice.

## Typography

| Role | Font | Weight | Style |
|---|---|---|---|
| **Display headings** | Space Mono | 700 | Hero, Tools and setup titles. |
| **Tool steps** | Manrope | 650 | Numbered headings within Tools at all widths. |
| **Body text** | IBM Plex Sans | 400, 500, 600 | Industrial, clean, readable. Has IBM engineering heritage. |
| **Code blocks** | JetBrains Mono | 400, 500 | Code snippets, config examples, tool names. |
| **Search demo** | JetBrains Mono | 400, 500, 600 | Queries, package names, stock and prices. |
| **Navigation and tabs** | IBM Plex Sans | 500, 600 | Sentence case. Use Space Mono for the wordmark and primary mobile destinations. |

**Never use:** Inter, Roboto, Arial, system fonts, or any generic sans-serif for display purposes.

## PCB Visual Elements

These are the building blocks of the visual language. Each maps to a real PCB feature:

### Traces
- Signal traces: `#1B4D35`, 1.8px stroke, 45° chamfer turns (never 90°)
- Power traces: `#1B4D35`, 4-6px stroke, can be horizontal runs
- Differential pairs: Two parallel traces 8px apart
- Bus routing: 4+ parallel traces with 45° fanout at endpoints
- Opacity: 0.3–0.4 for signal, 0.2 for power

### Vias
- Annular ring: Copper stroke (`#CD7F32`), 1.5px, r=5, opacity 0.2
- Fill drill holes with the surrounding background, using `--pcb-bg` or `--pcb-hero-bg` and a radius of 2.
- Via stitching: Smaller (r=3.5), lower opacity (0.1), in rows along edges and power rails

### Component Footprints
- **QFP pads**: Small copper rectangles (8×3px or 3×8px) around IC outline
- **0805/0603 pads**: Pairs of copper rectangles (5×8px), scattered across board
- **Through-hole pads**: Copper circles (r=4) with dark drill holes
- **Decoupling caps**: Small pad pairs placed near IC corners
- Pad fill: `#CD7F32` at opacity 0.1

### Silkscreen Outlines
- Component body outlines in `#E8E4D9` at opacity 0.055
- Pin 1 dot: Small circle inside IC corner
- IC notch: Small arc at top of DIP/SOIC packages
- Include QFP, SOIC, SOT-23, QFN, 0805, DIP, connectors, crystals, electrolytic caps

### Component Designators
- Labels like U1, U2, R1, R2, C1, Q1, J1, Y1 near their footprints
- Component values: 10K, 4K7, 100n
- Space Mono, 5-7px, opacity 0.04
- Also used on bento cards via `data-ref` attribute

### Board Features
- **Mounting holes**: Copper annular ring (r=18 outer stroke, r=10 inner stroke) with dark filled center (`#040a06`, opacity 0.9) for drilled-out look
- **Fiducial markers**: Concentric copper circles (r=6 and r=2) at top/bottom center
- **Board edge**: Copper outline (1.5px, opacity 0.08) around full board
- **Test points**: Exposed copper circles (r=7 ring, r=3 fill) at strategic points
- **Zone labels**: "ZONE: GND" in copper, uppercase Space Mono, opacity 0.15

### Setup section

Leave the central reading column clear. Above 620px the sprites move in the outer margins, with two columns on each side above 1240px. At 620px and below they travel in two horizontal rows above the heading. Keep the point-based `linear(0, .25, .5, .75, 1)` timing for the tracks and the equivalent `steady` arc easing so Safari continues to animate during scrolling. Respect reduced motion.

## UI Components

### Navigation

- Every page uses [header.inc](../catalog_site/header.inc), [chrome.css](../landing/home/chrome.css) and [chrome.js](../landing/home/chrome.js). The sticky bar occupies `min(90%, 1260px)`, with a 46px chip and 20px Space Mono wordmark. It is 72px high and goes solid after 4px of scroll. The sun or moon sits between the wordmark and the navigation.
- Guides opens a floating panel up to 1010px wide with three columns, 40px component drawings and short descriptions. [pages.toml](../catalog_site/pages.toml) supplies the guide groups and links. Tools and GitHub leave the top bar at 1080px.
- At 860px the bar becomes 62px high. The rightmost Menu button opens a full page of destinations below the bar. Numbered guide groups expand individually. The theme switch follows them. Part search remains beside Connect above 530px.
- Choosing a link or leaving the menu closes it. Escape returns focus to the trigger. Keep phone controls at least 44px and show outlines for keyboard focus.
- The copper **Connect to MCP** action opens a dialog on the homepage. At 530px and below the outlined face matches the 34px chip and retains a 44px touch target. Above 620px the dialog shows all four labeled commands and URLs with individual Copy buttons. At 620px and below the visitor chooses one method at a time. Elsewhere the action links to `/#setup`. Escape restores focus to Connect.

### Status Badge (LED)
- Round LED indicator with copper pad ring (`box-shadow`)
- Pulsing green glow when online
- Space Mono uppercase text

### Install command

Above 620px, keep the compact command and component arc together. Show **Other setups** beside the command above 1040px. From 621px through 1040px show both **Other setups** and **Tools** below it. The demo includes the stock and price dates and four example searches.

At 620px and below, give the headline, strapline, command, arc and search room to breathe. Hide both setup links, the dates and suggestions. Keep the Copy button at least 44px tall and keep flags and the URL intact across line breaks.

### Terminal Animation (CRT)
- VT323 font — retro CRT phosphor look
- Scanline overlay (repeating-linear-gradient, 3px period)
- CRT vignette (radial-gradient darkening edges)
- Green phosphor glow on all text
- Result lines use mixed colors: copper for LCSC codes, silkscreen white for MPNs, copper-bright for prices, dim green for stock
- **CRT power-on flicker**: `crt-on` keyframe animation with brightness flash + opacity flicker on load
- **CRT glitch clear**: `.crt-glitch` class adds `hue-rotate`, `skewX`, and position jitter for 120ms. Triggered at the end of each terminal animation cycle to "clear" the screen
- **Typewriter command**: The `$ claude "..."` command types character-by-character with random jitter (18–46 ms per character)
- **Search pause**: 900ms pause after "Searching for PCB components..." appears to simulate thinking
- **Letter spacing**: `0.06em` on tablet+ for wider terminal text (mobile keeps default)
- Terminal header title: "serial monitor" — references real embedded dev tooling

### Code blocks and client tabs

Use JetBrains Mono in `--pcb-code` on `--pcb-inset`. A copper underline marks the active tab. At 620px and below, the five tabs stay on one line and horizontal scrolling snaps to a tab. Fades and tappable chevrons appear at edges with more tabs. The chevrons scroll without changing the selected client. Left and Right wrap, and Home and End move to the first and last client. All instructions remain visible without JavaScript.

### Bento Cards
- Background: `--pcb-card`
- Border: `--pcb-trace` (1px), sharp radius (4px, like IC packages)
- Component designator label in top-right (`data-ref` attribute)
- Copper solder pads at all four corners (via `::before` box-shadow trick)
- Hover: copper border glow, pads brighten, slight lift — **transition 0.15s** (fast, no perceived delay)
- Tool name codes: copper-bright on dark background with copper border
- **Emoji icons**: Default `saturate(0.3) sepia(0.6) hue-rotate(50deg) brightness(0.8)` filter for muted green/yellow tint. On card hover, animates to full color with 0.4s transition. No transform on hover (prevents shift)

### Schematic Symbol Dividers
- SVG inline dividers placed between sections
- **Resistor zigzag**: Horizontal copper lines flanking a classic resistor zigzag polyline, labeled "R∞"
- **Capacitor plates**: Two parallel vertical lines (capacitor symbol) connecting horizontal copper lines, labeled "100n"
- Stroke: `var(--copper)`, opacity 0.2–0.25
- Labels: Space Mono, 5px, copper, opacity 0.15
- Fade in via Intersection Observer (0.3s delay after section reveal)

### Animated Signal Flow
- 5 selected SVG trace paths in the background have `.trace-signal` class
- `stroke-dasharray: 12 280` creates a short moving dot along the path
- Animated with `stroke-dashoffset` over 4.5–7s at varying delays
- Copper-bright stroke, opacity 0.5, `will-change: stroke-dashoffset` (no `drop-shadow` filter for performance)

### Glowing Via Pulses
- 7 via circles with `.via-glow` class at key routing intersections
- `via-flash` animation: opacity-only (0.15 → 0.8 → 0.3) at ~90% of cycle. No `drop-shadow` filter for performance. `will-change: opacity`.
- Default state: dim (opacity 0.15), copper-bright fill
- Flash simulates signal arrival at a junction point
- Staggered durations (4.5–7s) and delays so flashes are asynchronous

### Section Reveal Animation
- All `<section>` elements start with `opacity: 0; transform: translateY(20px)`
- Intersection Observer adds `.revealed` class at 15% threshold
- Smooth 0.6s ease-out transition on opacity and transform
- Hero section is exempt (always visible)

### Chromatic Aberration (Headings)
- Section headings have `data-text` attribute duplicating their text content
- `::before` and `::after` pseudo-elements render red (#ff4444) and cyan (#44ffff) shifted copies
- Triggered on `:hover` with `clip-path: inset()` to show only partial offset
- 0.25s `steps(2)` animation with 2px translate offset
- Subtle, brief — simulates CRT color misalignment

### Footer

Every page uses [footer.inc](../catalog_site/footer.inc) and [chrome.css](../landing/home/chrome.css). Align the brand and credit on the left and the two link groups on the right. At a footer width of 760px or less, the links sit under the brand. At 520px or less they form three columns. On phones up to 620px wide, center both rows and use a three-column link grid. Keep the 15 gold contacts centered and flush with the bottom edge.

## Spacing & Layout

- Container max-width: 1140px
- Hero CTA / terminal section: max-width 800px (aligned)
- Section padding: 80px vertical
- Card gap: 14px
- Border radius: 4px (cards), 6px (code blocks, terminal), 3px (tabs, buttons)
- Keep radii small and sharp — PCB components don't have soft curves

## Iconography

Currently using emoji for bento card icons. If replacing with custom icons, they should reference:
- Schematic symbols (resistor zigzag, capacitor plates, IC rectangle)
- PCB features (trace paths, via circles, pad shapes)
- Tool metaphors (magnifying glass made of traces, clipboard as BOM)

## Tone of Voice

- Technical and direct, not marketing-fluffy
- Assume the reader knows what a QFP-48 is
- Concise — monospaced fonts reward brevity
- Light engineering humor welcome ("MADE WITH ELECTRONS")

## File Naming

- OG image: `landing/pcbparts-og.jpg`, 2400×1260 (1200×630 at 2x) JPEG at quality 90 (about 250 KB), the homepage hero captured by `scripts/og_image.cjs` (Node with Playwright, as for `tests/catalog_browser.cjs`) from the local preview (`scripts/preview_site.py`). Every page links it as `https://pcbparts.dev/pcbparts-og.jpg?v=N`; after regenerating it, raise `N` in `landing/index.html`, `landing/privacy.html`, `landing/terms.html` and `catalog_site/layout.html` so social sites fetch the new image.
- Favicon files: unchanged (already green branded)
- Assets: lowercase, hyphenated (`pcb-trace-pattern.svg`)

## Don'ts

- Don't use glass morphism / frosted glass on content surfaces — this is a PCB, not iOS (the near-opaque nav bar's 10px backdrop blur is the one exception)
- Don't use gradient orbs or blobby soft shapes — PCBs are geometric
- Don't use rounded corners larger than 6px — components are sharp
- Don't use blue — the entire palette is green + copper + warm white
- Don't use generic sans-serif fonts for any display text
- Don't add decorative elements that don't map to a real PCB feature
