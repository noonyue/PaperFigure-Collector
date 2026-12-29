"use strict";
const records=JSON.parse(document.getElementById("report-data").textContent);
for(const element of document.querySelectorAll("[data-bi]")) {
  const record=records[Number(element.dataset.bi)];
  element.replaceChildren(PFC.content(record,record.original_text));
}
PFC.boot();
