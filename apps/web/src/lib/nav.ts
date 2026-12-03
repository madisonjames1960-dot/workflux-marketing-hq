/**
 * Main navigation (from the product brief). Items without `href` are not built yet and are
 * shown as "coming", with the phase that delivers them — never as fake pages.
 */
export type NavItem = { label: string; href?: string; phase?: number };

export const NAV: NavItem[] = [
  { label: "Marketing Overview", href: "/overview" },
  { label: "AI Employees", href: "/ai-team" },
  { label: "Marketing Strategy", href: "/strategy" },
  { label: "Content Studio", href: "/content" },
  { label: "Campaigns", href: "/campaigns" },
  { label: "Social Media", phase: 7 },
  { label: "Leads and CRM", phase: 7 },
  { label: "Brand Centre", href: "/brand" },
  { label: "Analytics and Reports", phase: 8 },
  { label: "Approvals", href: "/approvals" },
  { label: "Tasks", href: "/tasks" },
  { label: "Integrations", phase: 7 },
  { label: "Billing", phase: 6 },
];

export const SETTINGS_NAV: NavItem[] = [
  { label: "Business profile", href: "/onboarding" },
  { label: "Team", href: "/team" },
  { label: "Security", href: "/settings/security" },
];
