// Номер сборки: по нему установленное приложение узнаёт, что вышла новая версия.
// Через process.env, чтобы все процессы одной сборки получили одно значение.
process.env.NEXT_PUBLIC_BUILD_ID ||= String(Date.now());

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  env: { NEXT_PUBLIC_BUILD_ID: process.env.NEXT_PUBLIC_BUILD_ID },
};

export default nextConfig;
