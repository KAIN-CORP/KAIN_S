import {
  Clapperboard,
  Radar,
  Search,
  Send,
  ShieldCheck,
  type LucideIcon,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { PipelineStats } from "@/lib/types";
import { cn } from "@/lib/utils";

interface Stage {
  key: string;
  label: string;
  icon: LucideIcon;
  description: string;
  states: string[];
  iconClass: string;
  iconBg: string;
}

const STAGES: Stage[] = [
  {
    key: "gatherer",
    label: "Gatherer",
    icon: Search,
    description: "Collects, scores, dedupes and verifies ideas; writes briefs.",
    states: ["IDEA", "BRIEFED"],
    iconClass: "text-sky-300",
    iconBg: "bg-sky-400/10",
  },
  {
    key: "creator",
    label: "Creator",
    icon: Clapperboard,
    description: "Script, voice, visuals, captions, assembly and thumbnail.",
    states: ["CREATING", "CREATED", "REJECTED"],
    iconClass: "text-violet-300",
    iconBg: "bg-violet-400/10",
  },
  {
    key: "tester",
    label: "Tester",
    icon: ShieldCheck,
    description: "Technical, factual, legal, policy and originality gates.",
    states: ["TESTING", "NEEDS_REVIEW", "APPROVED"],
    iconClass: "text-emerald-300",
    iconBg: "bg-emerald-400/10",
  },
  {
    key: "publisher",
    label: "Publisher",
    icon: Send,
    description: "Schedules and posts through a real browser, like a human.",
    states: ["SCHEDULED", "PUBLISHING", "PUBLISHED", "TRACKING"],
    iconClass: "text-amber-300",
    iconBg: "bg-amber-400/10",
  },
];

function formatState(state: string): string {
  return state
    .toLowerCase()
    .split("_")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

function stateVariant(state: string): "default" | "success" | "warning" | "danger" | "info" {
  if (state === "FAILED") return "danger";
  if (state === "NEEDS_REVIEW" || state === "REJECTED") return "warning";
  if (state === "APPROVED" || state === "PUBLISHED") return "success";
  if (state === "TESTING" || state === "PUBLISHING") return "info";
  return "default";
}

export function PipelineBoard({ stats }: { stats: PipelineStats }) {
  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
      {STAGES.map((stage) => {
        const Icon = stage.icon;
        const total = stats.pipeline[stage.key] ?? 0;
        return (
          <Card key={stage.key} className="flex flex-col">
            <CardHeader className="flex-row items-start justify-between gap-3">
              <div className="flex items-center gap-3">
                <span className={cn("flex h-9 w-9 items-center justify-center rounded-lg", stage.iconBg)}>
                  <Icon className={cn("h-4 w-4", stage.iconClass)} />
                </span>
                <div>
                  <CardTitle>{stage.label}</CardTitle>
                  <p className="mt-0.5 text-[11px] text-muted-foreground">
                    {total} job{total === 1 ? "" : "s"} in stage
                  </p>
                </div>
              </div>
              <span className="font-mono text-2xl font-semibold tabular-nums">{total}</span>
            </CardHeader>
            <CardContent className="mt-auto space-y-3">
              <p className="text-xs leading-relaxed text-muted-foreground">{stage.description}</p>
              <div className="space-y-1.5">
                {stage.states.map((state) => {
                  const count = stats.by_status[state] ?? 0;
                  return (
                    <div key={state} className="flex items-center justify-between gap-2 text-xs">
                      <Badge variant={stateVariant(state)}>{formatState(state)}</Badge>
                      <span className="font-mono tabular-nums text-muted-foreground">{count}</span>
                    </div>
                  );
                })}
              </div>
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}

export function BoardSkeleton() {
  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
      {[0, 1, 2, 3].map((index) => (
        <Card key={index} className="h-64 animate-pulse bg-muted/20" />
      ))}
    </div>
  );
}

export function OrchestratorBadge() {
  return (
    <span className="inline-flex items-center gap-1.5 text-[11px] text-muted-foreground">
      <Radar className="h-3.5 w-3.5 text-amber-300" />
      Orchestrator online
    </span>
  );
}
