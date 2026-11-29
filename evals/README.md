# 평가셋

G5: 최종 평가셋은 **50건 이상**(동결 시점 기준)이고 **관련 질문과 비관련 질문이 각각 절반**입니다. 개선 전후를 같은 셋으로 두 번 이상 재서 회귀를 숫자로 보입니다.

**평가셋이 쉬우면 어떤 개선도 보이지 않습니다.** 같은 문항 구성이라도 코퍼스가 작으면 검색 방식 네 가지가 모두 거의 같은 점수를 냅니다(DART 242청크에서 Recall@5가 0.93~1.00이었고, 11,022청크로 키우자 같은 문항의 순위 점수(MRR)가 0.10~0.22 내려갔습니다). 코퍼스를 다 모은 뒤에 v1을 동결하고, 일부러 어려운 문항을 넣으세요.

## 두 번에 나눠 동결합니다

| 버전 | 시점 | 건수 | 하는 일 |
|---|---|---|---|
| v1 | 11/3(화) | 30건 (관련 15, 비관련 15) | 사람이 정답을 판정하고 동결, 검색 베이스라인 점수 |
| v2 | 11/6(금) 중간 점검 전 | 50건 이상 (관련 25, 비관련 25) | v1의 30건은 그대로 두고 관련 10건과 비관련 10건 이상을 더해 다시 동결 |

v2를 동결한 뒤에는 **단일 에이전트 기준 점수도 v2로 다시 재고**, 멀티에이전트와 이후 모든 개선 전후 비교를 v2로 잽니다.

## 파일과 형식

`dataset_v1.jsonl`이 현재 형식과 기준 문항입니다. v2는 v1의 기존 30건을 그대로 보존하고, 새 질문 20건의 독립 판정이 끝난 뒤 `dataset_v2.jsonl`로 확정합니다.

현재 준비 중인 `dataset_v2.draft.jsonl`은 검토 전 초안이며, 함께 있는 `v2_gold_review_sheet.md`에서 다른 팀원이 새 질문의 정답과 근거를 판정해야 합니다. 초안은 기본적으로 평가 실행이나 동결에 사용하지 않습니다. 사용자가 명시적으로 승인한 비공식 파일럿만 실행기의 `--draft-pilot`으로 허용하며, 결과는 `draft_pilot`·비동결로 기록되고 공식 기준선이나 동결 자료로 취급하지 않습니다. 공식 v2 평가는 독립 검토 완료 후 정답 필드를 확정해 `dataset_v2.jsonl`로 저장하고 동결한 뒤 실행합니다. 초안 첫 30건은 v1 파일의 바이트를 그대로 복사한 것입니다.

| 필드 | 뜻 |
|---|---|
| `kind` | `relevant`(코퍼스에 답이 있다) 또는 `irrelevant`(주제 안이지만 코퍼스에 답이 없다. 거절이 정답) |
| `irrelevant_type` | 비관련만. 아래 4종 중 하나: `out_of_domain`, `unknown_entity`, `missing_attribute`, `wrong_period` |
| `as_of` | 정답 기준일. 코퍼스가 바뀌면 정답이 바뀌는 문항(최신 공시, 개정 법령)을 가려내는 근거 |
| `corpus_version` | 이 문항을 쓸 때의 코퍼스 버전(`data/manifest.jsonl`의 해시 또는 날짜) |
| `expected` | 정답 또는 판정 기준 |
| `gold_chunks` | 정답 근거가 있는 청크나 문서 위치. 비관련은 빈 목록 |
| `why` | 정답을 정한 기준. 팀원끼리 판단이 갈릴 때 돌아보는 근거 |

**잘 되는 것만 모으면 평가가 아니라 자랑입니다.** 비관련 질문, 애매한 질문, 말을 바꿔 묻는 질문을 반드시 넣으세요.

## 비관련 질문은 4종을 섞습니다

한 종류만 쓰면 쉬운 거절만 늘어 점수가 부풀려집니다. 비관련 절반 안에서 4종이 모두 들어가야 합니다.

| `irrelevant_type` | 뜻 | 예 (금융 공시 코퍼스) |
|---|---|---|
| `out_of_domain` | 도메인 밖 | "서울 날씨는?" |
| `unknown_entity` | 코퍼스에 없는 기업이나 대상 | 코퍼스에 없는 회사의 영업이익 |
| `missing_attribute` | 있는 대상이지만 코퍼스에 없는 항목 | 있는 회사의 코퍼스에 없는 항목 |
| `wrong_period` | 같은 공시인데 기간이 다름 | 3분기를 물었는데 코퍼스에는 2분기만 있음 |

## 질문은 정답을 보지 않고 씁니다

질문을 쓰는 사람은 정답 청크를 열어 보지 않고 질문을 씁니다. 정답을 보고 쓴 질문은 정답 문장의 낱말을 그대로 따라 쓰게 되어 검색이 쉬워집니다. 정답 청크는 다른 팀원이 나중에 찾아 `gold_chunks`에 적습니다.

## 동결

```bash
python evals/freeze.py dataset_v1.jsonl     # sha256과 건수를 FROZEN.json에 기록
python evals/freeze.py --check              # 동결 이후 바뀐 파일이 없는지 확인
```

동결 뒤에는 정답을 고치지 않습니다. `tests/test_frozen_evals.py`가 PR마다 해시를 확인하고, 바뀌면 CI가 실패합니다. 정답이 정말 틀렸다면 파일을 고치지 말고 `docs/`에 이유를 적고 강사와 상의하세요.

### 동결 뒤에 코퍼스를 바꿨다면

코퍼스가 바뀌면 정답이 달라지는 문항이 생깁니다(DART 실험에서는 동결한 v1 30건 중 10건이 그랬습니다). 평가셋 파일은 고치지 않고 `evals/exclusions.json`에 문항 id와 사유를 적어 **지표에서만 뺍니다**. 사유를 공개하는 것이 조건이며, 제외 때문에 50건 밑으로 줄어도 감점하지 않습니다. `EVAL_REPORT.md` 2장에 제외 건수를 적으세요.

```json
{"as_of": "2026-11-08", "excluded": [{"id": 7, "reason": "신규 공시로 정답 청크가 바뀜"}]}
```

## 판정 방식

정확 일치, 스키마 통과, 규칙 기반, LLM-as-judge 모두 가능합니다. 다만 **어떤 방식이고 한계가 무엇인지** `EVAL_REPORT.md`에 적어야 합니다. 생성 모델과 판정 모델은 같은 것으로 두지 마세요. 후한 점수가 나옵니다.

청크 id가 일치하는지만 보면 "답이 질문에 맞는가"는 알 수 없습니다. 한계로 적으세요. 하나의 정확도로 합치지 말고 `EVAL_REPORT.md` 2장의 **지표 5개**로 나눠 보고합니다.

## 결과 보관

재측정 결과의 원시 파일은 `evals/results/`에 둡니다. 평가자가 샘플 몇 문항을 다시 돌려 숫자가 맞는지 보므로, **한 줄 재현 명령**을 `EVAL_REPORT.md` 9장에 적으세요.

## Deep Agent ON/OFF 짝비교 파일럿

`run_deep_agent_toggle.py`는 사전 계산한 `fix_plan` 입력과 검색 후보 스냅샷을 같은 해시로 고정한 뒤, 별도 `thread_id`에서 OFF/ON을 각각 실행합니다. 두 arm은 같은 답변 작성기와 검증기를 사용하며, ON arm에만 답변 작성 전 Deep Agent 분석을 추가합니다. Deep Agent가 실패하면 공통 작성기가 예산 안에서 분석 메모 없이 이어갑니다. 검증 거절은 검색 근거를 고정한 채 답변 수정·재검증을 최대 한 번 합니다. 비대상 task나 근거 부족은 두 arm 모두 `no_result`로 끝납니다.

기본 데모 모드는 실제 모델을 부르지 않으므로 답변을 생성하거나 의미 검증을 하지 않습니다. 그래프 경로와 ON/OFF 상태 초기화만 확인하며 품질 비교 결과로 쓰면 안 됩니다. 실제 답변 비교는 명시적인 `--live` 실행에서만 가능하고, JSONL 결과의 `draft`, `verification_result`, `fallback`, 각 arm의 `usage`, `reported_model_id_status`를 함께 확인합니다. 세 단계는 모두 `.env`의 같은 `OPENROUTER_CHAT_MODEL` 설정을 사용합니다. 결과는 응답에서 보고된 모델 ID가 양쪽에서 같은지도 확인하지만, 공급자 별칭(alias)을 쓰면 동일 모델 revision까지 고정됐다고 보장할 수 없습니다. 점수화와 공식 비교는 아니며, 주 지표·비용 한도 등을 `evals/PREREGISTER.md`에 먼저 등록해야 합니다.

입력은 문항마다 JSON 객체 한 개를 둔 JSONL입니다. 필수 필드는 `case_id`, `task` (`fix_plan`), `question`, `code_snippet`, `evidence_sufficient`, `retrieval_hits`입니다. 각 검색 결과는 `RetrievalHit` 형식이며, `Chunk` 원문·해시·출처 메타데이터가 검증되어야 합니다. 검색 설정은 선택 필드 `retrieval_config`에 평탄한 값으로 넣을 수 있고, 함께 검색 해시에 포함됩니다. 기존 `dataset_v1.jsonl`은 코드 조각과 고정 검색 후보가 없는 일반 질의 평가셋이므로 이 runner 입력으로 사용하지 않습니다.

기본 실행은 실제 모델을 부르지 않는 결정적 데모입니다.

```bash
python evals/run_deep_agent_toggle.py path/to/fix_plan_cases.jsonl
```

실제 OpenRouter 파일럿은 `.env`에 있는 기존 `OPENROUTER_CHAT_MODEL`·`OPENROUTER_API_KEY`를 사용하고 `--live`를 명시해야 합니다. 실행 사례 수를 명시한 상한으로 제한합니다. 체크아웃에 `.env`가 없다면 기존 로컬 `.env` 경로를 `--env-file`로 지정합니다.

```bash
python evals/run_deep_agent_toggle.py path/to/fix_plan_cases.jsonl --live --max-cases 1 --max-provider-attempts 11 --env-file path/to/.env
```

적격 ON arm의 Deep Agent는 공급자 요청 시도 최대 3회입니다. `--max-provider-attempts`는 두 arm과 모든 문항에서 Deep Agent·작성기·검증기를 합친 배치 전체 상한입니다. 한 문항이 모든 경로(Deep Agent 3회 및 양 arm 검증 수정 1회)를 쓰면 최대 11회가 필요합니다. 더 낮게 지정하면 남은 문항이나 단계가 예산 부족으로 끝날 수 있고 그 상태가 결과에 기록됩니다. 이 요청 상한은 금액 상한을 대체하지 않습니다. 비용 기준과 주 지표를 `evals/PREREGISTER.md`에 먼저 합의·등록한 뒤 측정해야 합니다. runner는 결과를 `evals/results/`의 새 JSONL 파일로 저장하며 동결 평가 파일을 덮어쓰지 않습니다. Langfuse가 켜져 있으면 metadata에는 문항 원문 없이 각 arm의 `retrieval_hash`와 조건 식별자를 기록하고, 실제 모델 generation observation에는 전달 messages와 반환 메시지를 원문으로 기록합니다. 따라서 평가 문항·코드·보안 내용이 prompt에 포함되면 Langfuse trace에서 열람할 수 있습니다.
