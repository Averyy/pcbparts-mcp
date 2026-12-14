(() => {
  const diagram = one(".sm-board")
  const columns = all("[role=group]", diagram)
  const pins = all("[data-pin]", diagram)
  const buses = all(".sm-options button")
  const readout = one(".sm-readout")
  const link = one(".sm-pin .sm-link")
  const byName = (name) => pins.find((pin) => pin.dataset.pin === name)
  const byBus = (name) => buses.find((bus) => bus.dataset.bus === name)
  const members = (bus) => bus.dataset.pins.split(" ")

  const initial = byName(members(buses[0])[0])
  function select(pin, hash) {
    const name = pin.dataset.pin
    const bus = byBus(hash) || buses.find((option) => members(option).includes(name))
    for (const button of pins) {
      const on = button === pin
      button.tabIndex = on ? 0 : -1
      button.setAttribute("aria-pressed", on)
      button.classList.toggle("paired", !on && !!bus && members(bus).includes(button.dataset.pin))
    }
    for (const button of buses) button.setAttribute("aria-pressed", button === bus)
    one("strong", readout).textContent = one("b", pin).textContent
    one("span", readout).textContent = pin.dataset.role
    one("p", readout).textContent = pin.dataset.note
    link.dataset.clip = location.origin + location.pathname + "#" + name
    if (hash) history.replaceState(history.state, "", "#" + hash)
  }

  function fromHash() {
    const hash = location.hash.slice(1)
    const bus = byBus(hash)
    const pin = byName(bus ? members(bus)[0] : hash)
    if (hash && !pin) return
    select(pin || initial, bus?.dataset.bus)
    if (pin) one(".sm-diagram").scrollIntoView({ block: "nearest" })
  }

  for (const pin of pins) {
    pin.addEventListener("click", () => select(pin, pin.dataset.pin))
  }
  for (const bus of buses) {
    bus.addEventListener("click", () => {
      select(byName(members(bus)[0]), bus.dataset.bus)
      one(".sm-diagram").scrollIntoView({ block: "nearest" })
    })
  }
  diagram.addEventListener("keydown", (event) => {
    const pin = event.target
    const column = pin.parentElement
    const row = Array.from(column.children).indexOf(pin)
    const opposite = columns.find((group) => group !== column).children[row]
    const destinations = {
      ArrowUp: pin.previousElementSibling || column.lastElementChild,
      ArrowDown: pin.nextElementSibling || column.firstElementChild,
      ArrowLeft: opposite,
      ArrowRight: opposite,
      Home: column.firstElementChild,
      End: column.lastElementChild,
    }
    const next = destinations[event.key]
    if (!next) return
    event.preventDefault()
    select(next, next.dataset.pin)
    next.focus()
  })
  window.addEventListener("hashchange", fromHash)
  select(initial)
  fromHash()
})()
