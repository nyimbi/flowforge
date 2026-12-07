(() => {
  const root = document.documentElement;

  const toggle = document.getElementById("theme-toggle");
  if (toggle) {
    toggle.addEventListener("click", () => {
      const next = root.dataset.theme === "dark" ? "light" : "dark";
      root.dataset.theme = next;
      try { localStorage.setItem("ff-theme", next); } catch (_) {}
    });
  }

  const searchData = document.getElementById("site-search-data");
  const input = document.getElementById("site-search-input");
  const results = document.getElementById("site-search-results");
  if (searchData && input && results) {
    let entries = [];
    try { entries = JSON.parse(searchData.textContent || "[]"); } catch (_) {}
    let active = -1;

    const close = () => { results.hidden = true; active = -1; };

    const render = (query) => {
      const needle = query.trim().toLowerCase();
      results.replaceChildren();
      if (!needle) { close(); return; }
      const matches = entries.filter((entry) => (
        `${entry.title} ${entry.description || ""} ${(entry.headings || []).join(" ")}`
          .toLowerCase().includes(needle)
      )).slice(0, 8);
      if (!matches.length) {
        const empty = document.createElement("p");
        empty.className = "empty";
        empty.textContent = "No matching pages";
        results.appendChild(empty);
      } else {
        for (const entry of matches) {
          const link = document.createElement("a");
          link.href = entry.url;
          link.setAttribute("role", "option");
          const strong = document.createElement("strong");
          strong.textContent = entry.title;
          const span = document.createElement("span");
          span.textContent = entry.description || "";
          link.append(strong, span);
          results.appendChild(link);
        }
      }
      results.hidden = false;
      active = -1;
    };

    input.addEventListener("input", (event) => render(event.target.value));
    input.addEventListener("keydown", (event) => {
      const links = Array.from(results.querySelectorAll("a"));
      if (event.key === "Escape") { close(); input.blur(); }
      if (event.key === "ArrowDown" && links.length) {
        event.preventDefault();
        active = Math.min(active + 1, links.length - 1);
        links[active].focus();
      }
      if (event.key === "ArrowUp" && links.length) {
        event.preventDefault();
        active = Math.max(active - 1, 0);
        links[active].focus();
      }
    });
    document.addEventListener("click", (event) => {
      if (!event.target.closest(".search-wrap")) close();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "/" && !/^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName)) {
        event.preventDefault();
        input.focus();
      }
    });
  }

  for (const block of document.querySelectorAll("article pre")) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "copy-button";
    button.textContent = "Copy";
    button.addEventListener("click", async () => {
      const code = block.querySelector("code");
      if (!code) return;
      try {
        await navigator.clipboard.writeText(code.textContent || "");
        button.textContent = "Copied";
      } catch (_) {
        button.textContent = "Failed";
      }
      setTimeout(() => { button.textContent = "Copy"; }, 1500);
    });
    block.appendChild(button);
  }

  const links = Array.from(document.querySelectorAll(".toc a"));
  if (links.length && "IntersectionObserver" in window) {
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        const id = entry.target.id;
        for (const link of links) {
          link.classList.toggle("active", link.getAttribute("href") === `#${id}`);
        }
      }
    }, { rootMargin: "-100px 0px -70% 0px" });
    for (const heading of document.querySelectorAll("article h2[id], article h3[id]")) {
      observer.observe(heading);
    }
  }
})();
