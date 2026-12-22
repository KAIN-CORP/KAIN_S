"use client";

import { useCallback, useEffect, useState } from "react";
import { ExternalLink, Film, RefreshCw } from "lucide-react";

import { SiteHeader } from "@/components/site-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { ApiError, fetchChannels, fetchLibrary, getToken } from "@/lib/api";
import type { Channel, LibraryVideo } from "@/lib/types";
import { useSession } from "@/lib/use-session";
import { cn } from "@/lib/utils";

function fileName(url: string): string {
  const parts = url.split(/[\\/]/);
  return parts[parts.length - 1] || url;
}

export default function LibraryPage() {
  const { user, router } = useSession();
  const [videos, setVideos] = useState<LibraryVideo[]>([]);
  const [channels, setChannels] = useState<Channel[]>([]);
  const [channelFilter, setChannelFilter] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    try {
      const [nextVideos, nextChannels] = await Promise.all([
        fetchLibrary({ channel_id: channelFilter || undefined }),
        fetchChannels(),
      ]);
      setVideos(nextVideos);
      setChannels(nextChannels);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to load library");
    }
  }, [channelFilter, router]);

  useEffect(() => {
    if (!getToken()) return;
    void load();
  }, [load]);

  async function refresh() {
    setRefreshing(true);
    await load();
    setRefreshing(false);
  }

  const channelName = (id: string) => channels.find((channel) => channel.id === id)?.name ?? id.slice(0, 8);

  return (
    <div className="min-h-screen">
      <SiteHeader user={user} />

      <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">Library</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              Every produced video with its script and AI-disclosure metadata.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Select
              className="h-8 w-44 text-xs"
              value={channelFilter}
              onChange={(event) => setChannelFilter(event.target.value)}
            >
              <option value="">all channels</option>
              {channels.map((channel) => (
                <option key={channel.id} value={channel.id}>
                  {channel.name}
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

        {videos.length === 0 ? (
          <Card className="mt-6">
            <CardContent className="flex flex-col items-center gap-2 py-12 text-center">
              <Film className="h-6 w-6 text-muted-foreground" />
              <p className="text-sm">No videos yet.</p>
              <p className="text-xs text-muted-foreground">
                The Creator writes here after assembling a video.
              </p>
            </CardContent>
          </Card>
        ) : (
          <div className="mt-6 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {videos.map((video) => (
              <Card key={video.id}>
                <CardHeader className="flex-row items-start justify-between gap-2">
                  <div className="min-w-0">
                    <CardTitle className="truncate">{fileName(video.file_url) || video.id.slice(0, 8)}</CardTitle>
                    <p className="mt-1 text-[11px] text-muted-foreground">
                      {channelName(video.channel_id)} · job {video.job_id.slice(0, 8)}
                    </p>
                  </div>
                  <Badge variant={video.format === "short" ? "info" : "default"}>{video.format}</Badge>
                </CardHeader>
                <CardContent className="space-y-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Badge>{video.status}</Badge>
                    {video.ai_disclosure ? <Badge variant="warning">AI disclosure</Badge> : null}
                  </div>
                  <p className="text-[11px] text-muted-foreground">
                    {new Date(video.created_at).toLocaleString()}
                  </p>
                  {video.file_url.startsWith("http") ? (
                    <a
                      href={video.file_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-[11px] text-accent hover:underline"
                    >
                      <ExternalLink className="h-3 w-3" /> Open media
                    </a>
                  ) : (
                    <p className="truncate font-mono text-[10px] text-muted-foreground">
                      {video.file_url}
                    </p>
                  )}
                </CardContent>
              </Card>
            ))}
          </div>
        )}
      </main>
    </div>
  );
}
