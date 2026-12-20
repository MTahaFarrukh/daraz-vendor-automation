"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { locate } from "@/lib/sections";

export function SectionTabs() {
  const pathname = usePathname();
  const found = locate(pathname);
  if (!found || found.section.tabs.length < 2) return null;
  return (
    <nav aria-label={`${found.section.label} sections`} className="mb-6 flex flex-wrap gap-1 border-b border-line/70">
      {found.section.tabs.map((tab) => {
        const active = tab.href === found.tab;
        return (
          <Link
            key={tab.href}
            href={tab.href}
            aria-current={active ? "page" : undefined}
            className={`-mb-px border-b-2 px-4 py-2.5 text-sm transition ${
              active ? "border-accent font-medium text-white" : "border-transparent text-slate-400 hover:text-slate-100"
            }`}
          >
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}
