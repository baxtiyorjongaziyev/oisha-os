import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";

export async function POST(request: NextRequest): Promise<NextResponse> {
  const baseUrl =
    process.env.INTERNAL_API_URL ??
    process.env.OISHA_API_URL ??
    process.env.NEXT_PUBLIC_OISHA_API_URL ??
    "http://127.0.0.1:8080";

  const headers: HeadersInit = { "content-type": "application/json" };
  const cookie = request.headers.get("cookie");
  if (cookie) headers["cookie"] = cookie;
  const authHeader = request.headers.get("authorization");
  if (authHeader) headers["authorization"] = authHeader;
  const apiSecret = process.env.OISHA_API_SECRET;
  if (apiSecret && !authHeader) headers["authorization"] = `Bearer ${apiSecret}`;

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ detail: "Invalid JSON payload" }, { status: 400 });
  }

  try {
    const response = await fetch(`${baseUrl.replace(/\/$/, "")}/api/dashboard/sales-chat/ask`, {
      method: "POST",
      cache: "no-store",
      headers,
      body: JSON.stringify(body),
    });
    const payload = await response.json();
    return NextResponse.json(payload, { status: response.status });
  } catch (error) {
    return NextResponse.json(
      {
        real_data: false,
        answer: `Oisha API unavailable: ${error instanceof Error ? error.message : "unknown error"}`,
      },
      { status: 503 }
    );
  }
}
