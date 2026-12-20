"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { ApiError, apiFetch } from "@/lib/api";
import type { User } from "@/lib/types";

const navigation = [
  {
    heading: "Overview",
    items: [{ href: "/", label: "Dashboard" }],
  },
  {
    heading: "Operations",
    items: [
      { href: "/orders", label: "Orders" },
      { href: "/matching/review", label: "Matching review" },
      { href: "/matching/mappings", label: "Mappings" },
      { href: "/sourcing", label: "Sourcing requests" },
    ],
  },
  {
    heading: "Stock & money",
    items: [
      { href: "/inventory", label: "Inventory" },
      { href: "/inventory/reconciliation", label: "Stock reconciliation" },
      { href: "/vendors", label: "Vendors & payables" },
      { href: "/payments", label: "Payments & settlements" },
      { href: "/ledger", label: "Ledger / Hisaab" },
    ],
  },
  {
    heading: "Integrations",
    items: [
      { href: "/integrations/daraz", label: "Daraz" },
      { href: "/integrations/sheets", label: "Google Sheets" },
      { href: "/integrations/whatsapp", label: "WhatsApp" },
    ],
  },
  {
    heading: "System",
    items: [{ href: "/settings", label: "Settings" }],
  },
];

function matches(pathname: string, href: string): boolean {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

/** Only the most specific menu entry is highlighted (e.g. Reconciliation, not also Inventory). */
function activeHref(pathname: string): string | null {
  const all = navigation.flatMap((group) => group.items.map((item) => item.href));
  const hits = all.filter((href) => matches(pathname, href)).sort((a, b) => b.length - a.length);
  return hits[0] ?? null;
}

export default function DashboardLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const pathname = usePathname();
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [checking, setChecking] = useState(true);
  const [loggingOut, setLoggingOut] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    let active = true;
    apiFetch<User>("/auth/me")
      .then((profile) => {
        if (active) {
          setUser(profile);
          setChecking(false);
        }
      })
      .catch((caught) => {
        if (!active) return;
        if (caught instanceof ApiError && caught.status === 401) {
          router.replace("/login");
          return;
        }
        setError(caught instanceof ApiError ? caught.message : "The session could not be verified.");
        setChecking(false);
      });
    return () => {
      active = false;
    };
  }, [router]);

  useEffect(() => setMenuOpen(false), [pathname]);

  async function logout() {
    setLoggingOut(true);
    try {
      await apiFetch<void>("/auth/logout", { method: "POST" });
    } finally {
      router.replace("/login");
      router.refresh();
    }
  }

  if (checking) {
    return (
      <main className="flex min-h-screen items-center justify-center text-sm text-slate-400" role="status">
        Checking session...
      </main>
    );
  }

  if (error || !user) {
    return (
      <main className="flex min-h-screen items-center justify-center px-6">
        <div className="card max-w-md p-7 text-center">
          <p className="text-lg font-semibold text-white">Session unavailable</p>
          <p className="mt-2 text-sm text-slate-400">{error ?? "Sign in again to continue."}</p>
          <Link href="/login" className="button-primary mt-5">
            Go to sign in
          </Link>
        </div>
      </main>
    );
  }

  const sidebar = (
    <div className="flex h-full flex-col">
      <Link href="/" className="flex items-center gap-3 px-5 py-5">
        <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-blue-500 to-sky-400 text-sm font-bold text-white shadow-glow">
          DV
        </span>
        <span>
          <span className="block text-sm font-semibold tracking-tight text-white">Daraz Vendor</span>
          <span className="block text-[11px] uppercase tracking-[0.18em] text-slate-500">Admin console</span>
        </span>
      </Link>
      <nav className="flex-1 space-y-5 overflow-y-auto px-3 pb-4" aria-label="Main">
        {navigation.map((group) => (
          <div key={group.heading}>
            <p className="px-3 pb-1.5 text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-600">
              {group.heading}
            </p>
            <ul className="space-y-0.5">
              {group.items.map((item) => {
                const active = activeHref(pathname) === item.href;
                return (
                  <li key={item.href}>
                    <Link
                      href={item.href}
                      aria-current={active ? "page" : undefined}
                      className={`flex items-center rounded-lg px-3 py-2 text-sm transition ${
                        active
                          ? "bg-accent/15 font-medium text-white ring-1 ring-inset ring-accent/30"
                          : "text-slate-400 hover:bg-white/5 hover:text-slate-100"
                      }`}
                    >
                      {item.label}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>
      <div className="border-t border-line/70 p-4">
        <p className="truncate text-sm font-medium text-slate-200">{user.username}</p>
        <p className="text-xs text-slate-500">Administrator</p>
        <button type="button" className="button-ghost button-sm mt-3 w-full" onClick={logout} disabled={loggingOut}>
          {loggingOut ? "Signing out..." : "Sign out"}
        </button>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen lg:pl-64">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 border-r border-line/70 bg-panel/90 lg:block">
        {sidebar}
      </aside>

      <header className="sticky top-0 z-20 flex items-center justify-between border-b border-line/70 bg-ink/90 px-4 py-3 backdrop-blur lg:hidden">
        <Link href="/" className="text-sm font-semibold text-white">
          Daraz Vendor
        </Link>
        <button type="button" className="button-ghost button-sm" onClick={() => setMenuOpen(true)} aria-label="Open menu">
          Menu
        </button>
      </header>

      {menuOpen ? (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-black/70" onClick={() => setMenuOpen(false)} aria-hidden="true" />
          <aside className="absolute inset-y-0 left-0 w-72 border-r border-line bg-panel">{sidebar}</aside>
        </div>
      ) : null}

      <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">{children}</main>
    </div>
  );
}
