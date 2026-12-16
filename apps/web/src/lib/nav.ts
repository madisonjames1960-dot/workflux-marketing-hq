/**
 * Main navigation (from the product brief). Items without `href` are not built yet and are
 * shown as "coming", with the phase that delivers them — never as fake pages.
 */
export type NavItem = { label: string; href?: string; phase?: number };

export const NAV: NavItem[] = [
  { label: "Team Chat", href: "/chat" },
  { label: "Marketing Overview", href: "/overview" },
  { label: "AI Employees", href: "/ai-team" },
  { label: "Marketing Strategy", href: "/strategy" },
  { label: "Content Studio", href: "/content" },
  { label: "Campaigns", href: "/campaigns" },
  { label: "Email & SMS", href: "/messaging" },
  { label: "Social Media", href: "/social" },
  { label: "Leads and CRM", href: "/leads" },
  { label: "Brand Centre", href: "/brand" },
  { label: "Brand Protection", href: "/brand-protection" },
  { label: "Analytics and Reports", href: "/analytics" },
  { label: "Approvals", href: "/approvals" },
  { label: "Tasks", href: "/tasks" },
  { label: "Integrations", href: "/integrations" },
  { label: "Billing", href: "/billing" },
];

/** Shown only to Marketing HQ platform admins. */
export const ADMIN_NAV: NavItem[] = [{ label: "Customers and trials", href: "/admin/billing" }];

export const SETTINGS_NAV: NavItem[] = [
  { label: "Business profile", href: "/onboarding" },
  { label: "Team", href: "/team" },
  { label: "Security", href: "/settings/security" },
];
