import type { Metadata, Viewport } from "next";
import { Providers } from "@/components/providers";
import { AppShell } from "@/components/auth/app-shell";
import appleIcon from "@/branding/apple-icon-180.png";
import { brandFont } from "@/branding/fonts";
import icon from "@/branding/icon.svg";
import { APP_DESCRIPTION, APP_NAME, THEME_COLOR } from "@/lib/brand";
import "./globals.css";

export const metadata: Metadata = {
  title: APP_NAME,
  description: APP_DESCRIPTION,
  applicationName: APP_NAME,
  icons: {
    icon: { url: icon.src, type: "image/svg+xml" },
    apple: { url: appleIcon.src, sizes: "180x180" },
  },
};

export const viewport: Viewport = { themeColor: THEME_COLOR };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    // suppressHydrationWarning: next-themes sets the class on <html> before hydration.
    <html
      lang="fa"
      dir="rtl"
      className={`${brandFont.variable} h-full antialiased`}
      suppressHydrationWarning
    >
      <body className="min-h-full flex flex-col">
        <Providers>
          <AppShell>{children}</AppShell>
        </Providers>
      </body>
    </html>
  );
}
