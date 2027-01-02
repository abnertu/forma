// Each app of WinBoat starts in the session of the running FreeRDP client.
// Usage: node remoteapp-launch.js <patched source of WinBoat>
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const { registerHooks, stripTypeScriptTypes } = require("node:module");
const os = require("node:os");
const path = require("node:path");
const { setTimeout: sleep } = require("node:timers/promises");
const { fileURLToPath, pathToFileURL } = require("node:url");

// The launch pipe as rail_ipc.c of FreeRDP 3.34.2 reads it: one JSON value from
// one read of 1024 bytes. The rest of that read is lost.
function fakeClient(directory, args) {
  const { O_RDONLY, O_WRONLY, O_NONBLOCK } = fs.constants;
  if (args[0] === "--version") {
    console.log("This is FreeRDP version 3.34.2");
    return;
  }

  const connectMs = Number(process.env.FAKE_CONNECT_MS);
  const record = (kind, line) =>
    fs.appendFileSync(path.join(directory, `${process.pid}.${kind}`), `${line}\n`);
  record("args", JSON.stringify(args));
  record("password", fs.readFileSync(0, "utf8").trim());
  for (const output of [1, 2]) {
    for (let written = 0; written < 2 ** 21; written += 2 ** 10) {
      fs.writeSync(output, "x".repeat(2 ** 10));
    }
  }

  // FreeRDP ends with this code when another client takes the session.
  process.on("SIGTERM", () => process.exit(5));
  // Keeps the process when the pipe never opens.
  setInterval(() => {}, 1000);
  setTimeout(() => {
    const pipe = path.join(directory, `freerdp-rail-v1-${"a1".repeat(32)}.fifo`);
    fs.rmSync(pipe, { force: true });
    execFileSync("mkfifo", ["-m", "600", pipe]);
    let reader = fs.openSync(pipe, O_RDONLY | O_NONBLOCK);
    const writer = fs.openSync(pipe, O_WRONLY | O_NONBLOCK);
    const opened = Date.now();
    if (process.env.FAKE_REUSE) {
      setTimeout(() => {
        const moved = fs.openSync(pipe, O_RDONLY | O_NONBLOCK);
        fs.closeSync(reader);
        fs.closeSync(writer);
        reader = moved;
        for (const name of ["reused-1", "reused-2"]) fs.openSync(path.join(directory, name), "w");
      }, 300);
    }

    setInterval(() => {
      const buffer = Buffer.alloc(1024);
      try {
        const length = fs.readSync(reader, buffer);
        const order = buffer.toString("utf8", 0, length).split("}{")[0];
        // Windows takes no app before the desktop order that starts the own app of the client.
        if (length > 0 && Date.now() - opened > 500) record("orders", order);
      } catch (error) {
        if (error.code !== "EAGAIN") throw error;
      }
    }, 20);
  }, connectMs);
}

// What winboat.ts imports beside the code under test.
const STUBS = `
  const nothing = () => {};
  export const ref = (value) => ({ value });
  export const WINBOAT_DIR = process.env.FAKE_DIRECTORY;
  export const createLogger = () => ({ info: nothing, warn: nothing, error: nothing });
  export const AppIcons = {};
  export const openLink = nothing, assert = nothing, setIntervalImmediately = nothing;
  export const QMPManager = {}, ContainerManager = {}, ContainerStatus = {};
  export const CommonPorts = {}, ContainerRuntimes = {};
  export const WinboatConfig = { getInstance: () => ({ config: globalThis.winboatConfig }) };
  export const createContainer = () => ({ getStatus: async () => undefined });
  export const getActiveHostPort = () => 1;
  export default {};
`;
const TESTED = /\/(lib\/(winboat|remoteapp|exec-helper)|utils\/getFreeRDP|data\/internalapps)$/;

function loadWinboat(source, freerdp) {
  // Electron gives the renderer this function.
  globalThis.require = (name) => (name.startsWith("node:") ? require(name) : {});
  registerHooks({
    resolve(specifier, context, next) {
      if (specifier.startsWith("file:") || specifier.startsWith("node:")) {
        return next(specifier, context);
      }
      const url = new URL(specifier, context.parentURL).href;
      return { url: TESTED.test(url) ? `${url}.ts` : "stub:", shortCircuit: true };
    },
    load(url, context, next) {
      if (url === "stub:") return { format: "module", source: STUBS, shortCircuit: true };
      if (!url.endsWith(".ts")) return next(url, context);

      let text = fs
        .readFileSync(fileURLToPath(url), "utf8")
        // Vite drops this import of a type.
        .replace('import { ExecFileAsyncError } from "./exec-helper";', "");
      if (url.endsWith("getFreeRDP.ts")) {
        // Never the real client, which can be present outside the sandbox.
        text = text.replace(/"[^"]*xfreerdp"/g, JSON.stringify(freerdp));
      }
      return {
        format: "module",
        source: stripTypeScriptTypes(text, { mode: "transform" }),
        shortCircuit: true,
      };
    },
  });
  return import(pathToFileURL(path.join(source, "src/renderer/lib/winboat.ts")).href);
}

async function main(source) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "remoteapp-launch-"));
  const freerdp = path.join(directory, "xfreerdp");
  fs.writeFileSync(
    freerdp,
    `#!${process.execPath}\nrequire(${JSON.stringify(__filename)}).fakeClient(__dirname, process.argv.slice(2));\n`,
    { mode: 0o755 },
  );
  Object.assign(process.env, { FAKE_DIRECTORY: directory, FAKE_CONNECT_MS: "300" });
  globalThis.winboatConfig = { rdpArgs: [], customApps: [] };
  const { Winboat } = await loadWinboat(source, freerdp);
  const { RemoteAppLauncher } = await import(
    pathToFileURL(path.join(source, "src/renderer/lib/remoteapp.ts")).href
  );
  const { getFreeRDP } = await import(
    pathToFileURL(path.join(source, "src/renderer/utils/getFreeRDP.ts")).href
  );

  const read = (pid, kind) => {
    const file = path.join(directory, `${pid}.${kind}`);
    return fs.existsSync(file) ? fs.readFileSync(file, "utf8").trim().split("\n") : [];
  };
  // In the order of their start.
  const clients = [];
  const findClients = () => {
    for (const name of fs.readdirSync(directory)) {
      const pid = Number(name.split(".args")[0]);
      if (pid && !clients.includes(pid)) clients.push(pid);
    }
    return clients.length;
  };
  const until = async (check, message) => {
    for (const deadline = Date.now() + 20_000; !check(); await sleep(20)) {
      assert.ok(Date.now() < deadline, message);
    }
  };
  const startsClient = async (count, message) => {
    await until(() => findClients() >= count, message);
    assert.equal(clients.length, count, message);
  };
  const receives = async (pid, names, message) => {
    await until(() => read(pid, "orders").length >= names.length, message);
    assert.deepEqual(read(pid, "orders").sort(), names.map(order).sort(), message);
  };
  // Node collects a child and sets its exit code in one step.
  const end = async (pid, signal) => {
    process.kill(pid, signal);
    await until(() => !fs.existsSync(`/proc/${pid}`), "the client must end");
  };
  const app = (name, more = {}) => ({
    Name: name,
    Path: `%windir%\\${name}.exe`,
    Args: "C:\\é, x",
    ...more,
  });
  const order = (name) =>
    JSON.stringify({ flags: 0, program: `%windir%\\${name}.exe`, arguments: '"C:\\é, x"' });

  const scenario = async () => {
    const winboat = Winboat.getInstance();
    winboat.appMgr = { incrementAppUsage() {}, writeToDisk() {} };
    winboat.getCredentials = () => ({ username: "user", password: "fake password" });

    const names = ["first", "second", "third"];
    const launches = names.map((name) => winboat.launchApp(app(name)));
    await startsClient(1, "a second app must not start a second client");
    const args = JSON.parse(read(clients[0], "args")[0]);
    // Each launch looks for FreeRDP first, so any of them can start the client.
    const own = args.at(-2).split(".").at(-1);
    assert.deepEqual(args.slice(-2), [
      `/wm-class:winboat.remoteapp.${own}`,
      // FreeRDP takes all after cmd: as the arguments of the app.
      `/app:program:%windir%\\${own}.exe,name:${own},command-pipe:on,cmd:"C:\\é, x"`,
    ]);
    const further = names.filter((name) => name !== own);
    await receives(clients[0], further, "the client must get each further app");
    assert.deepEqual(read(clients[0], "password"), ["fake password"]);
    assert.ok(!args.some((arg) => arg.includes("fake password")), "a password must stay out");

    // A replaced client that ends late removes the name of the pipe of its successor.
    fs.rmSync(path.join(directory, `freerdp-rail-v1-${"a1".repeat(32)}.fifo`));
    await winboat.launchApp(app("unnamed"));
    await receives(clients[0], [...further, "unnamed"], "the pipe works without a name");

    winboat.launchApp(app("long", { Args: "x".repeat(1024) }));
    await startsClient(2, "a message that FreeRDP cuts needs a new client");

    globalThis.winboatConfig.rdpArgs = [{ newArg: "/other", isReplacement: false }];
    winboat.launchApp(app("other"));
    await startsClient(3, "a client of another connection must not get the app");

    winboat.launchApp({ Name: "Desktop", Path: "WINDOWS_DESKTOP", Args: "" });
    await startsClient(4, "a full desktop needs a new client");
    winboat.launchApp(app("after desktop"));
    await startsClient(5, "a full desktop takes no app");

    await end(clients[0]);
    await Promise.all(launches);
    await end(clients[4]);
    process.env.FAKE_REUSE = "1";
    winboat.launchApp(app("after end"));
    await startsClient(6, "a client that ended takes no app");
    await winboat.launchApp(app("moved"));
    await receives(clients[5], ["moved"], "the client can move its pipe to another number");
    assert.equal(fs.readFileSync(path.join(directory, "reused-1"), "utf8"), "");
    delete process.env.FAKE_REUSE;
    await end(clients[5], "SIGKILL");
    winboat.launchApp(app("after crash"));
    await startsClient(7, "a client that crashed takes no app");

    process.env.FAKE_CONNECT_MS = "60000";
    await end(clients[6], "SIGKILL");
    winboat.launchApp(app("connecting"));
    await startsClient(8, "a client that crashed takes no app");
    // A launch reads these arguments just before it waits for the launches ahead of it.
    const { rdpArgs } = globalThis.winboatConfig;
    let isWaiting = false;
    Object.defineProperty(globalThis.winboatConfig, "rdpArgs", {
      get: () => {
        isWaiting = true;
        return rdpArgs;
      },
    });
    winboat.launchApp(app("waiting"));
    await until(() => isWaiting, "the launch must reach its arguments");
    winboat.launchApp({ Name: "Desktop", Path: "WINDOWS_DESKTOP", Args: "" });
    const isDesktop = (pid) => JSON.parse(read(pid, "args")[0]).includes("+f");
    await until(
      () => findClients() && clients.filter(isDesktop).length === 2,
      "a full desktop must not wait for another launch",
    );
    process.env.FAKE_CONNECT_MS = "300";

    const installation = await getFreeRDP();
    const launch = (launcher, name) =>
      launcher.launch("server", { program: name, arguments: "" }, () => {
        const execution = installation.start([name], "");
        execution.catch(() => {});
        return execution;
      });
    const launcher = new RemoteAppLauncher({ connectMs: 20_000, readMs: 2000 });
    const broken = () => {
      throw new Error("no process");
    };
    await assert.rejects(launcher.launch("server", app("broken"), broken), /no process/);
    const hung = (await launch(launcher, "hung")).execution.child;
    // Both launches write in one turn of the event loop, unless one waits for the other.
    await Promise.all(["before", "hang"].map((name) => launch(launcher, name)));
    assert.equal(read(hung.pid, "orders").length, 2, "FreeRDP must get one message in one read");
    hung.kill("SIGSTOP");
    const next = await launch(launcher, "lost");
    assert.ok(next.execution, "a client that hangs must not block the launch");
    hung.kill("SIGCONT");
    await sleep(200);
    assert.equal(read(hung.pid, "orders").length, 2, "the app must not start twice");

    process.env.FAKE_CONNECT_MS = "60000";
    const impatient = new RemoteAppLauncher({ connectMs: 300, readMs: 600 });
    await launch(impatient, "stuck");
    const after = await launch(impatient, "next");
    assert.ok(after.execution, "a client that never connects must not block the launch");

    process.env.FAKE_CONNECT_MS = "300";
    const patient = new RemoteAppLauncher({ connectMs: 20_000, readMs: 90_000 });
    const crashing = (await launch(patient, "crashing")).execution.child;
    await launch(patient, "last");
    crashing.kill("SIGSTOP");
    setTimeout(() => crashing.kill("SIGKILL"), 300);
    await launch(patient, "after crash");

    const open = fs.readdirSync("/proc/self/fd").filter((name) => {
      const file = `/proc/self/fd/${name}`;
      return fs.existsSync(file) && fs.readlinkSync(file).includes("freerdp-rail");
    });
    assert.deepEqual(open, [], "a launch must close the pipe");

    const failing = installation.start(["failing"], "");
    failing.child.kill("SIGKILL");
    await assert.rejects(failing, { code: null, signal: "SIGKILL" });
    const command = (file) => new installation.constructor(file);
    // More than a pipe holds, so the write fails when the client ends first.
    await assert.rejects(command("false").start([], "x".repeat(2 ** 20)), { code: 1 });
    await assert.rejects(command("/nonexistent").start([], ""), { code: "ENOENT" });
  };

  // An error that no launch handles ends this process too.
  process.on("exit", () => {
    findClients();
    for (const pid of clients) {
      try {
        process.kill(pid, "SIGKILL");
      } catch {
        // The client has ended.
      }
    }
    fs.rmSync(directory, { recursive: true });
  });
  await Promise.race([
    scenario(),
    sleep(90_000).then(() => {
      throw new Error("a launch did not end");
    }),
  ]);
}

module.exports = { fakeClient };
if (require.main === module) {
  main(path.resolve(process.argv[2])).then(
    // The constructor of WinBoat keeps an interval.
    () => process.exit(0),
    (error) => {
      console.error(error);
      process.exit(1);
    },
  );
}
