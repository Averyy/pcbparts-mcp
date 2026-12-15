const kc = (selector) => document.querySelector(selector)
const packages = [
  {
    mpn: "LM358DR",
    number: "C5423",
    pkg: "SOIC-8",
    code: "D",
    pitch: 1.27,
    row: 2.475,
    width: 1.95,
    height: 0.6,
    scale: 50,
    silk: [2.06, 2.56, 2.465, 2.6, 2.47],
    file: "Package_SO.pretty/SOIC-8_3.9x4.9mm_P1.27mm",
    check: "The PW version also has eight leads, but its pitch is only 0.65 mm.",
  },
  {
    mpn: "LM358PWR",
    number: "C7951",
    pkg: "TSSOP-8",
    code: "PW",
    pitch: 0.65,
    row: 2.8625,
    width: 1.475,
    height: 0.4,
    scale: 53,
    silk: [2.31, 1.61, 1.435, 2.87, 1.44],
    file: "Package_SO.pretty/TSSOP-8_4.4x3mm_P0.65mm",
    check: "Check the 4.4 mm body width. KiCad also has a narrower 3 mm TSSOP-8 with the same pitch.",
  },
  {
    mpn: "LM358P",
    number: "C5213",
    pkg: "PDIP-8",
    code: "P",
    pitch: 2.54,
    row: 3.81,
    width: 1.6,
    height: 1.6,
    scale: 28,
    drill: 0.8,
    file: "Package_DIP.pretty/DIP-8_W7.62mm",
    check: "The lead rows are 7.62 mm apart. Check the plated holes against the lead dimensions.",
  },
]
const pinButtons = Array.from(document.querySelectorAll(".kc-pins button"))
const names = pinButtons.map((button) => button.querySelector("code").textContent)
const pkgControls = document.querySelectorAll(".kc-options button")
const drawings = document.querySelectorAll("[data-drawing]")
const params = new URLSearchParams(location.search)
let active = packages.find((part) => part.number === params.get("part")) || packages[0]
let pads = true
let selectedPin = 1

const sizes = kc(".kc-size")
packages.forEach((part, i) => {
  const button = document.createElement("button")
  button.type = "button"
  const span = (n) => Number(n.toFixed(3))
  const x = span(2 * part.row + part.width)
  const y = span(3 * part.pitch + part.height)
  button.setAttribute("aria-label", part.pkg + ", copper span " + x + " by " + y + " mm")
  button.innerHTML =
    '<svg viewBox="-6 -6 12 12" aria-hidden="true"><defs><pattern id="pitch-' +
    i +
    '" width="1" height="1" patternUnits="userSpaceOnUse"><path d="M1 0H0V1" fill="none" stroke="var(--rule)" stroke-width=".06"/></pattern></defs><rect x="-6" y="-6" width="12" height="12" fill="url(#pitch-' +
    i +
    ')"/>' +
    drawFootprint({ ...part, scale: 1 }, true) +
    "</svg><b>" +
    part.pkg +
    "</b><span>" +
    x +
    " × " +
    y +
    "</span>"
  button.onclick = () => pkgControls[i].click()
  sizes.append(button)
})
function drawFootprint(part, comparison = false) {
  const { scale, width, height, pitch, row, silk, drill } = part
  const w = width * scale
  const h = height * scale
  let art = comparison ? "<g>" : '<g transform="translate(310 172)">'
  art +=
    '<g fill="none" stroke="var(--silk)" stroke-width=".12" stroke-linecap="round" stroke-linejoin="round" transform="scale(' +
    scale +
    ')">'
  if (drill) {
    art += '<path d="M-1-5.14h-1.65V5.14h5.3V-5.14H1a1 1 0 0 1-2 0"/>'
  } else {
    const [x, y, tip, mx, my] = silk
    art +=
      '<path d="M-' +
      x +
      " -" +
      tip +
      "V-" +
      y +
      "H" +
      x +
      "V-" +
      tip +
      "M-" +
      x +
      " " +
      tip +
      "V" +
      y +
      "H" +
      x +
      "V" +
      tip +
      '"/>'
    art += '<path d="M-' + mx + " -" + my + 'l-.24-.33h.48Z" fill="var(--silk)"/>'
  }
  art += "</g>"
  names.forEach((name, i) => {
    const side = i < 4 ? -1 : 1
    const y = ((i < 4 ? i : 7 - i) - 1.5) * pitch * scale
    const x = side * row * scale
    const outer = Math.abs(x) + w / 2
    const r = drill ? (i === 0 ? scale * 0.25 : w / 2) : h * 0.25
    if (comparison) {
      art +=
        '<rect data-pad-number="' +
        (i + 1) +
        '" x="' +
        (x - w / 2) +
        '" y="' +
        (y - h / 2) +
        '" width="' +
        w +
        '" height="' +
        h +
        '" rx="' +
        r +
        '" fill="var(--copper)"/>'
      if (drill) art += '<circle cx="' + x + '" cy="' + y + '" r="' + drill / 2 + '" fill="var(--pcb-inset)"/>'
      return
    }
    art += '<g data-terminal="' + (i + 1) + '" transform="translate(0 ' + y + ')">'
    const left = side < 0 ? -308 : 48
    const lineHeight = Math.min(55, pitch * scale)
    art += `<rect class="kc-band" x="${left}" y="${-lineHeight / 2}" width="260" height="${lineHeight}" rx="5"/>`
    art += '<path d="M' + x + " 0H" + side * 203 + '" stroke="var(--pcb-line)" stroke-width="5"/>'
    art +=
      '<rect x="' +
      (x - w / 2) +
      '" y="' +
      -h / 2 +
      '" width="' +
      w +
      '" height="' +
      h +
      '" rx="' +
      r +
      '" class="kc-pad" fill="url(#gold)" stroke-width="6"/>'
    art +=
      '<rect x="' +
      (x - w / 2) +
      '" y="' +
      -h / 2 +
      '" width="' +
      w +
      '" height="' +
      h +
      '" rx="' +
      r +
      '" fill="url(#gold)" stroke="url(#edge)" stroke-width="2"/>'
    if (drill)
      art +=
        '<circle cx="' +
        x +
        '" r="' +
        (drill * scale) / 2 +
        '" class="kc-hole" stroke-width="2"/>'
    const number = drill ? side * (outer + 19) : x
    art +=
      '<text x="' +
      number +
      '" class="kc-num' +
      (drill ? "" : " on-pad") +
      '">' +
      (i + 1) +
      "</text>"
    art += '<circle cx="' + side * 203 + '" r="4.8" fill="var(--paper)" stroke="var(--bright)" stroke-width="2"/>'
    art += '<text x="' + side * 255 + '" class="kc-name">' + name + "</text></g>"
  })
  if (comparison) return art + "</g>"
  art += '<text y="-16" class="kc-reference">U1</text><text y="17" class="kc-part">' + part.mpn + "</text>"
  art += '<text y="43" class="kc-view">TOP VIEW</text></g>'
  return art
}

function drawSymbol() {
  let art = '<g stroke-linecap="round" stroke-linejoin="round" fill="none" stroke-width="3">'
  for (const [index, y] of [91, 253].entries()) {
    const [top, bottom, out] = index ? [5, 6, 7] : [3, 2, 1]
    art +=
      '<g transform="translate(0 ' + y + ')"><path d="M116-37H195M116 37H195M334 0H407" stroke="var(--bright)"/>'
    art +=
      '<path d="M195-74V74L334 0Z" stroke="var(--copper)" fill="var(--selected)"/><path d="M210-37h16m-8-8v16m-8 66h16" stroke="var(--copper)"/>'
    art += '<text class="kc-part" x="247" y="1">U1' + (index ? "B" : "A") + "</text>"
    for (const [x, offset, n] of [
      [116, -37, top],
      [116, 37, bottom],
      [407, 0, out],
    ]) {
      const left = x === 116 ? 12 : 333
      art += `<g data-terminal="${n}"><rect class="kc-band" x="${left}" y="${offset - 28}" width="181" height="56" rx="6"/>`
      art += '<circle cx="' + x + '" cy="' + offset + '" r="5" stroke="var(--bright)"/>'
      art +=
        '<text class="kc-name" x="' +
        (x === 116 ? 61 : 456) +
        '" y="' +
        offset +
        '">' +
        names[n - 1] +
        "</text>"
      art +=
        '<text class="kc-num" x="' +
        (x === 116 ? 155 : 366) +
        '" y="' +
        (offset - 15) +
        '">' +
        n +
        "</text></g>"
    }
    art += "</g>"
  }
  art +=
    '<path d="M554 62V132M554 212V282" stroke="var(--bright)"/><path d="M530 132h48v80h-48Z" stroke="var(--copper)" fill="var(--selected)"/>'
  for (const [pin, cy, labelY, numY] of [
    [8, 62, 36, 95],
    [4, 282, 308, 244],
  ]) {
    art += `<g data-terminal="${pin}"><rect class="kc-band" x="516" y="${pin === 8 ? 12 : 218}" width="76" height="112" rx="6"/>
      <circle cx="554" cy="${cy}" r="5" stroke="var(--bright)"/>
      <text x="554" y="${labelY}" class="kc-name">${names[pin - 1]}</text>
      <text x="534" y="${numY}" class="kc-num">${pin}</text></g>`
  }
  art += '<text x="554" y="172" class="kc-view">U1C</text></g>'
  return art
}

function redraw() {
  drawings.forEach((el) => el.setAttribute("aria-pressed", String((el.dataset.drawing === "pads") === pads)))
  kc("#kc-lines").innerHTML = pads ? drawFootprint(active) : drawSymbol()
  kc("#kc-desc").textContent =
    active.mpn +
    (pads ? " top view, " + active.pkg : " dual amplifier symbol and supply pins") +
    ". " +
    names.map((name, i) => i + 1 + " " + name).join(", ")
  highlight(selectedPin)
}
function highlight(number) {
  selectedPin = number
  sizes
    .querySelectorAll("[data-pad-number]")
    .forEach((pad) => pad.classList.toggle("marked", Number(pad.dataset.padNumber) === number))
  const selected = pinButtons[number - 1]
  pinButtons.forEach((button) => button.setAttribute("aria-pressed", String(button === selected)))
  document.querySelectorAll("#kc-lines [data-terminal]").forEach((group) => {
    group.classList.toggle("kc-selected", Number(group.dataset.terminal) === number)
  })
  kc("#kc-active").textContent =
    number + " · " + names[number - 1] + " · " + selected.querySelector("span").textContent
}

function selectPart(part) {
  active = part
  Array.from(sizes.children).forEach((button, i) => button.setAttribute("aria-pressed", packages[i] === part))
  pkgControls.forEach((el) => el.setAttribute("aria-pressed", String(packages[el.dataset.i] === part)))
  kc("#pitch").textContent = part.pitch.toFixed(2) + " mm"
  kc("#padsize").textContent = part.drill
    ? "Ø 0.8 mm drill"
    : part.width + " × " + part.height.toFixed(2) + " mm"
  kc("#padsize").parentElement.firstChild.textContent = part.drill ? "Hole" : "Pad size"
  kc("#mount").textContent = part.drill ? "Through-hole" : "Surface"
  kc("#kc-package").textContent = part.pkg
  const dataset = window.catalog
  const row = dataset?.parts?.[part.number]
  const date = (s) =>
    s
      ? new Date(s + "T00:00Z").toLocaleDateString("en-US", {
          month: "short",
          day: "numeric",
          year: "numeric",
          timeZone: "UTC",
        })
      : "undated"
  const cost = Number.isFinite(row?.price)
    ? "$" + row.price.toFixed(4) + " per part · " + date(dataset.pricesDate)
    : "Price unavailable"
  kc("#kc-supply").textContent =
    row?.mpn === part.mpn
      ? row.stock.toLocaleString("en-US") + " in stock · " + date(dataset.date) + " / " + cost
      : "Not listed in this snapshot"
  kc("#part-link").href = "/parts/?q=" + part.number
  kc("#part-link").textContent = "View " + part.number + " →"
  kc("#maker-link").href = "https://www.ti.com/product/LM358/part-details/" + part.mpn
  kc("#lib-link").href =
    "https://gitlab.com/kicad/libraries/kicad-footprints/-/blob/master/" + part.file + ".kicad_mod"
  kc("#kc-focus").textContent =
    part.mpn + " uses TI’s " + part.code + " package with a " + part.pitch + " mm pitch. " + part.check
  kc("#kc-file").textContent = part.file.replace(".pretty/", ":")

  const copy = kc('[data-copy="kc-file"]')
  copy.textContent = "Copy"
  redraw()
}

pkgControls.forEach((el) =>
  el.addEventListener("click", () => {
    selectPart(packages[el.dataset.i])
    const url = new URL(location.href)
    url.searchParams.set("part", active.number)
    history.replaceState(null, "", url)
  }),
)
drawings.forEach((el) =>
  el.addEventListener("click", () => {
    pads = el.dataset.drawing === "pads"
    redraw()
  }),
)
pinButtons.forEach((button, i) => button.addEventListener("click", () => highlight(i + 1)))
kc("#kc-lines").addEventListener("click", (e) => {
  const terminal = e.target.closest("[data-terminal]")
  if (terminal) highlight(Number(terminal.dataset.terminal))
})
kc("#kc-prev").onclick = () => highlight(selectedPin === 1 ? pinButtons.length : selectedPin - 1)
kc("#kc-next").onclick = () => highlight((selectedPin % pinButtons.length) + 1)
for (const button of document.querySelectorAll(".kc-id button")) {
  let timer
  button.addEventListener("click", async () => {
    const el = kc("#" + button.dataset.copy)
    const text = el.textContent
    try {
      await navigator.clipboard.writeText(text)
      if (el.textContent !== text) return
      button.textContent = "Copied"
    } catch {
      const range = document.createRange()
      range.selectNodeContents(el)
      const selection = window.getSelection()
      selection.removeAllRanges()
      selection.addRange(range)
      button.textContent = "Selected"
    }
    clearTimeout(timer)
    timer = setTimeout(() => (button.textContent = "Copy"), 1500)
  })
}
selectPart(active)
