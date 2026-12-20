"use client";

/**
 * Plain-language explanations of why "available" can differ from the spreadsheet quantity.
 * The examples are illustrative (fixed numbers) and are labelled as such.
 */

export function StockFormula({ formula }: { formula: string }) {
  return <p className="num rounded-md bg-ink/60 px-2.5 py-1.5 font-mono text-xs text-sky-200">{formula}</p>;
}

const EXAMPLES = [
  {
    title: "You allocate, but have not updated the sheet yet",
    sheet: "Sheet says 10",
    steps: ["You allocate 3 units to orders.", "You have not edited the sheet."],
    result: "Available = 10 − 3 = 7",
    why: "The sheet does not know about your 3 allocations, so we keep them reserved. A sync never releases them.",
  },
  {
    title: "You updated the sheet AFTER allocating",
    sheet: "Sheet changes 10 → 7",
    steps: ["You allocated 3 units earlier.", "Later you lowered the sheet to 7 (those 3 were taken out)."],
    result: "Until you confirm: 7 − 3 = 4. After you confirm “the sheet includes my 3”: 7",
    why: "We cannot tell if the drop already includes your 3. We use the lower number so you never oversell, and wait for you to confirm.",
  },
  {
    title: "You updated the sheet BEFORE allocating",
    sheet: "Sheet changes 10 → 7",
    steps: ["You lowered the sheet to 7 (e.g. 3 units sold elsewhere).", "Then you allocate 2 units."],
    result: "Available = 7 − 2 = 5",
    why: "The sheet could not include an allocation made after it was edited, so the 2 are reserved. Confirm the drop as a real change (not allocations).",
  },
  {
    title: "The sheet number goes UP",
    sheet: "Sheet changes 10 → 14",
    steps: ["You typed a higher number (restock, correction, or a typo)."],
    result: "Available stays 10 until you confirm the +4",
    why: "A spreadsheet edit never adds sellable stock by itself. You confirm that the extra 4 are real first.",
  },
];

export function StockExamples() {
  return (
    <div className="grid gap-3 md:grid-cols-2">
      {EXAMPLES.map((ex) => (
        <div key={ex.title} className="card-flat p-4">
          <p className="text-sm font-medium text-white">{ex.title}</p>
          <p className="num mt-1 text-xs font-semibold text-sky-300">{ex.sheet}</p>
          <ul className="mt-2 space-y-0.5 text-xs text-slate-400">
            {ex.steps.map((step) => (
              <li key={step}>• {step}</li>
            ))}
          </ul>
          <p className="num mt-2 rounded-md bg-ink/60 px-2.5 py-1.5 text-xs text-emerald-200">{ex.result}</p>
          <p className="mt-2 text-xs text-slate-500">{ex.why}</p>
        </div>
      ))}
    </div>
  );
}
