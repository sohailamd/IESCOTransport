document.querySelectorAll('input[type="password"]').forEach((field, index) => {
  if (!field.id) field.id = `password-${index}`;
  const wrapper = document.createElement("span");
  wrapper.className = "password-control";
  field.before(wrapper);
  wrapper.append(field);
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "password-toggle";
  toggle.setAttribute("aria-controls", field.id);
  toggle.setAttribute("aria-label", "Show password");
  toggle.setAttribute("aria-pressed", "false");
  toggle.title = "Show password";
  toggle.innerHTML = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/><path class="eye-slash" d="m3 3 18 18"/></svg>';
  toggle.addEventListener("click", () => {
    const show = field.type === "password";
    field.type = show ? "text" : "password";
    toggle.setAttribute("aria-pressed", String(show));
    toggle.setAttribute("aria-label", show ? "Hide password" : "Show password");
    toggle.title = show ? "Hide password" : "Show password";
  });
  wrapper.append(toggle);
});

const themeRoot = document.documentElement;
const styleSetting = document.querySelector("[data-style-setting]");
const modeSetting = document.querySelector("[data-mode-setting]");
const themeFeedback = document.querySelector("[data-theme-feedback]");

function saveAppearance(key, value) {
  try {
    localStorage.setItem(key, value);
    return true;
  } catch {
    return false;
  }
}

function setColorMode(mode) {
  themeRoot.dataset.theme = mode;
  if (modeSetting) modeSetting.value = mode;
  const saved = saveAppearance("iesco-theme", mode);
  if (themeFeedback) themeFeedback.textContent = saved ? "Color mode saved." : "Color mode applied for this page.";
}

if (styleSetting) styleSetting.value = themeRoot.dataset.style || "classic";
if (modeSetting) modeSetting.value = themeRoot.dataset.theme;
styleSetting?.addEventListener("change", () => {
  themeRoot.dataset.style = styleSetting.value;
  const saved = saveAppearance("iesco-style", styleSetting.value);
  if (styleSetting.value === "oasel") setColorMode("dark");
  themeFeedback.textContent = saved ? "Theme saved." : "Theme applied for this page.";
});
modeSetting?.addEventListener("change", () => setColorMode(modeSetting.value));
document.querySelector("[data-theme-toggle]")?.addEventListener("click", () => {
  setColorMode(themeRoot.dataset.theme === "dark" ? "light" : "dark");
});

const sidebarToggles = [...document.querySelectorAll("[data-sidebar-toggle]")];
const navGroups = [...document.querySelectorAll("[data-nav-group]")];
const desktopSidebar = window.matchMedia("(min-width: 741px)");
const expandedNavState = new Map();

for (const group of navGroups) {
  const key = "iesco-nav-" + group.dataset.navGroup;
  try {
    const saved = localStorage.getItem(key);
    if (saved !== null && !group.querySelector(".active")) group.open = saved === "open";
  } catch {}
  expandedNavState.set(group, group.open);
  group.querySelector("summary").addEventListener("click", () => {
    expandedNavState.set(group, !group.open);
    saveAppearance(key, group.open ? "closed" : "open");
  });
  for (const link of group.querySelectorAll("a")) {
    link.title = link.lastChild.textContent.trim();
  }
}

function updateSidebar() {
  const collapsed = desktopSidebar.matches && themeRoot.dataset.sidebar === "collapsed";
  const label = collapsed ? "Expand sidebar" : "Collapse sidebar";
  for (const toggle of sidebarToggles) {
    toggle.setAttribute("aria-expanded", String(!collapsed));
    toggle.setAttribute("aria-label", label);
    toggle.title = label;
  }
  for (const group of navGroups) group.open = collapsed || expandedNavState.get(group);
}

for (const toggle of sidebarToggles) {
  toggle.addEventListener("click", () => {
    const collapsed = themeRoot.dataset.sidebar !== "collapsed";
    themeRoot.dataset.sidebar = collapsed ? "collapsed" : "expanded";
    saveAppearance("iesco-sidebar", themeRoot.dataset.sidebar);
    updateSidebar();
    document.querySelector(collapsed ? ".sidebar-rail-toggle" : ".sidebar-toggle")?.focus();
  });
}
desktopSidebar.addEventListener("change", updateSidebar);
updateSidebar();

const menu = document.querySelector("[data-menu]");
menu?.addEventListener("click", () => {
  const open = document.querySelector("#sidebar").classList.toggle("open");
  menu.setAttribute("aria-expanded", String(open));
});

document.querySelectorAll("[data-confirm]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (!window.confirm(form.dataset.confirm)) event.preventDefault();
  });
});
document.querySelector("[data-print]")?.addEventListener("click", () => window.print());

const input = document.querySelector("#quick-search");
const results = document.querySelector("#search-results");
let timeout;
let active;
function closeSearch() {
  clearTimeout(timeout);
  active?.abort();
  if (results) results.hidden = true;
}
document.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k" && input) {
    event.preventDefault();
    input.focus();
  }
  if (event.key === "Escape") closeSearch();
});
document.addEventListener("pointerdown", (event) => {
  if (!event.target.closest(".global-search")) closeSearch();
});
input?.addEventListener("input", () => {
  closeSearch();
  const query = input.value.trim();
  if (query.length < 2) return;
  timeout = setTimeout(async () => {
    active = new AbortController();
    try {
      const response = await fetch("/search/?q=" + encodeURIComponent(query), {signal: active.signal});
      if (!response.ok || !response.headers.get("Content-Type")?.includes("application/json")) return;
      const data = await response.json();
      results.replaceChildren();
      for (const record of data.results) {
        const link = document.createElement("a");
        link.href = "/vehicles/" + record.id + "/?" + new URLSearchParams({ list_query: new URLSearchParams({ q: query }).toString() });
        if (record.photo) {
          const img = document.createElement("img");
          img.alt = "";
          img.src = "/files/" + record.photo + "/";
          link.append(img);
        }
        const detail = document.createElement("span");
        const name = document.createElement("strong");
        name.textContent = record.registration + " · " + record.vehicle;
        const info = document.createElement("small");
        info.textContent = [record.office, record.status, record.purpose].filter(Boolean).join(" \u00b7 ");
        detail.append(name);
        if (record.model_year) {
          const year = document.createElement("small");
          year.textContent = record.model_year;
          detail.append(year);
        }
        detail.append(info);
        link.append(detail);
        results.append(link);
      }
      if (!data.results.length) {
        const empty = document.createElement("p");
        empty.textContent = "No matching vehicles";
        results.append(empty);
      }
      results.hidden = false;
    } catch (error) {
      if (error.name !== "AbortError") results.hidden = true;
    }
  }, 180);
});

const officeTree = document.querySelector("[data-office-tree]");
officeTree?.addEventListener("click", (event) => {
  const toggle = event.target.closest(".tree-toggle");
  if (!toggle) return;
  const opening = toggle.getAttribute("aria-expanded") === "false";
  toggle.setAttribute("aria-expanded", String(opening));
  toggle.textContent = opening ? "− Collapse" : "＋ Expand";
  const closed = [];
  for (const row of officeTree.querySelectorAll("tr[data-depth]")) {
    const level = Number(row.dataset.depth);
    while (closed.length && closed.at(-1) >= level) closed.pop();
    row.hidden = closed.length > 0;
    if (row.querySelector("[aria-expanded=false]")) closed.push(level);
  }
});

const officeExport = document.querySelector("[data-office-export]");
if (officeExport) {
  const all = officeExport.querySelector("[data-select-offices]");
  const rows = [...officeExport.querySelectorAll('[name="office"]')];
  all.disabled = rows.length === 0;
  all.addEventListener("change", () => rows.forEach(row => { row.checked = all.checked; }));
  officeExport.addEventListener("change", (event) => {
    if (event.target.name !== "office") return;
    const count = rows.filter(row => row.checked).length;
    all.checked = count === rows.length;
    all.indeterminate = count > 0 && count < rows.length;
  });
}

const calendarMonths = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
document.querySelectorAll("[data-date-calendar]").forEach((field) => {
  const picker = document.createElement("input");
  picker.type = "date";
  if (picker.type !== "date" || typeof picker.showPicker !== "function") return;
  picker.className = "native-calendar";
  picker.tabIndex = -1;
  picker.setAttribute("aria-hidden", "true");

  const wrapper = document.createElement("span");
  wrapper.className = "date-calendar";
  field.before(wrapper);

  const button = document.createElement("button");
  button.type = "button";
  button.textContent = "📅";
  button.title = "Open calendar";
  const label = field.labels?.[0]?.textContent.trim().replace(/:$/, "");
  button.setAttribute("aria-label", label ? "Open calendar for " + label : "Open calendar");
  wrapper.append(field, button, picker);

  button.addEventListener("click", () => {
    const value = field.value.trim();
    const fmt = field.dataset.dateFormat || "%d/%b/%Y";
    const tokens = fmt.match(/%[dmbY]/g);
    const parts = value.split(/[\/-]/);
    const values = {};
    tokens.forEach((token, index) => { values[token] = parts[index]; });
    const month = values["%b"] ? calendarMonths.findIndex(name => name.toLowerCase() === values["%b"].toLowerCase()) + 1 : Number(values["%m"]);
    picker.value = values["%Y"] && month && values["%d"] ? `${values["%Y"]}-${String(month).padStart(2,"0")}-${values["%d"].padStart(2,"0")}` : "";
    picker.showPicker();
  });
  picker.addEventListener("change", () => {
    const [year, month, day] = picker.value.split("-");
    const fmt = field.dataset.dateFormat || "%d/%b/%Y";
    field.value = picker.value ? fmt.replace("%d", day).replace("%m", month).replace("%b", calendarMonths[Number(month)-1]).replace("%Y", year) : "";
    field.dispatchEvent(new Event("change", { bubbles: true }));
    field.focus();
  });
});

function enableTableSort(table) {
  const headerRow = table.tHead?.rows[0];
  const body = table.tBodies[0];
  const summary = table.classList.contains("age-summary");
  if (!headerRow || !body || headerRow.cells.length < 2 || headerRow.querySelector(".table-sort")) return;

  const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });
  const months = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
  const sortValue = (cell) => {
    const value = cell.textContent.trim();
    if (summary && cell.cellIndex > 0 && value === "-") return "0";
    const date = /^(\d{2})\/([a-z]{3})\/(\d{4})(.*)$/i.exec(value);
    if (date) {
      const month = months.indexOf(date[2].toLowerCase());
      if (month >= 0) return date[3] + "-" + String(month + 1).padStart(2, "0") + "-" + date[1] + date[4];
    }
    return value;
  };

  [...headerRow.cells].forEach((header, index) => {
    const label = header.textContent.trim();
    if (!label || label === "Select" || header.querySelector("input, button, a")) return;

    const button = document.createElement("button");
    button.type = "button";
    button.className = "table-sort table-sort-button";
    button.append(label + " ");
    const arrow = document.createElement("span");
    arrow.setAttribute("aria-hidden", "true");
    arrow.textContent = "↕";
    button.append(arrow);
    header.replaceChildren(button);
    button.addEventListener("click", () => {
      const descending = header.getAttribute("aria-sort") === "ascending";
      const compare = (a, b) => {
        const left = sortValue(a.cells[index]);
        const right = sortValue(b.cells[index]);
        if (left === "" || left === "—") return right === "" || right === "—" ? 0 : 1;
        if (right === "" || right === "—") return -1;
        return (descending ? -1 : 1) * collator.compare(left, right);
      };
      const rows = [...body.rows].filter(row => row.cells.length === headerRow.cells.length);
      if (summary) {
        for (const section of table.tBodies) {
          const subtotal = section.querySelector(".summary-total");
          if (!subtotal) continue;
          [...section.rows]
            .filter(row => row !== subtotal && row.cells.length === headerRow.cells.length)
            .sort(compare)
            .forEach(row => section.insertBefore(row, subtotal));
        }
      } else if (body.hasAttribute("data-office-tree")) {
        const roots = [];
        const stack = [];
        for (const row of rows) {
          const depth = Number(row.dataset.depth);
          while (stack.length && stack.at(-1).depth >= depth) stack.pop();
          const node = { row, depth, children: [] };
          (stack.at(-1)?.children ?? roots).push(node);
          stack.push(node);
        }
        const pending = roots.sort((a, b) => compare(a.row, b.row)).reverse();
        while (pending.length) {
          const node = pending.pop();
          body.append(node.row);
          pending.push(...node.children.sort((a, b) => compare(b.row, a.row)));
        }
      } else {
        rows.sort(compare).forEach(row => body.append(row));
      }

      for (const cell of headerRow.cells) {
        cell.removeAttribute("aria-sort");
        const indicator = cell.querySelector(".table-sort-button span");
        if (indicator) indicator.textContent = "↕";
      }
      header.setAttribute("aria-sort", descending ? "descending" : "ascending");
      arrow.textContent = descending ? "↓" : "↑";
    });
  });
}

document.querySelectorAll("table").forEach(enableTableSort);

if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
  const formatter = new Intl.NumberFormat();
  const counters = [...document.querySelectorAll("[data-count-up]")]
    .map((element) => ({ element, total: Number(element.dataset.countUp) }))
    .filter(({ total }) => Number.isSafeInteger(total) && total > 0);
  if (counters.length) {
    const start = performance.now();
    const tick = (now) => {
      const progress = Math.min(1, (now - start) / 650);
      const eased = 1 - (1 - progress) ** 3;
      for (const { element, total } of counters) {
        element.textContent = formatter.format(Math.round(total * eased));
      }
      if (progress < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }
}

const vehicleOptions = document.querySelector("[data-vehicle-options]");
function finishOptionEdit() {
  vehicleOptions.elements.option_original.value = "";
  vehicleOptions.elements.option_field.disabled = false;
  vehicleOptions.querySelector('[type="submit"]').textContent = "Add option";
  vehicleOptions.querySelector("[data-cancel-option]").hidden = true;
}

if (vehicleOptions) {
  document.querySelector("#vehicle-options").addEventListener("click", (event) => {
    const remove = event.target.closest("[data-delete-option]");
    if (remove) {
      const value = remove.dataset.deleteOption;
      if (!window.confirm(`Delete "${value}" from future selections? Existing vehicle records will be preserved.`)) return;
      const form = document.createElement("form");
      form.method = "post";
      form.setAttribute("action", vehicleOptions.getAttribute("action") || window.location.pathname);
      const fields = {csrfmiddlewaretoken: vehicleOptions.elements.csrfmiddlewaretoken.value,
        action: "delete_vehicle_option", option_field: remove.closest("[data-option-list]").dataset.optionList,
        option_value: value};
      for (const [name, value] of Object.entries(fields)) {
        const input = document.createElement("input");
        input.type = "hidden"; input.name = name; input.value = value; form.append(input);
      }
      document.body.append(form); form.submit(); return;
    }
    const edit = event.target.closest("[data-edit-option]");
    if (edit) {
      const group = edit.closest("[data-option-list]");
      vehicleOptions.elements.option_field.value = group.dataset.optionList;
      vehicleOptions.elements.option_field.dispatchEvent(new Event("change"));
      vehicleOptions.elements.option_field.disabled = true;
      vehicleOptions.elements.option_original.value = edit.dataset.editOption;
      vehicleOptions.elements.option_value.value = edit.dataset.editOption;
      vehicleOptions.querySelector('[type="submit"]').textContent = "Save changes to all matching vehicles";
      vehicleOptions.querySelector("[data-cancel-option]").hidden = false;
      vehicleOptions.elements.option_value.focus();
      vehicleOptions.elements.option_value.select();
    } else if (event.target.closest("[data-cancel-option]")) {
      finishOptionEdit();
      vehicleOptions.elements.option_value.value = "";
    }
  });
}

vehicleOptions?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = new FormData(vehicleOptions);
  data.set("option_field", vehicleOptions.elements.option_field.value);
  const button = vehicleOptions.querySelector("button[type=submit]");
  const valueInput = vehicleOptions.elements.option_value;
  const feedback = document.querySelector("[data-option-feedback]");
  button.disabled = true;
  feedback.hidden = false;
  feedback.className = "notice";
  feedback.textContent = "Saving…";
  try {
    const response = await fetch(vehicleOptions.getAttribute("action") || window.location.href, {
      method: "POST", body: data, headers: { Accept: "application/json" },
    });
    if (!response.headers.get("Content-Type")?.includes("application/json")) throw new Error();
    const result = await response.json();
    if (result.level === "error") feedback.classList.add("error");
    feedback.textContent = result.message;
    if (result.level === "success") {
      const group = [...document.querySelectorAll("[data-option-list]")]
        .find((list) => list.dataset.optionList === data.get("option_field"));
      if (group) {
        group.querySelector("summary").textContent = group.dataset.label + " (" + result.values.length + ")";
        const items = result.values.map((value) => {
          const li = document.createElement("li");
          const count = result.counts[String(value)] || 0;
          li.append(`${value} — ${count} vehicle${count === 1 ? "" : "s"} `);
          const edit = document.createElement("button");
          edit.type = "button";
          edit.dataset.editOption = value;
          edit.textContent = "Edit";
          const remove = document.createElement("button");
          remove.type = "button"; remove.dataset.deleteOption = value; remove.textContent = "Delete";
          li.append(edit, " ", remove);
          return li;
        });
        group.querySelector("ul").replaceChildren(...items);
      }
      if (valueInput.value === data.get("option_value")) valueInput.value = "";
      if (data.get("option_original")) finishOptionEdit();
    }
  } catch {
    feedback.classList.add("error");
    feedback.textContent = "Could not confirm the save. Check your session and try again.";
  } finally {
    button.disabled = false;
    valueInput.focus({ preventScroll: true });
  }
});

const rowSelectionAnchors = new WeakMap();
document.addEventListener("click", (event) => {
  const checkbox = event.target.closest('tbody input[type="checkbox"]:is([name="vehicle"],[name="entry"])');
  if (!checkbox || checkbox.disabled) return;
  const body = checkbox.closest("tbody");
  const anchor = rowSelectionAnchors.get(body);
  if (event.shiftKey && anchor) {
    const checkboxes = [...body.querySelectorAll('input[type="checkbox"]:is([name="vehicle"],[name="entry"]):enabled')]
      .filter((input) => input.name === checkbox.name && input.form === checkbox.form && !input.closest("tr").hidden);
    const first = checkboxes.indexOf(anchor);
    const last = checkboxes.indexOf(checkbox);
    if (first >= 0 && last >= 0) {
      for (const input of checkboxes.slice(Math.min(first, last), Math.max(first, last) + 1)) {
        if (input.checked === checkbox.checked) continue;
        input.checked = checkbox.checked;
        input.dispatchEvent(new Event("change", { bubbles: true }));
      }
    }
  }
  rowSelectionAnchors.set(body, checkbox);
});

const dashboardLayouts = [...document.querySelectorAll("[data-dashboard-layout]")];
const resetDashboard = document.querySelector("[data-reset-dashboard]");
const dashboardEditKey = "iesco-dashboard-edit";
const dashboardEditSetting = document.querySelector("[data-dashboard-edit-setting]");
const finishDashboard = document.querySelector("[data-finish-dashboard]");
let dashboardEditing = false;
try { dashboardEditing = localStorage.getItem(dashboardEditKey) === "on"; } catch {}

if (dashboardEditSetting) {
  dashboardEditSetting.checked = dashboardEditing;
  dashboardEditSetting.addEventListener("change", () => {
    saveAppearance(dashboardEditKey, dashboardEditSetting.checked ? "on" : "off");
  });
}

if (resetDashboard) resetDashboard.closest("[data-layout-controls]").hidden = !dashboardEditing;
finishDashboard?.addEventListener("click", () => {
  dashboardEditing = false;
  saveAppearance(dashboardEditKey, "off");
  finishDashboard.closest("[data-layout-controls]").hidden = true;
  document.querySelectorAll(".dashboard-box-controls").forEach((controls) => controls.remove());
});

for (const layout of dashboardLayouts) {
  const key = "iesco-dashboard-" + layout.dataset.dashboardLayout;
  const defaults = [...layout.children].filter((box) => box.hasAttribute("data-dashboard-box"));
  const byId = new Map(defaults.map((box) => [box.dataset.dashboardBox, box]));
  let dragging = null;

  function saveDashboardOrder() {
    const ids = [...layout.children].filter((box) => box.hasAttribute("data-dashboard-box"))
      .map((box) => box.dataset.dashboardBox);
    saveAppearance(key, JSON.stringify(ids));
  }

  function moveDashboardBox(box, target) {
    if (!target || target === box || target.parentElement !== layout) return;
    if (box.compareDocumentPosition(target) & Node.DOCUMENT_POSITION_FOLLOWING) target.after(box);
    else target.before(box);
    saveDashboardOrder();
  }

  try {
    const saved = JSON.parse(localStorage.getItem(key));
    if (Array.isArray(saved)) {
      for (const id of new Set(saved)) {
        const box = byId.get(id);
        if (box) layout.append(box);
      }
      for (const box of defaults) if (!saved.includes(box.dataset.dashboardBox)) layout.append(box);
    }
  } catch {}

  if (!dashboardEditing) continue;

  for (const box of defaults) {
    const title = box.querySelector("h2, :scope.metric > div")?.textContent.trim();
    const label = box.getAttribute("aria-label") || title || "dashboard panel";
    const controls = document.createElement("div");
    controls.className = "dashboard-box-controls";
    const handle = document.createElement("button");
    handle.type = "button";
    handle.draggable = true;
    handle.textContent = "⠿";
    handle.title = "Drag or use the arrow keys to move " + label;
    handle.setAttribute("aria-label", handle.title);
    handle.addEventListener("dragstart", (event) => {
      dragging = box;
      event.dataTransfer.effectAllowed = "move";
      event.dataTransfer.setData("text/plain", box.dataset.dashboardBox);
      box.classList.add("dashboard-dragging");
    });
    handle.addEventListener("dragend", () => {
      box.classList.remove("dashboard-dragging");
      dragging = null;
    });
    const move = (forward) => {
      moveDashboardBox(box, forward ? box.nextElementSibling : box.previousElementSibling);
    };
    handle.addEventListener("keydown", (event) => {
      if (!["ArrowUp", "ArrowLeft", "ArrowDown", "ArrowRight"].includes(event.key)) return;
      event.preventDefault();
      move(event.key === "ArrowDown" || event.key === "ArrowRight");
      handle.focus({preventScroll: true});
    });
    controls.append(handle);
    for (const forward of [false, true]) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = forward ? "↓" : "↑";
      button.title = "Move " + label + (forward ? " later" : " earlier");
      button.setAttribute("aria-label", button.title);
      button.addEventListener("click", () => {
        move(forward);
        button.focus({preventScroll: true});
      });
      controls.append(button);
    }
    box.prepend(controls);
  }
  layout.addEventListener("dragover", (event) => {
    if (dragging) {
      event.preventDefault();
      event.dataTransfer.dropEffect = "move";
    }
  });
  layout.addEventListener("drop", (event) => {
    if (!dragging) return;
    event.preventDefault();
    let target = event.target;
    while (target && target !== layout && target.parentElement !== layout) target = target.parentElement;
    moveDashboardBox(dragging, target);
  });
  resetDashboard?.addEventListener("click", () => {
    layout.append(...defaults);
    try { localStorage.removeItem(key); } catch {}
  });
}

const dashboardGrid = document.querySelector('[data-dashboard-layout="panels"]');
if (dashboardGrid && "ResizeObserver" in window) {
  const desktop = window.matchMedia("(min-width: 741px)");
  const cards = [...dashboardGrid.children];
  const categoryCard = dashboardGrid.querySelector('[data-dashboard-box="category"]');
  const categoryDetails = categoryCard?.querySelector(".dashboard-category-more");
  const visibleCategories = categoryCard?.querySelector(":scope > .dashboard-ranking");
  const extraCategories = categoryDetails?.querySelector(".dashboard-ranking");
  const categorySummary = categoryDetails?.querySelector("summary");
  const categoryRows = visibleCategories && extraCategories
    ? [...visibleCategories.children, ...extraCategories.children] : [];

  function setVisibleCategories(count) {
    if (!categoryRows.length || visibleCategories.children.length === count) return;
    visibleCategories.append(...categoryRows.slice(0, count));
    extraCategories.append(...categoryRows.slice(count));
    const remaining = categoryRows.length - count;
    categoryDetails.hidden = remaining === 0;
    categorySummary.textContent = "Show " + remaining + " more " + (remaining === 1 ? "category" : "categories");
  }

  function fillCategoryCard(height) {
    if (!categoryRows.length) return;
    // Fit complete rows, including room for the Show more control.
    for (let count = 6; count <= categoryRows.length; count++) {
      setVisibleCategories(count);
      if (categoryCard.getBoundingClientRect().height > height + 0.5) {
        setVisibleCategories(count - 1);
        break;
      }
    }
  }

  let layoutFrame = 0;

  function placeCard(card) {
    // Reserve the card height plus an 8px gutter independently in each column.
    card.style.gridRowEnd = "span " + Math.ceil(card.getBoundingClientRect().height + 8);
  }

  function packDashboard() {
    dashboardGrid.classList.toggle("dashboard-packed", desktop.matches);
    categoryCard?.classList.remove("dashboard-category-matched");
    categoryCard?.style.removeProperty("height");
    if (!categoryDetails?.open) setVisibleCategories(5);
    if (!desktop.matches) {
      for (const card of cards) card.style.removeProperty("grid-row-end");
      return;
    }

    // Measure the natural layout first so matching is independent of the previous height.
    for (const card of cards) placeCard(card);
    if (!categoryCard || categoryDetails?.open) return;

    const category = categoryCard.getBoundingClientRect();
    let bestOverlap = 0;
    let matchingHeight = 0;
    for (const card of cards) {
      if (card === categoryCard || card.classList.contains("dashboard-wide")) continue;
      const bounds = card.getBoundingClientRect();
      if (bounds.left < category.right && bounds.right > category.left) continue;
      const overlap = Math.min(bounds.bottom, category.bottom) - Math.max(bounds.top, category.top);
      if (overlap > bestOverlap) {
        bestOverlap = overlap;
        matchingHeight = bounds.height;
      }
    }
    if (matchingHeight) {
      fillCategoryCard(matchingHeight);
      categoryCard.style.height = matchingHeight + "px";
      categoryCard.classList.add("dashboard-category-matched");
      placeCard(categoryCard);
    }
  }

  function scheduleDashboardPack() {
    if (layoutFrame) return;
    layoutFrame = requestAnimationFrame(() => {
      layoutFrame = 0;
      packDashboard();
    });
  }
  const dashboardResize = new ResizeObserver(scheduleDashboardPack);
  cards.forEach((card) => dashboardResize.observe(card));
  new MutationObserver(scheduleDashboardPack).observe(dashboardGrid, { childList: true });
  categoryDetails?.addEventListener("toggle", scheduleDashboardPack);
  desktop.addEventListener("change", scheduleDashboardPack);
  packDashboard();
}

document.querySelectorAll("[data-hide-categories]").forEach((button) => {
  const categories = button.closest("details");
  button.hidden = false;
  button.addEventListener("click", () => {
    categories.open = false;
    categories.querySelector("summary").focus();
  });
});

const modelPurposeData = document.querySelector("#model-purpose-values");
const modelPurposeSelect = document.querySelector("#id_model");
const modelPurposePreview = document.querySelector("#model-purpose-preview");
if (modelPurposeData && modelPurposeSelect && modelPurposePreview) {
  const purposes = JSON.parse(modelPurposeData.textContent);
  const showPurpose = () => {
    const key = modelPurposeSelect.value.toLowerCase();
    modelPurposePreview.textContent = (Object.hasOwn(purposes, key) && purposes[key]) || "Not assigned";
  };
  modelPurposeSelect.addEventListener("change", showPurpose);
  showPurpose();
}


// Alphabetical choices throughout the app; preserve office hierarchy and numeric lists.
function alphabetizeSelect(select) {
  if (select.hasAttribute("data-office-typeahead")) return;
  const options = [...select.options];
  const placeholders = options.filter(option => !option.value || option.value === "__all__" || /^(all\b|select\b|not assigned|not recorded|---------)/i.test(option.textContent.trim()));
  const choices = options.filter(option => !placeholders.includes(option));
  if (choices.length < 2 || choices.every(option => /^\d+(?:\.\d+)?$/.test(option.textContent.trim()))) return;
  const selected = select.value;
  choices.sort((a,b) => a.textContent.trim().localeCompare(b.textContent.trim(), undefined, {sensitivity:"base", numeric:true}));
  select.replaceChildren(...placeholders, ...choices);
  select.value = selected;
}
document.querySelectorAll("select").forEach(alphabetizeSelect);

// Separate office selectors by type; submit the most specific selected office.
document.querySelectorAll("select[data-office-typeahead]").forEach(original => {
  if (original.disabled || original.name === "destination") return;
  const options = [...original.options];
  const types = JSON.parse(original.dataset.officeTypes || "{}");
  const parents = JSON.parse(original.dataset.officeParents || "{}");
  const entries = options.filter(option => option.value).map(option => ({
    id: option.value, parent: option.dataset.officeParent || parents[option.value] || "",
    type: option.dataset.officeType || types[option.value] || "Other",
    name: option.textContent.replace(/^[\s\u21b3]+/u, "")
  }));
  const byId = new Map(entries.map(entry => [entry.id, entry]));
  const category = entry => {
    const type = entry.type.toLowerCase();
    if (type === "division") return "Division";
    if (type === "sub-division" || type === "sub division") return "Sub-Division";
    if (["department", "departments", "directorate"].includes(type)) {
      let parent = byId.get(entry.parent), seen = new Set();
      while (parent && !seen.has(parent.id)) {
        seen.add(parent.id);
        if (["department", "departments", "directorate"].includes(parent.type.toLowerCase())) return "Formation / User";
        parent = byId.get(parent.parent);
      }
      return "Department";
    }
    return entry.type;
  };
  entries.forEach(entry => { entry.group = category(entry); });
  const container = document.createElement("span");
  container.className = "office-type-boxes";
  const label = original.closest("label");
  const anchor = label || original;
  anchor.before(container);
  anchor.hidden = true;
  original.hidden = true;
  original.dataset.officeSource = "true";
  const groups = ["Division", "Sub-Division", "Department", "Formation / User"];
  const controls = new Map();
  let selected = original.value;
  for (const group of new Set(groups)) {
    if (!entries.some(entry => entry.group === group)) continue;
    const fieldLabel = document.createElement("label");
    fieldLabel.append(group === "Department" ? "Departments" : group === "Formation / User" ? "Department subsection" : group);
    const control = document.createElement("select");
    control.setAttribute("aria-label", group);
    control.setAttribute("data-office-source", "type-filter");
    fieldLabel.append(control); container.append(fieldLabel);
    controls.set(group, control);
  }
  const isUnder = (entry, ancestor) => {
    const seen = new Set();
    while (entry && !seen.has(entry.id)) {
      if (entry.id === ancestor) return true;
      seen.add(entry.id); entry = byId.get(entry.parent);
    }
    return false;
  };
  function refresh() {
    const division = controls.get("Division")?.value;
    const department = controls.get("Department")?.value;
    for (const [group, control] of controls) {
      const previous = control.value;
      const available = entries.filter(entry => entry.group === group &&
        (group !== "Sub-Division" || !division || isUnder(entry, division)) &&
        (group !== "Formation / User" || !department || isUnder(entry, department)));
      control.replaceChildren(new Option("All / Select " + group.toLowerCase(), ""),
        ...available.map(entry => new Option(entry.name, entry.id)));
      alphabetizeSelect(control);
      control.value = available.some(entry => entry.id === previous) ? previous : "";
      control.dispatchEvent(new Event("change", { bubbles: false }));
    }
  }
  let refreshing = true;
  refresh();
  const current = byId.get(selected);
  if (current) {
    let entry = current, seen = new Set();
    while (entry && !seen.has(entry.id)) {
      seen.add(entry.id);
      if (controls.has(entry.group)) controls.get(entry.group).value = entry.id;
      entry = byId.get(entry.parent);
    }
    refresh();
  }
  refreshing = false;
  for (const [group, control] of controls) control.addEventListener("change", () => {
    if (refreshing) return;
    refreshing = true;
    const id = control.value;
    if (id) {
      const opposite = group === "Division" || group === "Sub-Division" ? ["Department", "Formation / User"] :
        group === "Department" || group === "Formation / User" ? ["Division", "Sub-Division"] : [];
      opposite.forEach(key => { if (controls.has(key)) controls.get(key).value = ""; });
    }
    if (group === "Division") { if (controls.has("Sub-Division")) controls.get("Sub-Division").value = ""; }
    if (group === "Department") { if (controls.has("Formation / User")) controls.get("Formation / User").value = ""; }
    refresh();
    original.value = id || controls.get("Sub-Division")?.value || controls.get("Formation / User")?.value || controls.get("Division")?.value || controls.get("Department")?.value || "";
    original.dispatchEvent(new Event("change", { bubbles: true }));
    refreshing = false;
  });
  original.addEventListener("invalid", event => { event.preventDefault(); controls.values().next().value?.focus(); });
});

// Shared dropdown listbox keeps keyboard matches visible throughout the app.
document.querySelectorAll("select:not([multiple]):not([data-office-source])").forEach((select, number) => {
  if (select.size > 1) return;
  const labelElement = select.labels?.[0];
  const labelText = labelElement ? [...labelElement.childNodes].filter(node => node.nodeType === Node.TEXT_NODE).map(node => node.textContent).join(" ").trim() : "";
  const wrapper = document.createElement("span");
  wrapper.className = "office-picker";
  select.before(wrapper);
  wrapper.append(select);
  select.hidden = true;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "office-picker-button";
  button.id = `office-picker-${number}`;
  button.setAttribute("role", "combobox");
  button.setAttribute("aria-haspopup", "listbox");
  button.setAttribute("aria-expanded", "false");
  button.setAttribute("aria-label", labelText || select.getAttribute("aria-label") || select.name || "Select option");
  button.disabled = select.disabled;
  const list = document.createElement("span");
  list.className = "office-picker-list";
  list.id = `office-list-${number}`;
  list.setAttribute("role", "listbox");
  list.setAttribute("aria-label", button.getAttribute("aria-label"));
  list.hidden = true;
  button.setAttribute("aria-controls", list.id);
  wrapper.append(button, list);
  const options = [...select.options];
  let officeTypeFilter = "";
  const typeMap = JSON.parse(select.dataset.officeTypes || "{}");
  const optionType = option => option.dataset.officeType || typeMap[option.value] || "";
  const parentMap = JSON.parse(select.dataset.officeParents || "{}");
  const parentOf = option => option.dataset.officeParent || parentMap[option.value] || "";
  const byValue = new Map(options.map(option => [option.value, option]));
  const rootOf = option => {
    let current = option, seen = new Set();
    while (current && parentOf(current) && byValue.has(parentOf(current)) && !seen.has(current.value)) {
      seen.add(current.value); current = byValue.get(parentOf(current));
    }
    return current?.value || option.value;
  };
  let parentFilter = "", parentSelect;
  const allowedOption = option => !!option && (!officeTypeFilter || !option.value || optionType(option) === officeTypeFilter)
    && (!parentFilter || !option.value || rootOf(option) === parentFilter);
  let typeSelect;
  if (!select.disabled && select.hasAttribute("data-office-typeahead") && select.name !== "destination") {
    const typeLabel = document.createElement("label");
    typeLabel.className = "office-type-filter";
    typeLabel.append("Office type");
    typeSelect = document.createElement("select");
    typeSelect.setAttribute("aria-label", "Office type");
    typeSelect.append(new Option("All office types", ""));
    [...new Set(options.map(optionType).filter(Boolean))].sort().forEach(type => typeSelect.append(new Option(type, type)));
    typeLabel.append(typeSelect);
    const container = document.createElement("span");
    container.className = "office-selection-boxes";
    const parentLabel = select.closest("label");
    if (parentLabel && parentLabel.contains(wrapper)) {
      parentLabel.before(container); container.append(typeLabel, parentLabel);
    } else {
      wrapper.before(container); container.append(typeLabel, wrapper);
    }
    const groupLabel = document.createElement("label");
    groupLabel.append("Department / Parent office");
    parentSelect = document.createElement("select");
    parentSelect.setAttribute("aria-label", "Department or parent office");
    groupLabel.append(parentSelect);
    typeLabel.after(groupLabel);
    function updateParents() {
      const previous = parentSelect.value;
      parentSelect.replaceChildren(new Option("All parent offices", ""));
      const roots = new Set(options.filter(option => option.value && (!officeTypeFilter || optionType(option) === officeTypeFilter)).map(rootOf));
      for (const option of options) {
        if (roots.has(option.value)) parentSelect.append(new Option(option.textContent.trim(), option.value));
      }
      parentSelect.value = roots.has(previous) ? previous : "";
      parentFilter = parentSelect.value;
    }
    parentSelect.addEventListener("change", () => {
      parentFilter = parentSelect.value;
      items.forEach((item, index) => { item.hidden = !allowedOption(options[index]); });
      const target = options.findIndex(option => option.value === parentFilter);
      choose(target >= 0 ? target : options.findIndex(option => !option.value));
      close();
    });
    updateParents();
    typeSelect.addEventListener("change", () => {
      officeTypeFilter = typeSelect.value;
      updateParents();
      items.forEach((item, index) => { item.hidden = !allowedOption(options[index]); });
      if (!allowedOption(options[select.selectedIndex])) choose(options.findIndex(option => !option.value));
      close();
    });
  }
  const items = options.map((option, index) => {
    const item = document.createElement("span");
    item.className = "office-picker-option";
    item.id = `${list.id}-${index}`;
    item.setAttribute("role", "option");
    item.setAttribute("aria-disabled", String(option.disabled));
    item.textContent = option.textContent;
    item.title = option.title;
    item.addEventListener("mousedown", event => event.preventDefault());
    item.addEventListener("click", () => {
      if (option.disabled) return;
      choose(index); close(); button.focus();
    });
    list.append(item);
    return item;
  });
  let typed = "", lastKeyAt = 0;
  function sync() {
    button.disabled = select.disabled;
    button.setAttribute("aria-required", String(select.required));
    button.textContent = (options[select.selectedIndex]?.textContent || "Select option").trim();
    items.forEach((item, index) => item.setAttribute("aria-selected", String(index === select.selectedIndex)));
    if (!list.hidden && select.selectedIndex >= 0) {
      button.setAttribute("aria-activedescendant", items[select.selectedIndex].id);
      items[select.selectedIndex].scrollIntoView({ block: "nearest" });
    }
  }
  function open() {
    list.hidden = false;
    button.setAttribute("aria-expanded", "true");
    sync();
  }
  function close() {
    list.hidden = true; typed = "";
    button.setAttribute("aria-expanded", "false");
    button.removeAttribute("aria-activedescendant");
  }
  function choose(index) {
    if (select.disabled || index < 0 || options[index].disabled || !allowedOption(options[index])) return;
    select.selectedIndex = index; sync();
    select.dispatchEvent(new Event("input", { bubbles: true }));
    select.dispatchEvent(new Event("change", { bubbles: true }));
  }
  button.addEventListener("click", () => list.hidden ? open() : close());
  button.addEventListener("blur", close);
  select.addEventListener("change", sync);
  select.addEventListener("invalid", event => {
    event.preventDefault(); button.focus(); open();
    button.setAttribute("aria-invalid", "true");
    button.title = select.validationMessage;
  });
  select.addEventListener("change", () => {
    button.removeAttribute("aria-invalid"); button.title = "";
  });
  new MutationObserver(sync).observe(select, { attributes: true, attributeFilter: ["disabled", "required"] });
  labelElement?.addEventListener("click", event => {
    if (event.target === labelElement) button.focus();
  });
  select.form?.addEventListener("reset", () => setTimeout(sync, 0));
  button.addEventListener("keydown", event => {
    if (select.disabled || event.ctrlKey || event.metaKey || event.altKey || event.isComposing) return;
    if (event.key === "Escape" || event.key === "Tab") { close(); return; }
    if (event.key === "Enter" || (event.key === " " && !typed)) {
      event.preventDefault(); list.hidden ? open() : close(); return;
    }
    if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
      event.preventDefault(); typed = ""; open();
      const direction = event.key === "ArrowUp" || event.key === "End" ? -1 : 1;
      let index = event.key === "Home" ? 0 : event.key === "End" ? options.length - 1 : select.selectedIndex + direction;
      while (index >= 0 && index < options.length && (options[index].disabled || !allowedOption(options[index]))) index += direction;
      if (index >= 0 && index < options.length) choose(index);
      return;
    }
    if (event.key.length !== 1 || !/[\p{L}\p{N} ]/u.test(event.key)) return;
    event.preventDefault();
    const now = Date.now(), key = event.key.toLocaleLowerCase();
    if (now - lastKeyAt > 900) typed = "";
    typed = typed === key ? key : typed + key;
    lastKeyAt = now;
    const find = prefix => {
      const start = select.selectedIndex + (prefix.length === 1 ? 1 : 0);
      for (let step = 0; step < options.length; step++) {
        const index = (start + step + options.length) % options.length;
        const name = options[index].textContent.replace(/^[\s\u21b3]+/u, "").toLocaleLowerCase();
        if (!options[index].disabled && allowedOption(options[index]) && name.startsWith(prefix)) return index;
      }
      return -1;
    };
    let index = find(typed);
    if (index < 0 && typed.length > 1) { typed = key; index = find(typed); }
    open();
    if (index >= 0) choose(index);
  });
  sync();
});


// Download exports without leaving the page, with a persistent status panel.
const exportPanel = document.createElement("section");
exportPanel.className = "export-progress-panel";
exportPanel.setAttribute("aria-label", "Export progress");
exportPanel.setAttribute("aria-live", "polite");
exportPanel.hidden = true;
document.body.append(exportPanel);
async function downloadWithProgress(url, options = {}, label = "Report") {
  exportPanel.hidden = false;
  const task = document.createElement("div");
  task.className = "export-progress-task";
  const title = document.createElement("strong"); title.textContent = `Preparing ${label}`;
  const status = document.createElement("span"); status.textContent = "Generating file…";
  const bar = document.createElement("progress"); bar.removeAttribute("value");
  const close = document.createElement("button"); close.type = "button"; close.textContent = "×";
  close.setAttribute("aria-label", "Dismiss export status"); close.hidden = true;
  close.addEventListener("click", () => { task.remove(); exportPanel.hidden = !exportPanel.children.length; });
  task.append(title, close, status, bar); exportPanel.append(task);
  try {
    const response = await fetch(url, { credentials: "same-origin", ...options });
    const disposition = response.headers.get("Content-Disposition") || "";
    if (!response.ok || !/attachment/i.test(disposition)) throw new Error("The export was not generated. Check your session and export selections, then try again.");
    const length = Number(response.headers.get("Content-Length"));
    const chunks = []; let received = 0;
    if (response.body) {
      const reader = response.body.getReader();
      while (true) {
        const {done, value} = await reader.read();
        if (done) break;
        chunks.push(value); received += value.length;
        if (length > 0) {
          bar.max = length; bar.value = received;
          status.textContent = `Receiving file: ${Math.min(100, Math.round(received / length * 100))}%`;
        } else status.textContent = `Receiving file: ${Math.ceil(received / 1024)} KB`;
      }
    } else chunks.push(await response.blob());
    const blob = new Blob(chunks, {type: response.headers.get("Content-Type") || "application/octet-stream"});
    const utfName = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
    const plainName = /filename="?([^";]+)"?/i.exec(disposition);
    const filename = utfName ? decodeURIComponent(utfName[1]) : plainName?.[1] || "report";
    const objectURL = URL.createObjectURL(blob);
    const link = document.createElement("a"); link.href = objectURL; link.download = filename;
    document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(objectURL), 60000);
    title.textContent = `${label} ready`; status.textContent = "Download started.";
    bar.max = 100; bar.value = 100;
    setTimeout(() => { task.remove(); exportPanel.hidden = !exportPanel.children.length; }, 8000);
  } catch (error) {
    task.classList.add("export-failed"); title.textContent = "Export failed";
    status.textContent = error.message || "Could not download. Please try again."; bar.hidden = true;
  } finally { close.hidden = false; }
}
document.addEventListener("click", event => {
  const link = event.target.closest("a[href]");
  if (!link || event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || link.target === "_blank") return;
  const url = new URL(link.href, location.href);
  const format = url.searchParams.get("format");
  if (url.origin !== location.origin || !["xlsx", "pdf", "csv"].includes(format)) return;
  event.preventDefault();
  downloadWithProgress(url.href, {}, format === "xlsx" ? "Excel" : format.toUpperCase());
});
document.addEventListener("submit", event => {
  if (event.defaultPrevented) return;
  const form = event.target, submitter = event.submitter;
  const data = new FormData(form);
  if (submitter?.name) data.set(submitter.name, submitter.value);
  let format = data.get("format");
  if (data.get("action") === "vehicle_pdf") format = "pdf";
  if (!["xlsx", "pdf", "csv"].includes(format)) return;
  event.preventDefault();
  const url = new URL(form.getAttribute("action") || location.href, location.href);
  const options = {};
  if (form.method.toLowerCase() === "post") { options.method = "POST"; options.body = data; }
  else for (const [key, value] of data) url.searchParams.append(key, value);
  downloadWithProgress(url.href, options, format === "xlsx" ? "Excel" : format.toUpperCase());
});

document.querySelector("[data-bulk-transfer-url]")?.addEventListener("click", event => {
  const selected = [...document.querySelectorAll('input[name="vehicle"]:checked')];
  if (!selected.length) { alert("Select at least one vehicle to transfer."); return; }
  const form = document.createElement("form"); form.method = "post"; form.action = event.currentTarget.dataset.bulkTransferUrl;
  const token = document.querySelector('[name="csrfmiddlewaretoken"]')?.value;
  for (const [name, value] of [["csrfmiddlewaretoken", token], ...selected.map(input => ["vehicle", input.value])]) {
    const input = document.createElement("input"); input.type = "hidden"; input.name = name; input.value = value; form.append(input);
  }
  document.body.append(form); form.submit();
});


// Retain the sidebar position when following navigation links.
const sidebarNavigation = document.querySelector(".sidebar nav");
if (sidebarNavigation) {
  const positionKey = "iesco-sidebar-scroll";
  const settingsMenu = sidebarNavigation.querySelector(".settings-submenu");
  try {
    const state = sessionStorage.getItem("iesco-settings-expanded");
    if (settingsMenu && state !== null) settingsMenu.open = state === "true";
    const position = Number(sessionStorage.getItem(positionKey) || 0);
    sidebarNavigation.scrollTop = position;
    requestAnimationFrame(() => { sidebarNavigation.scrollTop = position; });
  } catch {}
  const savePosition = () => {
    try {
      sessionStorage.setItem(positionKey, String(sidebarNavigation.scrollTop));
      if (settingsMenu) sessionStorage.setItem("iesco-settings-expanded", String(settingsMenu.open));
    } catch {}
  };
  sidebarNavigation.addEventListener("scroll", savePosition, { passive: true });
  sidebarNavigation.addEventListener("click", event => {
    const link = event.target.closest("a");
    if (link) savePosition();
  });
  settingsMenu?.addEventListener("toggle", savePosition);
  window.addEventListener("pagehide", savePosition);
}

const selectAllAudit = document.querySelector("[data-select-audit-all]");
if (selectAllAudit) {
  const form = selectAllAudit.closest("form");
  const entries = [...form.querySelectorAll('input[name="entry"]')];
  const syncAuditSelection = () => {
    const count = entries.filter(entry => entry.checked).length;
    selectAllAudit.checked = entries.length > 0 && count === entries.length;
    selectAllAudit.indeterminate = count > 0 && count < entries.length;
    selectAllAudit.disabled = entries.length === 0;
  };
  selectAllAudit.addEventListener("change", () => {
    entries.forEach(entry => { entry.checked = selectAllAudit.checked; });
    syncAuditSelection();
  });
  form.addEventListener("change", event => {
    if (event.target.matches('input[name="entry"]')) syncAuditSelection();
  });
  syncAuditSelection();
}


// Back follows the user's previous active page, including its query and fragment.
if (!document.body.classList.contains("anonymous")) {
  const key = "iesco-page-history";
  let pages = [];
  const current = location.pathname + location.search + location.hash;
  try { pages = JSON.parse(sessionStorage.getItem(key) || "[]"); } catch {}
  pages = Array.isArray(pages) ? pages.filter(page => typeof page === "string" && page.startsWith("/") && !page.startsWith("//") && !/^\/(login|logout)\//.test(page)) : [];
  if (pages.at(-1) !== current) pages.push(current);
  pages = pages.slice(-80);
  const storePages = () => { try { sessionStorage.setItem(key, JSON.stringify(pages)); } catch {} };
  storePages();
  const buttons = [...document.querySelectorAll("main a, main button")].filter(element => /^(?:[←‹]\s*)?back$/i.test(element.textContent.trim()));
  if (!buttons.length && location.pathname !== "/") {
    const button = document.createElement("button"); button.type = "button"; button.className = "button global-back"; button.textContent = "← Back";
    const heading = document.querySelector("main .heading");
    (heading || document.querySelector("main"))?.append(button);
    buttons.push(button);
  }
  buttons.forEach(button => {
    if (button.tagName === "BUTTON") button.type = "button";
    button.addEventListener("click", event => {
      event.preventDefault();
      if (pages.length < 2) return;
      pages.pop(); const target = pages.at(-1); storePages(); location.assign(target);
    });
    if (pages.length < 2) { button.setAttribute("aria-disabled", "true"); button.title = "No previous page in this tab"; }
  });
}

// Keep heading actions and Back together in one toolbar.
document.querySelectorAll("main .heading").forEach(heading => {
  const back = [...heading.querySelectorAll("a, button")].find(element => /^(?:[←‹]\s*)?back$/i.test(element.textContent.trim()));
  if (!back) return;
  let toolbar = [...heading.children].find(element => element.classList.contains("actions"));
  if (!toolbar) {
    toolbar = document.createElement("div"); toolbar.className = "actions";
    heading.append(toolbar);
  }
  [...heading.children].forEach(element => {
    if (element !== toolbar && element.matches("a, button")) toolbar.append(element);
  });
  toolbar.append(back);
  toolbar.classList.add("page-action-toolbar");
});

const aiQuestionForm = document.querySelector("[data-ai-search-form]");
aiQuestionForm?.addEventListener("submit", event => {
  if (event.defaultPrevented || !aiQuestionForm.checkValidity()) return;
  const button = aiQuestionForm.querySelector('button[type="submit"]');
  button.disabled = true; button.textContent = "Searching…";
  aiQuestionForm.querySelector("[data-ai-working]").hidden = false;
});
window.addEventListener("pageshow", () => {
  if (!aiQuestionForm) return;
  const button = aiQuestionForm.querySelector('button[type="submit"]');
  if (button.textContent === "Searching…") { button.disabled = false; button.textContent = "Ask AI"; aiQuestionForm.querySelector("[data-ai-working]").hidden = true; }
});

// Capture the page of the tab being signed out, including filters and section.
document.querySelectorAll("[data-signout-form]").forEach(form => {
  form.addEventListener("submit", () => {
    form.elements.return_to.value = location.pathname + location.search + location.hash;
  });
});
