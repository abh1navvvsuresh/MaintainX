import {
  Activity,
  AlertTriangle,
  BarChart3,
  Bot,
  BookOpen,
  Boxes,
  Brain,
  CalendarDays,
  ClipboardList,
  Cog,
  Cpu,
  Database,
  FileBarChart,
  Gauge,
  History,
  LayoutDashboard,
  type LucideIcon,
  MessagesSquare,
  Network,
  Package,
  Plug,
  Radar,
  ScanSearch,
  Settings,
  SlidersHorizontal,
  Stethoscope,
  Timer,
  TrendingDown,
  Users,
  Wallet,
  Wrench,
} from "lucide-react";

export interface NavItem {
  title: string;
  href: string;
  icon: LucideIcon;
}

export interface NavSection {
  title: string;
  items: NavItem[];
}

export const NAVIGATION: NavSection[] = [
  {
    title: "Overview",
    items: [
      { title: "Executive Dashboard", href: "/dashboard", icon: LayoutDashboard },
      { title: "Fleet Overview", href: "/fleet", icon: Boxes },
      { title: "Live Monitoring", href: "/live", icon: Activity },
    ],
  },
  {
    title: "Asset Management",
    items: [
      { title: "Components", href: "/components", icon: Cpu },
      { title: "Asset Registry", href: "/assets", icon: Database },
    ],
  },
  {
    title: "Intelligence",
    items: [
      { title: "Predictive Analytics", href: "/intelligence/predictive", icon: Brain },
      { title: "Failure Predictions", href: "/intelligence/failures", icon: TrendingDown },
      { title: "Anomaly Detection", href: "/intelligence/anomalies", icon: Radar },
      { title: "Model Performance", href: "/intelligence/models", icon: Gauge },
      { title: "Explainability", href: "/intelligence/explainability", icon: ScanSearch },
    ],
  },
  {
    title: "AI Operations",
    items: [
      { title: "Agent Control Center", href: "/agents", icon: Bot },
      { title: "Alert Inbox", href: "/alerts", icon: AlertTriangle },
      { title: "Fault Diagnosis", href: "/diagnosis", icon: Stethoscope },
      { title: "Maintenance Copilot", href: "/copilot", icon: MessagesSquare },
      { title: "Knowledge Base", href: "/knowledge", icon: BookOpen },
    ],
  },
  {
    title: "Maintenance",
    items: [
      { title: "Work Orders", href: "/work-orders", icon: ClipboardList },
      { title: "Maintenance Calendar", href: "/calendar", icon: CalendarDays },
      { title: "Repair History", href: "/repairs", icon: History },
      { title: "Technician Management", href: "/technicians", icon: Wrench },
      { title: "Spare Parts Inventory", href: "/parts", icon: Package },
    ],
  },
  {
    title: "Analytics",
    items: [
      { title: "Downtime Analytics", href: "/analytics/downtime", icon: Timer },
      { title: "Failure Analysis", href: "/analytics/failures", icon: BarChart3 },
      { title: "Maintenance Cost Analysis", href: "/analytics/costs", icon: Wallet },
      { title: "Operational Reports", href: "/analytics/reports", icon: FileBarChart },
    ],
  },
  {
    title: "Administration",
    items: [
      { title: "Integrations", href: "/admin/integrations", icon: Plug },
      { title: "Data Sources", href: "/admin/data-sources", icon: Network },
      { title: "Model Configuration", href: "/admin/models", icon: SlidersHorizontal },
      { title: "Agent Configuration", href: "/admin/agents", icon: Cog },
      { title: "User Management", href: "/admin/users", icon: Users },
      { title: "System Settings", href: "/admin/settings", icon: Settings },
    ],
  },
];

export const ALL_NAV_ITEMS: NavItem[] = NAVIGATION.flatMap((section) => section.items);

export function findNavItem(pathname: string): { section: NavSection; item: NavItem } | null {
  for (const section of NAVIGATION) {
    for (const item of section.items) {
      if (pathname === item.href || pathname.startsWith(`${item.href}/`)) return { section, item };
    }
  }
  return null;
}

