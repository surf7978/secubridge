"use client";

import { useEffect, useState } from "react";

export default function GoogleLinkNotice() {
  const [message, setMessage] = useState("");

  useEffect(() => {
    const result = new URLSearchParams(window.location.search).get("google_link");
    if (result === "success")
      setMessage("Google 계정 연결을 완료했습니다. 이 계정이 GCP 프로젝트 팀원인지 확인한 뒤 검토할 수 있습니다.");
    else if (result === "failed")
      setMessage("Google 계정 연결을 완료하지 못했습니다. 설정과 계정 권한을 확인한 뒤 다시 시도해 주세요.");
  }, []);

  return message ? <p role="status">{message}</p> : null;
}
