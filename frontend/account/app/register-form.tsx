'use client';
import { useState, type FormEvent } from 'react';

export default function RegisterForm({ initialName, editing = false }: { initialName: string; editing?: boolean }) {
  const [name, setName] = useState([...initialName].slice(0, 40).join(''));
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [saved, setSaved] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (busy) return;
    setBusy(true); setError(''); setSaved(false);
    try {
      const response = await fetch('/api/account', {
        method: editing ? 'PATCH' : 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ displayName: name.trim() }),
      });
      const data = await response.json() as { registered?: boolean; error?: unknown };
      if (!response.ok || data?.registered !== true) throw Error(typeof data?.error === 'string' ? data.error : '가입 정보를 저장하지 못했습니다.');
      if (editing) { setSaved(true); setBusy(false); } else window.location.assign('/demo');
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '연결을 확인한 후 다시 시도해 주세요.'); setBusy(false);
    }
  }
  return <form className="register-form" onSubmit={submit}>
    <label htmlFor="display-name">표시 이름</label><input id="display-name" autoComplete="nickname" value={name} onChange={e => setName([...e.target.value].slice(0, 40).join(''))} minLength={1} maxLength={80} required placeholder="이름 또는 닉네임" disabled={busy} />
    <p>계정과 작업 공간에 표시할 이름입니다. (최대 40자)</p>
    {saved && <p role="status">프로필 이름을 저장했습니다.</p>}
    {error && <div role="alert" className="account-error">{error}</div>}
    <button className="primary auth-submit" type="submit" disabled={busy || !name.trim()}>{busy ? '저장 중…' : editing ? '이름 변경 저장' : '시큐브릿지 회원가입'}</button>
  </form>;
}
