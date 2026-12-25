import type { Metadata, Viewport } from "next";
import "./globals.css";
import { APP_NAME } from "@/lib/api";
import { STARTUP_IMAGES } from "@/lib/splash";

export const metadata: Metadata = {
  title: `${APP_NAME} — подскажем, что делать, если плохо`,
  description:
    "Опишите, что беспокоит: подскажем, насколько это срочно, что делать сейчас и как подготовиться к врачу. Без ФИО и паспорта.",
  manifest: "/manifest.json",
  appleWebApp: { capable: true, title: APP_NAME, statusBarStyle: "default", startupImage: STARTUP_IMAGES },
  // Next пишет только mobile-web-app-capable, а экраны запуска на айфоне требуют имя с apple-
  other: { "apple-mobile-web-app-capable": "yes" },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#0f766e",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="ru">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
