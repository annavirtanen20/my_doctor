// Версия сборки на сервере: установленное приложение сверяет её со своей (components/AppUpdate.tsx)
export const dynamic = "force-dynamic";

export function GET() {
  return Response.json(
    { version: process.env.NEXT_PUBLIC_BUILD_ID },
    { headers: { "Cache-Control": "no-store" } }
  );
}
