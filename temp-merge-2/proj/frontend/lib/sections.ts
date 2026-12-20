// Navigation structure: six top-level areas, existing screens as tabs inside them.

export interface SectionDef {
  key: string;
  label: string;
  tabs: { href: string; label: string }[];
}

export const SECTIONS: SectionDef[] = [
  { key: "dashboard", label: "Dashboard", tabs: [{ href: "/", label: "Dashboard" }] },
  {
    key: "orders",
    label: "Orders",
    tabs: [
      { href: "/orders", label: "Orders" },
      { href: "/matching/review", label: "Needs matching" },
      { href: "/sourcing", label: "Sourcing requests" },
    ],
  },
  {
    key: "hisaab",
    label: "Vendor Hisaab",
    tabs: [
      { href: "/vendors", label: "Balances" },
      { href: "/payments", label: "Payments" },
      { href: "/ledger", label: "Ledger" },
    ],
  },
  { key: "whatsapp", label: "WhatsApp", tabs: [{ href: "/whatsapp", label: "WhatsApp" }] },
  {
    key: "stock",
    label: "Inventory / Stock",
    tabs: [
      { href: "/inventory", label: "Inventory" },
      { href: "/inventory/reconciliation", label: "Stock reconciliation" },
      { href: "/matching/mappings", label: "Product mappings" },
    ],
  },
  {
    key: "settings",
    label: "Settings",
    tabs: [
      { href: "/settings", label: "Overview" },
      { href: "/integrations/daraz", label: "Daraz" },
      { href: "/integrations/sheets", label: "Google Sheets" },
    ],
  },
];

function matches(pathname: string, href: string): boolean {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

/** The most specific tab that matches, across all sections (e.g. Reconciliation beats Inventory). */
export function locate(pathname: string): { section: SectionDef; tab: string } | null {
  let best: { section: SectionDef; tab: string } | null = null;
  for (const section of SECTIONS) {
    for (const tab of section.tabs) {
      if (matches(pathname, tab.href) && (best === null || tab.href.length > best.tab.length)) {
        best = { section, tab: tab.href };
      }
    }
  }
  return best;
}

