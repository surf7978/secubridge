# 로그인 테스트 공개주소 배포 준비

## 대상
- GCP 프로젝트 `proj3-d`, 리전 `asia-northeast3`
- 신규 서비스 후보 `secubridge-login-preview`
- 기존 운영 서비스 `proj3-d`는 변경하지 않는다.
- 데이터는 운영 계정과 분리된 테스트 PostgreSQL에만 저장한다. 기존 Supabase에 임의 마이그레이션을 적용하지 않는다.

## 확인된 접근
- 현재 로그인한 GCP 계정은 Cloud Run 서비스 생성·변경, Cloud Build 빌드 생성 권한이 있다.
- 프로젝트 IAM testIamPermissions 응답에서 `run.services.setIamPolicy`, `secretmanager.secrets.create`, `secretmanager.versions.add` 권한은 없다.
- Artifact Registry 프로젝트 단위 업로드 권한도 확인되지 않았다. 실제 빌드 시에는 지정된 빌드 서비스 계정의 저장소 권한을 별도로 확인해야 한다.
- 공개 접근을 설정하는 두 방법 모두 `run.services.setIamPolicy` 권한이 필요하다. 기존 서비스의 공개 설정을 변경하거나 우회하지 않는다.

## 준비 파일
아래 명령은 코드만 담긴 새 배포 폴더를 만들고 파일 해시를 `output/password-preview/source-manifest.json`에 저장한다.

```powershell
.\.venv\Scripts\python.exe scripts/prepare_password_preview.py --target tmp/password-preview-package
```

## 관리자와 필요한 설정
1. 테스트용 PostgreSQL 접속 정보를 전용 Secret `sb-login-preview-database-url`로 등록한다. Secret 값은 채팅이나 명령 인수로 전달하지 않고 관리 콘솔의 비밀 입력 경로로 등록한다.
2. 신규 런타임 서비스 계정 `sb-login-preview`를 만들고 이 Secret에만 Secret Accessor 권한을 부여한다. 기존 운영 Secret 접근을 일괄 허용하지 않는다.
3. 테스트 DB에 검토된 `003_password_accounts.sql`을 적용한다. 운영 테이블에 적용하지 않는다.
4. 신규 테스트 서비스만 공개하도록 관리자가 설정한다. 현재 사용자의 프로젝트 전체 권한을 넓힐 필요는 없다.

위 설정 확인 후에만 다음 명령을 실행한다. 빌드·저장·네트워크·실행 비용이 발생할 수 있으며, 최소 인스턴스 0은 비용 0을 보장하지 않는다.

```powershell
gcloud.cmd run deploy secubridge-login-preview --project=proj3-d --region=asia-northeast3 --source=tmp/password-preview-package --service-account=sb-login-preview@proj3-d.iam.gserviceaccount.com --min-instances=0 --max-instances=1 --cpu=1 --memory=512Mi --concurrency=8 --timeout=30s --no-allow-unauthenticated --set-secrets=DATABASE_URL=sb-login-preview-database-url:1 --set-env-vars=PASSWORD_AUTH_ORIGIN=https://secubridge-login-preview-179014930688.asia-northeast3.run.app
```

관리자가 신규 서비스를 공개하려면:

```powershell
gcloud.cmd run services add-iam-policy-binding secubridge-login-preview --project=proj3-d --region=asia-northeast3 --member=allUsers --role=roles/run.invoker
```

`status.url`로 실제 발급 주소를 확인하고, 로그인 페이지 원점과 `PASSWORD_AUTH_ORIGIN`이 정확히 일치하도록 설정한다. 주소를 추측해 배포 성공으로 보고하지 않는다. 기존 서비스 트래픽·IAM·비밀값·DB는 변경하지 않는다.

## 공개 검증
가입·중복·로그인·잘못된 비밀번호·새로고침·로그아웃·비로그인 대시보드 차단, Secure/HttpOnly 쿠키, 잘못된 Origin 거부를 실제 공개주소에서 재검증한다. 업무 분석 연결은 이 로그인 테스트 서비스 범위에 포함되지 않는다.
