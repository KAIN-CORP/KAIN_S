"use client";

import { useCallback, useEffect, useState } from "react";
import { Check, ClipboardCheck, Loader2, X } from "lucide-react";

import { SiteHeader } from "@/components/site-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { decideReview, fetchReviewQueue } from "@/lib/api";
import type { ReviewItem } from "@/lib/types";
import { useSession } from "@/lib/use-session";

export default function ReviewPage() {
  const { user } = useSession();
  const [items, setItems] = useState<ReviewItem[]>([]);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [outcome, setOutcome] = useState<Record<string, string>>({});
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setItems(await fetchReviewQueue());
      setError(null);
    } catch (err) {
      setError(
        err instanceof Error
          ? `${err.message} -- is the Tester API running on :8001?`
          : "Failed to load the review queue",
      );
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 15_000);
    return () => window.clearInterval(timer);
  }, [load]);

  async function onDecide(jobId: string, decision: "approve" | "reject") {
    setPending(jobId);
    try {
      const result = await decideReview(jobId, decision, notes[jobId] ?? "");
      setOutcome((prev) => ({
        ...prev,
        [jobId]: `${decision}d · job ${result.job_status} · review ${result.review_status}`,
      }));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Decision failed");
    } finally {
      setPending(null);
    }
  }

  return (
    <div className="min-h-screen">
      <SiteHeader user={user} />

      <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6 lg:px-8">
        <h1 className="text-2xl font-semibold tracking-tight">Review queue</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Anything the Tester flagged -- warnings, sensitive topics or exhausted retries --
          waits here for a human. Automated checks are not legal advice.
        </p>

        {error ? (
          <div role="alert" className="mt-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">
            {error}
          </div>
        ) : null}

        {items.length === 0 ? (
          <Card className="mt-6">
            <CardContent className="flex flex-col items-center gap-2 py-12 text-center">
              <ClipboardCheck className="h-6 w-6 text-emerald-300" />
              <p className="text-sm">Nothing waiting for a human.</p>
              <p className="text-xs text-muted-foreground">
                Approved and rejected jobs leave this queue automatically.
              </p>
            </CardContent>
          </Card>
        ) : (
          <div className="mt-6 space-y-3">
            {items.map((item) => (
              <Card key={item.id}>
                <CardHeader className="flex-row flex-wrap items-start justify-between gap-2">
                  <div>
                    <CardTitle>{item.video_title ?? `Job ${item.job_id.slice(0, 8)}`}</CardTitle>
                    <p className="mt-1 text-[11px] text-muted-foreground">
                      job {item.job_id} · {new Date(item.created_at).toLocaleString()}
                    </p>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <Badge variant="warning">{item.job_status}</Badge>
                    <Badge>retries {item.retry_count}/2</Badge>
                  </div>
                </CardHeader>
                <CardContent className="space-y-3">
                  <p className="text-xs text-muted-foreground">{item.reason || "Flagged by the automated gate."}</p>
                  {outcome[item.job_id] ? (
                    <p className="text-xs text-emerald-300">{outcome[item.job_id]}</p>
                  ) : null}
                  <Input
                    value={notes[item.job_id] ?? ""}
                    onChange={(event) =>
                      setNotes((prev) => ({ ...prev, [item.job_id]: event.target.value }))
                    }
                    placeholder="Reviewer notes (stored in the audit trail)"
                  />
                  <div className="flex items-center gap-2">
                    <Button
                      size="sm"
                      onClick={() => onDecide(item.job_id, "approve")}
                      disabled={pending === item.job_id}
                    >
                      {pending === item.job_id ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Check className="h-3.5 w-3.5" />
                      )}
                      Approve
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => onDecide(item.job_id, "reject")}
                      disabled={pending === item.job_id}
                    >
                      <X className="h-3.5 w-3.5" />
                      Reject
                    </Button>
                    {item.video_id ? (
                      <span className="text-[11px] text-muted-foreground">
                        video {item.video_id.slice(0, 8)}
                      </span>
                    ) : null}
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        )}
      </main>
    </div>
  );
}
