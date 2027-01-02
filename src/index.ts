import { Container, getContainer } from "@cloudflare/containers";

interface Env {
  MY_CONTAINER: DurableObjectNamespace<MyContainer>;
  VIDEO_EDITOR_TOKEN?: string;
}

export class MyContainer extends Container<Env> {
  defaultPort = 8000;
  sleepAfter = "10m";
  envVars = { VIDEO_EDITOR_TOKEN: this.env.VIDEO_EDITOR_TOKEN ?? "" };

  override onStart() {
    console.log("Video Editor container started");
  }

  override onStop() {
    console.log("Video Editor container stopped");
  }

  override onError(error: unknown) {
    console.error("Container error:", error);
  }
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/health") {
      return Response.json({ status: "gateway-ready" });
    }
    const token = env.VIDEO_EDITOR_TOKEN;
    if (!token || token.length < 32) return new Response("Service not configured", { status: 503 });
    const expected = new TextEncoder().encode(`Bearer ${token}`);
    const provided = new TextEncoder().encode(request.headers.get("Authorization") ?? "");
    if (provided.length !== expected.length || !crypto.subtle.timingSafeEqual(expected, provided)) {
      return new Response("Unauthorized", { status: 401 });
    }
    if (request.method === "POST") {
      const length = request.headers.get("Content-Length");
      if (length === null || !/^\d+$/.test(length)) {
        return new Response("Content-Length required", { status: 411 });
      }
      if (Number(length) > 51 * 1024 * 1024) {
        return new Response("Payload too large", { status: 413 });
      }
    }
    const response = await getContainer(env.MY_CONTAINER, "video-editor").fetch(request);
    const headers = new Headers(response.headers);
    headers.set("Cache-Control", "no-store");
    headers.set("X-Content-Type-Options", "nosniff");
    return new Response(response.body, { status: response.status, headers });
  },
};
