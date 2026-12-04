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
