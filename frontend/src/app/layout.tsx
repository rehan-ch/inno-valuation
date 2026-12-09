import type { Metadata, Viewport } from "next";
import { IBM_Plex_Sans } from "next/font/google";
import { connection } from "next/server";
import "./globals.css";

const body = IBM_Plex_Sans({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-body",
});

export const metadata: Metadata = {
  title: "InnoValuation",
  description: "Innovation diagnostic platform.",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
};

export default async function RootLayout({ children }: LayoutProps<"/">) {
  // Every page is rendered per request, never ahead of time: the content policy set in
  // src/proxy.ts carries a nonce that Next.js must put on the scripts of this very
  // response. A page built ahead would hold scripts without one, and none would run.
  await connection();
  return (
    <html lang="en" className={`${body.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col">
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:fixed focus:top-4 focus:left-4 focus:z-50 focus:rounded-md focus:border focus:border-neutral-300 focus:bg-white focus:px-3 focus:py-2 focus:text-sm focus:text-neutral-900"
        >
          Skip to content
        </a>
        {children}
      </body>
    </html>
  );
}
