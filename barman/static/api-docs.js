"use strict";
fetch("/openapi.json").then(r => r.json()).then(spec => {
  const container = document.getElementById("endpoints");
  for (const [path, methods] of Object.entries(spec.paths)) {
    for (const [method, operation] of Object.entries(methods)) {
      const section = document.createElement("section"); section.className = "panel";
      section.dataset.search = `${method} ${path} ${operation.summary || ""}`.toLowerCase();
      const heading = document.createElement("h2"); heading.textContent = `${method.toUpperCase()} ${path}`;
      const summary = document.createElement("p"); summary.textContent = operation.summary || "";
      section.append(heading, summary);
      if (operation.requestBody) { const pre = document.createElement("pre"); pre.textContent = JSON.stringify(operation.requestBody.content, null, 2); section.append(pre); }
      container.append(section);
    }
  }
  for (const [name, schema] of Object.entries(spec.components?.schemas || {})) { const heading = document.createElement("h2"); heading.textContent = name; const pre = document.createElement("pre"); pre.textContent = JSON.stringify(schema, null, 2); document.getElementById("schemas").append(heading, pre); }
  document.getElementById("filter").addEventListener("input", e => { const q = e.target.value.toLowerCase(); for (const section of container.children) section.hidden = !section.dataset.search.includes(q); });
}).catch(() => { document.getElementById("endpoints").textContent = "The API schema is temporarily unavailable."; });
