// Mirrors backend/app/services/finance/stock.py so the UI preview can never disagree with the server.

export interface PoolInput {
  imported: number; // what the sheet says now
  accepted: number; // what the admin last confirmed
  allocated: number;
  reflected: number; // allocations confirmed as already deducted in the sheet
  adjustments: number;
}

export function availableQty(p: PoolInput): number {
  const effectiveSheet = Math.min(p.imported, p.accepted); // decreases apply at once, increases are held
  return Math.max(effectiveSheet + p.adjustments - (p.allocated - p.reflected), 0);
}

export interface DecisionPreview {
  expectedSheet: number;
  unexplained: number;
  needsAcknowledgement: boolean;
  availableAfter: number;
}

/** What recording a decision (accept the sheet + mark some allocations as already deducted) implies. */
export function previewDecision(p: PoolInput, reflectedNow: number): DecisionPreview {
  const expectedSheet = p.accepted - reflectedNow;
  const unexplained = p.imported - expectedSheet;
  const after: PoolInput = { ...p, accepted: p.imported, reflected: p.reflected + reflectedNow };
  return {
    expectedSheet,
    unexplained,
    needsAcknowledgement: unexplained !== 0,
    availableAfter: availableQty(after),
  };
}
