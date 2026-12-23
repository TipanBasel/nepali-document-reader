"use strict";
// Text from a bill is always added with textContent or value, never as HTML.

const FIELDS = [
  ["seller_name", "Seller name", "विक्रेताको नाम"], ["seller_pan", "Seller PAN", "स्थायी लेखा नं."],
  ["buyer_name", "Buyer name", "क्रेताको नाम"], ["buyer_pan", "Buyer PAN", "स्थायी लेखा नं."],
  ["bill_number", "Bill number", "बीजक नं."], ["date_bs", "Date (BS)", "मिति"],
];
const AMOUNTS = [
  ["subtotal", "Subtotal", "जम्मा"], ["discount", "Discount", "छुट"],
  ["taxable", "Taxable amount", "करयोग्य रकम"], ["vat", "VAT 13%", "मू.अ.कर"],
  ["total", "Total", "कुल जम्मा"],
];
const ITEM = ["description", "quantity", "rate", "amount"];
const STATUS = { needs_review: "Please check", looks_good: "Looks good", approved: "Approved" };
const CHECK = { pass: "✓ OK", fail: "✕ Problem", skipped: "– Not checked" };

const $ = (id) => document.getElementById(id);
let current = null;   // the open bill
let changed = false;  // typed but not saved
let timer = 0;
let checkNumber = 0;

function element(tag, text = "", className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

function say(text, isError = false) {
  $("message").textContent = text;
  $("message").hidden = !text;
  $("message").classList.toggle("error", isError);
}

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("The program is not answering. Is it still running?");
  }
  if (response.ok) return response.status === 204 ? null : response.json();
  const body = await response.json().catch(() => ({}));
  if (typeof body.detail === "string") throw new Error(body.detail);
  const place = body.detail?.[0]?.loc?.filter((part) => !["body", "bill"].includes(part)).join(" ");
  throw new Error(place ? `Please correct this value: ${place}.` : "Something went wrong.");
}

const sendJson = (method, data) => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
});

// ---------- list ----------
async function loadList() {
  const bills = await api("/api/documents");
  $("list").replaceChildren(...bills.map((bill) => {
    const button = element("button");
    button.type = "button";
    button.setAttribute("aria-current", String(bill.id === current?.id));
    button.append(element("span", bill.seller_name || bill.filename),
      element("small", bill.total ? `Rs. ${bill.total}` : "No total found"),
      element("span", STATUS[bill.status], `badge ${bill.status}`));
    button.onclick = () => run(() => open(bill.id));
    const line = element("li");
    line.append(button);
    return line;
  }));
}

// ---------- form ----------
function makeInput(name, value, label, isNumber = false) {
  const input = element("input", "", isNumber ? "number" : "");
  input.name = name;
  input.value = value ?? "";
  input.setAttribute("aria-label", label);
  if (isNumber) input.inputMode = "decimal";
  return input;
}

function fieldRow([name, english, nepali], bill, isNumber) {
  const row = element("div", "", "field");
  row.dataset.field = name;
  const label = element("span", english);
  label.append(element("small", nepali));
  row.append(label, makeInput(name, bill[name], english, isNumber));
  if (current.unsure.includes(name) && current.status !== "approved") {
    row.classList.add("unsure");
    row.append(element("span", "The reader was not sure. Compare with the photo.", "note"));
  }
  return row;
}

function itemRow(item, place) {
  const row = element("tr");
  if (place) row.dataset.place = place;  // where this row is in the photo
  for (const name of ITEM) {
    const cell = element("td");
    cell.append(makeInput(name, item[name], name, name !== "description"));
    if (place && current.status !== "approved" && current.unsure.includes(`${place}.${name}`)) {
      cell.className = "unsure";
      cell.append(element("span", "Not sure. Compare with the photo.", "note"));
    }
    row.append(cell);
  }
  const remove = element("button", "×");
  remove.type = "button";
  remove.setAttribute("aria-label", "Remove this row");
  remove.onclick = () => { row.remove(); edited(); };
  const cell = element("td");
  cell.append(remove);
  row.append(cell);
  return row;
}

function toEnglishDigits(text) {
  return text.replace(/[०-९]/g, (digit) => String(digit.charCodeAt(0) - 0x966));
}
const words = (input) => input.value.trim() || null;
const number = (input) => toEnglishDigits(input.value).replace(/[,\s]/g, "") || null;

function readForm() {
  const bill = {};
  for (const [name] of FIELDS) {
    const value = words($("fields").querySelector(`[name=${name}]`));
    bill[name] = value && !name.endsWith("name") ? toEnglishDigits(value) : value;
  }
  for (const [name] of AMOUNTS) bill[name] = number($("amounts").querySelector(`[name=${name}]`));
  bill.items = [...$("items").rows].map((row) => {
    const get = (name) => row.querySelector(`[name=${name}]`);
    return { description: words(get("description")) ?? "", quantity: number(get("quantity")),
      rate: number(get("rate")), amount: number(get("amount")) };
  });
  return bill;
}

function showChecks(checks) {
  $("checks").replaceChildren(...checks.map((check) => {
    const line = element("li", "", check.status);
    line.append(element("b", CHECK[check.status]), ` ${check.name}: ${check.message}`);
    return line;
  }));
  const wrong = new Set(checks.filter((c) => c.status === "fail").flatMap((c) => c.fields));
  for (const row of document.querySelectorAll(".field")) {
    row.classList.toggle("wrong", wrong.has(row.dataset.field));
  }
  [...$("items").rows].forEach((row, i) => row.classList.toggle("wrong", wrong.has(`items.${i}`)));
}

function edited() {
  changed = true;
  clearTimeout(timer);
  timer = setTimeout(async () => {
    const mine = ++checkNumber;
    try {
      const checks = await api("/api/check", sendJson("POST", readForm()));
      if (mine === checkNumber) { showChecks(checks); say(""); }
    } catch (error) {
      if (mine === checkNumber) say(error.message, true);
    }
  }, 300);
}

function show(bill) {
  clearTimeout(timer);
  checkNumber += 1;  // ignore answers about the bill that was open before
  current = bill;
  changed = false;
  $("empty").hidden = Boolean(bill);
  $("review").hidden = !bill;
  $("marker").hidden = true;
  if (!bill) return;
  $("image").src = `/api/documents/${bill.id}/image`;
  $("unreadable").hidden = bill.extraction.readable || bill.status === "approved";
  $("filename").textContent = bill.filename;
  $("status").textContent = STATUS[bill.status];
  $("status").className = `badge ${bill.status}`;
  $("fields").replaceChildren(...FIELDS.map((field) => fieldRow(field, bill.bill, false)));
  $("amounts").replaceChildren(...AMOUNTS.map((field) => fieldRow(field, bill.bill, true)));
  // Places belong to the rows as they were first read. After rows are added or removed the
  // numbers no longer match, so then no place is shown.
  const sameRows = bill.bill.items.length === bill.extraction.bill.items.length;
  $("items").replaceChildren(...bill.bill.items.map(
    (item, i) => itemRow(item, sameRows ? `items.${i}` : "")));
  showChecks(bill.checks);
}

function markPlace(event) {
  const name = event.target.closest("tr")?.dataset.place ?? event.target.name;
  const box = current?.extraction.evidence[name]?.box;
  const marker = $("marker");
  marker.hidden = !box;
  if (!box) return;
  const { clientWidth: width, clientHeight: height } = $("image");
  marker.style.left = `${box.x * width - 6}px`;
  marker.style.top = `${box.y * height - 6}px`;
  marker.style.width = `${box.w * width + 12}px`;
  marker.style.height = `${box.h * height + 12}px`;
  const photo = $("photo");
  photo.scrollTop = box.y * height - photo.clientHeight / 2;
}

// ---------- actions ----------
async function run(action) {
  try {
    await action();
  } catch (error) {
    say(error.message, true);
  }
}

const mayLeave = () => !changed || confirm("Your changes are not saved. Leave this bill?");

async function open(id) {
  if (!mayLeave()) return;
  show(await api(`/api/documents/${id}`));
  say("");
  await loadList();
}

async function save(approve) {
  const id = current.id;
  const saved = await api(`/api/documents/${id}`, sendJson("PUT", { bill: readForm(), approve }));
  if (current?.id === id) show(saved);
  say(approve ? "Approved." : "Saved.");
  await loadList();
}

$("upload").onchange = (event) => run(async () => {
  const files = [...event.target.files];
  event.target.value = "";
  if (!files.length || !mayLeave()) return;
  changed = false;
  $("upload").disabled = true;
  $("upload-label").classList.add("busy");
  const problems = [];
  let last = null;
  for (const [index, file] of files.entries()) {
    say(`Reading photo ${index + 1} of ${files.length}. This takes a few seconds.`);
    const body = new FormData();
    body.append("file", file);
    try {
      last = await api("/api/documents", { method: "POST", body });
    } catch (error) {
      problems.push(`${file.name}: ${error.message}`);
    }
  }
  $("upload").disabled = false;
  $("upload-label").classList.remove("busy");
  if (last && mayLeave()) show(last);
  say(problems.join(" "), problems.length > 0);
  await loadList();
});
$("form").onsubmit = (event) => { event.preventDefault(); run(() => save(true)); };
$("save").onclick = () => run(() => save(false));
$("delete").onclick = () => run(async () => {
  if (!confirm("Delete this bill and its photo? This cannot be undone.")) return;
  await api(`/api/documents/${current.id}`, { method: "DELETE" });
  show(null);
  say("Deleted.");
  await loadList();
});
$("add-row").onclick = () => { $("items").append(itemRow({})); edited(); };
$("form").addEventListener("input", edited);
$("form").addEventListener("focusin", markPlace);
window.addEventListener("beforeunload", (event) => { if (changed) event.preventDefault(); });

run(loadList);
