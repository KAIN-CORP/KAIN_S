"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Activity, AlertTriangle, RefreshCw, ShieldAlert } from "lucide-react";

import { BoardSkeleton, OrchestratorBadge, PipelineBoard } from "@/components/pipeline-board";
import { SiteHeader } from "@/components/site-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ApiError, fetchMe, fetchPipelineStats, getToken } from "@/lib/api";
import type { PipelineStats, User } from "@/lib/types";
import { cn } from "@/lib/utils";

export default function OverviewPage() {
  const router = useRouter();
  const [stats, setStats] = useState<PipelineStats | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const loadStats = useCallback(async () => {
    try {
      const next = await fetchPipelineStats();
      setStats(next);
      setLastUpdated(new Date());
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to load pipeline stats");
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
    void loadStats();
    const timer = window.setInterval(() => void loadStats(), 10_000);
    return () => window.clearInterval(timer);
  }, [loadStats, router]);

  async function refresh() {
    setRefreshing(true);
    await loadStats();
    setRefreshing(false);
  }

  const statusEntries = stats
    ? Object.entries(stats.by_status)
        .filter(([, count]) => count > 0)
        .sort((a, b) => b[1] - a[1])
    : [];
  const maxStatusCount = Math.max(1, ...statusEntries.map(([, count]) => count));

  const attention = [
    {
      label: "Needs review",
      value: stats?.by_status.NEEDS_REVIEW ?? 0,
      description: "Warnings or sensitive topics waiting for a human decision.",
      variant: "warning" as const,
    },
    {
      label: "Rejected",
      value: stats?.by_status.REJECTED ?? 0,
      description: "Back with the Creator. Two retries maximum, then review.",
      variant: "warning" as const,
    },
    {
      label: "Failed",
      value: stats?.by_status.FAILED ?? 0,
      description: "Terminal failures. Inspect the audit trail and dead-letter queue.",
      variant: "danger" as const,
    },
  ];

  return (
    <div className="min-h-screen">
      <SiteHeader user={user} />

      <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <div className="flex items-center gap-3">
              <h1 className="text-2xl font-semibold tracking-tight">Pipeline overview</h1>
              <OrchestratorBadge />
            </div>
            <p className="mt-1 text-sm text-muted-foreground">
              Live job counts across the agent pipeline. Refreshes every 10 seconds.
            </p>
          </div>
          <div className="flex items-center gap-3 text-xs text-muted-foreground">
            {lastUpdated ? <span>Updated {lastUpdated.toLocaleTimeString()}</span> : null}
            <Button variant="outline" size="sm" onClick={refresh} disabled={refreshing}>
              <RefreshCw className={cn("h-3.5 w-3.5", refreshing && "animate-spin")} />
              Refresh
            </Button>
          </div>
        </div>

        {error ? (
          <div
            role="alert"
            className="mt-6 flex items-start gap-2 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        ) : null}

        <section className="mt-8">
          {stats ? <PipelineBoard stats={stats} /> : <BoardSkeleton />}
        </section>

        <section className="mt-8 grid gap-4 lg:grid-cols-3">
          <Card>
            <CardHeader className="flex-row items-center justify-between">
              <CardTitle className="flex items-center gap-2">
                <ShieldAlert className="h-4 w-4 text-amber-300" />
                Needs attention
              </CardTitle>
              <Badge variant="warning">
                {attention.reduce((sum, item) => sum + item.value, 0)}
              </Badge>
            </CardHeader>
            <CardContent className="space-y-4">
              {attention.map((item) => (
                <div key={item.label} className="flex items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <Badge variant={item.variant}>{item.label}</Badge>
                      <span className="font-mono text-sm tabular-nums">{item.value}</span>
                    </div>
                    <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground">
                      {item.description}
                    </p>
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>

          <Card className="lg:col-span-2">
            <CardHeader className="flex-row items-center justify-between">
              <CardTitle className="flex items-center gap-2">
                <Activity className="h-4 w-4 text-emerald-300" />
                Jobs by state
              </CardTitle>
              {stats ? (
                <span className="font-mono text-xs text-muted-foreground">
                  {stats.total} total
                </span>
              ) : null}
            </CardHeader>
            <CardContent>
              {statusEntries.length > 0 ? (
                <div className="space-y-2.5">
                  {statusEntries.map(([state, count]) => (
                    <div key={state} className="flex items-center gap-3">
                      <span className="w-32 shrink-0 text-[11px] text-muted-foreground">
                        {state.replaceAll("_", " ")}
                      </span>
                      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted">
                        <div
                          className="h-full rounded-full bg-accent/70"
                          style={{ width: `${Math.max(4, (count / maxStatusCount) * 100)}%` }}
                        />
                      </div>
                      <span className="w-8 text-right font-mono text-[11px] tabular-nums">
                        {count}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="py-6 text-center text-xs text-muted-foreground">
                  No jobs yet. The Gatherer creates the first ones once it runs.
                </p>
              )}
            </CardContent>
          </Card>
        </section>

        <footer className="mt-10 flex flex-col gap-1 border-t border-border pt-5 text-[11px] text-muted-foreground sm:flex-row sm:items-center sm:justify-between">
          <span>AutoReel P1 -- shared contracts, auth and pipeline shell.</span>
          <span>Automated risk checks are not legal advice.</span>
        </footer>
      </main>
    </div>
  );
}
