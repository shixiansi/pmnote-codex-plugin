#!/usr/bin/env node
"use strict";

const { spawn } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

const scriptPath = path.resolve(__dirname, "..", "run_pmnote_server.py");
const pythonCommand =
  process.env.PMNOTE_PYTHON ||
  process.env.PYTHON ||
  (process.platform === "win32" ? "python" : "python3");
const debugLogPath = process.env.PMNOTE_MCP_DEBUG_LOG;
const rawArgs = process.argv.slice(2);
const forwardedArgs = rawArgs[0] === "pmnote-mcp" ? rawArgs.slice(1) : rawArgs;

const debugLog = (event, payload = null) => {
  if (!debugLogPath) {
    return;
  }
  try {
    fs.appendFileSync(
      debugLogPath,
      `${JSON.stringify({ event, payload })}\n`,
      "utf8",
    );
  } catch {
    // Debug logging must never interfere with MCP stdio.
  }
};

debugLog("node_wrapper_start", {
  argv: rawArgs,
  forwardedArgv: forwardedArgs,
  cwd: process.cwd(),
  pythonCommand,
});

const child = spawn(pythonCommand, [scriptPath, ...forwardedArgs], {
  cwd: process.cwd(),
  env: process.env,
  stdio: ["pipe", "pipe", "pipe"],
  windowsHide: true,
});

const ignoreBrokenPipe = (error) => {
  if (error && error.code !== "EPIPE") {
    console.error(error.message);
  }
};

const startForwardingStdin = () => {
  debugLog("node_child_spawn");
  process.stdin.on("data", (chunk) => {
    debugLog("node_stdin_data", { bytes: chunk.length });
    child.stdin.write(chunk);
  });
  process.stdin.on("end", () => {
    debugLog("node_stdin_end");
    child.stdin.end();
  });
  process.stdin.resume();
};

// Keep the npx-launched Node process as the stdio owner. This avoids relying on
// grandchild handle inheritance on Windows when Codex launches npx.cmd.
child.once("spawn", startForwardingStdin);
child.stdout.on("data", (chunk) => {
  debugLog("node_stdout_data", { bytes: chunk.length });
  process.stdout.write(chunk);
});
child.stderr.on("data", (chunk) => {
  debugLog("node_stderr_data", { bytes: chunk.length });
  process.stderr.write(chunk);
});

process.stdin.on("error", ignoreBrokenPipe);
process.stdout.on("error", ignoreBrokenPipe);
process.stderr.on("error", ignoreBrokenPipe);
child.stdin.on("error", ignoreBrokenPipe);
child.stdout.on("error", ignoreBrokenPipe);
child.stderr.on("error", ignoreBrokenPipe);

child.on("error", (error) => {
  console.error(`Failed to start PMNote MCP Python server: ${error.message}`);
  process.exit(1);
});

child.on("exit", (code, signal) => {
  if (signal) {
    process.kill(process.pid, signal);
    return;
  }
  process.exit(code ?? 1);
});

for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => {
    child.kill(signal);
  });
}
