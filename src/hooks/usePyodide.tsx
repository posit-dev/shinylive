import React, { useEffect } from "react";
import { assetExists, checkEngineAssetReachable } from "../engine-load-guard";
import { loadStatusStore } from "../load-status";
import type { ProxyType, PyodideProxy } from "../pyodide-proxy";
import { loadPyodideProxy } from "../pyodide-proxy";
import { pythonRelease } from "../shiny-version";
import * as utils from "../utils";

export type PyodideProxyHandle =
  | {
      ready: false;
      shinyReady: false;
      initError: false;
    }
  | {
      ready: true;
      engine: "pyodide";
      pyodide: PyodideProxy;
      shinyReady: boolean;
      initError: boolean;
      // The shiny version the engine really loaded, from its installed metadata.
      shinyVersion: string;
      // Run code directly with Pyodide. (Output will print in the terminal.)
      runCode: (command: string) => Promise<void>;
      tabComplete: (command: string) => Promise<string[]>;
    };

export function pyodideLockUrl(baseUrl: string, shinyMinor: string): string {
  return `${baseUrl}pyodide-lock-shiny-${shinyMinor}.json`;
}

// =============================================================================
// initPyodide
// =============================================================================
export async function initPyodide({
  proxyType = "webworker",
  stdout,
  stderr,
  shinyMinor,
}: {
  proxyType?: ProxyType;
  stdout?: (msg: string) => Promise<void>;
  stderr?: (msg: string) => void;
  shinyMinor: string;
}): Promise<PyodideProxyHandle> {
  // Defaults for stdout and stderr if not provided: log to console
  if (!stdout) stdout = async (x: string) => console.log("pyodide echo:" + x);
  if (!stderr) stderr = (x: string) => console.error("pyodide error:" + x);

  const status = loadStatusStore("python");

  // The bundled shiny runs on pyodide/. A shiny from an earlier release runs
  // on that release's Pyodide, which the site build copies into
  // pyodide-<version>/ with one lock per shiny minor. An export or Quarto page
  // has only pyodide/, so it falls back there; the version check in App.tsx
  // reports when the fallback is not the version the app asked for.
  const scriptDir = utils.currentScriptDir() + "/";
  let baseUrl = scriptDir + "pyodide/";
  let lockFileURL = baseUrl + "pyodide-lock.json";
  let loaderURL: string | undefined;
  const release = pythonRelease(shinyMinor);
  if (release) {
    const releaseDir = `${scriptDir}pyodide-${release.pyodide}/`;
    const releaseLock = pyodideLockUrl(releaseDir, shinyMinor);
    if (await assetExists(releaseLock)) {
      baseUrl = releaseDir;
      lockFileURL = releaseLock;
      // The bundled loader only starts the bundled Pyodide.
      loaderURL = releaseDir + "pyodide.mjs";
    }
  }

  // Pyodide 314 resolves package files against the lock's URL with new URL(),
  // so the lock URL must be absolute; scriptDir is only a path.
  lockFileURL = new URL(lockFileURL, globalThis.location.href).href;

  status.set("engine-download");
  // Checked because loadPyodide() hangs rather than failing when the wasm is
  // missing; see engine-load-guard.ts. This throw propagates to App.tsx, which
  // records it as "failed".
  const unreachable = await checkEngineAssetReachable("python", baseUrl);
  if (unreachable) throw new Error(unreachable);

  const pyodideProxy = await loadPyodideProxy(
    { type: proxyType, indexURL: baseUrl, lockFileURL, loaderURL },
    stdout,
    stderr,
  );

  let initError = false;
  let shinyVersion = "";
  try {
    // One-time initialization of Python session. This await also loads the base
    // packages, since the worker calls loadPackagesFromImports before running
    // the code, so boot and package loading are reported as a single stage.
    status.set("engine-start");
    await pyodideProxy.runPyAsync(load_python_pre);
    // The installed distribution's version, which matches shiny.__version__.
    // Read from metadata so startup does not import shiny: that import takes
    // about a second and is the app's to pay for, and in editor-terminal mode
    // nothing else imports shiny at all.
    shinyVersion = (await pyodideProxy.runPyAsync(
      'from importlib.metadata import version\nversion("shiny")',
      { returnResult: "value" },
    )) as string;
    status.set("ready");
  } catch (e) {
    initError = true;
    status.set("failed", e instanceof Error ? e.message : String(e));
    console.error(e);
  }

  // Public functions
  async function runCode(command: string) {
    try {
      await pyodideProxy.runPyAsync(command, { printResult: true });
    } catch (e) {
      if (e instanceof Error) {
        // outputCallbacks.stderr(e.message);
        console.error(e.message);
      } else {
        console.error(e);
      }
    }
  }

  async function tabComplete(code: string): Promise<string[]> {
    return await pyodideProxy.tabComplete(code);
  }

  return {
    ready: true,
    engine: "pyodide",
    pyodide: pyodideProxy,
    shinyReady: false,
    initError: initError,
    shinyVersion,
    runCode,
    tabComplete,
  };
}

// =============================================================================
// initShiny
// =============================================================================
// This is to be called after initPyodide(), as in:
//   pyodideProxyHandle = await initPyodide({ ... })
//   pyodideProxyHandle = await initShiny({ pyodideProxyHandle })
export async function initShiny({
  pyodideProxyHandle,
}: {
  pyodideProxyHandle: PyodideProxyHandle;
}): Promise<PyodideProxyHandle> {
  if (!pyodideProxyHandle.ready) {
    throw new Error("pyodideProxyHandle is not ready");
  }

  const pyodideProxy = pyodideProxyHandle.pyodide;
  ensureOpenChannelListener(pyodideProxy);

  return {
    ...pyodideProxyHandle,
    shinyReady: true,
  };
}

// =============================================================================
// usePyodide
// =============================================================================
export function usePyodide({
  pyodideProxyHandlePromise,
}: {
  pyodideProxyHandlePromise: Promise<PyodideProxyHandle>;
}) {
  const [pyodideProxyHandle, setPyodideProxyHandle] =
    React.useState<PyodideProxyHandle>({
      ready: false,
      shinyReady: false,
      initError: false,
    });

  useEffect(() => {
    // A new promise means a restart: drop back to not-ready so the previous
    // engine's handle is not used while the new one loads.
    setPyodideProxyHandle({
      ready: false,
      shinyReady: false,
      initError: false,
    });
    // eslint-disable-next-line @typescript-eslint/no-floating-promises
    (async () => {
      const pyodideProxyHandle = await pyodideProxyHandlePromise;
      setPyodideProxyHandle(pyodideProxyHandle);
    })().catch((e) => {
      // Already surfaced to the user via the load status store;
      // logged to console so it isn't an unhandled rejection.
      console.error(e);
    });
  }, [pyodideProxyHandlePromise]);

  return pyodideProxyHandle;
}

// =============================================================================
// Python code for setting up session
// =============================================================================
const load_python_pre =
  `
def _mock_multiprocessing():
    import sys
    sys.modules['_multiprocessing'] = object


def _mock_ipykernel():
    import sys
    import types
    mods = sys.modules

    class MockKernel:
        class Events:
            def register(self, *args):
                pass
        def __init__(self):
            self.comm_manager = CommManager()
            self.events = MockKernel.Events()
    class Comm:
        pass
    class CommManager:
        def register_target(self, *args):
            pass

    m = types.ModuleType("ipykernel")
    m.kernel = MockKernel()
    mods["ipykernel"] = m

    m = types.ModuleType("ipykernel.comm")
    m.Comm = Comm
    m.CommManager = CommManager
    mods["ipykernel.comm"] = m

_mock_multiprocessing()
_mock_ipykernel()

def _pyodide_env_init():
    import os
    import sys
    import pyodide_http

    # We don't use ssl in this function, but this is needed for Shiny to load.
    import ssl

    # With a WebWorker, matplotlib needs to use the AGG backend instead of
    # the default Canvas one.
    os.environ["MPLBACKEND"] = "AGG"

    # There are no processes to fork in Pyodide. Without this, joblib (used by
    # scikit-learn) warns at import that it will "operate in serial mode".
    os.environ["JOBLIB_MULTIPROCESSING"] = "0"

    # Add current directory to Python path.
    sys.path.insert(0, "")

    # Patch http libraries to work with Pyodide
    pyodide_http.patch_all()

_pyodide_env_init()

# Function for saving a set of files so we can load them as a module.
def _save_files(files: list[dict[str, str]], destdir: str, rm_destdir: bool = True) -> None:
    import shutil
    import pyodide
    # If called from JS and passed an Object, we need to convert it to a
    # dict.
    if isinstance(files, pyodide.ffi.JsProxy):
        files = files.to_py()

    import os
    if rm_destdir and os.path.exists(destdir):
        shutil.rmtree(destdir)
    os.makedirs(destdir, exist_ok=True)

    for file in files:
        subdir = os.path.dirname(file["name"])
        if subdir:
            os.makedirs(os.path.join(destdir, subdir), exist_ok=True)

        if "type" in file and file["type"] == "binary":
            with open(destdir + "/" + file["name"], "wb") as f:
                f.write(file["content"])
        else:
            with open(destdir + "/" + file["name"], "w") as f:
                f.write(file["content"])

def _report_app_stage(stage: str, run_id) -> None:
    # Defined by the web worker for the loading screen; absent when Pyodide runs
    # on the main thread.
    import js
    if hasattr(js, "shinyliveAppStage"):
        # run_id lets the loading screen drop steps from an older start that
        # is still running after a re-run.
        js.shinyliveAppStage(stage, run_id)

def _report_app_start_ended(run_id) -> None:
    import js
    if hasattr(js, "shinyliveAppStartEnded"):
        js.shinyliveAppStartEnded(run_id)

async def _install_requirements_from_dir(dir: str, run_id = None) -> None:
    import os
    import re
    import micropip
    import sys
    import importlib.metadata

    files = os.listdir(dir)
    if "requirements.txt" not in files:
        return
    _report_app_stage("requirements", run_id)
    with open(os.path.join(dir, "requirements.txt"), "r") as f:
        reqs = f.readlines()

    for req in reqs:
        req = req.strip()
        extras = set()

        if req == "" or req.startswith("#"):
            continue
        # If it's a URL, then it must be a wheel file.
        if req.startswith("http://") or req.startswith("https://"):
            pkg_name = re.sub(r"^.+/(.*)-\\d.*$", r"\\1", req)
        else:
            # If we got here, it's a package specification.
            # https://peps.python.org/pep-0508/#examples
            # Remove any trailing version info: "my-package (>= 1.0.0)" -> "my-package"
            # or "shiny [theme] == 1.2.0" -> "shiny[theme]"
            pkg_name = re.sub(r" \\[", "[", req)
            pkg_name = re.sub(r"([a-zA-Z0-9._,\\[\\]-]+)(.*)", r"\\1", pkg_name).strip()

            match_extras = re.match(r"([^\\[]+)(?:\\[(.*)\\])?", pkg_name)
            if match_extras and match_extras.group(2):
                pkg_name = match_extras.group(1)
                extras.update({e.strip() for e in match_extras.group(2).split(",")})

        if pkg_name not in micropip.list():
            req = re.sub(r"#.+$", "", req).strip()
            print(f"\\nInstalling {req}...", end=" ", flush=True)
            await micropip.install(req)
            print("done.", flush=True)

        if len(extras) == 0:
            continue
        else:
            # Because micropip.install() doesn't install extras if the primary
            # package was already installed, we have to find the package
            # requirements of each extra and install them manually if needed.
            dist = importlib.metadata.distribution(pkg_name)

            # Extra names are compared in normalized form (PEP 685): lowercase,
            # with each run of "-", "_" and "." made one "-". So "embedding_atlas"
            # matches an extra the package lists as "embedding-atlas".
            def _norm_extra(name):
                return re.sub(r"[-_.]+", "-", name).lower()

            provided_extras = {
                _norm_extra(e) for e in dist.metadata.get_all("Provides-Extra") or []
            }
            requested_extras = {_norm_extra(e): e for e in extras}
            valid_extras = [e for e in requested_extras if e in provided_extras]
            invalid_extras = [
                e for n, e in requested_extras.items() if n not in provided_extras
            ]
            if len(invalid_extras):
                raise ValueError(
                    f"Invalid extras for package {pkg_name}: {','.join(invalid_extras)}. "
                    f"Found in '{req}' in requirements.txt."
                )

            pkg_reqs = dist.requires or []

            for extra in valid_extras:
                # Find the requires records of this extra, such as
                # 'libsass>=0.23.0; extra == "theme"'
                extra_reqs = [
                    r for r in pkg_reqs
                    if extra in {
                        _norm_extra(m)
                        for m in re.findall(r"""extra *== *["']([^"']+)["']""", str(r))
                    }
                ]

                for extra_req in extra_reqs:
                    # Drop the marker but keep the version limits, so a cap the
                    # package sets on an extra's requirement still applies:
                    # 'plotly>=5.12.0,<7; extra == "leafmap"' -> 'plotly>=5.12.0,<7'
                    extra_req_spec = str(extra_req).split(";", 1)[0].strip()
                    extra_req_name = re.sub(r"([a-zA-Z0-9._,-]+)(.*)", r"\\1", extra_req_spec).strip()
                    if extra_req_name not in micropip.list():
                        print(f"\\nInstalling {extra_req_spec} for {pkg_name}[{extra}]...", end=" ", flush = True)
                        await micropip.install(extra_req_spec)
                        print("done.", flush = True)


async def _load_packages_from_dir(dir: str) -> None:
    import os
    import pyodide
    files = os.listdir(dir)
    imports: list[str] = []
    for file in files:
        if file.endswith(".py"):
            with open(os.path.join(dir, file)) as f:
                await js_pyodide.loadPackagesFromImports(f.read())
` +
  // In the function below, the odd importlib step for matplotlib is to work
  // around Pyodide's automatic import detection via
  // `loadPackagesFromImports()`. When this code is initially evaluated (but
  // before the _to_html() function is executed), Pyodide will scan the text and
  // install packages which are in `import xx` statements. So if we have `import
  // matplotlib.figure`, even the conditional branch, Pyodide will _always_ load
  // it when initially evaluating this code, because the code is first passed to
  // `loadPackagesFromImports()`.
  `
def _to_html(x):
    import sys
    if hasattr(x, 'to_html'):
      return { "type": "html", "value": x.to_html() }

    if "matplotlib" in sys.modules:
      import importlib
      figure = importlib.import_module('matplotlib.figure')

      if isinstance(x, figure.Figure):
        import io
        import base64
        img = io.BytesIO()
        x.savefig(img, format='png', bbox_inches='tight')
        img.seek(0)
        img_encoded = base64.b64encode(img.getvalue())
        img_html = '<img src="data:image/png;base64, {}">'.format(img_encoded.decode('utf-8'))
        return { "type": "html", "value": img_html }

    return { "type": "text", "value": repr(x) }
` +
  // Reformat Python code using black. The odd importlib stuff is so that we
  // only load black (and dependencies) when we actually need it. Otherwise
  // Pyodide will load it automatically as soon as as it's loaded.
  `
async def _format_py_code(x: str):
    import sys
    import importlib
    if "black" not in sys.modules:
        import micropip
        await micropip.install("tomli")
        await micropip.install("black")
    black = importlib.import_module("black")
    result = black.format_str(x, mode=black.Mode())
    return result
` +
  // When we start the app, add the app's directory to the sys.path so that it
  // can import other files in the dir with "import foo". We'll remove it from
  // the path as soon as the app has started, to reduce the risk of interfering
  // with other apps that are running using the same pyodide instance. (For
  // example, if two apps both have "import utils", but their respective
  // utils.py files are different, then depending on the order that things
  // happen, it's possible for one app to load the other's utils.py.) This could
  // cause problems if an app has an import that occurs after startup (like in a
  // function).
  `
_shiny_app_registry = {}

# The purpose of this class is for Shiny express apps to have the same "shape"
# as regular Shiny apps which are loaded with:
#   importlib.import_module(f"{app_name}.app")
# Essentially we are wrapping the express app in an object that looks like a
# Python (not Shiny) module. The express app has the name "app" in that module.
class ShinyExpressAppModule:
    def __init__(self, app_path):
        import shiny.express
        self.app = shiny.express.wrap_express_app(app_path)

def _set_static_files_route_path():
    # Under Pyodide, Shiny serves files with its own StaticFiles, which removes
    # root_path (such as "/lib/pkg-1.0+local") from the front of the path with
    # an unescaped regex. Any regex character in a dependency's version then
    # breaks the match: "+" means "one or more", so every file of a package at
    # version 1.0+local got a 404. That class uses scope["route_path"] instead
    # when it is set, so set it with a plain prefix check.
    import shiny.http_staticfiles

    cls = getattr(shiny.http_staticfiles, "StaticFiles", None)
    if cls is None or getattr(cls, "_shinylive_sets_route_path", False):
        return
    call = cls.__call__

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http" and "route_path" not in scope:
            root_path = scope.get("route_root_path", scope.get("root_path", ""))
            path = scope.get("path", "")
            if path.startswith(root_path):
                scope = {**scope, "route_path": path[len(root_path):]}
        return await call(self, scope, receive, send)

    cls.__call__ = __call__
    cls._shinylive_sets_route_path = True

async def _start_app(app_name, scope = _shiny_app_registry, dev_mode = False, run_id = None):
    try:
        await _start_app_steps(app_name, scope, dev_mode, run_id)
    finally:
        # Also on failure, so the worker stops counting downloads.
        _report_app_start_ended(run_id)

async def _start_app_steps(app_name, scope, dev_mode, run_id):
    # On a fresh engine, importing shiny takes about a second.
    _report_app_stage("shiny-import", run_id)
    import os
    import sys
    import importlib
    import shiny
    import shiny.express
    from pathlib import Path

    _set_static_files_route_path()

    if (
        hasattr(shiny, "bookmark")
        and hasattr(shiny.bookmark, "set_global_save_dir_fn")
        and hasattr(shiny.bookmark, "set_global_restore_dir_fn")
    ):

        def not_configured(id):
            raise NotImplementedError(
                "shinylive is not configured to save sessions to disk."
            )

        shiny.bookmark.set_global_save_dir_fn(not_configured)
        shiny.bookmark.set_global_restore_dir_fn(not_configured)

    app_dir = f"/home/pyodide/{app_name}"
    sys.path.insert(0, app_dir)

    await _install_requirements_from_dir(app_dir, run_id)

    _report_app_stage("packages", run_id)
    await _load_packages_from_dir(app_dir)

    # This prevents random occurrences of ModuleNotFoundError.
    importlib.invalidate_caches()

    class ModuleApp:
        app = None

    if dev_mode:
        # Enable shiny dev mode for error console
        os.environ["SHINY_DEV_MODE"] = "1"

    # Runs app.py, including its own imports.
    _report_app_stage("app-run", run_id)
    if shiny.express.is_express_app("app.py", app_dir):
        app_obj = ShinyExpressAppModule(Path(app_dir) / "app.py")
    else:
        app_obj = importlib.import_module(f"{app_name}.app")

    if dev_mode:
        os.environ.pop("SHINY_DEV_MODE")

    scope[app_name] = app_obj

    sys.path.remove(app_dir)


async def _stop_app(app_name, scope = _shiny_app_registry):
    import sys
    _res = False

    if app_name in list(scope):
        app_obj = scope[app_name]
        import shiny

        if "app" in dir(app_obj) and isinstance(app_obj.app, shiny.App):
            await app_obj.app.stop()
            _res = True

        del scope[app_name]
        # Unload app module and submodules
        for name, module in list(sys.modules.items()):
            if name == app_name or name.startswith(app_name):
                sys.modules.pop(name)
            elif (
                hasattr(module, "__file__")
                and module.__file__ is not None
                and module.__file__.startswith("/home/pyodide")
            ):
                # This will find submodules of the app if they are from files
                # loaded with 'import foo', as opposed to 'from . import foo'.
                sys.modules.pop(name)
    return _res
  `;

// =============================================================================
// Misc stuff
// =============================================================================

// The window has one "openChannel" listener, and it answers with the proxy of
// the engine that most recently started shiny. An engine restart replaces the
// proxy, and the listener must not keep sending channels to the terminated one.
let channelProxy: PyodideProxy | null = null;
function ensureOpenChannelListener(pyodideProxy: PyodideProxy): void {
  const alreadyListening = channelProxy !== null;
  channelProxy = pyodideProxy;
  if (alreadyListening) return;

  window.addEventListener("message", async (event) => {
    const msg = event.data;
    if (msg.type === "openChannel") {
      const proxy = channelProxy!;
      const appExists = await proxy.runPyAsync(
        `
        "${msg.appName}" in _shiny_app_registry
      `,
        { returnResult: "value" },
      );
      if (appExists) {
        await proxy.openChannel(msg.path, msg.appName, event.ports[0]);
      }
    }
  });
}
