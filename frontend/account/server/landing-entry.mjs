export function landingForAccount(html, authenticated) {
  if (authenticated) return html;
  return html.replace('<a href="/demo?theme=dark">대시보드 ↗</a>',
    '<a href="/login">로그인 / 회원가입 ↗</a>')
    .replace('<a href="/demo?theme=dark">대시보드로 이동 ↗</a>',
      '<div class="entry-actions"><a href="/login">로그인하고 시작하기 ↗</a><a href="/signup" class="entry-signup">처음 오셨나요? 회원가입 →</a></div>')
    .replace('</head>', '<style>#ending .entry-actions{display:flex;flex-direction:column;align-items:center;gap:14px}#ending .entry-signup{background:transparent;color:#a3b8d6;padding:5px 10px;font-size:12px;border:0;box-shadow:none}#ending .entry-signup:hover{color:#e0ebff}</style></head>');
}
export function dashboardRedirect(authenticated) { return authenticated ? null : '/login'; }
