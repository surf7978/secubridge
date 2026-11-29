import { redirect } from "next/navigation";
import {
  getChatGPTUser,
  chatGPTSignInPath,
  chatGPTSignOutPath,
} from "./chatgpt-auth";
import { getProfile } from "../server/profile-store";
import RegisterForm from "./register-form";
import AccountBridge from "./account-bridge";
import GoogleLinkNotice from "./google-link-notice";

export default async function MemberScreen({
  intent,
}: {
  intent: "login" | "signup" | "account";
}) {
  const user = await getChatGPTUser();
  let profile = null,
    unavailable = false;
  if (user) {
    try {
      profile = await getProfile(user.userId);
    } catch {
      unavailable = true;
    }
  }
  if (user && !unavailable && intent === "login")
    redirect(profile ? "/demo" : "/signup");
  if (!user && intent === "account") redirect("/login");
  if (user && profile && intent === "signup") redirect("/demo");
  const registered = Boolean(profile);
  const localPreview = process.env.NODE_ENV === "development";
  const title =
    intent === "login"
      ? "좋은 흐름의 시작."
      : intent === "account" && registered
        ? "내 계정"
        : "시큐브릿지에 오신 것을 환영합니다.";
  return (
    <div className="auth-page">
      <aside className="auth-story">
        <a href="/demo" className="auth-brand-link">
          <img className="theme-logo-dark"
            src="/demo/assets/secubridge-logo.png"
            alt="SecuBridge"
            width="240"
            height="160"
          />          <img className="theme-logo-light"
            src="/demo/assets/secubridge-logo-light.png"
            alt="SecuBridge"
            width="240"
            height="160"
          />
        </a>
        <div className="auth-story-body">
          <span className="eyebrow">A LITTLE CLARITY. A BETTER FLOW.</span>
          <h1>
            흩어진 기록이,
            <br />
            하나의 흐름이 되는 곳.
          </h1>
          <p>근거를 잇고, 변화를 기록하고, 함께 검토해요.</p>
          <AccountBridge />
        </div>
        <span className="auth-story-footer">
          <i /> SecuBridge · 연결에서 시작하는 보안
        </span>
      </aside>
      <section className="auth-main">
        <header>
          <a href="/demo">← 작업 공간 둘러보기</a>
          <div className="theme-control" role="group" aria-label="화면 모드">
            <button
              data-theme-choice="light"
              aria-pressed="true"
              aria-label="라이트 모드"
            >
              라이트
            </button>
            <button
              data-theme-choice="dark"
              aria-pressed="false"
              aria-label="다크 모드"
            >
              다크
            </button>
          </div>
        </header>
        <div className="auth-content">
          <div className="auth-welcome-mark" aria-hidden="true">
            <span>↗</span>
            <i />
            <i />
            <i />
          </div>
          <span className="eyebrow">YOUR NEXT CHAPTER</span>
          <h2>{title}</h2>
          {unavailable ? (
            <>
              <p role="alert" className="account-error">
                계정 정보를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.
              </p>
              <a
                href={intent === "account" ? "/account" : "/signup"}
                className="primary"
              >
                다시 시도
              </a>
            </>
          ) : !user ? (
            <>
              <p>
                {intent === "login"
                  ? "반가워요. 나의 작업 공간으로 이어가 볼까요?"
                  : "ChatGPT 계정으로 본인 확인 후 시큐브릿지 프로필을 등록하세요."}
              </p>
              <a
                href={chatGPTSignInPath(
                  intent === "signup" ? "/signup" : "/login",
                )}
                target="_top"
                className="primary auth-submit"
                data-auth-submit
              >
                {localPreview
                  ? "개발용 계정으로 흐름 확인"
                  : `ChatGPT 계정으로 ${intent === "signup" ? "가입 시작" : "로그인"}`}
                <span>↗</span>
              </a>
              <div className="auth-method-note">
                비밀번호는 ChatGPT에서 관리합니다.
                <br />
                처음 이용하시는 경우 인증 후 표시 이름을 등록합니다.
              </div>
              <div className="auth-switch">
                {intent === "login" ? "처음 오셨나요? " : "이미 가입하셨나요? "}
                <a href={intent === "login" ? "/signup" : "/login"}>
                  {intent === "login" ? "회원가입" : "로그인"}
                </a>
              </div>
            </>
          ) : registered ? (
            <>
              <GoogleLinkNotice />
              <p>시큐브릿지에 등록된 내 계정입니다.</p>
              <dl className="account-details">
                <div>
                  <dt>표시 이름</dt>
                  <dd><RegisterForm initialName={profile!.displayName} editing /></dd>
                </div>
                <div>
                  <dt>인증된 이메일</dt>
                  <dd>{user.email}</dd>
                </div>
              </dl>
              <p>팀원 승인을 위해 GCP 프로젝트에 등록된 Google 계정을 연결해 주세요.</p>
              <a href="/api/google-link/start" target="_top" className="account-signout">
                Google 계정 연결
              </a>
              <a href="/demo" className="primary auth-submit">
                작업 공간으로 이동 →
              </a>
              <a
                className="account-signout"
                href={chatGPTSignOutPath("/demo")}
                target="_top"
              >
                로그아웃
              </a>
            </>
          ) : (
            <>
              <p>
                본인 확인이 완료되었습니다.
                <br />
                작업 공간에서 사용할 이름을 입력해 주세요.
              </p>
              <div className="verified-identity">
                <span>인증된 이메일</span>
                <strong>{user.email}</strong>
              </div>
              <RegisterForm initialName={user.fullName ?? ""} />
            </>
          )}
          <div className="auth-sample-note">
            {localPreview && (
              <p className="auth-development-note">
                로컬 개발 미리보기 · 실제 ChatGPT 인증 대신 개발용 계정을
                사용합니다. 공개 사이트의 계정과 연결되지 않습니다.
              </p>
            )}
            현재 업무 화면은 샘플 데이터로 제공됩니다.
            <br />
            계정 가입은 실제로 저장되며, 보안 분석 기능과는 별개입니다.
          </div>
        </div>
        <footer>SecuBridge · 근거를 잇고, 보안을 기록하다.</footer>
      </section>
    </div>
  );
}
