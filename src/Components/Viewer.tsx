import * as React from "react";
import { makeAppRunQueue } from "../app-run-queue";
import { useLoadStatus } from "../hooks/useLoadStatus";
import type { EngineName } from "../load-status";
import { ENGINE_LABEL, loadStatusStore } from "../load-status";
import type { PyodideProxy } from "../pyodide-proxy";
import { rCharacterField } from "../r-status";
import * as utils from "../utils";
import type { WebRProxy } from "../webr-proxy";
import type { ProxyHandle } from "./App";
import { LoadingStatus } from "./LoadingStatus";
import "./Viewer.css";
import type { FileContent } from "./filecontent";
import skull from "./skull.svg";

export type ViewerMethods =
  | { ready: false }
  | {
      ready: true;
      runApp: (appCode: string | FileContent[]) => Promise<void>;
      stopApp: () => Promise<void>;
    };

// =============================================================================
// Misc stuff
// =============================================================================

// Register a unique app path with the service worker. When fetches in our
// origin match against the app path, navigation should be proxied through
// the current window and then passed to the Wasm engine.
//
// The engine answers requests only while the app is running, as set with
// `setServing()`. The iframe's requests are asynchronous, so the viewer can
// receive one after `stopApp()` has removed the app from the engine's
// registry (for example, a navigation that started just before the stop). The engine fails
// such a request (Pyodide raises an uncaught KeyError), so the viewer answers
// it with a 503 instead.
function setupAppProxyPath(proxy: PyodideProxy | WebRProxy): {
  appName: string;
  urlPath: string;
  setServing: (serving: boolean) => void;
  dispose: () => void;
} {
  const appName = `app_${utils.makeRandomKey(20)}`;
  const urlPath = appName + "/";
  let serving = false;
  const isServing = () => serving;

  if (!navigator.serviceWorker.controller) {
    throw new Error("ServiceWorker controller was not found!");
  }

  // There are two times that we need to register the app path with the service
  // worker. One time is when this Viewer component starts up. Another time is
  // when the service worker restarts: service workers can shut down at any time
  // and will restart as needed. When the service worker shuts down, it will
  // lose the state that tells it how to proxy requests for `urlPath`, so when
  // it restarts, we need to re-register with the service worker.
  createHttpRequestChannel(proxy, appName, urlPath, isServing);

  // Re-register when the service worker restarts (see the comment above).
  // Removed on dispose: after an engine restart this proxy is gone, and
  // re-registering a port to a terminated worker would only leak.
  const onServiceWorkerMessage = (event: MessageEvent) => {
    if (event.data.type === "serviceworkerStart") {
      createHttpRequestChannel(proxy, appName, urlPath, isServing);
    }
  };
  navigator.serviceWorker.addEventListener("message", onServiceWorkerMessage);

  return {
    appName,
    urlPath,
    setServing: (value: boolean) => {
      serving = value;
    },
    dispose: () => {
      serving = false;
      navigator.serviceWorker.removeEventListener(
        "message",
        onServiceWorkerMessage,
      );
    },
  };
}

// Register the app path with the service worker
function createHttpRequestChannel(
  proxy: PyodideProxy | WebRProxy,
  appName: string,
  urlPath: string,
  isServing: () => boolean,
): MessageChannel {
  if (!navigator.serviceWorker.controller) {
    throw new Error("ServiceWorker controller was not found!");
  }

  // Will this get GC'd on subsequent calls?
  const httpRequestChannel = new MessageChannel();

  httpRequestChannel.port1.addEventListener("message", (event) => {
    const msg = event.data;
    if (msg.type === "makeRequest") {
      if (!isServing()) {
        respondUnavailable(event.ports[0]);
        return;
      }
      // eslint-disable-next-line @typescript-eslint/no-floating-promises
      proxy.makeRequest(msg.scope, appName, event.ports[0]);
    }
  });
  httpRequestChannel.port1.start();

  navigator.serviceWorker.controller.postMessage(
    {
      type: "configureProxyPath",
      path: urlPath,
    },
    [httpRequestChannel.port2],
  );

  return httpRequestChannel;
}

// Answer a proxied request with an empty 503, in the message format that
// fetchASGI() in messageporthttp.ts reads.
function respondUnavailable(clientPort: MessagePort): void {
  clientPort.postMessage({
    type: "http.response.start",
    status: 503,
    headers: {},
  });
  clientPort.postMessage({
    type: "http.response.body",
    body: new Uint8Array(0),
    more_body: false,
  });
}

// Recovery hint shown above the error log when the engine itself fails to load.
// A stale cache is a common cause, so suggest the user to try a hard refresh
function RecoveryHint() {
  return (
    <div className="error-recovery">
      <p className="error-recovery-lead">
        First, try a hard refresh: <kbd>Cmd+Shift+R</kbd> on macOS, or{" "}
        <kbd>Ctrl+Shift+R</kbd> on Windows and Linux.
      </p>
      <p>
        If that doesn’t help, clear this site’s cookies and cached data, then
        reload. Stale cached files are a common cause of loading failures.
      </p>
    </div>
  );
}

// The failure screen for both engine and app syntax failures. `kind` dictates
// if the recovery hint is shown in the engine-failure case, which isn't
// relevant for an application-level error (it shows the traceback/error instead)
export function ViewerError({
  kind,
  engine,
  message,
}: {
  kind: "engine" | "app";
  engine: EngineName;
  message: string | null;
}) {
  return (
    <div className="loading-wrapper loading-wrapper-error">
      <div className="error-alert">
        <div className="error-icon">
          <img src={skull} alt="" />
        </div>
        <div className="error-message" role="alert">
          {kind === "engine"
            ? `Error loading ${ENGINE_LABEL[engine]}!`
            : "Error starting app!"}
        </div>
        {kind === "engine" ? <RecoveryHint /> : null}
        <div className="error-log">
          <pre>{message}</pre>
        </div>
      </div>
    </div>
  );
}

// Ids for app starts, unique across every Viewer on the page.
let lastRunId = 0;
function nextRunId(): number {
  return ++lastRunId;
}

async function resetPyAppFrame(
  pyodide: PyodideProxy,
  appName: string,
  appFrame: HTMLIFrameElement,
): Promise<void> {
  // Reset the app iframe before shutting down the app, so that the user doesn't
  // see the flash of gray indicating a closed session.
  appFrame.src = "";

  const stoppedPreviousApp = (await pyodide.runPyAsync(
    `_stop_app('${appName}')`,
    { returnResult: "value", printResult: false },
  )) as boolean;

  // If we stopped a previously-running app, pause for a bit before continuing.
  if (stoppedPreviousApp) {
    await utils.sleep(5);
  }
}

async function resetRAppFrame(
  webRProxy: WebRProxy,
  appName: string,
  appFrame: HTMLIFrameElement,
): Promise<void> {
  // Reset the app iframe before shutting down the app, so that the user doesn't
  // see the flash of gray indicating a closed session.
  appFrame.src = "";

  await webRProxy.runRAsync(`.stop_app('${appName}')`);

  // Pause for a bit before continuing.
  await utils.sleep(200);
}

// =============================================================================
// Viewer component
// =============================================================================
export function Viewer({
  proxyHandle,
  setViewerMethods,
  devMode = false,
  setWindowTitle = false,
  engine,
  notice = null,
}: {
  proxyHandle: ProxyHandle;
  setViewerMethods: React.Dispatch<React.SetStateAction<ViewerMethods>>;
  devMode?: boolean;
  setWindowTitle?:
    | {
        prefix: string;
        defaultTitle: string;
      }
    | false;
  engine: EngineName;
  notice?: string | null;
}) {
  const viewerFrameRef = React.useRef<HTMLIFrameElement>(null);
  const [appRunningState, setAppRunningState] = React.useState<
    "loading" | "running" | "errored" | "empty"
  >("loading");
  const shinyIntervalRef = React.useRef<number>(0);
  const [lastErrorMessage, setLastErrorMessage] = React.useState<string | null>(
    null,
  );
  const engineStatus = useLoadStatus(engine);
  // The id of the latest app start. It starts the loading bar over for each
  // start, even when the previous start is still loading.
  const [runId, setRunId] = React.useState(0);

  // Lets the loading screen tell whether other apps share this engine. App.tsx
  // keeps its own count (appInstances) for engine restarts; the two count the
  // same apps, since each App renders one Viewer.
  React.useEffect(() => loadStatusStore(engine).registerViewer(), [engine]);

  // Add effect to monitor iframe title changes
  React.useEffect(() => {
    if (!setWindowTitle || !viewerFrameRef.current) return;

    const iframe = viewerFrameRef.current;
    const observer = new MutationObserver(() => {
      if (iframe.contentDocument?.title) {
        document.title = setWindowTitle.prefix + iframe.contentDocument.title;
      } else {
        document.title = setWindowTitle.defaultTitle;
      }
    });

    // Start observing once the iframe loads
    const onLoad = () => {
      if (iframe.contentDocument) {
        observer.observe(iframe.contentDocument, {
          subtree: true,
          childList: true,
          characterData: true,
        });
      }
    };

    iframe.addEventListener("load", onLoad);

    return () => {
      observer.disconnect();
      iframe.removeEventListener("load", onLoad);
    };
  }, [setWindowTitle]);

  // Shiny for R
  React.useEffect(() => {
    if (!proxyHandle.shinyReady) return;
    if (proxyHandle.engine !== "webr") return;

    const webRProxy = proxyHandle.webRProxy;
    const appInfo = setupAppProxyPath(webRProxy);
    const runQueue = makeAppRunQueue();

    async function runApp(appCode: string | FileContent[]): Promise<void> {
      try {
        if (!viewerFrameRef.current)
          throw new Error("Viewer iframe is not yet initialized");

        setAppRunningState("loading");
        setRunId(nextRunId());

        if (typeof appCode === "string") {
          appCode = [
            {
              name: "app.R",
              content: appCode,
              type: "text",
            },
          ];
        }

        const appName = appInfo.appName;
        const appDir = "/home/web_user/" + appName;
        const shelter = await new webRProxy.webR.Shelter();
        // TODO: Simplify R list creation once webR accepts Uint8Array for RRaw
        const files = await new shelter.RList(
          Object.fromEntries(
            await Promise.all(
              appCode.map(async (f) => {
                if (f.type === "text") {
                  return [f.name, await new shelter.RCharacter(f.content)];
                }
                return [f.name, await new shelter.RRaw(Array.from(f.content))];
              }),
            ),
          ),
        );
        try {
          await webRProxy.runRAsync(".save_files(files, appDir)", {
            env: { files, appDir },
            captureStreams: false,
          });
          // .start_app reports failure by returning a status list rather than
          // raising, because captureConditions is false here: a raised error would
          // print in the terminal without triggering this catch, and the viewer would
          // show an app that never started. We evaluate on the shelter rather
          // than through runRAsync because runRAsync purges its own shelter
          // before returning, and we need the list to outlive the call to show
          // information about the error to the user.
          const startResult = await shelter.evalR(
            ".start_app(appName, appDir, devMode)",
            {
              env: { appName, appDir, devMode },
              captureConditions: false,
              captureStreams: false,
            },
          );
          const start = await startResult.toJs();
          // Anything other than an explicit "ok" is a failure, including a reply
          // that did not survive the conversion above.
          if (rCharacterField(start, "status")[0] !== "ok") {
            const message =
              rCharacterField(start, "message")[0] ||
              // Distinct from .start_app's own no-message fallback to distinguish
              // between R raising an empty condition and no readable status coming
              // back at all.
              "The app failed to start, and R reported no status.";
            const call = rCharacterField(start, "call")[0];
            const error = new Error(
              call ? `Error in ${call}: ${message}` : message,
            );
            console.error("R startup failure", rCharacterField(start, "class"));
            throw error;
          }
        } finally {
          await shelter.purge();
        }

        // Run R Shiny housekeeping every 100ms
        if (shinyIntervalRef.current) clearTimeout(shinyIntervalRef.current);
        shinyIntervalRef.current = window.setInterval(() => {
          // eslint-disable-next-line @typescript-eslint/no-floating-promises
          webRProxy.runRAsync(".shiny_tick()");
        }, 100);

        appInfo.setServing(true);
        viewerFrameRef.current.src = appInfo.urlPath;
        setAppRunningState("running");
      } catch (e) {
        setAppRunningState("errored");
        if (e instanceof Error) {
          console.error(e.message);
          setLastErrorMessage(e.message);
        } else {
          console.error(e);
        }
      }
    }

    async function stopApp(): Promise<void> {
      if (!viewerFrameRef.current) return;

      // Stop the periodic R Shiny housekeeping
      if (shinyIntervalRef.current) clearTimeout(shinyIntervalRef.current);

      appInfo.setServing(false);

      await resetRAppFrame(webRProxy, appInfo.appName, viewerFrameRef.current);
      setAppRunningState("empty");
    }

    setViewerMethods({
      ready: true,
      runApp: runQueue.start(runApp),
      stopApp: runQueue.stop(stopApp),
    });

    return () => {
      if (shinyIntervalRef.current) clearInterval(shinyIntervalRef.current);
      appInfo.dispose();
      setViewerMethods({ ready: false });
    };
  }, [proxyHandle, devMode, setViewerMethods]);

  // Shiny for Python
  React.useEffect(() => {
    if (!proxyHandle.shinyReady) return;
    if (proxyHandle.engine !== "pyodide") return;

    const pyodideproxy = proxyHandle.pyodide;
    const appInfo = setupAppProxyPath(pyodideproxy);
    const runQueue = makeAppRunQueue();

    async function runApp(appCode: string | FileContent[]): Promise<void> {
      try {
        if (!viewerFrameRef.current)
          throw new Error("Viewer iframe is not yet initialized");

        setAppRunningState("loading");
        const startRunId = nextRunId();
        setRunId(startRunId);

        if (typeof appCode === "string") {
          appCode = [
            {
              name: "app.py",
              content: appCode,
              type: "text",
            },
          ];
        }

        const appName = appInfo.appName;

        // Show only this start's steps and downloads on the loading screen.
        loadStatusStore("python").resetAppProgress(startRunId);

        // Save the code in /home/pyodide/{appName} so we can load it as a
        // module.
        await pyodideproxy.callPyAsync({
          fnName: ["_save_files"],
          args: [appCode, "/home/pyodide/" + appName],
        });

        await pyodideproxy.callPyAsync({
          fnName: ["_start_app"],
          args: [appName],
          kwargs: { dev_mode: devMode, run_id: startRunId },
        });

        appInfo.setServing(true);
        viewerFrameRef.current.src = appInfo.urlPath;
        setAppRunningState("running");
      } catch (e) {
        setAppRunningState("errored");
        if (e instanceof Error) {
          console.error(e.message);
          setLastErrorMessage(e.message);
        } else {
          console.error(e);
        }
      }
    }

    async function stopApp(): Promise<void> {
      if (!viewerFrameRef.current) return;

      appInfo.setServing(false);
      await resetPyAppFrame(
        pyodideproxy,
        appInfo.appName,
        viewerFrameRef.current,
      );
      setAppRunningState("empty");
    }

    setViewerMethods({
      ready: true,
      runApp: runQueue.start(runApp),
      stopApp: runQueue.stop(stopApp),
    });

    return () => {
      appInfo.dispose();
      setViewerMethods({ ready: false });
    };
  }, [proxyHandle, devMode, setViewerMethods]);

  const engineFailed = engineStatus.stage === "failed";

  // Screen readers announce a change to a live region that is already in the
  // page, so the region always renders and its text is set after mount.
  const [shownNotice, setShownNotice] = React.useState<string | null>(null);
  React.useEffect(() => {
    const timer = setTimeout(() => setShownNotice(notice), 100);
    return () => clearTimeout(timer);
  }, [notice]);

  return (
    <div className="shinylive-viewer">
      <div className="shinylive-version-notice" role="status">
        {shownNotice}
      </div>
      <iframe ref={viewerFrameRef} className="app-frame" title="Shiny app" />
      {engineFailed || appRunningState === "errored" ? (
        <ViewerError
          kind={engineFailed ? "engine" : "app"}
          engine={engine}
          message={engineFailed ? engineStatus.error : lastErrorMessage}
        />
      ) : appRunningState === "loading" ? (
        <div className="loading-wrapper">
          <LoadingStatus runId={runId} engine={engine} />
        </div>
      ) : null}
    </div>
  );
}
