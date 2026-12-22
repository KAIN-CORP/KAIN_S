"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Coins, RefreshCw } from "lucide-react";

import { SiteHeader } from "@/components/site-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError, fetchCosts, fetchMe, getToken } from "@/lib/api";
import type { CostSummary, Money, User } from "@/lib/types";
import { cn } from "@/lib/utils";

function money(value: Money): string {
  return `$${Number(value).toFixed(4)}`;
}

export default function CostsPage() {
  const router = useRouter();
  const [summary, setSummary] = useState<CostSummary | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await fetchCosts({ limit: 100 });
      setSummary(data);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to load costs");
    }
  }, [router]);

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    fetchMe()
      .then(setUser)
      .catch(() => router.replace("/login"));
    void load();
    const timer = window.setInterval(() => void load(), 15_000);
    return () => window.clearInterval(timer);
  }, [load, router]);

  async function refresh() {
    setRefreshing(true);
    await load();
    setRefreshing(false);
  }

  const agents = summary
    ? Object.entries(summary.by_agent).sort((a, b) => Number(b[1]) - Number(a[1]))
    : [];

  return (
    <div className="min-h-screen">
      <SiteHeader user={user} />

      <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">Costs</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              Every provider call is logged per agent. Budget caps arrive with P6.
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={refresh} disabled={refreshing}>
            <RefreshCw className={cn("h-3.5 w-3.5", refreshing && "animate-spin")} />
            Refresh
          </Button>
        </div>

        {error ? (
          <div
            role="alert"
            className="mt-6 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300"
          >
            {error}
          </div>
        ) : null}

        <div className="mt-6 grid gap-4 md:grid-cols-3">
          <Card className="md:col-span-1">
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Coins className="h-4 w-4 text-amber-300" />
                Total spend
              </CardTitle>
            </CardHeader>
            <CardContent>
              <p className="font-mono text-3xl font-semibold tabular-nums">
                {summary ? money(summary.total_amount) : "--"}
              </p>
              <p className="mt-1 text-xs text-muted-foreground">
                {summary ? `${summary.items.length} recent entries` : "Loading..."}
              </p>
            </CardContent>
          </Card>

          <Card className="md:col-span-2">
            <CardHeader>
              <CardTitle>By agent</CardTitle>
            </CardHeader>
            <CardContent>
              {agents.length === 0 ? (
                <p className="py-4 text-xs text-muted-foreground">
                  No costs recorded yet. Provider calls log their spend automatically.
                </p>
              ) : (
                <div className="grid gap-2 sm:grid-cols-2">
                  {agents.map(([agent, amount]) => (
                    <div
                      key={agent}
                      className="flex items-center justify-between rounded-md border border-border px-3 py-2"
                    >
                      <span className="text-xs">{agent}</span>
                      <span className="font-mono text-xs tabular-nums">{money(amount)}</span>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </div>

        <Card className="mt-4">
          <CardHeader>
            <CardTitle>Recent provider calls</CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-y border-border bg-muted/40 text-muted-foreground">
                  <tr>
                    <th className="px-4 py-2 font-medium">When</th>
                    <th className="px-4 py-2 font-medium">Agent</th>
                    <th className="px-4 py-2 font-medium">Provider</th>
                    <th className="px-4 py-2 font-medium">Description</th>
                    <th className="px-4 py-2 text-right font-medium">Amount</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {summary?.items.map((item) => (
                    <tr key={item.id}>
                      <td className="whitespace-nowrap px-4 py-2 text-muted-foreground">
                        {new Date(item.created_at).toLocaleString()}
                      </td>
                      <td className="px-4 py-2">
                        <Badge>{item.agent}</Badge>
                      </td>
                      <td className="px-4 py-2 text-muted-foreground">{item.provider}</td>
                      <td className="px-4 py-2 text-muted-foreground">
                        {item.description || "--"}
                      </td>
                      <td className="px-4 py-2 text-right font-mono tabular-nums">
                        {money(item.amount)}
                      </td>
                    </tr>
                  ))}
                  {summary && summary.items.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="px-4 py-8 text-center text-muted-foreground">
                        No cost entries yet.
                      </td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      </main>
    </div>
  );
}
