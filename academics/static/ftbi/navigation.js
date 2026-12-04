const portalMenu = document.querySelector(".portal-menu-toggle");
const portalLinks = document.getElementById("portal-nav-links");

if (portalMenu && portalLinks) {
  portalLinks.querySelector("[aria-current='page']")?.closest("details")?.setAttribute("open", "");
  portalMenu.hidden = false;
  portalLinks.dataset.collapsed = "true";

  portalMenu.addEventListener("click", () => {
    const opening = portalMenu.getAttribute("aria-expanded") === "false";
    portalMenu.setAttribute("aria-expanded", String(opening));
    portalLinks.dataset.collapsed = String(!opening);
  });
}

const finder = document.getElementById("portal-finder");
const findButton = document.querySelector(".portal-find-button");

if (finder && findButton && typeof finder.showModal === "function") {
  const query = document.getElementById("portal-finder-query");
  const results = document.getElementById("portal-finder-results");
  const status = document.getElementById("portal-finder-status");
  const courseSearch = document.getElementById("portal-finder-course");
  const links = document.querySelectorAll(".portal-nav a[href], .account-link[href]");
  const destinations = new Map();

  for (const link of links) {
    if (!link.getAttribute("href")) continue;
    const title = link.textContent.trim();
    const group = link.closest("details")?.querySelector("summary")?.textContent
      ?? link.closest(".portal-nav-operations")?.querySelector(".portal-nav-label")?.textContent
      ?? "";
    const searchable = [title, group, link.dataset.searchTerms].join(" ").toLowerCase();
    destinations.set(link.href, { href: link.href, title, group, searchable });
  }
  const pages = Array.from(destinations.values());

  function showMatches() {
    const words = query.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const matches = pages.filter(({ searchable }) => words.every(word => searchable.includes(word)));
    const items = matches.slice(0, 12).map(({ href, title, group }) => {
      const item = document.createElement("li");
      const anchor = document.createElement("a");
      const name = document.createElement("span");
      name.textContent = title;
      anchor.href = href;
      anchor.append(name);
      if (group) {
        const context = document.createElement("small");
        context.textContent = group;
        anchor.append(context);
      }
      item.append(anchor);
      return item;
    });
    results.replaceChildren(...items);
    status.textContent = !words.length ? "Start typing to search your portal pages."
      : !matches.length ? "No matching pages."
      : matches.length > items.length ? `Showing ${items.length} of ${matches.length} matching pages.`
      : `${matches.length} matching ${matches.length === 1 ? "page" : "pages"}.`;
    const contentUrl = new URL(courseSearch.href);
    contentUrl.searchParams.delete("q");
    if (query.value.trim()) contentUrl.searchParams.set("q", query.value.trim());
    courseSearch.href = contentUrl;
  }

  function openFinder() {
    if (finder.open) return;
    query.value = "";
    showMatches();
    finder.showModal();
    query.focus();
  }

  findButton.hidden = false;
  findButton.addEventListener("click", openFinder);
  finder.addEventListener("close", () => findButton.focus());
  finder.addEventListener("keydown", event => {
    if (event.key === "Escape") {
      event.preventDefault();
      finder.close();
    }
  });
  query.addEventListener("input", showMatches);
  query.addEventListener("keydown", event => {
    const firstResult = results.querySelector("a");
    if (event.key === "ArrowDown" && firstResult) {
      event.preventDefault();
      firstResult.focus();
    }
  });
  document.addEventListener("keydown", event => {
    if (event.key.toLowerCase() !== "k" || event.altKey || !(event.ctrlKey || event.metaKey) || event.defaultPrevented
        || event.target.closest("input, textarea, select, [contenteditable], dialog")) return;
    event.preventDefault();
    openFinder();
  });
}
