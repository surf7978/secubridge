import type { ReactNode } from "react";

export const metadata = {
  title: "시큐브릿지 · 계정",
  description: "시큐브릿지 회원가입 및 로그인",
  robots: { index: false, follow: false },
};

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="ko" suppressHydrationWarning>
      <head>
        <meta name="theme-color" content="#f5f6f8" />
        <link rel="icon" type="image/png" href="/demo/assets/secubridge-favicon.png?v=3" />
        <script src="/demo/assets/theme.js?v=12" />
        <link rel="stylesheet" href="/demo/assets/style.css?v=4" />
        <link rel="stylesheet" href="/demo/assets/themes.css?v=1" />
        <link rel="stylesheet" href="/demo/assets/account.css?v=2" />
        <link rel="stylesheet" href="/demo/assets/brand-refinement.css?v=1" />
        <link rel="stylesheet" href="/demo/assets/main-presentation.css?v=5" />
        <link rel="stylesheet" href="/demo/assets/auth-experience.css?v=1" />
        <link
          rel="stylesheet"
          href="/demo/assets/auth-experience-responsive.css?v=1"
        />
      </head>
      <body>{children}</body>
    </html>
  );
}
