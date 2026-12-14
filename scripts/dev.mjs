import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, "..");
const backendDir = path.join(rootDir, "backend");
const frontendDir = path.join(rootDir, "frontend");
const envPath = path.join(rootDir, ".env");

// Bootstrap a safe local-dev .env if missing (never committed; ignored by .gitignore)
if (!fs.existsSync(envPath)) {
  const jwtSecret = crypto.randomBytes(48).toString("base64url");
  const masterKey = crypto.randomBytes(32).toString("base64url");
  const cmdSecret = crypto.randomBytes(32).toString("base64url");
  const localEnv = [
    "NEXUS_ENV=development",
    "NEXUS_APP_NAME=NEXUS AI",
    "NEXUS_API_PREFIX=/api/v1",
    "NEXUS_BASE_URL=http://127.0.0.1:8000",
    "NEXUS_FRONTEND_URL=http://127.0.0.1:5173",
    "NEXUS_CORS_ORIGINS=http://127.0.0.1:5173,http://localhost:5173",
    `NEXUS_JWT_SECRET_KEY=${jwtSecret}`,
    `NEXUS_MASTER_ENCRYPTION_KEY=${masterKey}`,
    `NEXUS_COMMAND_SIGNING_SECRET=${cmdSecret}`,
    "DATABASE_URL=sqlite+aiosqlite:///./nexus_dev.db",
    "REDIS_URL=",
    "VITE_API_BASE_URL=/api/v1",
    "",
  ].join("\n");
  fs.writeFileSync(envPath, localEnv, "utf-8");
  console.log("[nexus] Created local development .env");
}

const isWin = process.platform === "win32";
const pythonBin = isWin
  ? path.join(backendDir, ".venv", "Scripts", "python.exe")
  : path.join(backendDir, ".venv", "bin", "python");

if (!fs.existsSync(pythonBin)) {
  console.error(`[nexus] Backend virtualenv not found at ${pythonBin}`);
  process.exit(1);
}

console.log("[nexus] Running Alembic database migrations...");
const migrate = spawnSync(pythonBin, ["-m", "alembic", "upgrade", "head"], {
  cwd: backendDir,
  stdio: "inherit",
});
if (migrate.status !== 0) {
  console.error("[nexus] Alembic migration failed.");
  process.exit(migrate.status ?? 1);
}

console.log("[nexus] Starting FastAPI backend (http://127.0.0.1:8000) and Vite frontend (http://127.0.0.1:5173)...");

const backendProc = spawn(
  pythonBin,
  ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload"],
  { cwd: backendDir, stdio: "inherit" }
);

const npmBin = isWin ? "npm.cmd" : "npm";
const frontendProc = spawn(npmBin, ["run", "dev"], {
  cwd: frontendDir,
  stdio: "inherit",
  shell: isWin,
});

function shutdown(signal) {
  console.log(`\n[nexus] Received ${signal}, shutting down services...`);
  backendProc.kill("SIGTERM");
  frontendProc.kill("SIGTERM");
  process.exit(0);
}

process.on("SIGINT", () => shutdown("SIGINT"));
process.on("SIGTERM", () => shutdown("SIGTERM"));

backendProc.on("exit", (code) => {
  if (code !== null && code !== 0) {
    console.error(`[nexus] Backend exited with code ${code}`);
    frontendProc.kill("SIGTERM");
    process.exit(code);
  }
});

frontendProc.on("exit", (code) => {
  if (code !== null && code !== 0) {
    console.error(`[nexus] Frontend exited with code ${code}`);
    backendProc.kill("SIGTERM");
    process.exit(code);
  }
});
