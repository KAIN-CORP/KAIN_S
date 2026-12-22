"use client";

import { useCallback, useEffect, useState } from "react";
import { History, RefreshCw } from "lucide-react";

import { SiteHeader } from "@/components/site-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ApiError, fetchLogs, getToken } from "@/lib/api";
import type { AuditEntry } from "@/lib/types";
import { useSession } from "@/lib/use-session";
import { cn } from "@/lib/utils";

export default function LogsPage() {
  const { user, router } = useSession();
  const [entries, setEntries] = useState<AuditEntry[]>([]);
  const [action, setAction] = useState("");
  const [entityType, setEntityType] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    try {
      setEntries(
        await fetchLogs({
          action: action || undefined,
          entity_type: entityType || undefined,
          limit: 200,
        }),
      );
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to load logs");
    }
  }, [action, entityType, router]);

  useEffect(() => {
    if (!getToken()) return;
    void load();
    const timer = window.setInterval(() => void load(), 15_000);
    return () => window.clearInterval(timer);
  }, [load]);

  async function refresh() {
    setRefreshing(true);
    await load();
    setRefreshing(false);
  }

  return (
    <div className="min-h-screen">
      <SiteHeader user={user} />

      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6 lg:px-8">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">Logs</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              Append-only audit trail of every agent and user action.
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={refresh} disabled={refreshing}>
            <RefreshCw className={cn("h-3.5 w-3.5", refreshing && "animate-spin")} />
            Refresh
          </Button>
        </div>

        <div className="mt-4 flex flex-col gap-2 sm:flex-row">
          <Input
            className="sm:max-w-xs"
            value={action}
            onChange={(event) => setAction(event.target.value)}
            placeholder="Filter action, e.g. job.transition"
          />
          <Input
            className="sm:max-w-xs"
            value={entityType}
            onChange={(event) => setEntityType(event.target.value)}
            placeholder="Filter entity type, e.g. job"
          />
          <Badge variant="info" className="self-center">
            {entries.length} entries
          </Badge>
        </div>

        {error ? (
          <div role="alert" className="mt-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">
            {error}
          </div>
        ) : null}

        <Card className="mt-4">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <History className="h-4 w-4 text-violet-300" />
              Audit entries
            </CardTitle>
          </CardHeader>
          <CardContent>
            {entries.length === 0 ? (
              <p className="py-6 text-center text-xs text-muted-foreground">
                No entries match these filters.
              </p>
            ) : (
              <div className="max-h-[70vh] divide-y divide-border overflow-y-auto">
                {entries.map((entry) => (
                  <div key={entry.id} className="py-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-medium">{entry.action}</span>
                      <Badge>{entry.entity_type}</Badge>
                      <span className="font-mono text-[11px] text-muted-foreground">
                        {entry.entity_id.slice(0, 12)}
                      </span>
                      <span className="text-[11px] text-muted-foreground">by {entry.actor}</span>
                      <span className="ml-auto text-[11px] text-muted-foreground">
                        {new Date(entry.created_at).toLocaleString()}
                      </span>
                    </div>
                    <pre className="mt-1.5 overflow-x-auto rounded-md bg-background/70 p-2 text-[10px] leading-relaxed text-muted-foreground">
                      {JSON.stringify(entry.details, null, 2)}
                    </pre>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </main>
    </div>
  );
}
