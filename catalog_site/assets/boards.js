;(function study() {
  const $ = (id) => document.getElementById(id)
  const titles = ["Corne v4", "Adafruit RP2040 USB Host", "PocketPD", "Open 10BASE-T1L Field Switch"]
  const types = ["Split keyboard", "Feather development board", "USB-C bench supply", "Ethernet switch"]
  const summaries = [
    "Corne v4 specifies an 18 pF load for Y1. The 27 pF pair contributes 13.5 pF, leaving 4.5 pF for stray capacitance.",
    "Adafruit specifies a 12 pF load for Y1. The 22 pF pair contributes 11 pF, leaving 1 pF for stray capacitance.",
    "PocketPD uses two 30 pF capacitors for a 15 pF contribution. The schematic identifies the 12 MHz crystal as C133334 and omits its rated load.",
    "The field switch uses two 10 pF capacitors for a 5 pF contribution. Check the datasheet for ABM8G-12.000MHZ-B4Y-T, the crystal named in the schematic, for its rated load.",
  ]
  const plus = (x, y) => `<path d="M${x - 6} ${y}h12m-6 -6v12" stroke="var(--pcb-line)" stroke-width="1.1"/>`
  const frame = (art, label) =>
    `<svg viewBox="0 0 710 300" role="img" aria-label="${label}">${plus(22, 20)}${plus(688, 20)}${plus(22, 280)}${plus(688, 280)}${art}</svg>`
  const text = (x, y, s, c = "", align = "middle") =>
    `<text x="${x}" y="${y}" class="${c}" text-anchor="${align}">${s}</text>`
  const line = (d, stroke = "var(--ink)", w = 3) =>
    `<path d="${d}" stroke="${stroke}" stroke-width="${w}" fill="none" stroke-linejoin="round"/>`
  const repeat = (n, f) => Array.from({ length: n }, (_, i) => f(i)).join("")
  function schematic(d) {
    const [chip, y, c1, c2, r] = d.parts.map((p) => p.ref)
    const pins = repeat(
      14,
      (i) =>
        `<path d="M${68 + i * 12} 62v-12m0 200v-12M58 ${72 + i * 12}h-12" fill="none" stroke="var(--pcb-line)" stroke-width="6"/>`,
    )
    const chipArt = `${pins}<rect class="chip-body" x="58" y="62" width="177" height="176" rx="7" stroke="var(--pcb-line)"/><rect x="66" y="70" width="161" height="160" rx="4" fill="none" stroke="var(--pcb-line)"/><circle class="marking" cx="79" cy="84" r="4"/>
 ${text(190, 98, "XIN", "marking")}${text(190, 214, "XOUT", "marking")}${text(85, 137, chip, "minor marking", "start")}
 <text class="marking" x="85" y="167" style="font-size:25px;font-weight:700">RP2040</text>`
    const wires = line("M235 92H556M235 208H298 M382 208H556 M440 92V131M440 169V208", "var(--copper)", 3.4)
    const resistor = `<rect x="298" y="197" width="84" height="22" fill="var(--pcb-tint)" stroke="var(--ink)" stroke-width="3"/>${text(340, 187, r)}${text(340, 244, "1 kΩ")}`
    const crystal = `${line("M410 131h60M410 169h60")}<rect x="420" y="139" width="40" height="22" fill="var(--selected)" stroke="var(--ink)" stroke-width="3"/>${text(405, 143, y, "", "end")}${text(405, 164, "12 MHz", "", "end")}`
    const cap = (yy, id, top) =>
      `<g transform="translate(0 ${yy})"><circle cx="440" cy="0" r="5.7" fill="var(--copper)"/>${line("M556 -23v46M568 -23v46", "var(--copper)", 4)}${line("M568 0h58M626 -17v34m9 -28v22m9 -16v10")}${text(562, top ? -37 : 48, id + "  ·  " + d.cap + " pF", "hot")}</g>`
    return frame(
      chipArt + wires + resistor + crystal + cap(92, c1, true) + cap(208, c2, false),
      "RP2040 XIN to crystal and " +
        c1 +
        "; XOUT through " +
        r +
        " to the crystal and " +
        c2 +
        ". Both capacitors return to ground.",
    )
  }
  function placement(d) {
    const pts = d.parts.map((p) => ({ ...p, y: d.format === "eagle" ? -p.y : p.y }))
    const w = pts[2].footprint === "0603" ? 1.6 : 1
    const dims = [[7, 7], d.format === "eagle" ? [2.5, 2] : [3.2, 2.5], [w, w / 2], [w, w / 2], [w, w / 2]]
    const lowX = Math.min(...pts.map((p, i) => p.x - (i ? 1.6 : 3.5))),
      lowY = Math.min(...pts.map((p, i) => p.y - (i ? 1.6 : 3.5)))
    const highX = Math.max(...pts.map((p, i) => p.x + (i ? 1.6 : 3.5))),
      highY = Math.max(...pts.map((p, i) => p.y + (i ? 1.6 : 3.5)))
    const k = Math.min(350 / (highX - lowX), 245 / (highY - lowY))
    let drawing = ""
    pts.forEach((p, i) => {
      const x = 205 + (p.x - (lowX + highX) / 2) * k,
        y = 150 + (p.y - (lowY + highY) / 2) * k
      const [width, height] = dims[i].map((s) => s * k),
        color = ["var(--ink)", "var(--bright)", "var(--copper)", "var(--copper)", "var(--muted)"][i]
      drawing += `<g transform="translate(${x} ${y}) rotate(${-(p.rot || 0)})"><rect x="${-width / 2}" y="${-height / 2}" width="${width}" height="${height}" rx="2" fill="${color}"/>`
      if (i === 0)
        drawing += repeat(
          4,
          (j) =>
            `<g transform="rotate(${j * 90})">${repeat(14, (n) => `<rect x="${(n - 6.5) * k * 0.5 - k * 0.11}" y="${height / 2 - k * 0.36}" width="${k * 0.22}" height="${k * 0.46}" fill="var(--pcb-line)"/>`)}</g>`,
        )
      else if (i > 1)
        drawing += line(
          `M${-width * 0.36} ${-height / 2}v${height}M${width * 0.36} ${-height / 2}v${height}`,
          "var(--paper)",
          width * 0.18,
        )
      drawing += "</g>"
      if (i <= 1) drawing += text(x, y + 5, p.ref, "inverse minor")
      else
        drawing += text(
          x + (x > pts[1].x * k + 205 - ((lowX + highX) / 2) * k - 1 ? 23 : -23),
          y + 5,
          p.ref,
          "minor",
          x > pts[1].x * k + 205 - ((lowX + highX) / 2) * k - 1 ? "start" : "end",
        )
      const ty = 92 + i * 32
      drawing +=
        `<rect x="421" y="${ty - 12}" width="12" height="12" fill="${color}"/>` +
        text(445, ty, p.ref, "", "start") +
        text(645, ty, p.value.replace("kohm", " kΩ").replace("MHz", " MHz").replace("pF", " pF"), "", "end")
    })
    drawing +=
      text(420, 51, "REF", "minor", "start") +
      text(645, 51, "VALUE", "minor", "end") +
      line("M420 63H646", "var(--pcb-line)", 1)
    drawing +=
      line(`M421 265v-10m0 5h${k * 2}m0 -5v10`, "var(--ink)", 2) +
      text(436 + k * 2, 265, "2 mm", "minor", "start")
    return frame(drawing, "Relative positions of the five selected parts, based on the board file")
  }
  const params = new URLSearchParams(location.search)
  let index = Math.max(
    0,
    boardStudy.findIndex((d) => d.slug === params.get("board")),
  )
  let layout = params.get("view") === "placement"
  const inputs = [$("cap-a"), $("cap-b"), $("cap-stray")]
  const showPf = (value) => Number(value.toFixed(3)) + " pF"
  let lastBoard
  function calculateLoad() {
    const [left, right, stray] = inputs.map((input) => input.valueAsNumber)
    const pair = 1 / (1 / left + 1 / right)
    const invalid =
      inputs.some((input) => !input.validity.valid) ||
      left <= 0 ||
      right <= 0 ||
      !Number.isFinite(pair + stray)
    $("pair").textContent = invalid
      ? "Use positive capacitors and nonnegative stray capacitance."
      : showPf(pair) + " in series"
    $("series").textContent = invalid ? "—" : showPf(pair + stray) + " estimated load"
  }
  function resetLoad() {
    const d = boardStudy[index]
    $("cap-left").textContent = d.parts[2].ref
    $("cap-right").textContent = d.parts[3].ref
    inputs[0].value = inputs[1].value = d.cap
    inputs[2].value = 3
    calculateLoad()
  }
  inputs.forEach((input) => input.addEventListener("input", calculateLoad))
  $("reset-load").onclick = resetLoad
  function render() {
    const d = boardStudy[index]
    const [chip, y, c1, c2, r] = d.parts.map((p) => p.ref)
    if (location.protocol.startsWith("http")) {
      const url = new URL(location.href)
      if (index) url.searchParams.set("board", d.slug)
      else url.searchParams.delete("board")
      if (layout) url.searchParams.set("view", "placement")
      else url.searchParams.delete("view")
      if (url.href !== location.href) history.replaceState(null, "", url)
    }
    $("active").textContent = titles[index]
    $("viewRemark").textContent = layout
      ? (d.parts[0].side === "back" ? "Back layer" : "Front layer") +
        " · Board coordinates, simplified bodies"
      : "12 MHz  ·  " + r + "  1 kΩ  ·  " + d.parts[2].footprint
    $("drawing").innerHTML = layout ? placement(d) : schematic(d)
    $("original").href = d.source
    $("schema").setAttribute("aria-pressed", !layout)
    $("layout").setAttribute("aria-pressed", layout)
    $("explain").textContent = summaries[index]
    if (lastBoard !== index) resetLoad()
    lastBoard = index
    $("nettitle").textContent = titles[index] + " ↗"
    $("nettitle").href = d.source
    $("detail").textContent =
      `${chip}.XIN connects directly to ${y}. On the other side, ${chip}.XOUT reaches the crystal through ${r}. ${c1} and ${c2} each connect one crystal terminal to ground.`
    $("nets").innerHTML = d.nets
      .map(([net, pins]) => `<div><b>${net}</b><span>${pins.join(" · ")}</span></div>`)
      .join("")
    Array.from($("choices").children).forEach((el, i) => el.setAttribute("aria-pressed", i === index))
    $("copy").textContent = "Copy nets"
  }
  boardStudy.forEach((d, i) => {
    const button = document.createElement("button")
    button.innerHTML = `<span class="name">${titles[i]}<small>${types[i]}</small></span><span class="rating">${d.cap}<small>pF</small></span><span class="pair-value">${d.cap / 2}<small>pF</small></span>`
    button.setAttribute(
      "aria-label",
      titles[i] + ", " + d.cap + " pF per capacitor, " + d.cap / 2 + " pF in series",
    )
    button.onclick = () => {
      index = i
      render()
    }
    $("choices").appendChild(button)
    const a = document.createElement("a")
    a.href = d.source
    a.textContent = titles[i] + " ↗"
    $("sources").appendChild(a)
  })
  $("layout").onclick = () => {
    layout = true
    render()
  }
  $("schema").onclick = () => {
    layout = false
    render()
  }
  $("copy").onclick = async () => {
    try {
      await navigator.clipboard.writeText(
        boardStudy[index].nets.map(([net, pins]) => [net, ...pins].join("\t")).join("\n"),
      )
      $("copy").textContent = "Copied ✓"
    } catch {
      const range = document.createRange()
      range.selectNodeContents($("nets"))
      const selection = getSelection()
      selection.removeAllRanges()
      selection.addRange(range)
      $("copy").textContent = "Selection ready"
    }
  }
  render()
})()
