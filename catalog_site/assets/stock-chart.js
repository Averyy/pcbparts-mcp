function mountStockChart(part, signal) {
  const el = (id) => document.getElementById(id)
  const many = (sel) => [...document.querySelectorAll(sel)]
  const valid = Number.isFinite
  const soldOut = (d) => d.stock === 0 && !valid(d.price)
  const recorded = (d) => valid(d.stock) && (valid(d.price) || soldOut(d))
  const fmt = (value) => (valid(value) ? value.toLocaleString("en-US") : "—")
  const price = (value) => (valid(value) ? "$" + value.toFixed(4) : "—")
  const clocks = [false, true].map(
    (year) =>
      new Intl.DateTimeFormat("en-US", {
        month: "short",
        day: "numeric",
        year: year ? "numeric" : undefined,
        timeZone: "UTC",
      }),
  )
  const shortDate = (day, year = false) =>
    day ? clocks[year ? 1 : 0].format(new Date(day + "T00:00:00Z")) : "date unavailable"
  const plot = el("part-plot")
  many("#ranges button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.range === "31"))
  let days = part?.days || []
  let current = days.length - 1
  let x, y, u, left, right, baseline, missingNote
  const period = document.querySelector(".history .period")
  const delta = (a, b) =>
    !valid(a) || !valid(b) || b === 0 ? "" : (a > b ? "+" : "") + ((a / b - 1) * 100).toFixed(1) + "%"

  function selectDay(index) {
    current = Math.min(days.length - 1, Math.max(0, index))
    const d = days[current]
    el("qty-day").textContent = fmt(d.stock)
    el("usd-day").textContent = price(d.price)
    el("asof").textContent = shortDate(d.date)
    const stockNote = valid(d.stock)
      ? "Stock on " + shortDate(d.date, true)
      : "No stock record for " + shortDate(d.date, true)
    const priceNote = valid(d.price)
      ? "1 pc price · " + shortDate(d.prices_as_of, d.prices_as_of?.slice(0, 4) !== d.date.slice(0, 4))
      : soldOut(d)
        ? "Sold out, no price listed"
        : "No price recorded"
    const values =
      (valid(d.stock) ? fmt(d.stock) + " in stock" : "Stock unavailable") +
      ", " +
      (valid(d.price) ? price(d.price) + " per unit" : soldOut(d) ? "sold out" : "Price unavailable")
    plot.setAttribute("aria-valuenow", current)
    plot.setAttribute("aria-valuetext", shortDate(d.date, true) + ", " + values)
    el("plot-note").textContent = stockNote + " · " + priceNote + missingNote
    const cx = x(current)
    const dots = [
      [d.stock, y, "var(--leaf)"],
      [d.price, u, "var(--gold)"],
    ].filter(([v]) => valid(v))
    const dateX = Math.min(right - 25, Math.max(left + 25, cx))
    const guides = dots
      .map(([value, scale, color]) => {
        const cy = scale(value)
        const edge = scale === y ? left : right
        return (
          '<path d="M' +
          cx +
          " " +
          cy +
          " H" +
          edge +
          '" stroke="' +
          color +
          '" stroke-opacity=".72" stroke-dasharray="3 3"/><circle cx="' +
          cx +
          '" cy="' +
          cy +
          '" r="5" fill="' +
          color +
          '" stroke="var(--pcb)" stroke-width="2"/>'
        )
      })
      .join("")
    el("plot-focus").innerHTML =
      '<path d="M' +
      cx +
      " 9 V" +
      baseline +
      '" stroke="var(--pcb-line)" stroke-dasharray="3 4"/>' +
      guides +
      '<g class="date-tag" transform="translate(' +
      dateX +
      " " +
      (baseline + 20) +
      ')"><rect x="-28" y="-12" rx="4" width="56" height="21" fill="var(--silk)"/><text y="3" text-anchor="middle" font-weight="600" fill="var(--pcb)">' +
      shortDate(d.date) +
      "</text></g>"
  }

  function summarize(prefix, values, format, key) {
    const first = days[0][key]
    const last = days.at(-1)[key]
    const diff = delta(last, first)
    el(prefix + "-low").textContent = values.length ? format(Math.min(...values)) : "—"
    el(prefix + "-high").textContent = values.length ? format(Math.max(...values)) : "—"
    el(prefix + "-diff").textContent = diff || "—"
    el(prefix + "-diff").title = diff
      ? "Change from " + shortDate(days[0].date) + " to " + shortDate(days.at(-1).date)
      : "Change needs both endpoints and a nonzero starting value."
  }

  function niceStep(minimum) {
    const base = 10 ** Math.floor(Math.log10(Math.max(minimum, 0.0001)))
    return ([1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find((f) => f * base >= minimum) || 10) * base
  }

  let plotWidth, plotHeight
  function drawPlot() {
    const width = plot.clientWidth,
      height = plot.clientHeight
    plotWidth = width
    plotHeight = height
    const narrow = width < 520
    const top = 12,
      bottom = height - 33,
      count = days.length
    const stock = days.map((d) => d.stock).filter(valid)
    const prices = days.map((d) => d.price).filter(valid)
    summarize("qty", stock, fmt, "stock")
    summarize("usd", prices, price, "price")
    const missing = days.filter((d) => !recorded(d))
    missingNote = !missing.length
      ? ""
      : missing.length === 1
        ? " · Gap on " + shortDate(missing[0].date)
        : " · " + missing.length + " days with gaps"
    const stockStep = Math.ceil(niceStep(Math.max(...stock, 1) / 5))
    const low = prices.length ? Math.min(...prices) : 0
    const high = prices.length ? Math.max(...prices) : 0
    const unitStep = niceStep(Math.max(high - low, high * 0.015) / 4)
    const unitStart = Math.max(0, Math.floor((low + high) / 2 / unitStep - 2) * unitStep)
    const unitMin = Math.min(Math.floor(low / unitStep) * unitStep, unitStart)
    const digits = Math.max(2, String(Number(unitStep.toFixed(5))).split(".")[1]?.length || 0)
    const stockLabel = (n) => {
      if (!stock.length) return ""
      if (n >= 1000000) return Number((n / 1000000).toFixed(2)) + "M"
      return n >= 1000 ? Number((n / 1000).toFixed(2)) + "k" : String(n)
    }
    const unitLabel = (n) => (!prices.length ? "" : "$" + n.toFixed(digits))
    const font = narrow ? 6.2 : 7.4
    const l = Math.max(narrow ? 30 : 42, stockLabel(stockStep * 5).length * font + 10)
    const r = width - Math.max(narrow ? 41 : 55, unitLabel(unitMin + 5 * unitStep).length * font + 10)
    left = l
    right = r
    baseline = bottom
    x = (i) => l + ((r - l) * i) / Math.max(1, count - 1)
    y = (n) => bottom - ((bottom - top) * n) / (stockStep * 5)
    u = (p) => bottom - ((bottom - top) * (p - unitMin)) / (unitStep * 5)
    const segments = (key, scale) => {
      const groups = []
      let group = []
      days.forEach((d, i) => {
        if (!valid(d[key])) group = []
        else {
          if (!group.length) groups.push(group)
          group.push([x(i), scale(d[key]), d.prices_as_of])
        }
      })
      return groups
    }
    const grid = Array.from({ length: 6 }, (_, i) => {
      const cy = y(i * stockStep)
      return (
        '<path d="M' +
        l +
        " " +
        cy +
        " H" +
        r +
        '" stroke="var(--rule)"/><text x="' +
        (l - 9) +
        '" y="' +
        (cy + 4) +
        '" text-anchor="end" fill="var(--leaf)">' +
        stockLabel(i * stockStep) +
        '</text><text x="' +
        (r + 9) +
        '" y="' +
        (cy + 4) +
        '" fill="var(--gold)">' +
        unitLabel(unitMin + i * unitStep) +
        "</text>"
      )
    }).join("")
    const ticks = Math.min(count, Math.max(2, Math.floor((r - l) / 66) + 1), 6)
    const labels = Array.from({ length: ticks }, (_, j) => {
      const i = Math.round(((count - 1) * j) / Math.max(1, ticks - 1))
      return (
        '<text x="' +
        x(i) +
        '" y="' +
        (height - 8) +
        '" fill="var(--muted)" text-anchor="middle">' +
        shortDate(days[i].date) +
        "</text>"
      )
    }).join("")
    const bandWidth = (r - l) / Math.max(1, count - 1)
    const gaps = days
      .map((day, i) => {
        if (recorded(day)) return ""
        const a = Math.max(l, x(i) - bandWidth * 0.46)
        const b = Math.min(r, x(i) + bandWidth * 0.46)
        return (
          '<rect x="' +
          a +
          '" y="' +
          top +
          '" width="' +
          (b - a) +
          '" height="' +
          (bottom - top) +
          '" fill="url(#missing-day)"/>'
        )
      })
      .join("")
    const lines =
      segments("stock", y)
        .map((g) => {
          if (g.length === 1)
            return '<circle cx="' + g[0][0] + '" cy="' + g[0][1] + '" r="3" fill="var(--leaf)"/>'
          const path = "M" + g.map(([a, b]) => a + " " + b).join(" L")
          return (
            '<path d="' +
            path +
            " V" +
            bottom +
            " H" +
            g[0][0] +
            ' Z" fill="url(#leaf-fade)"/><path d="' +
            path +
            '" fill="none" stroke="var(--leaf)" stroke-width="2.6"/>'
          )
        })
        .join("") +
      segments("price", u)
        .map((g) => {
          let unit = "M" + g[0][0] + " " + g[0][1]
          for (let i = 1; i < g.length; i++) unit += " H" + g[i][0] + " V" + g[i][1]
          const marks = g
            .filter(([a, b, d], i) => !i || d !== g[i - 1][2] || b !== g[i - 1][1])
            .map(([a, b]) => '<circle cx="' + a + '" cy="' + b + '" r="3.4" fill="var(--gold)"/>')
            .join("")
          return '<path d="' + unit + '" fill="none" stroke="var(--gold)" stroke-width="2"/>' + marks
        })
        .join("")
    plot.innerHTML =
      '<svg aria-hidden="true" viewBox="0 0 ' +
      width +
      " " +
      height +
      '"><defs><linearGradient id="leaf-fade" x1="0" y1="0" x2="0" y2="1"><stop stop-color="var(--leaf)" stop-opacity=".26"/><stop offset="1" stop-color="var(--leaf)" stop-opacity=".018"/></linearGradient><pattern id="missing-day" width="6" height="6" patternUnits="userSpaceOnUse"><path d="M0 6L6 0" stroke="var(--muted)" opacity=".24"/></pattern></defs>' +
      grid +
      gaps +
      '<g class="dates">' +
      labels +
      '</g><g class="trends">' +
      lines +
      '</g><g id="plot-focus"></g></svg>'
    plot.setAttribute("aria-valuemax", count - 1)
    selectDay(current)
  }
  const available = days.some((day) => valid(day.price) || valid(day.stock))
  document.querySelector(".plot-tools").hidden = !available
  period.hidden = !available
  plot.classList.remove("scrubbing")
  if (available) {
    plot.setAttribute("role", "slider")
    plot.tabIndex = 0
    drawPlot()
    let frame, offset
    const observer = new ResizeObserver(() => {
      if (plot.clientWidth !== plotWidth || plot.clientHeight !== plotHeight) {
        offset = undefined
        requestAnimationFrame(() => {
          if (!signal.aborted) drawPlot()
        })
      }
    })
    observer.observe(plot)
    const scheme = new MutationObserver(drawPlot)
    scheme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-scheme"] })
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", drawPlot, { signal })
    signal.addEventListener("abort", () => {
      observer.disconnect()
      scheme.disconnect()
    })
    function pointer(e) {
      if (e.type === "pointerdown" && e.pointerType !== "mouse") plot.setPointerCapture(e.pointerId)
      if (offset === undefined || e.type === "pointerdown") offset = plot.getBoundingClientRect().left
      const i = Math.min(
        days.length - 1,
        Math.max(0, Math.round((e.clientX - offset - x(0)) / (x(1) - x(0)))),
      )
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        if (!signal.aborted && i !== current) selectDay(i)
      })

      plot.classList.add("scrubbing")
    }
    plot.addEventListener(
      "pointercancel",
      () => {
        cancelAnimationFrame(frame)
        offset = undefined
        plot.classList.remove("scrubbing")
        selectDay(days.length - 1)
      },
      { signal },
    )
    plot.addEventListener("pointermove", pointer, { signal })
    plot.addEventListener("pointerdown", pointer, { signal })
    plot.addEventListener(
      "pointerleave",
      (e) => {
        offset = undefined
        if (e.pointerType === "mouse") {
          cancelAnimationFrame(frame)
          plot.classList.remove("scrubbing")
          selectDay(days.length - 1)
        }
      },
      { signal },
    )
    plot.addEventListener(
      "keydown",
      (e) => {
        const i = { ArrowLeft: current - 1, ArrowRight: current + 1, Home: 0, End: days.length - 1 }[e.key]
        if (i !== undefined) {
          e.preventDefault()
          cancelAnimationFrame(frame)
          plot.classList.add("scrubbing")
          selectDay(i)
        }
      },
      { signal },
    )
    plot.addEventListener(
      "blur",
      () => {
        plot.classList.remove("scrubbing")
        selectDay(days.length - 1)
      },
      { signal },
    )
    many("#ranges button").forEach(
      (button) =>
        (button.onclick = () => {
          cancelAnimationFrame(frame)
          plot.classList.remove("scrubbing")
          days = part.days.slice(-Number(button.dataset.range))
          current = days.length - 1
          plot.addEventListener(
            "blur",
            () => {
              plot.classList.remove("scrubbing")
              selectDay(days.length - 1)
            },
            { signal },
          )
          many("#ranges button").forEach((b) => b.setAttribute("aria-pressed", b === button))
          drawPlot()
        }),
    )
    el("csv").onclick = () => {
      const link = document.createElement("a")
      const data = [
        "date,stock,unit_price_usd,prices_as_of",
        ...days.map((d) => [d.date, d.stock, d.price, d.prices_as_of].join(",")),
      ]
      link.href = URL.createObjectURL(new Blob([data.join("\r\n")], { type: "text/csv" }))
      link.download = part.lcsc + "-" + days[0].date + "-to-" + days.at(-1).date + ".csv"
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 1000)
    }
  } else {
    el("qty-diff").textContent = el("usd-diff").textContent = el("asof").textContent = ""
    plot.removeAttribute("role")
    plot.removeAttribute("tabindex")
    plot.textContent = "Historical observations unavailable"
    el("qty-day").textContent = fmt(part?.stock)
    el("usd-day").textContent = price(part?.price)
    el("plot-note").textContent = "No historical observations for this part."
  }
}
