import { redirect } from 'next/navigation';
import { getChatGPTUser, chatGPTSignOutPath } from './chatgpt-auth';
import { getProfile } from '../server/profile-store';
import { accountEntryState, loginEntryRedirect } from '../server/account-entry-state.mjs';
import RegisterForm from './register-form';
import AccountDetailsScreen from './account-details-screen';

export default async function MemberScreen({ intent }: { intent: 'login' | 'signup' | 'account' }) {
  if (intent === 'account') return <AccountDetailsScreen intent="account" />;
  const user = await getChatGPTUser();
  let profile = null, unavailable = false;
  if (user) { try { profile = await getProfile(user.userId); } catch { unavailable = true; } }
  const state = accountEntryState(user, profile, unavailable);
  const destination = loginEntryRedirect(intent, state);
  if (destination) redirect(destination);
  if (state === 'guest') return <iframe title="시큐브릿지 로그인 · 기록의 연결" src="/account-entry" style={{position:'fixed',inset:0,width:'100%',height:'100dvh',border:0,zIndex:20,background:'#05080f'}} />;
  const returning = state === 'returning';
  return <section className="live-entry">
    <link rel="stylesheet" href="/demo/assets/account-entry/member.css?v=1" />
    <header className="member-top"><a href="/" aria-label="시큐브릿지 소개"><img src="/demo/assets/secubridge-logo.png" alt="SecuBridge" /></a><span className="member-preview-label">나의 시큐브릿지 계정</span><a className="member-signout" href={chatGPTSignOutPath('/login')} target="_top">로그아웃 ↗</a></header>
    <div className="member-shell"><div className="member-context"><span className="member-kicker">YOUR NEXT CHAPTER</span>
      <h2>{returning ? <><span className="member-name">{profile!.displayName}</span>님,<br />다음 기록을 이어볼까요?</> : unavailable ? <>잠시 연결을<br />확인하고 있습니다.</> : <>당신의 이름으로,<br />첫 기록을 시작하세요.</>}</h2>
      <p>{returning ? '확인한 근거와 남겨둔 조치가 당신의 다음 작업으로 이어집니다.' : '흩어진 기록이 모이는 곳. 내 작업 공간에서 기록을 이어가세요.'}</p>
      <div className="member-thread"><span>근거</span><i /><span>수정</span><i /><span>검토</span><i /><span>기록</span></div><small>근거를 잇고, 보안을 기록하다.</small>
    </div><div className="member-destination">
      {unavailable ? <><h3>계정 정보를 불러오지 못했습니다.</h3><p role="alert">잠시 후 다시 시도해주세요. 기존 가입 정보는 변경되지 않았습니다.</p><a className="member-primary" href="/login">다시 시도 <span>↻</span></a></> : returning ? <>
        <div className="destination-heading"><span>YOUR WORKSPACE</span></div><div className="destination-icon" aria-hidden="true">↗</div><h3>나의 작업 공간</h3><p>프로젝트의 환경과 지적사항을 확인하고,<br />근거가 연결된 조치를 이어가세요.</p>
        <div className="destination-rows"><span>프로젝트 환경 <b>기술과 적용 조건</b></span><span>조치 작업 공간 <b>근거와 수정 기록</b></span><span>결과서 <b>제출 전 기록 확인</b></span></div><a className="member-primary" href="/demo?theme=dark">작업 공간으로 이동 <span>→</span></a>
      </> : <><div className="destination-heading"><span>MAKE IT YOURS</span></div><h3>어떤 이름으로<br />기록을 이어갈까요?</h3><p>계정과 작업 공간에 표시할 이름입니다.</p><div className="verified-member">인증된 이메일<strong>{user!.email}</strong></div><RegisterForm initialName={user!.fullName ?? ''} /></>}
    </div></div><footer className="member-footer"><a href="/">← 소개 화면으로</a><span>SECU BRIDGE / YOUR CONNECTED WORKSPACE</span></footer>
  </section>;
}
