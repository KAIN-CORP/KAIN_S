"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Clapperboard, LogOut } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { clearToken } from "@/lib/api";
import type { User } from "@/lib/types";
import { cn } from "@/lib/utils";

const NAV = [
  { label: "Overview", href: "/overview" },
  { label: "Channels", href: "/channels" },
  { label: "Accounts", href: "/accounts" },
  { label: "Ideas", href: "/ideas" },
  { label: "Instructions", href: "/instructions" },
  { label: "Queue", href: "/queue" },
  { label: "Review", href: "/review" },
  { label: "Library", href: "/library" },
  { label: "Analytics", href: "/analytics" },
  { label: "Costs", href: "/costs" },
  { label: "API keys", href: "/api-keys" },
  { label: "Logs", href: "/logs" },
  { label: "Settings", href: "/settings" },
];

export function SiteHeader({ user }: { user?: User | null }) {
  const pathname = usePathname();
  const router = useRouter();

  function signOut() {
    clearToken();
    router.replace("/login");
  }

  return (
    <header className="sticky top-0 z-20 border-b border-border bg-background/80 backdrop-blur">
      <div className="mx-auto flex h-16 max-w-7xl items-center gap-6 px-4 sm:px-6 lg:px-8">
        <Link href="/overview" className="flex shrink-0 items-center gap-2.5">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent text-accent-foreground">
            <Clapperboard className="h-4 w-4" />
          </span>
          <span className="text-sm font-semibold tracking-tight">AutoReel</span>
        </Link>

        <nav className="hidden min-w-0 items-center gap-1 overflow-x-auto md:flex">
          {NAV.map((item) => (
            <Link
              key={item.label}
              href={item.href}
              className={cn(
                "whitespace-nowrap rounded-md px-2.5 py-1.5 text-xs font-medium transition-colors",
                pathname === item.href
                  ? "bg-muted text-foreground"
                  : "text-muted-foreground hover:bg-muted/60 hover:text-foreground",
              )}
            >
              {item.label}
            </Link>
          ))}
        </nav>

        <div className="ml-auto flex items-center gap-3">
          {user ? (
            <div className="hidden items-center gap-2 sm:flex">
              <span className="text-xs text-muted-foreground">{user.email}</span>
              <Badge variant="info">{user.role}</Badge>
            </div>
          ) : null}
          <Button variant="ghost" size="sm" onClick={signOut}>
            <LogOut className="h-4 w-4" />
            Sign out
          </Button>
        </div>
      </div>
    </header>
  );
}
