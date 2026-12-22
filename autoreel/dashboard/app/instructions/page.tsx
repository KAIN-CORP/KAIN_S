"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";
import { NotebookPen, Plus, Trash2 } from "lucide-react";

import { SiteHeader } from "@/components/site-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import {
  ApiError,
  createInstruction,
  deleteInstruction,
  fetchChannels,
  fetchInstructions,
} from "@/lib/api";
import type { Channel, DailyInstruction } from "@/lib/types";
import { useSession } from "@/lib/use-session";

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

export default function InstructionsPage() {
  const { user, router } = useSession();
  const [instructions, setInstructions] = useState<DailyInstruction[]>([]);
  const [channels, setChannels] = useState<Channel[]>([]);
  const [content, setContent] = useState("");
  const [channelId, setChannelId] = useState("");
  const [onDate, setOnDate] = useState(today());
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  function fail(err: unknown) {
    if (err instanceof ApiError && err.status === 401) {
      router.replace("/login");
      return;
    }
    setError(err instanceof Error ? err.message : "Request failed");
  }

  const load = useCallback(async () => {
    try {
      const [nextInstructions, nextChannels] = await Promise.all([
        fetchInstructions(onDate),
        fetchChannels(),
      ]);
      setInstructions(nextInstructions);
      setChannels(nextChannels);
      setError(null);
    } catch (err) {
      fail(err);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [onDate, router]);

  useEffect(() => {
    void load();
  }, [load]);

  async function onCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    try {
      await createInstruction({
        content,
        channel_id: channelId || null,
        instruction_date: onDate,
      });
      setContent("");
      await load();
    } catch (err) {
      fail(err);
    } finally {
      setPending(false);
    }
  }

  async function onDelete(instruction: DailyInstruction) {
    try {
      await deleteInstruction(instruction.id);
      await load();
    } catch (err) {
      fail(err);
    }
  }

  return (
    <div className="min-h-screen">
      <SiteHeader user={user} />

      <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6 lg:px-8">
        <h1 className="text-2xl font-semibold tracking-tight">Instructions</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Today&apos;s steering note for the Gatherer -- e.g. &quot;2 shorts on mysteries + 1
          long on space&quot;. It shapes angles; it never bypasses source verification.
        </p>

        {error ? (
          <div role="alert" className="mt-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">
            {error}
          </div>
        ) : null}

        <Card className="mt-6">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <NotebookPen className="h-4 w-4 text-amber-300" />
              Daily instruction
            </CardTitle>
            <CardDescription>
              One or more notes per day; channel-specific notes apply only to that channel.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={onCreate} className="space-y-3">
              <textarea
                value={content}
                onChange={(event) => setContent(event.target.value)}
                required
                rows={3}
                placeholder="2 shorts on unsolved mysteries, 1 long on space. Avoid anything about celebrities today."
                className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              />
              <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
                <label className="block flex-1 space-y-1.5">
                  <span className="text-xs text-muted-foreground">Channel (optional)</span>
                  <Select value={channelId} onChange={(event) => setChannelId(event.target.value)}>
                    <option value="">all channels</option>
                    {channels.map((channel) => (
                      <option key={channel.id} value={channel.id}>
                        {channel.name}
                      </option>
                    ))}
                  </Select>
                </label>
                <label className="block space-y-1.5">
                  <span className="text-xs text-muted-foreground">Date</span>
                  <Input
                    type="date"
                    value={onDate}
                    onChange={(event) => setOnDate(event.target.value)}
                  />
                </label>
                <Button type="submit" disabled={pending || !content.trim()}>
                  <Plus className="h-4 w-4" />
                  Add instruction
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>

        <Card className="mt-4">
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle>Instructions for {onDate}</CardTitle>
            <Badge>{instructions.length}</Badge>
          </CardHeader>
          <CardContent className="p-0">
            {instructions.length === 0 ? (
              <p className="px-5 py-8 text-center text-xs text-muted-foreground">
                Nothing for this day. The Gatherer uses its normal scoring.
              </p>
            ) : (
              <div className="divide-y divide-border">
                {instructions.map((instruction) => (
                  <div
                    key={instruction.id}
                    className="flex items-start justify-between gap-3 px-5 py-3"
                  >
                    <div className="min-w-0">
                      <p className="text-sm leading-relaxed">{instruction.content}</p>
                      <p className="mt-1 text-[11px] text-muted-foreground">
                        {instruction.channel_id
                          ? channels.find((channel) => channel.id === instruction.channel_id)?.name ??
                            instruction.channel_id.slice(0, 8)
                          : "all channels"}{" "}
                        · {new Date(instruction.created_at).toLocaleString()}
                      </p>
                    </div>
                    <Button
                      variant="ghost"
                      size="sm"
                      aria-label="Deactivate instruction"
                      onClick={() => onDelete(instruction)}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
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
