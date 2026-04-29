#!/usr/bin/env node

import fs from "node:fs";
import path from "node:path";
import process from "node:process";
import { pathToFileURL } from "node:url";

function getArg(name) {
  const idx = process.argv.indexOf(name);
  if (idx < 0 || idx + 1 >= process.argv.length) {
    return null;
  }
  return process.argv[idx + 1];
}

function requiredArg(name) {
  const value = getArg(name);
  if (!value) {
    throw new Error(`Missing required arg: ${name}`);
  }
  return value;
}

async function main() {
  const openclawRoot = requiredArg("--openclaw-root");
  const cwd = requiredArg("--cwd");
  const sessionId = requiredArg("--session-id");
  const promptFile = requiredArg("--prompt-file");
  const outFile = requiredArg("--out-file");
  const agentId = getArg("--agent-id") || "main";
  const timeout = getArg("--timeout");

  process.chdir(openclawRoot);

  const agentModuleUrl = pathToFileURL(
    path.join(openclawRoot, "dist", "agent-command--EkV3fcG.js"),
  ).href;
  const agentModule = await import(agentModuleUrl);
  const agentCommand = agentModule.n;
  if (typeof agentCommand !== "function") {
    throw new Error("Could not load OpenClaw dist agentCommand export");
  }

  const promptText = fs.readFileSync(promptFile, "utf8");
  const result = await agentCommand({
    message: promptText,
    sessionId,
    agentId,
    workspaceDir: cwd,
    timeout,
    senderIsOwner: true,
    allowModelOverride: true,
    json: true,
  });
  const payload = {
    requestedSessionId: sessionId,
    actualSessionId: result?.meta?.agentMeta?.sessionId || sessionId,
    result,
  };
  fs.writeFileSync(outFile, JSON.stringify(payload, null, 2), "utf8");
}

main().catch((err) => {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
