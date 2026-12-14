;(() => {
  const header = document.querySelector(".site-header")
  if (!header) return
  const menus = [...header.querySelectorAll("details")]
  const scrolled = () => header.toggleAttribute("data-scrolled", window.scrollY > 4)
  addEventListener("scroll", scrolled, { passive: true })
  scrolled()
  for (const menu of menus) {
    menu.addEventListener("toggle", () => {
      if (menu.open) for (const other of menus) if (other !== menu) other.open = false
    })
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
      open.querySelector("summary").focus()
    },
    true,
  )
})()
