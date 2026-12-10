// Starts a Kivy app with pyjs. config.json is written by kivy-webpacker:
// what to load and which file to start.

const $ = (id) => document.getElementById(id);

// python: the app dir is unpacked at /app (working dir, on sys.path). The app's
// main file returns once the app runs (App.run() does not block in the browser).
// A main file with a top level "async def main()" has an async entry point:
// it is run as "__async_main__" (so its "if __name__ == '__main__':
// asyncio.run(main())" of the desktop is skipped) and main() is scheduled on
// the event loop of pyjs, which is always running.
// _kivy_resize: the Kivy window as large as the stage.
const SETUP = `
import ast, asyncio, os, runpy, sys, traceback
os.environ.update(KIVY_NO_ARGS="1", KIVY_NO_FILELOG="1",
                  # the canvas stays in the page, the page keeps its favicon
                  KCFG_GRAPHICS_FILL_DOCUMENT="0", KCFG_GRAPHICS_PAGE_ICON="0")
import pyjs
sys.path.insert(0, "/app")
os.chdir("/app")
pyjs.set_canvas(pyjs.js.document.getElementById("canvas"))

def _kivy_done(task):
    if not task.cancelled() and task.exception():
        traceback.print_exception(task.exception())

def _kivy_run(entry, width, height):
    os.environ.update(KCFG_GRAPHICS_WIDTH=str(width), KCFG_GRAPHICS_HEIGHT=str(height))
    sys.argv = [entry]
    with open(entry, encoding="utf-8") as f:
        body = ast.parse(f.read()).body
    if any(isinstance(n, ast.AsyncFunctionDef) and n.name == "main" for n in body):
        main = runpy.run_path(entry, run_name="__async_main__")["main"]
        asyncio.ensure_future(main()).add_done_callback(_kivy_done)
    else:
        runpy.run_path(entry, run_name="__main__")

def _kivy_resize(width, height):
    from kivy.base import EventLoop
    window = EventLoop.window
    if window is not None and tuple(window.system_size) != (width, height):
        window.system_size = width, height
`;

function showError(text) {
  $("status").textContent = text;
  $("loading").hidden = true;
}

async function main() {
  const config = await (await fetch("config.json", { cache: "no-cache" })).json();
  const absolute = (url) => new URL(url, location.href).href;
  const stage = $("stage");
  const size = () => `${Math.max(1, stage.clientWidth)}, ${Math.max(1, stage.clientHeight)}`;

  const { initializePyjsRuntime } = await import(absolute(config.pyjs));
  const pyjs = await initializePyjsRuntime({
    urls: config.urls.map(absolute),
    archives: config.archives.map(({ url, path }) => ({ url: absolute(url), path, cache: true })),
    onProgress: ({ item, phase, done, total }) => {
      $("loading-step").textContent = `${phase} ${item.split("/").pop()}…`;
      if (phase === "download" && total) $("loading-bar").style.width = `${Math.round((100 * done) / total)}%`;
    },
  });
  globalThis.pyjs = pyjs; // for the browser console

  await pyjs.runPythonAsync(SETUP);
  await pyjs.runPythonAsync(`_kivy_run(${JSON.stringify(config.main)}, ${size()})`);
  $("loading").hidden = true;
  console.info("kivy running:", config.main);
  $("canvas").focus({ preventScroll: true }); // keys go to the app
  new ResizeObserver(() => pyjs.runPython(`_kivy_resize(${size()})`)).observe(stage);
  await pyjs.saveBytecode(); // faster start on the next visit
}

main().catch((e) => {
  console.error(e);
  showError(`error: ${e?.message ?? e}`);
});
