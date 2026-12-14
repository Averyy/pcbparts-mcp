const pinout = document.querySelector(".po")
const viewButtons = pinout.querySelectorAll("[data-side]")
const pinButtons = pinout.querySelectorAll("button[data-pin]")
const terminals = pinout.querySelectorAll("details")
const frontText = pinout.querySelector(".reference-lead").innerHTML
const frontDescription = document.getElementById("po-desc").textContent
for (const control of viewButtons) {
  control.addEventListener("click", () => {
    const back = control.dataset.side === "back"
    if (pinout.hasAttribute("data-rear") === back) return
    const mold = pinout.querySelector(".po-mold")
    const face = pinout.querySelector(".po-face")
    const rear = pinout.querySelector(".po-back")
    for (const node of [mold, face, rear]) node.getAnimations().forEach((animation) => animation.cancel())
    pinout.toggleAttribute("data-rear", back)
    if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
      const timing = { duration: 320, easing: "cubic-bezier(.3,.1,.23,1)" }
      mold.animate(
        [
          { transform: "scaleX(1)" },
          { transform: "scaleX(.56) skewY(" + (back ? 3 : -3) + "deg)", offset: 0.5 },
          { transform: "scaleX(1)" },
        ],
        timing,
      )
      const outgoing = back ? face : rear
      const incoming = back ? rear : face
      outgoing.animate([{ opacity: 1 }, { opacity: 0, offset: 0.47 }, { opacity: 0 }], timing)
      incoming.animate([{ opacity: 0 }, { opacity: 0, offset: 0.43 }, { opacity: 1 }], timing)
    }
    for (const button of viewButtons) button.setAttribute("aria-pressed", String(button === control))
    for (const group of [pinButtons, terminals]) {
      const leads = Array.from(group)
      group[0].parentElement.append(...(back ? leads.reverse() : leads))
    }
    pinout.querySelector(".reference-lead").innerHTML = back
      ? "With the <strong>rounded back</strong> toward you and leads pointing down, read left to right."
      : frontText
    document.getElementById("po-desc").textContent = back
      ? "Rounded back, leads down. Pin 3 collector on the left, pin 2 base in the middle, pin 1 emitter on the right."
      : frontDescription
  })
}
pinButtons.forEach((button, i) => {
  const row = terminals[i]
  button.addEventListener("click", () => {
    row.open = !row.open
    if (row.open && row.getBoundingClientRect().bottom > window.innerHeight)
      row.scrollIntoView({ block: "nearest" })
  })
  row.addEventListener("toggle", () => button.setAttribute("aria-expanded", String(row.open)))
  for (const [el, other] of [
    [button, row],
    [row, button],
  ]) {
    el.addEventListener("pointerenter", (event) => {
      if (event.pointerType === "mouse") other.classList.add("linked")
    })
    el.addEventListener("pointerleave", () => other.classList.remove("linked"))
  }
})
