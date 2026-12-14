import type { Metadata, Viewport } from "next";
import "./globals.css";
import { APP_NAME } from "@/lib/api";

export const metadata: Metadata = {
  title: `${APP_NAME} — подскажем, что делать, если плохо`,
  description:
    "Опишите, что беспокоит: подскажем, насколько это срочно, что делать сейчас и как подготовиться к врачу. Без ФИО и паспорта.",
  manifest: "/manifest.json",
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
