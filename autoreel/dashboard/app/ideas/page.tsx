"use client";

import { useCallback, useEffect, useState } from "react";
import { Check, Lightbulb, Sparkles, X } from "lucide-react";

import { SiteHeader } from "@/components/site-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  ApiError,
  fetchChannels,
  fetchIdeas,
  forceMakeIdea,
  updateIdea,
} from "@/lib/api";
import type { Channel, Idea } from "@/lib/types";
import { useSession } from "@/lib/use-session";

function statusVariant(status: string): "success" | "warning" | "danger" | "info" | "default" {
  if (status === "accepted") return "success";
  if (status === "rejected") return "danger";
  if (status === "used") return "info";
  return "default";
}

function sourceLink(source: Record<string, unknown>): { url: string | null; title: string } {
  return {
    url: typeof source.url === "string" ? source.url : null,
    title: typeof source.title === "string" ? source.title : "source",
  };
}

export default function IdeasPage() {
  const { user, router } = useSession();
  const [ideas, setIdeas] = useState<Idea[]>([]);
  const [channels, setChannels] = useState<Channel[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);

  function fail(err: unknown) {
    if (err instanceof ApiError && err.status === 401) {
      router.replace("/login");
      return;
    }
    setError(err instanceof Error ? err.message : "Request failed");
  }

  const load = useCallback(async () => {
    try {
      const [nextIdeas, nextChannels] = await Promise.all([fetchIdeas(), fetchChannels()]);
      setIdeas(nextIdeas);
      setChannels(nextChannels);
      setError(null);
    } catch (err) {
      fail(err);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [router]);

  useEffect(() => {
    void load();
  }, [load]);

  async function onStatus(idea: Idea, status: string) {
    try {
      await updateIdea(idea.id, status);
      await load();
    } catch (err) {
      fail(err);
    }
  }

  async function onForce(idea: Idea) {
    if (
      !window.confirm(
        "Force-make bypasses research verification and always goes to human review. Continue?",
      )
    )
      return;
    setPending(idea.id);
    try {
      const job = await forceMakeIdea(idea.id);
      setNotice(`Job ${job.id.slice(0, 8)} created in ${job.status}.`);
      await load();
    } catch (err) {
      fail(err);
    } finally {
      setPending(null);
    }
  }

  const channelName = (id: string) =>
    channels.find((channel) => channel.id === id)?.name ?? id.slice(0, 8);

  return (
    <div className="min-h-screen">
      <SiteHeader user={user} />

      <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
        <h1 className="text-2xl font-semibold tracking-tight">Ideas</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Scored topics from the Gatherer. Accept, reject, or force one into production
          (unverified ideas always go to human review).
        </p>

        {error ? (
          <div role="alert" className="mt-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">
            {error}
          </div>
        ) : null}
        {notice ? (
          <div className="mt-4 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-300">
            {notice}
          </div>
        ) : null}

        {ideas.length === 0 ? (
          <Card className="mt-6">
            <CardContent className="flex flex-col items-center gap-2 py-12 text-center">
              <Lightbulb className="h-6 w-6 text-muted-foreground" />
              <p className="text-sm">No ideas yet.</p>
              <p className="text-xs text-muted-foreground">
                The Gatherer writes scored ideas after each research tick.
              </p>
            </CardContent>
          </Card>
        ) : (
          <div className="mt-6 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {ideas.map((idea) => (
              <Card key={idea.id} className="flex flex-col">
                <CardHeader className="flex-row items-start justify-between gap-2">
                  <div className="min-w-0">
                    <CardTitle className="text-sm leading-snug">{idea.topic}</CardTitle>
                    <p className="mt-1 text-[11px] text-muted-foreground">
                      {channelName(idea.channel_id)} · {new Date(idea.created_at).toLocaleDateString()}
                    </p>
                  </div>
                  <Badge variant="info">{idea.score.toFixed(0)}</Badge>
                </CardHeader>
                <CardContent className="mt-auto space-y-3">
                  <div className="flex items-center gap-2">
                    <Badge variant={statusVariant(idea.status)}>{idea.status}</Badge>
                  </div>
                  {idea.sources.length > 0 ? (
                    <div className="space-y-1">
                      {idea.sources.slice(0, 3).map((source, index) => {
                        const { url, title } = sourceLink(source);
                        return url ? (
                          <a
                            key={index}
                            href={url}
                            target="_blank"
                            rel="noreferrer"
                            className="block truncate text-[11px] text-muted-foreground hover:text-foreground hover:underline"
                          >
                            {title}
                          </a>
                        ) : (
                          <p key={index} className="truncate text-[11px] text-muted-foreground">
                            {title}
                          </p>
                        );
                      })}
                    </div>
                  ) : null}
                  <div className="flex flex-wrap gap-1.5">
                    {idea.status === "new" || idea.status === "rejected" ? (
                      <Button size="sm" variant="outline" onClick={() => onStatus(idea, "accepted")}>
                        <Check className="h-3.5 w-3.5" /> Accept
                      </Button>
                    ) : null}
                    {idea.status !== "rejected" && idea.status !== "used" ? (
                      <Button size="sm" variant="ghost" onClick={() => onStatus(idea, "rejected")}>
                        <X className="h-3.5 w-3.5" /> Reject
                      </Button>
                    ) : null}
                    {idea.status !== "used" ? (
                      <Button
                        size="sm"
                        onClick={() => onForce(idea)}
                        disabled={pending === idea.id}
                      >
                        <Sparkles className="h-3.5 w-3.5" /> Force make
                      </Button>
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
