;(() => {
  const code = new URLSearchParams(location.search).get("part")
  const codes = document.currentScript.dataset.codes.split(" ")
  if (!code || codes.indexOf(code) <= 0) return
  const root = document.documentElement
  root.dataset.resolving = code
  const status = document.createElement("p")
  status.id = "variant-status"
  status.role = "status"
  status.textContent = "Loading " + code + "…"
  document.addEventListener("readystatechange", () => {
    if (document.readyState === "interactive") document.querySelector("main").before(status)
  })
  document.addEventListener("DOMContentLoaded", () => {
    const listing = document.querySelector("#listing-code, #part-link")
    const supply = document.querySelector(".supply")
    const model = document.querySelector("[data-model][aria-pressed=true]")
    if (
      listing?.getAttribute("href") === "/parts/?q=" + code &&
      (!supply || supply.dataset.code === code) &&
      (!model || model.dataset.model === code)
    ) {
      status.remove()
      delete root.dataset.resolving
    } else {
      const link = document.createElement("a")
      link.href = "/parts/?q=" + code
      link.textContent = "Search the catalog for " + code + " →"
      status.replaceChildren("Unable to load this variant. ", link)
    }
  })
})()
