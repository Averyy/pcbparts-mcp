const one = (q, root = document) => root.querySelector(q)
const all = (q, root = document) => Array.from(root.querySelectorAll(q))
const fmt = (n) => Number(n).toLocaleString("en-US")
const money = (n) => (n == null ? "—" : "$" + Number(n).toFixed(4))
const escapeText = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";")
document.addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-clip]")
  if (!btn) return
  const label = btn.textContent,
    text = btn.dataset.clip || btn.previousElementSibling.textContent
  try {
    await navigator.clipboard.writeText(text)
    btn.textContent = "Copied ✓"
  } catch {
    window.prompt("Copy this text", text)
    return
  }
  btn.disabled = true
  setTimeout(() => {
    btn.disabled = false
    btn.textContent = label
  }, 1500)
})
async function findParts(params, signal) {
  const response = await fetch("/mcp/catalog/search?" + new URLSearchParams(params), { signal })
  if (response.status === 429) throw new Error("Too many lookups. Try again in a minute.")
  if (!response.headers.get("content-type")?.includes("application/json"))
    throw new Error("Catalog temporarily unavailable. Try again.")
  const result = await response.json()
  if (result.error) throw new Error(result.error)
  if (!response.ok || !Array.isArray(result.results)) throw new Error("Could not retrieve catalog results.")
  return result
}
function csvSave(filename, rows) {
  const cell = (v) => (typeof v === "string" && /^[\s]*[=+@-]/.test(v) ? "'" + v : String(v ?? ""))
  const text = rows.map((row) => row.map((v) => '"' + cell(v).replaceAll('"', '""') + '"').join(",")).join("\r\n")
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }))
  const link = document.createElement("a")
  link.href = url
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 5000)
}
