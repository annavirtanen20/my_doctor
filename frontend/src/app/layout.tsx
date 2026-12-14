import type { Metadata } from "next";
import "./globals.css";
import { APP_NAME } from "@/lib/api";

export const metadata: Metadata = {
  title: `${APP_NAME} — Анонимная медкарта и ИИ-консилиум`,
  description:
    "Умная персональная медкарта с автоудалением ФИО, одностраничная сводка для врача и предварительный ИИ-консилиум из 3 моделей.",
  manifest: "/manifest.json",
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
