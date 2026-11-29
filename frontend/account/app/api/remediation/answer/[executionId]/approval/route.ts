import { forward } from "../../route";

export const dynamic = "force-dynamic";

export async function POST(request: Request, context: { params: Promise<{ executionId: string }> }) {
  const { executionId } = await context.params;
  if (!/^[0-9a-f]{32}$/.test(executionId)) {
    return Response.json({ detail: { code: "EXECUTION_NOT_FOUND" } }, { status: 404, headers: { "cache-control": "private, no-store" } });
  }
  return forward(request, `/v1/remediation/answer/${executionId}/approval`);
}
