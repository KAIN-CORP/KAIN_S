"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Activity, RefreshCw } from "lucide-react";

import { SiteHeader } from "@/components/site-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { ApiError, fetchJobAudit, fetchJobs, fetchMe, getToken } from "@/lib/api";
import type { AuditEntry, JobSummary, User } from "@/lib/types";
import { cn } from "@/lib/utils";

const JOB_STATES = [
  "IDEA",
  "BRIEFED",
  "CREATING",
  "CREATED",
  "TESTING",
  "REJECTED",
  "NEEDS_REVIEW",
  "APPROVED",
  "SCHEDULED",
  "PUBLISHING",
  "PUBLISHED",
  "TRACKING",
  "FAILED",
  "CANCELLED",
];

function statusVariant(status: string): "default" | "success" | "warning" | "danger" | "info" {
  if (status === "FAILED") return "danger";
  if (status === "NEEDS_REVIEW" || status === "REJECTED") return "warning";
  if (status === "APPROVED" || status === "PUBLISHED" || status === "TRACKING") return "success";
  if (status === "TESTING" || status === "PUBLISHING" || status === "CREATING") return "info";
  return "default";
}

export default function QueuePage() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const loadJobs = useCallback(async () => {
    try {
      const data = await fetchJobs(statusFilter || undefined);
      setJobs(data);
      setSelectedId((current) => current ?? data[0]?.id ?? null);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to load jobs");
    }
  }, [router, statusFilter]);

  const loadAudit = useCallback(async (jobId: string) => {
    try {
      setAudit(await fetchJobAudit(jobId));
    } catch {
      setAudit([]);
    }
  }, []);

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    fetchMe()
      .then(setUser)
      .catch(() => router.replace("/login"));
    void loadJobs();
    const timer = window.setInterval(() => void loadJobs(), 10_000);
    return () => window.clearInterval(timer);
  }, [loadJobs, router]);

  useEffect(() => {
    if (selectedId) void loadAudit(selectedId);
    else setAudit([]);
  }, [loadAudit, selectedId]);

  async function refresh() {
    setRefreshing(true);
    await loadJobs();
    if (selectedId) await loadAudit(selectedId);
    setRefreshing(false);
  }

  const selected = jobs.find((job) => job.id === selectedId) ?? null;

  return (
    <div className="min-h-screen">
      <SiteHeader user={user} />

      <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">Queue</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              Live job states with their full audit trail. Refreshes every 10 seconds.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Select
              className="h-8 w-40 text-xs"
              value={statusFilter}
              onChange={(event) => {
                setStatusFilter(event.target.value);
                setSelectedId(null);
              }}
            >
              <option value="">all states</option>
              {JOB_STATES.map((state) => (
                <option key={state} value={state}>
                  {state}
                </option>
              ))}
            </Select>
            <Button variant="outline" size="sm" onClick={refresh} disabled={refreshing}>
              <RefreshCw className={cn("h-3.5 w-3.5", refreshing && "animate-spin")} />
              Refresh
            </Button>
          </div>
        </div>

        {error ? (
          <div role="alert" className="mt-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">
            {error}
          </div>
        ) : null}

        <div className="mt-6 grid gap-4 lg:grid-cols-[1.15fr_1fr]">
          <Card>
            <CardHeader className="flex-row items-center justify-between">
              <CardTitle className="flex items-center gap-2">
                <Activity className="h-4 w-4 text-emerald-300" />
                Jobs
              </CardTitle>
              <span className="font-mono text-xs text-muted-foreground">{jobs.length}</span>
            </CardHeader>
            <CardContent className="p-0">
              {jobs.length === 0 ? (
                <p className="px-5 py-8 text-center text-xs text-muted-foreground">
                  No jobs for this filter.
                </p>
              ) : (
                <div className="max-h-[65vh] divide-y divide-border overflow-y-auto">
                  {jobs.map((job) => (
                    <button
                      key={job.id}
                      type="button"
                      onClick={() => setSelectedId(job.id)}
                      className={cn(
                        "flex w-full items-center justify-between gap-3 px-5 py-3 text-left transition-colors hover:bg-muted/40",
                        job.id === selectedId && "bg-muted/60",
                      )}
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <Badge variant={statusVariant(job.status)}>{job.status}</Badge>
                          <span className="font-mono text-[11px] text-muted-foreground">
                            {job.id.slice(0, 8)}
                          </span>
                          {job.retry_count > 0 ? (
                            <span className="text-[11px] text-amber-300">
                              retry {job.retry_count}/2
                            </span>
                          ) : null}
                        </div>
                        <p className="mt-1 truncate text-[11px] text-muted-foreground">
                          {job.last_error ?? `updated ${new Date(job.updated_at).toLocaleString()}`}
                        </p>
                      </div>
                      <span className="shrink-0 text-[11px] text-muted-foreground">
                        {new Date(job.updated_at).toLocaleTimeString()}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Audit trail</CardTitle>
              {selected ? (
                <p className="font-mono text-[11px] text-muted-foreground">
                  {selected.id} · {selected.status}
                </p>
              ) : null}
            </CardHeader>
            <CardContent>
              {!selected ? (
                <p className="py-6 text-center text-xs text-muted-foreground">
                  Select a job to inspect its transitions.
                </p>
              ) : audit.length === 0 ? (
                <p className="py-6 text-center text-xs text-muted-foreground">
                  No audit entries yet.
                </p>
              ) : (
                <ol className="max-h-[65vh] space-y-4 overflow-y-auto border-l border-border pl-4">
                  {audit.map((entry) => (
                    <li key={entry.id} className="relative">
                      <span className="absolute -left-[21px] top-1.5 h-2 w-2 rounded-full bg-accent" />
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-xs font-medium">{entry.action}</span>
                        <span className="text-[11px] text-muted-foreground">{entry.actor}</span>
                      </div>
                      <p className="mt-0.5 text-[11px] text-muted-foreground">
                        {new Date(entry.created_at).toLocaleString()}
                      </p>
                      <pre className="mt-1.5 overflow-x-auto rounded-md bg-background/70 p-2 text-[10px] leading-relaxed text-muted-foreground">
                        {JSON.stringify(entry.details, null, 2)}
                      </pre>
                    </li>
                  ))}
                </ol>
              )}
            </CardContent>
          </Card>
        </div>
      </main>
    </div>
  );
}
