const { chromium } = require("playwright")
const path = require("node:path")

const OUTPUT = process.argv[2] || path.join(__dirname, "..", "landing", "pcbparts-og.jpg")
const HOME = process.env.PREVIEW_URL || "http://127.0.0.1:4321/"
const CARD = `
.site-nav, .site-menu, .site-connect { display: none !important; }
.og-domain { font: 700 22px/1 'Space', monospace; color: #e8a94f; letter-spacing: .02em; }
.quick { visibility: hidden !important; }
#demo > :not(.line) { visibility: hidden !important; }
#headline { font-size: 64px !important; line-height: 1.08 !important; }
#strap { font-size: 23px !important; line-height: 1.4 !important; max-width: 760px !important; margin-left: auto !important; margin-right: auto !important; }
section.pitch { transform: translateY(36px); }
section.parts, #demo { transform: translateY(-28px); }
`

function prepare(css) {
  Object.defineProperty(Document.prototype, "hidden", { get: () => true, configurable: true })
  Object.defineProperty(Document.prototype, "visibilityState", { get: () => "hidden", configurable: true })
  const style = document.createElement("style")
  style.textContent = css
  new MutationObserver((_, observer) => {
    if (!document.head) return
    document.head.append(style)
    observer.disconnect()
  }).observe(document, { childList: true, subtree: true })
  document.addEventListener("DOMContentLoaded", () => {
    const domain = document.createElement("span")
    domain.className = "og-domain"
    domain.textContent = "pcbparts.dev"
    document.querySelector(".site-bar").append(domain)
  })
}

function settle() {
  for (const animation of document.getAnimations()) {
    animation.pause()
    animation.currentTime = 0
  }
  for (const part of document.querySelectorAll(".carrier .part")) {
    part.classList.toggle("active", part.dataset.index === "0")
    part.setAttribute("aria-pressed", "false")
  }
  document.querySelector("#demo").removeAttribute("aria-busy")
}

;(async () => {
  const browser = await chromium.launch()
  const context = await browser.newContext({
    viewport: { width: 1200, height: 630 },
    deviceScaleFactor: 2,
    reducedMotion: "reduce",
  })
  await context.addInitScript(prepare, CARD)
  const page = await context.newPage()
  await page.goto(HOME, { waitUntil: "networkidle" })
  await page.evaluate(() => document.fonts.ready)
  await page.evaluate(settle)
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  await page.screenshot({ path: OUTPUT, type: "jpeg", quality: 90 })
  await browser.close()
  console.log(`Wrote ${OUTPUT}`)
})()
