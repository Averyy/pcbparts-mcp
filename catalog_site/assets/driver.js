;(() => {
  const get = (id) => document.getElementById(id)
  const pins = Array.from(document.querySelectorAll("#drv-pins button"), (b) =>
    b.firstChild.textContent.trim(),
  )
  const help = {
    nSLEEP: "High enables both bridges. Low resets the logic and puts the outputs in a high-impedance state.",
    nFAULT: "Open-drain fault indication. Low signals an overcurrent or overtemperature fault.",
    VCP: "Charge pump connection. TI specifies a 10 nF X7R ceramic capacitor rated at least 16 V between VCP and VM.",
    VM: "Motor supply, 2.7–10.8 V. TI recommends at least 10 µF of ceramic bypass capacitance to ground.",
    GND: "Connect both this pin and the exposed thermal pad underneath the PWP package to ground.",
    VINT: "Internal supply bypass. Connect a 2.2 µF, 6.3 V capacitor from this pin to ground.",
  }
  const levels = { H: "High", L: "Low", Z: "High-Z" }
  const tone = { H: "var(--copper)", L: "var(--bright)", Z: "var(--muted)" }
  const modes = [
    ["Coast", "Z", "Z", "Both outputs are high impedance. Fast decay."],
    ["Reverse", "L", "H", "OUT2 drives high and OUT1 drives low."],
    ["Forward", "H", "L", "OUT1 drives high and OUT2 drives low."],
    ["Brake", "L", "L", "Both outputs drive low. Slow decay."],
  ]
  let bridge = "A",
    chosen = 16
  const states = { A: 2, B: 0 }
  const pinButton = (n) => get("drv-pin-" + n)
  const level = (name) =>
    name.includes("OUT")
      ? modes[states[name[0]]][Number(name.at(-1))]
      : (states[name[0]] >> (2 - Number(name.at(-1)))) & 1
        ? "H"
        : "L"
  function inspect(n) {
    chosen = n
    const p = pins[n - 1]
    const b = p[0]
    let text = help[p]
    if (p.includes("ISEN"))
      text =
        "Current-sense return for bridge " +
        b +
        ". Use a sense resistor to ground, or ground directly when current control is unused."
    if (p.includes("OUT"))
      text =
        "Bridge " +
        b +
        " output " +
        p.at(-1) +
        " connects to the motor winding. Its current logic state is " +
        levels[level(p)].toLowerCase() +
        "."
    if (/^[AB]IN/.test(p))
      text =
        "Bridge " +
        b +
        " input " +
        p.at(-1) +
        " controls " +
        b +
        "OUT" +
        p.at(-1) +
        ". It has an internal pulldown and is currently set " +
        levels[level(p)].toLowerCase() +
        "."
    get("pin-id").textContent = "Pin " + n
    get("pin-name").textContent = p
    get("pin-description").textContent = text
    pins.forEach((_, i) => pinButton(i + 1).setAttribute("aria-pressed", i + 1 === n))
  }
  function createPackage() {
    let legs = "",
      traces = ""
    pins.forEach((p, i) => {
      const left = i < 8
      const y = 153 + ((left ? i : 15 - i) - 3.5) * 35.75
      const axis = left ? "" : "translate(580 0) scale(-1 1)"
      legs += '<use href="#leg" transform="' + axis + " translate(0 " + (y - 7) + ')"/>'
      traces += '<path d="M102 ' + y + 'h12" transform="' + axis + '" stroke="var(--pcb-line)" stroke-width="1.35"/>'
    })
    get("drv-legs").innerHTML = legs
    get("drv-traces").innerHTML = traces
    pins.forEach(
      (p, i) =>
        (pinButton(i + 1).onclick = () => {
          if (/^[AB](IN|OUT|ISEN)/.test(p)) bridge = p[0]
          chosen = i + 1
          render()
        }),
    )
  }
  const ring = get("rotor-ring")
  const motion = matchMedia("(prefers-reduced-motion: reduce)")
  let lastState
  let lastBridge
  let rotation
  function direction(state) {
    if (lastState === state && lastBridge === bridge) return
    rotation?.cancel()
    const forward = state === 2
    const driving = state === 1 || forward
    const coasting = state === 0 && lastBridge === bridge && (lastState === 1 || lastState === 2)
    const spin = (coasting ? lastState === 2 : forward) ? 1 : -1
    ring.style.opacity = driving ? 1 : coasting ? 0.55 : 0
    ring.style.scale = spin === 1 ? "1" : "-1 1"
    if (!motion.matches && (driving || coasting)) {
      rotation = ring.animate([{ transform: "rotate(0deg)" }, { transform: "rotate(360deg)" }], {
        duration: coasting ? 1100 : 1280,
        iterations: coasting ? 1 : 2,
        easing: coasting ? "ease-out" : "linear",
      })
      if (coasting)
        rotation.onfinish = () => {
          ring.style.opacity = 0
        }
    } else if (!driving) ring.style.opacity = 0
    lastState = state
    lastBridge = bridge
  }
  function render() {
    const state = states[bridge]
    const row = modes[state]
    document
      .querySelectorAll("[data-bridge]")
      .forEach((b) => b.setAttribute("aria-pressed", b.dataset.bridge === bridge))
    pins.forEach((p, i) => {
      const highlighted = p[0] === bridge && (p.includes("OUT") || p.includes("IN"))
      pinButton(i + 1).classList.toggle("on", highlighted)
      pinButton(i + 1).classList.toggle("high", highlighted && level(p) === "H")
      pinButton(i + 1).classList.toggle("floating", highlighted && level(p) === "Z")
    })
    for (const n of [1, 2]) {
      const input = get("drv-in" + n)
      const value = (state >> (2 - n)) & 1
      input.querySelector("span").textContent = bridge + "IN" + n
      input.querySelector("i").textContent = value
      input.setAttribute("aria-pressed", !!value)
      get("drv-out" + n).textContent = bridge + "OUT" + n
      get("level" + n).textContent = levels[row[n]]
      for (const id of ["level", "drv-out", "drv-t"]) get(id + n).setAttribute("fill", tone[row[n]])
      get("drv-lead" + n).setAttribute("stroke", tone[row[n]])
      get("drv-lead" + n).setAttribute("stroke-dasharray", row[n] === "Z" ? "4 5" : "none")
    }
    get("drv-head").innerHTML = ["IN1", "IN2", "OUT1", "OUT2", "Mode"]
      .map((x) => "<span>" + (x === "Mode" ? x : bridge + x) + "</span>")
      .join("")
    modes.forEach(([name, o1, o2], i) => {
      const b = get("drv-row" + i)
      b.setAttribute(
        "aria-label",
        name +
          ", " +
          bridge +
          "IN1 " +
          (i >> 1) +
          ", " +
          bridge +
          "IN2 " +
          (i & 1) +
          ", " +
          bridge +
          "OUT1 " +
          levels[o1] +
          ", " +
          bridge +
          "OUT2 " +
          levels[o2],
      )
      b.setAttribute("aria-pressed", i === state)
    })
    direction(state)
    get("drv-mode").textContent = row[0]
    get("drv-how").textContent = row[3].replaceAll("OUT", bridge + "OUT")
    inspect(chosen)
  }
  get("drv-rows").innerHTML = modes
    .map(
      ([name, o1, o2], i) =>
        '<button id="drv-row' +
        i +
        '">' +
        [i >> 1, i & 1, o1, o2, name].map((t) => "<span>" + t + "</span>").join("") +
        "</button>",
    )
    .join("")
  modes.forEach(
    (_, i) =>
      (get("drv-row" + i).onclick = () => {
        states[bridge] = i
        render()
      }),
  )
  document.querySelectorAll("[data-bridge]").forEach(
    (b) =>
      (b.onclick = () => {
        bridge = b.dataset.bridge
        chosen = pins.indexOf(bridge + "IN1") + 1
        render()
      }),
  )
  for (const n of [1, 2])
    get("drv-in" + n).onclick = () => {
      states[bridge] ^= 1 << (2 - n)
      chosen = pins.indexOf(bridge + "IN" + n) + 1
      render()
    }
  const catalog = window.catalog
  const part = catalog?.parts?.C50506
  const date = (d) =>
    d
      ? new Date(d + "T00:00Z").toLocaleDateString("en-US", {
          month: "short",
          day: "numeric",
          year: "numeric",
          timeZone: "UTC",
        })
      : "date unavailable"
  get("drv-stock").textContent = Number.isFinite(part?.stock)
    ? part.stock.toLocaleString("en-US")
    : "Not listed"
  get("drv-price").textContent = Number.isFinite(part?.price) ? "$" + part.price.toFixed(4) : "Unavailable"
  get("drv-dates").textContent =
    "JLCPCB snapshot · " + date(catalog?.date) + " · Prices · " + date(catalog?.pricesDate)
  createPackage()
  render()
})()
