import type { Metadata, Viewport } from "next";

import { PwaSetup } from "@/components/PwaSetup";
import { ServerWakeBanner } from "@/components/ServerWake";
import { SessionProvider } from "@/lib/session";

import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Workflux Marketing HQ", template: "%s · Workflux Marketing HQ" },
  description: "Your coordinated AI marketing department.",
  applicationName: "Marketing HQ",
  appleWebApp: { capable: true, title: "Marketing HQ", statusBarStyle: "default" },
  icons: {
    icon: [{ url: "/favicon.png", sizes: "32x32" }, { url: "/icons/icon-192.png", sizes: "192x192" }],
    apple: [{ url: "/icons/apple-touch-icon.png", sizes: "180x180" }],
  },
  formatDetection: { telephone: false },
};

export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover", themeColor: "#4f46e5" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-screen font-sans antialiased">
        <SessionProvider>{children}</SessionProvider>
        <ServerWakeBanner />
        <PwaSetup />
      </body>
    </html>
  );
}
