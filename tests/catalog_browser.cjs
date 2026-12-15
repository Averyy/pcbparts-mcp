const assert = require("node:assert/strict")
const { test } = require("node:test")
const { webkit } = require("playwright")

test("opening stock history keeps the part and the plot together on a phone", async () => {
  const browser = await webkit.launch()
  try {
    const page = await browser.newPage({
      viewport: { width: 390, height: 844 },
      isMobile: true,
      hasTouch: true,
    })
    await page.goto(new URL("/parts/?q=C92489", process.env.PREVIEW_URL || "http://127.0.0.1:4321").href)
    const trigger = page.getByRole("button", { name: /history.*C92489/ })
    await trigger.tap()
    const plot = page.getByRole("slider")
    await plot.locator("svg").first().waitFor()
    await page.evaluate(() => document.fonts.ready)
    assert.ok((await trigger.boundingBox()).y >= 0)
    const chart = await plot.boundingBox()
    assert.ok(chart.y + chart.height <= page.viewportSize().height)
  } finally {
    await browser.close()
  }
})

test("a board name can open its pinout when there is no matching catalog listing", async () => {
  const browser = await webkit.launch()
  try {
    const page = await browser.newPage()
    await page.goto(
      new URL("/parts/?q=ESP32-C3+SuperMini", process.env.PREVIEW_URL || "http://127.0.0.1:4321").href,
    )
    await page.locator("#rows:not([aria-busy])").waitFor({ state: "attached" })
    const guide = page.locator('main a[href="/parts/esp32-c3-supermini/"]')
    assert.ok(await guide.isVisible())
    await guide.click()
    assert.equal(new URL(page.url()).pathname, "/parts/esp32-c3-supermini/")
  } finally {
    await browser.close()
  }
})

test("the initial board estimate fits the displayed inventory", async (t) => {
  const browser = await webkit.launch()
  try {
    const page = await browser.newPage()
    await page.goto(
      new URL("/parts/esp32-devkitc-v4/", process.env.PREVIEW_URL || "http://127.0.0.1:4321").href,
    )
    if (!(await page.locator("#order-qty").isVisible())) return t.skip("This build has no price tiers")
    const available = Number((await page.locator("#qty-day").textContent()).replaceAll(",", ""))
    assert.ok(Number(await page.locator("#order-qty").inputValue()) <= available)
  } finally {
    await browser.close()
  }
})

test("a model search keeps that model selected in the wiring guide and pricing", async () => {
  const browser = await webkit.launch()
  try {
    const page = await browser.newPage()
    await page.goto(new URL("/parts/?q=SCD41", process.env.PREVIEW_URL || "http://127.0.0.1:4321").href)
    await page.locator("#reference-match").click()
    await page.waitForURL("**/scd4x/?part=C3659294", { waitUntil: "domcontentloaded" })
    assert.equal(await page.locator("#order-code").inputValue(), "C3659294")
    assert.equal(
      await page.locator('[data-model][aria-pressed="true"]').getAttribute("data-model"),
      "C3659294",
    )
  } finally {
    await browser.close()
  }
})

test("a variant link never shows another model's pins or stock while scripts load", async () => {
  const browser = await webkit.launch()
  try {
    const page = await browser.newPage()
    for (const [path, code, script, selector] of [
      ["ld2410", "C19723500", "supply", "[data-header=C5183132]"],
      ["scd4x", "C3659294", "supply", ".supply[data-code=C3659421]"],
      ["2n3904", "C900703", "supply", ".supply[data-code=C124482]"],
      ["kicad-footprints", "C7951", "kicad-guide", '#part-link[href*="C5423"]'],
    ]) {
      const url = new URL(
        "/parts/" + path + "/?part=" + code,
        process.env.PREVIEW_URL || "http://127.0.0.1:4321",
      )
      let release
      const gate = new Promise((resolve) => {
        release = resolve
      })
      const filter = "**/assets/" + script + ".js*"
      await page.route(filter, async (route) => {
        await gate
        await route.continue()
      })
      try {
        await page.goto(url.href, { waitUntil: "commit" })
        await page.locator("footer").waitFor({ state: "attached" })
        assert.equal(await page.locator(selector).isVisible(), false, path)
      } finally {
        release()
      }
      await page.waitForLoadState()
      await page.unroute(filter)
      assert.ok(
        await page.locator(`#listing-code[href*="${code}"], #part-link[href*="${code}"]`).isVisible(),
        path,
      )
    }
  } finally {
    await browser.close()
  }
})

test("the home demo and catalog agree and the results link preserves the query", async () => {
  const browser = await webkit.launch()
  try {
    const page = await browser.newPage({ viewport: { width: 640, height: 840 }, reducedMotion: "reduce" })
    const base = process.env.PREVIEW_URL || "http://127.0.0.1:4321"
    await page.goto(new URL("/", base).href)
    await page.evaluate(() => document.fonts.ready)
    const nav = page.locator("header .part-search")
    assert.ok(await nav.isVisible())
    assert.equal(
      await nav.evaluate((link) => {
        const content = document.createRange()
        content.selectNodeContents(link)
        return content.getClientRects().length
      }),
      1,
    )
    const query = page.locator("#q")
    assert.ok(await query.isVisible())
    await page.getByRole("button", { name: "RP2040", exact: true }).click()
    assert.equal(await query.inputValue(), "RP2040")
    await query.fill("C2913202")
    await query.press("Enter")
    await page.locator("#demo tbody tr").filter({ hasText: "C2913202" }).waitFor()
    await page.locator('#demo a[href*="q=C2913202"]').waitFor()
    const first = await page.locator("#demo tbody tr").first().innerText()
    await page.locator('#demo a[href*="q=C2913202"]').click()
    await page.waitForURL("**/parts/?q=C2913202")
    for (const column of [".price", ".stock", ".model strong"]) {
      assert.ok(
        first.includes(
          await page
            .locator(".row " + column)
            .first()
            .innerText(),
        ),
      )
    }
  } finally {
    await browser.close()
  }
})

test("an ESP32-S3 variant can be read with both quantity prices on a narrow screen", async () => {
  const browser = await webkit.launch()
  try {
    const page = await browser.newPage({
      viewport: { width: 320, height: 740 },
      isMobile: true,
      hasTouch: true,
    })
    await page.goto(
      new URL("/parts/esp32-s3-wroom-1-n16r8/#variants", process.env.PREVIEW_URL || "http://127.0.0.1:4321")
        .href,
    )
    await page.evaluate(() => document.fonts.ready)
    const row = page.locator("#variants tbody tr[aria-current=true]")
    assert.equal(await row.locator("td:visible").count(), 5)
    assert.ok(await page.locator(".variant-wrap").evaluate((el) => el.scrollWidth <= el.clientWidth))
  } finally {
    await browser.close()
  }
})
