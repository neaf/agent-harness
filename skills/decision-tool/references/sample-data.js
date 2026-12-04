window.DECISION_DATA = {
  "id": "sample",
  "title": "Sample decisions",
  "generated": "2026-01-01",
  "intro": [
    "This sample uses invented data. It shows the shape of data.js and checks the template.",
    "Nothing here is a real decision."
  ],
  "overview": "<p class=\"small muted\">The overview can hold a table or a figure built from the same data as the steps.</p>",
  "sections": [
    { "key": "Q", "title": "Questions, answer once each" },
    { "key": "A", "title": "Pages", "note": "Invented" }
  ],
  "steps": [
    {
      "id": "Q1",
      "kind": "group",
      "section": "Q",
      "title": "Which rows count as linked?",
      "context": ["Invented question. A row counts when both of its fields are set."],
      "visual": "<figure class=\"chart\"><svg viewBox=\"0 0 760 120\" role=\"img\" aria-label=\"Rows with and without a second field\"><text class=\"svg-label\" x=\"0\" y=\"20\">Both fields set</text><rect x=\"300\" y=\"8\" width=\"300\" height=\"18\" rx=\"2\" fill=\"#1565a8\"/><text class=\"svg-value\" x=\"610\" y=\"22\">412</text><text class=\"svg-label\" x=\"0\" y=\"74\">One field empty</text><rect x=\"300\" y=\"62\" width=\"90\" height=\"18\" rx=\"2\" fill=\"#7b3fa6\"/><text class=\"svg-value\" x=\"400\" y=\"76\">124</text></svg><figcaption>Invented counts, 2026-01-01, sample data.</figcaption></figure>",
      "options": [
        { "letter": "A", "text": "Count only rows with both fields set.", "consequence": "Rows with one field empty drop out of the list." },
        { "letter": "B", "text": "Count every row.", "consequence": "The list grows by 124 rows, most of them half-linked." }
      ],
      "recommendation": { "letter": "A", "why": "A half-linked row looks linked when it is not." }
    },
    {
      "id": "A1",
      "kind": "item",
      "section": "A",
      "title": "Client list",
      "path": "app/pages/client_list.tsx",
      "follows": ["Q1"],
      "context": ["The list shows one line per client."],
      "details": [{ "label": "What it does today", "text": "Shows every linked row, so a client can appear twice." }],
      "tags": ["Invented tag"]
    },
    {
      "id": "A2",
      "kind": "item",
      "section": "A",
      "title": "Export screen",
      "path": "app/pages/export.tsx",
      "follows": ["Q1"],
      "context": ["The export writes the rows the list shows."],
      "options": [
        { "letter": "A", "text": "Keep the old rule for the export only.", "consequence": "The list and the export disagree until the next release." },
        { "letter": "B", "text": "Use the same rule as the list.", "consequence": "The export loses the half-linked rows." }
      ],
      "recommendation": { "letter": "B", "why": "One rule keeps the two screens in step." },
      "screens": [
        { "file": "screenshots/missing.png", "title": "Export screen", "caption": "The export button, with a capture that does not exist in this sample.", "page": "Exports, route /exports" }
      ]
    },
    {
      "id": "A3",
      "kind": "item",
      "section": "A",
      "title": "Three pages with no change",
      "confirm": "Confirm the three pages as listed, with no change.",
      "list": ["Settings page", "Help page", "Print page"]
    }
  ]
};
