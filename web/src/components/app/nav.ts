import { Activity, AudioLines, BookOpen, ChartColumn, Flag, FlaskConical, Inbox, LayoutDashboard, ListChecks, Settings, SquarePen, Users } from "lucide-react";
import type { AppPath } from "@/router";

export interface NavItem {
  to: AppPath;
  label: string;
  icon: typeof Inbox;
  /** second key after "g" */
  key: string;
  description: string;
}

export const NAV_GROUPS: { label: string; items: NavItem[] }[] = [
  {
    label: "Workspace",
    items: [
      { to: "/", label: "Overview", icon: LayoutDashboard, key: "o", description: "Today at a glance" },
      { to: "/inbox", label: "Inbox", icon: Inbox, key: "i", description: "What needs you" },
      { to: "/activity", label: "Activity", icon: Activity, key: "a", description: "Every message and comment" },
      { to: "/people", label: "People", icon: Users, key: "e", description: "Who you talk to, and what the assistant remembers" },
      { to: "/page", label: "Page", icon: Flag, key: "f", description: "Posts, comments, profile and insights of your Page" },
      { to: "/studio", label: "Studio", icon: SquarePen, key: "c", description: "Write, approve and schedule Page posts" },
      { to: "/insights", label: "Insights", icon: ChartColumn, key: "n", description: "How things are going" },
    ],
  },
  {
    label: "Agent",
    items: [
      { to: "/training", label: "Training", icon: AudioLines, key: "t", description: "Personality, rules and your voice" },
      { to: "/knowledge", label: "Knowledge", icon: BookOpen, key: "k", description: "What the agent knows" },
      { to: "/plans", label: "Plans", icon: ListChecks, key: "l", description: "Give the agent a goal — you approve each step" },
      { to: "/playground", label: "Playground", icon: FlaskConical, key: "p", description: "Try a message safely" },
    ],
  },
  {
    label: "System",
    items: [{ to: "/settings", label: "Settings", icon: Settings, key: "s", description: "Mode and connection health" }],
  },
];

export const NAV_ITEMS = NAV_GROUPS.flatMap((g) => g.items);
