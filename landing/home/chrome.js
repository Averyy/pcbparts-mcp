;(() => {
  const header = document.querySelector(".site-header")
  if (!header) return
  const root = document.documentElement
  const system = matchMedia("(prefers-color-scheme: dark)")
  const icon = header.querySelector(".site-bar > .theme-toggle")
  const toggle = header.querySelector(".menu-panel .theme-toggle")
  const isDark = () => (root.dataset.scheme ? root.dataset.scheme === "dark" : system.matches)
  function updateControls() {
    const dark = isDark()
    icon.title = dark ? "Switch to light theme" : "Switch to dark theme"
    icon.setAttribute("aria-label", icon.title)
    icon.dataset.icon = dark ? "sun" : "moon"
    toggle.setAttribute("aria-checked", String(dark))
  }
  function applyTheme(scheme) {
    root.dataset.scheme = scheme
    document.querySelector('meta[name="color-scheme"]').content = scheme
    const color = getComputedStyle(root).backgroundColor
    for (const tag of document.querySelectorAll('meta[name="theme-color"]')) tag.content = color
    updateControls()
  }
  function chooseTheme() {
    const scheme = isDark() ? "light" : "dark"
    applyTheme(scheme)
    try {
      localStorage.setItem("pcbparts-theme", scheme)
    } catch {}
  }
  addEventListener("pageshow", (event) => {
    if (!event.persisted) return
    try {
      const scheme = localStorage.getItem("pcbparts-theme")
      if (scheme === "light" || scheme === "dark") applyTheme(scheme)
    } catch {}
  })
  system.addEventListener("change", updateControls)
  updateControls()
  for (const button of [icon, toggle]) {
    button.hidden = false
    button.addEventListener("click", chooseTheme)
  }

  const menus = [...header.querySelectorAll(".site-guides, .site-menu")]
  const scrolled = () => header.toggleAttribute("data-scrolled", window.scrollY > 4)
  addEventListener("scroll", scrolled, { passive: true })
  scrolled()
  matchMedia("(max-width: 860px)").addEventListener("change", () => {
    for (const menu of menus) menu.open = false
  })
  for (const menu of menus) {
    menu.addEventListener("click", (event) => {
      if (event.target.closest("a")) menu.open = false
    })
  }
  const outside = (event) => {
    for (const menu of menus) if (menu.open && !menu.contains(event.target)) menu.open = false
  }
  document.addEventListener("click", outside)
  document.addEventListener("focusin", outside)
  document.addEventListener(
    "keydown",
    (event) => {
      if (event.key !== "Escape") return
      const open = menus.find((menu) => menu.open)
      if (!open) return
      event.preventDefault()
      open.open = false
      open.querySelector("summary").focus({ preventScroll: true })
    },
    true,
  )
})()
