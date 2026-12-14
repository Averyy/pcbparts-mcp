;(() => {
  const catalog = window.catalog || {}
  const el = (id) => document.getElementById(id)
  const many = (sel) => [...document.querySelectorAll(sel)]
  const valid = Number.isFinite
  const fmt = (value) => (valid(value) ? value.toLocaleString("en-US") : "—")
  const price = (value) => (valid(value) ? "$" + value.toFixed(4) : "—")
  const shortDate = (day, year = false) =>
    day
      ? new Date(day + "T00:00:00Z").toLocaleDateString("en-US", {
          month: "short",
          day: "numeric",
          year: year ? "numeric" : undefined,
          timeZone: "UTC",
        })
      : "date unavailable"
  const section = document.querySelector(".supply")
  const choose = el("order-code")
  let pickedQuantity = false
  let cleanup
  function mount(code) {
    cleanup?.abort()
    cleanup = new AbortController()
    const record = catalog.parts?.[code]
    const part = window.partHistory?.[code]
    const updateBreaks = code !== section.dataset.code
    section.dataset.code = code
    document.querySelector(".estimate").hidden = false
    if (choose) {
      el("listing-code").href = "/parts/?q=" + code
      el("listing-code").textContent = code + " ↗"
    }
    mountStockChart(part || record, cleanup.signal)

    const tiersFor = (v) => (v?.tiers || []).filter(([q, p]) => q > 0 && valid(p)).sort((a, b) => a[0] - b[0])
    const tiers = tiersFor(record)
    el("tier-date").textContent = tiers.length
      ? shortDate(catalog.tiersDate, catalog.tiersDate?.slice(0, 4) !== catalog.date?.slice(0, 4))
      : ""
    if (tiers.length && catalog.tiersDate) el("tier-date").dateTime = catalog.tiersDate
    const input = el("order-qty")
    if (!pickedQuantity && tiers.length) input.value = tiers[0][0]
    if (updateBreaks)
      el("breaks").innerHTML = tiers
        .map(([q, p]) => '<button data-qty="' + q + '">' + fmt(q) + "+<i></i>" + price(p) + "</button>")
        .join("")
    function calculate() {
      const n = input.valueAsNumber
      const ok = input.validity.valid && Number.isInteger(n)
      const active = ok && tiers.filter(([qty]) => n >= qty).at(-1)
      many("#breaks button").forEach((b) =>
        b.setAttribute("aria-pressed", !!active && Number(b.dataset.qty) === active[0]),
      )
      el("order-total").textContent = active
        ? (Math.round((n * Math.round(active[1] * 10000)) / 100) / 100).toLocaleString("en-US", {
            style: "currency",
            currency: "USD",
          })
        : "—"
      const warning = !valid(record?.stock) ? "Stock unknown · " : n > record.stock ? "Exceeds stock · " : ""
      el("order-note").textContent = !ok
        ? "Enter a whole quantity from 1 to 9,999,999."
        : !active
          ? "No price for this quantity."
          : warning + "Parts only · Excludes assembly"
    }
    many("#breaks button").forEach(
      (b) =>
        (b.onclick = () => {
          pickedQuantity = true
          input.value = b.dataset.qty
          calculate()
        }),
    )
    input.oninput = () => {
      pickedQuantity = true
      calculate()
    }
    if (tiers.length) calculate()
    else {
      document.querySelector(".estimate").hidden = true
      el("order-note").textContent = "No quantity pricing available for this part."
    }
  }
  if (choose) {
    const params = new URLSearchParams(location.search)
    const id = params.get("part")
    if ([...choose.options].some((o) => o.value === id)) choose.value = id
    choose.onchange = () => {
      params.set("part", choose.value)
      history.replaceState(null, "", "?" + params + location.hash)
      mount(choose.value)
    }
  }
  mount(choose?.value || section.dataset.code)
})()
