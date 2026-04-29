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
  const sessionId = requiredArg("--session-id");
  const sessionFile = requiredArg("--session-file");
  const cwd = requiredArg("--cwd");
  const promptFile = requiredArg("--prompt-file");

  process.chdir(openclawRoot);

  const runnerModuleUrl = pathToFileURL(
    path.join(openclawRoot, "dist", "pi-embedded-runner-BfhaX2Wv.js"),
  ).href;
  const { s: prepareSessionManagerForRun } = await import(runnerModuleUrl);
  if (typeof prepareSessionManagerForRun !== "function") {
    throw new Error("Could not load OpenClaw prepareSessionManagerForRun export");
  }

  const piAgentModuleUrl = pathToFileURL(
    path.join(
      openclawRoot,
      "node_modules",
      "@mariozechner",
      "pi-coding-agent",
      "dist",
      "index.js",
    ),
  ).href;
  const { SessionManager } = await import(piAgentModuleUrl);
  const promptText = fs.readFileSync(promptFile, "utf8");
  const sessionDir = path.dirname(sessionFile);
  const hadSessionFile = fs.existsSync(sessionFile);
  const sessionManager = hadSessionFile
    ? SessionManager.open(sessionFile, sessionDir, cwd)
    : SessionManager.create(cwd, sessionDir);

  if (!hadSessionFile) {
    sessionManager.newSession({ id: sessionId });
  }

  await prepareSessionManagerForRun({
    sessionManager,
    sessionFile: sessionManager.getSessionFile() || sessionFile,
    hadSessionFile,
    sessionId,
    cwd,
  });

  sessionManager.appendMessage({
    role: "user",
    content: promptText,
    timestamp: Date.now(),
  });
}

main().catch((err) => {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
