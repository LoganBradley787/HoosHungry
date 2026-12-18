// Starts HoosHungry locally: installs what is missing, prepares the database,
// loads today's menus once a day, then runs the backend and the frontend
// together until Ctrl+C. Run it with `npm start` from the repository root.
import { spawn, spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const backend = path.join(root, "backend");
const frontend = path.join(root, "frontend");
const backendPort = Number(process.env.BACKEND_PORT || 8765);
const frontendPort = Number(process.env.FRONTEND_PORT || 5899);

function fail(message) {
  console.error(`\nError: ${message}`);
  process.exit(1);
}

function step(message) {
  console.log(`\n== ${message}`);
}

// Runs a command to completion with its output shown; returns its exit code.
function run(command, args, cwd) {
  const result = spawnSync(command, args, { cwd, stdio: "inherit" });
  if (result.error?.code === "ENOENT") return -1;
  return result.status ?? 1;
}

function npm(args) {
  // Under `npm start`, npm_execpath is npm's own script: run it with this Node.
  const npmCli = process.env.npm_execpath;
  if (npmCli?.endsWith(".js")) return run(process.execPath, [npmCli, ...args], frontend);
  return spawnSync("npm", args, { cwd: frontend, stdio: "inherit", shell: true }).status ?? 1;
}

function portFree(port) {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.once("error", () => resolve(false));
    server.listen(port, "127.0.0.1", () => server.close(() => resolve(true)));
  });
}

// Prerequisites.
// Vite 7 supports Node ^20.19.0 || >=22.12.0.
const [major, minor] = process.versions.node.split(".").map(Number);
if (!((major === 20 && minor >= 19) || (major === 22 && minor >= 12) || major >= 23)) {
  fail(`Node.js 20.19+ or 22.12+ is needed; this is ${process.version}.`);
}
if (run("uv", ["--version"], backend) !== 0) {
  fail("uv was not found. Install it from https://docs.astral.sh/uv/ and open a new terminal.");
}
for (const [name, port] of [["BACKEND_PORT", backendPort], ["FRONTEND_PORT", frontendPort]]) {
  if (!Number.isInteger(port) || port < 1 || port > 65535) fail(`${name} must be a port number.`);
  if (!(await portFree(port))) {
    fail(`Port ${port} is already in use. Stop what uses it or pick another, e.g. ${name}=${port + 1}.`);
  }
}

step("Installing backend dependencies (uv sync)");
if (run("uv", ["sync"], backend) !== 0) fail("uv sync failed; see the output above.");

if (!existsSync(path.join(frontend, "node_modules", ".package-lock.json"))) {
  step("Installing frontend dependencies (npm install)");
  if (npm(["install"]) !== 0) fail("npm install failed; see the output above.");
}

step("Applying database migrations");
const manage = (...args) => run("uv", ["run", "python", "manage.py", ...args], backend);
if (manage("migrate") !== 0) fail("Database migrations failed; see the output above.");

// Today's menus count as loaded when the three dining halls and at least one
// other location have a stored day for today (the date in Charlottesville).
const loadedCheck = spawnSync("uv", ["run", "python", "manage.py", "shell", "-c", [
  "from datetime import datetime",
  "from zoneinfo import ZoneInfo",
  "from api.models import Day",
  "from api.scrapers import HALLS",
  "today = datetime.now(ZoneInfo('America/New_York')).date()",
  "names = set(Day.objects.filter(date=today).values_list('dining_hall__name', flat=True))",
  "print('loaded' if set(HALLS) <= names and len(names) > len(HALLS) else 'missing')",
].join("\n")], { cwd: backend, encoding: "utf8" });
if ((loadedCheck.stdout ?? "").trim().split(/\r?\n/).pop() === "loaded") {
  step("Today's menus are already loaded");
} else {
  step("Loading today's hours and menus from the UVA dining site (about a minute)");
  if (manage("scrape_menus", "--all-locations") !== 0) {
    console.log(
      "\nWarning: today's menus could not be fully loaded (see the errors above)." +
      "\nThe app starts anyway and shows only what was loaded before (nothing, on a first run)." +
      "\nTo retry, run in another terminal: npm run load-menus"
    );
  }
}

step("Starting the backend and the frontend");
const children = [
  spawn("uv", ["run", "python", "manage.py", "runserver", `127.0.0.1:${backendPort}`, "--noreload"], {
    cwd: backend,
    stdio: "inherit",
  }),
  spawn(process.execPath, [path.join("node_modules", "vite", "bin", "vite.js"), "--port", String(frontendPort), "--strictPort"], {
    cwd: frontend,
    stdio: "inherit",
    env: { ...process.env, VITE_API_BASE: `http://127.0.0.1:${backendPort}` },
  }),
];

let stopping = false;
function stopAll(code) {
  if (stopping) return;
  stopping = true;
  for (const child of children) {
    if (child.exitCode !== null) continue;
    if (process.platform === "win32") {
      spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore" });
    } else {
      child.kill("SIGTERM");
    }
  }
  process.exitCode = code;
}
for (const child of children) {
  child.on("exit", (code) => {
    if (!stopping) console.error("\nOne of the servers stopped; stopping the other.");
    stopAll(code ?? 0);
  });
}
process.on("SIGINT", () => stopAll(0));
process.on("SIGTERM", () => stopAll(0));

// Say where to go once both servers answer.
const appUrl = `http://127.0.0.1:${frontendPort}`;
for (let i = 0; i < 120 && !stopping; i++) {
  const up = await Promise.all([appUrl, `http://127.0.0.1:${backendPort}/api/locations/`].map(
    (url) => fetch(url).then((r) => r.ok, () => false)
  ));
  if (up.every(Boolean)) {
    console.log(`\nHoosHungry is running. Open ${appUrl}\nPress Ctrl+C to stop.\n`);
    break;
  }
  await new Promise((resolve) => setTimeout(resolve, 500));
}
