import { NextResponse } from "next/server";

export async function GET() {
  try {
    const backendUrl = process.env.BACKEND_API_URL;

    if (!backendUrl) {
      return NextResponse.json(
        {
          detail: "Backend API URL is not configured",
        },
        { status: 500 }
      );
    }

    const response = await fetch(
      `${backendUrl}/applications`,
      {
        method: "GET",
        cache: "no-store",
        signal: AbortSignal.timeout(30000),
      }
    );

    const data = await response.json();

    return NextResponse.json(data, {
      status: response.status,
    });
  } catch (error) {
    console.error("Application API error:", error);

    return NextResponse.json(
      {
        detail: "Unable to connect to DeployFlow backend",
      },
      { status: 502 }
    );
  }
}