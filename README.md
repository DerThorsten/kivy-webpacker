# kivy-webpacker

Build a static web page running a [Kivy](https://kivy.org) app: for GitHub
Pages or any other static hosting.

    kivy-webpacker my_app --out site       # starts my_app/main.py
    python -m http.server -d site 8000     # open http://localhost:8000

The app is ordinary Kivy code. The whole app directory is shipped (kv files,
images, sounds, ...) and is the working directory in the browser.

A complete example, with a workflow for GitHub Pages:
[kivy-web-demo](https://github.com/DerThorsten/kivy-web-demo).

## Install

    pip install git+https://github.com/DerThorsten/kivy-webpacker

Kivy itself is not needed to build a page.

## Options

| option       | meaning                                                        |
|--------------|----------------------------------------------------------------|
| `--out`      | the page directory (recreated)                                 |
| `--title`    | the page title (default: the app directory's name)             |
| `--main`     | the file that is started (default `main.py`)                   |
| `--packages` | more packages as conda specs: `--packages numpy "scipy >=1.15"` |
| `--arch`     | `wasm32` (default) or `wasm64`                                 |
| `--kivy`     | a local Kivy: a conda channel dir (a rattler-build output dir) |
| `--pyjs`     | the npm package dir of a local pyjs build                      |
| `--cache`    | the download cache (default `~/.cache/kivy-webpacker`)         |

## How it works

- Python in the browser is [pyjs](https://github.com/emscripten-forge/pyjs)
  (CPython compiled to WebAssembly), from npm, copied into the page. Its
  runtime contains SDL3 and WebGL2.
- Kivy and all other packages are conda packages of
  [emscripten-forge](https://emscripten-forge.org) (pure python ones also
  from conda-forge). Which ones is solved when the page is built, like for
  any conda environment (with [py-rattler](https://github.com/conda/rattler)),
  and pinned in the page: no solver in the browser.
- The page (`kivy_webpacker/web`) loads all that, unpacks the app at `/app`
  and runs its main file.

## What is different in the browser

- `App.run()` returns at once: the browser calls Kivy once per frame. Code
  after `run()` runs while the app is still open.
- An async entry point: a main file with a top level `async def main()` is
  run with `__name__ == "__async_main__"` and `main()` is scheduled on the
  event loop of pyjs, which is always running. `await App().async_run()`
  works. See `examples/async`: the same file runs on the desktop with
  `asyncio.run(main())`.
- No threads: `AsyncImage`, `UrlRequest` and `kivy.loader` do not work.
- No video and no camera.
- Files written at runtime live in memory and are gone after a reload.

## Development

    pixi run pack                  # examples/hello -> site/
    pixi run kivy-webpacker examples/async --out site
    pixi run serve                 # http://localhost:8000
    pixi run -e test test          # site/ in headless chromium
