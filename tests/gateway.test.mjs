/**
 * Execute the exact TypeScript Worker entrypoint with a fake Durable Object
 * boundary. This is a local contract check, not Cloudflare container emulation.
 */
import assert from "node:assert/strict";
import { timingSafeEqual } from "node:crypto";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import vm from "node:vm";
import ts from "typescript";

const source = await readFile(new URL("../src/index.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 },
});
const context = vm.createContext({
  Request, Response, Headers, URL, TextEncoder,
  crypto: { subtle: { timingSafeEqual } },
  console,
});
const fakeLibrary = new vm.SyntheticModule(["Container", "getContainer"], function () {
  this.setExport("Container", class { constructor(_ctx, env) { this.env = env; } });
  this.setExport("getContainer", (binding, name) => binding.get(name));
}, { context });
const workerModule = new vm.SourceTextModule(outputText, { context });
await workerModule.link((specifier) => {
  assert.equal(specifier, "@cloudflare/containers");
  return fakeLibrary;
});
await workerModule.evaluate();
const { default: worker, MyContainer } = workerModule.namespace;

const token = "synthetic-test-only-not-production-000000";
const valid = { Authorization: `Bearer ${token}` };
const request = (path, options) => new Request(`https://synthetic.example${path}`, options);

test("health, missing/short token and invalid credentials never acquire a container", async () => {
  let acquisitions = 0;
  const MY_CONTAINER = { get() { acquisitions++; throw new Error("unexpected acquisition"); } };
  assert.equal((await worker.fetch(request("/health"), { MY_CONTAINER })).status, 200);
  for (const VIDEO_EDITOR_TOKEN of [undefined, "", "short"]) {
    assert.equal((await worker.fetch(request("/docs"), { VIDEO_EDITOR_TOKEN, MY_CONTAINER })).status, 503);
  }
  const env = { VIDEO_EDITOR_TOKEN: token, MY_CONTAINER };
  for (const Authorization of ["", "Bearer incorrect", `Bearer ${"x".repeat(token.length)}`]) {
    assert.equal((await worker.fetch(request("/docs", { headers: { Authorization } }), env)).status, 401);
  }
  assert.equal(acquisitions, 0);
});

test("invalid or oversized body lengths never acquire a container", async () => {
  const MY_CONTAINER = { get() { throw new Error("unexpected acquisition"); } };
  const env = { VIDEO_EDITOR_TOKEN: token, MY_CONTAINER };
  for (const [length, status] of [[undefined, 411], ["not-a-number", 411], ["-1", 411], [String(52 * 1024 * 1024), 413]]) {
    const headers = { ...valid };
    if (length !== undefined) headers["Content-Length"] = length;
    assert.equal((await worker.fetch(request("/api/v1/upload", { method: "POST", headers }), env)).status, status);
  }
});

test("the owner path passes credentials through and returns no-store protected media", async () => {
  let acquiredName;
  let seenRequest;
  const MY_CONTAINER = {
    get(name) {
      acquiredName = name;
      return { async fetch(req) {
        seenRequest = req;
        assert.equal(req.headers.get("Authorization"), valid.Authorization);
        assert.equal(await req.text(), "synthetic");
        return new Response("processed", {
          status: 201,
          headers: { "Content-Type": "application/octet-stream", "Cache-Control": "public" },
        });
      } };
    },
  };
  const env = { VIDEO_EDITOR_TOKEN: token, MY_CONTAINER };
  const req = request("/api/v1/upload", {
    method: "POST", headers: { ...valid, "Content-Length": "9" }, body: "synthetic",
  });
  const result = await worker.fetch(req, env);
  assert.equal(acquiredName, "video-editor");
  assert.equal(seenRequest, req);
  assert.equal(result.status, 201);
  assert.equal(await result.text(), "processed");
  assert.equal(result.headers.get("Cache-Control"), "no-store");
  assert.equal(result.headers.get("X-Content-Type-Options"), "nosniff");
  assert.equal(result.headers.get("Content-Type"), "application/octet-stream");
  // Verify the class's declared environment configuration without starting a VM.
  assert.equal(new MyContainer({}, env).envVars.VIDEO_EDITOR_TOKEN, token);
  assert.equal(new MyContainer({}, { MY_CONTAINER }).envVars.VIDEO_EDITOR_TOKEN, "");
});
