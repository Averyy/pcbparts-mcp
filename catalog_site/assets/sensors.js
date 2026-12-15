;(() => {
  const wires = all(".wire")
  const reading = one(".wire-reading")
  const marker = one(".controller-board i")
  const contacts = all("[data-contact]")
  const pins = all("[data-gpio]")
  const layout = one(".sensor-layout")
  const inspector = one(".inspector")
  const slot = one(".diagram-slot")
  const dialog = one("#diagram-detail")
  const targets = all("[data-signal]")
  const controller = one(".controller-board")
  const wireControl = (target, wire) => {
    target.addEventListener("pointerenter", () => inspect(wire))
    target.addEventListener("pointerleave", () => inspect(selected))
    target.addEventListener("click", () => wire.click())
  }
  for (const target of targets) {
    const wire = wires.find((w) => w.lastElementChild.textContent === target.dataset.signal)
    const halo = document.createElementNS("http://www.w3.org/2000/svg", "circle")
    halo.setAttribute("r", "13.5")
    target.append(halo)
    wireControl(target, wire)
  }
  one(".inspect-toggle").addEventListener("click", () => {
    slot.style.minHeight = slot.offsetHeight + "px"
    dialog.append(inspector)
    dialog.showModal()
  })
  dialog.addEventListener("close", () => {
    slot.append(inspector)
    slot.style.minHeight = ""
    inspect(selected)
  })
  dialog.addEventListener("click", (e) => {
    if (e.target !== dialog) return
    const box = dialog.getBoundingClientRect()
    if (e.clientX < box.left || e.clientX > box.right || e.clientY < box.top || e.clientY > box.bottom)
      dialog.close()
  })
  let selected = one('.wire[aria-pressed="true"]')
  function inspect(wire) {
    wires.forEach((b) => b.classList.toggle("inspecting", b === wire))
    layout.dataset.wire = inspector.dataset.wire = wire.dataset.wire
    const pad = wire.dataset.pad
    marker.hidden = !pad
    if (pad) {
      marker.style.left = Number(pad) < 8 ? "7.5%" : "92.5%"
      marker.style.top = ((72 + 51 * (Number(pad) % 8)) / 490) * 100 + "%"
    }
    const start = wire.firstElementChild.textContent
    const end = wire.lastElementChild.textContent
    for (const target of targets) target.classList.toggle("lit", target.dataset.signal === end)
    for (const pin of pins) pin.classList.toggle("connected", pin.dataset.gpio === start)
    for (const pin of contacts) pin.classList.toggle("connected", pin.dataset.contact === end)
    one("span", reading).textContent = wire.dataset.purpose
  }
  wires.forEach((wire) => {
    const pad = wire.dataset.pad
    if (pad) {
      const hit = document.createElement("span")
      hit.style.left = Number(pad) < 8 ? "7.5%" : "92.5%"
      hit.style.top = ((72 + 51 * (Number(pad) % 8)) / 490) * 100 + "%"
      hit.title = wire.firstElementChild.textContent
      controller.append(hit)
      wireControl(hit, wire)
    }
    wire.addEventListener("click", () => {
      selected = wire
      wires.forEach((b) => b.setAttribute("aria-pressed", b === wire))
      inspect(wire)
    })
    wire.addEventListener("focus", () => inspect(wire))
    wire.addEventListener("blur", () => inspect(selected))
    wire.addEventListener("pointerenter", () => inspect(wire))
    wire.addEventListener("pointerleave", () => inspect(selected))
  })
  inspect(selected)

  const choice = one("#order-code")
  if (choice) {
    const models = all("[data-model]")
    function select() {
      models.forEach((b) => b.setAttribute("aria-pressed", b.dataset.model === choice.value))
      for (const header of all("[data-header]")) header.hidden = header.dataset.header !== choice.value
      for (const image of all("[data-illustration]"))
        image.toggleAttribute("hidden", image.dataset.illustration !== choice.value)
      const scale = one(".ppm-scale i")
      if (scale) {
        const max = choice.selectedIndex === 0 ? 2000 : 5000
        one("#ppm").textContent = "400–" + fmt(max) + " ppm"
        scale.style.transform = "scaleX(" + (max - 400) / 4600 + ")"
      }
      one("#model-note").textContent = choice.selectedOptions[0].dataset.note
    }
    models.forEach((button) =>
      button.addEventListener("click", () => {
        choice.value = button.dataset.model
        choice.dispatchEvent(new Event("change"))
      }),
    )
    choice.addEventListener("change", select)
    select()
  }
  const address = one(".addresses select")
  const strap = one("#address-strap")
  const probes = one("#probes")
  const second = one("#second-board")
  const interval = one("#interval")
  const config = one("#sensor-config")
  const snippet = config?.innerHTML
  const entity = one(".entities span").textContent

  function configure(count) {
    const blocks = []
    const labels = []
    for (let i = 0; i < count; i++) {
      const name = count > 1 ? entity + " " + (i + 1) : entity
      let block = snippet.replace(entity, name)
      if (probes && count > 1) block = block.replace("dallas_temp", "dallas_temp\n    <b>index:</b> " + i)
      if (second && i === 1)
        block = block
          .replace(' id="yaml-address"', "")
          .replace(address.options[0].value, address.options[1 - address.selectedIndex].value)
      blocks.push(block)
      const label = document.createElement("span")
      label.textContent = name
      labels.push(label)
    }
    config.innerHTML = blocks.join("\n")
    const entities = one(".entities")
    entities.replaceChildren(one("strong", entities), ...labels)
  }

  function showBranch(i, count) {
    const x = 105 + (222 * (i + 0.5)) / count
    return (
      '<g transform="translate(' +
      x +
      ' 0)"><g stroke="var(--paper)" stroke-width="5"><path d="M-10 14v69M0 56v27"/></g>' +
      ["var(--wire-power)", "var(--wire-data)", "var(--wire-ground)"]
        .map((c, j) => {
          const y = [10, 52, 70][j]
          return (
            '<g transform="translate(' +
            (j - 1) * 10 +
            ' 0)" fill="' +
            c +
            '"><path d="M0 ' +
            y +
            'V84" stroke="' +
            c +
            '" stroke-width="2"/><circle cy="' +
            y +
            '" r="3"/></g>'
          )
        })
        .join("") +
      '<rect x="-18" y="82" width="36" height="20" rx="5" fill="var(--selected)" stroke="var(--pcb-line)"/><text y="96" text-anchor="middle" fill="var(--silk)" font-size="11">P' +
      (i + 1) +
      "</text></g>"
    )
  }

  function refresh() {
    if (probes) {
      const count = Number(probes.value)
      configure(count)
      one("#branches").innerHTML = Array.from({ length: count }, (_, i) => showBranch(i, count)).join("")
    }
    if (second) {
      configure(second.checked ? 2 : 1)
      const other = address.options[1 - address.selectedIndex]
      one("#other-address").textContent = second.checked
        ? "Board 2 · " + other.value + " · " + (address.selectedIndex ? "AD0 open" : "AD0 bridged")
        : ""
    }
    if (address) {
      one("#yaml-address").textContent = address.value
      one(".jumper span").textContent = address.selectedOptions[0].dataset.jumper
      strap.setAttribute("aria-pressed", String(address.selectedIndex === 1))
      one("output", strap).textContent = address.selectedIndex ? "Bridged" : "Open"
    }
    if (interval) one("#yaml-interval").textContent = interval.value
    one(".yaml [data-clip]").dataset.clip = one(".yaml code").textContent
  }
  for (const control of [address, second, probes, interval]) control?.addEventListener("change", refresh)
  strap?.addEventListener("click", () => {
    address.selectedIndex = 1 - address.selectedIndex
    refresh()
  })
  refresh()

  const cycle = one("#step-cycle")
  if (cycle) {
    const phases = ["A", "AB", "B", "BC", "C", "CD", "D", "DA"]
    const leds = all("[data-coil]")
    const step = one("#step-once")
    let phase = 0
    let timer
    function showPhase() {
      const index = phase % 8
      one("#phase").textContent = index + 1 + " / 8 · " + phases[index]
      one("#phase-pointer").style.transform = "rotate(" + phase * 45 + "deg)"
      leds.forEach((led, i) => led.classList.toggle("powered", phases[index].includes("ABCD"[i])))
    }
    function stop() {
      clearInterval(timer)
      timer = undefined
      cycle.textContent = "Run cycle"
      step.disabled = false
    }
    step.onclick = () => {
      phase++
      showPhase()
    }
    cycle.onclick = () => {
      if (timer) return stop()
      step.disabled = true
      cycle.textContent = "Stop"
      let remaining = 8
      const advance = () => {
        phase++
        showPhase()
        if (!--remaining) stop()
      }
      advance()
      timer = setInterval(advance, 450)
    }
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) stop()
    })
    showPhase()
  }
})()
