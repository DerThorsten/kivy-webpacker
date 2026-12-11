"""Build a static web page (e.g. for GitHub Pages) running a Kivy app.

    kivy-webpacker my_app --out site          # starts my_app/main.py
    python -m http.server -d site 8000        # open http://localhost:8000

The whole app directory is shipped (kv files, images, ...) and is the working
directory in the browser. The page needs no server-side setup: everything is
a conda package of emscripten-forge: python, pyjs (its runtime and JavaScript
are copied into the page), Kivy and the other packages. Which ones is solved
here, like for any conda environment (py-rattler), and pinned in the page.
"""

import argparse
import asyncio
import hashlib
import json
import shutil
import tarfile
import urllib.request
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import url2pathname

import rattler
import rattler.package_streaming

PYTHON_VERSION = "3.14"
# pyjs: the python module, the runtime (pyjs_runtime_browser.{js,wasm}) and
# the JavaScript of the npm package, all from the same build (7: SDL3 in the
# runtime, the runtime in its own package)
PYJS = ["pyjs >=7", "pyjs-runtime >=7", "pyjs-npm >=7"]
FORGE = "https://repo.prefix.dev/emscripten-forge/6x"
CONDA_FORGE = "https://conda.anaconda.org/conda-forge"
PAGE = Path(__file__).resolve().parent / "web"
# the environment the runtime starts with: python and pyjs (pyjs.js does not
# take them as urls), and Kivy. Repacked without what a page does not need,
# see STARTER_SKIP; the other packages are loaded as they are
STARTER = ["python", "pyjs", "kivy"]
# not urls: copied into the page (the runtime, the JavaScript), or STARTER
NOT_LOADED = {*STARTER, "pyjs-runtime", "pyjs-npm"}
# a local pyjs build (npm package dir): python and pyjs are in its assets
PROVIDED_BY_LOCAL_PYJS = {"python", "python_abi", "pyjs", "emscripten-abi", "pyjs-runtime", "pyjs-npm"}


def _cached(url, cache):
    path = cache / url.rsplit("/", 1)[-1]
    if not path.exists():
        print(f"downloading {url}")
        cache.mkdir(parents=True, exist_ok=True)
        # the channel's storage refuses urllib's default user agent
        request = urllib.request.Request(url, headers={"User-Agent": "kivy-webpacker"})
        with urllib.request.urlopen(request) as response:
            path.write_bytes(response.read())
    return path


def content_hash(data):
    return hashlib.sha256(data).hexdigest()[:16]


def solve(specs, channels, arch):
    """the packages for `specs` (conda match specs) with their dependencies,
    by name: a solve for the browser platform, the channels in order of
    priority (strict)"""
    try:
        records = asyncio.run(rattler.solve(channels, specs, platforms=[f"emscripten-{arch}", "noarch"]))
    except Exception as error:
        raise SystemExit(f"no solution for {specs}:\n{error}") from None
    return {r.name.normalized: r for r in records}


def _normalized(info):
    name = info.name.rsplit("/", 1)[-1]
    if name == "__pycache__" or name.endswith(".pyc") or (name.startswith(".") and name != "."):
        return None
    info.mtime, info.uid, info.gid, info.uname, info.gname = 0, 0, 0, "", ""
    return info


def _package(out, path):
    """a package file copied into the page, in a dir named by its hash (pyjs
    caches packages by url, and needs the file name): its url"""
    data = Path(path).read_bytes()
    url = f"packages/{content_hash(data)}/{Path(path).name}"
    (out / url).parent.mkdir(parents=True, exist_ok=True)
    (out / url).write_bytes(data)
    return url


def _extracted(url, cache):
    """the conda package at `url` (a local one too), extracted into the
    cache: its dir"""
    if url.startswith("file:"):
        # (a local build: its name says nothing about its content)
        path = Path(url2pathname(urlparse(url).path))
        stem = f"{path.name.removesuffix('.conda')}-{content_hash(path.read_bytes())}"
    else:
        path = _cached(url, cache)
        stem = path.name.removesuffix(".conda")
    target = cache / f"{stem}.extracted"
    if not target.exists():
        rattler.package_streaming.extract(path, target)
    return target


# not in the archives of STARTER: dirs, file endings (like empack's defaults
# for pyjs' npm package; Cython sources and headers, Kivy's dev tools)
STARTER_SKIP = {"info", "include", "__pycache__", "test", "tests", "idlelib", "ensurepip", "tkinter", "turtledemo"}
STARTER_SKIP_ENDINGS = (".a", ".pyc", ".pyx", ".pxd", ".pxi", ".h", "/kivy/tools")


def _starter_archive(record, cache, target):
    """the conda package `record` as a plain .tar.zst in `target` (the
    runtime unpacks the packages it starts with as plain archives; zstd like
    .conda, gzip is a lot bigger): its name"""
    root = _extracted(record.url, cache)
    name = record.file_name.removesuffix(".conda") + ".tar.zst"

    def keep(info):
        parts = Path(info.name).parts
        if any(part in STARTER_SKIP for part in parts) or info.name.endswith(STARTER_SKIP_ENDINGS):
            return None
        return _normalized(info)

    with tarfile.open(target / name, "w:zst", level=19) as tar:
        for path in sorted(root.iterdir()):
            tar.add(path, arcname=path.name, filter=keep)
    return name


def copy_pyjs(out, cache, arch, records, pyjs=None):
    """pyjs into the page: the JavaScript (dist/) and the assets of `arch`
    (the runtime + the environment it starts with) from the packages, or the
    npm package dir `pyjs` of a local build. The entry module's url"""
    target = out / "pyjs"
    if pyjs:
        wanted = ("dist/", f"assets/{arch}/")
        for path in Path(pyjs).rglob("*"):
            name = path.relative_to(pyjs).as_posix()
            if path.is_file() and name.startswith(wanted):
                (target / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target / name)
    else:
        versions = {records[name].version for name in ("pyjs", "pyjs-runtime", "pyjs-npm")}
        if len(versions) != 1:
            raise SystemExit(f"pyjs, pyjs-runtime and pyjs-npm differ in version: {versions}")
        shutil.copytree(_extracted(records["pyjs-npm"].url, cache) / "lib_js/pyjs/npm/dist", target / "dist")
        assets = target / "assets" / arch
        assets.mkdir(parents=True)
        runtime = _extracted(records["pyjs-runtime"].url, cache) / "lib_js/pyjs"
        # the JavaScript imports the runtime as an ES module (.mjs, its default
        # export); the package's is a classic script defining createModule
        script = (runtime / "pyjs_runtime_browser.js").read_text()
        (assets / "pyjs_runtime_browser.mjs").write_text(script + "\nexport default createModule;\n")
        shutil.copyfile(runtime / "pyjs_runtime_browser.wasm", assets / "pyjs_runtime_browser.wasm")
        # the environment the runtime starts with: python and pyjs, in the
        # page (the other packages are the config's urls)
        packages = []
        for name in STARTER:
            filename = _starter_archive(records[name], cache, assets)
            packages.append({"name": name, "version": str(records[name].version), "build": str(records[name].build),
                             "filename": filename, "filename_stem": filename.removesuffix(".tar.zst")})
        meta = {"prefix": "/", "packages": packages, "mounts": []}
        (assets / "empack_env_meta.json").write_text(json.dumps(meta, indent=2))
    # (index.js: the wasm32 runtime, wasm64.js: the wasm64 one)
    return f"./pyjs/dist/{'index' if arch == 'wasm32' else arch}.js"


def build(code, out, title=None, main="main.py", packages=(), kivy=None, pyjs=None, cache=None, arch="wasm32"):
    """write the page for the app directory `code` into `out` (recreated)"""
    code, out = Path(code).resolve(), Path(out).resolve()
    cache = Path(cache) if cache else Path.home() / ".cache" / "kivy-webpacker"
    if not (code / main).is_file():
        raise SystemExit(f"no {main} in {code}")
    if out.exists():
        if any(out.iterdir()) and not (out / "main.js").exists():
            raise SystemExit(f"{out} is not empty and not a page written by kivy-webpacker")
        shutil.rmtree(out)
    shutil.copytree(PAGE, out)
    index = (out / "index.html").read_text()
    (out / "index.html").write_text(index.replace("__TITLE__", title or code.name))
    # the packages: solved now and pinned (no solver in the browser), pyjs
    # and python included. emscripten-forge's are loaded from there, the
    # others (conda-forge, a local Kivy) are copied into the page
    specs = ["kivy", f"python {PYTHON_VERSION}.*", *PYJS, *packages]
    channels = [FORGE, CONDA_FORGE]
    if kivy is not None:
        channels.insert(0, Path(kivy).resolve().as_uri())
    records = solve(specs, channels, arch)
    pyjs_url = copy_pyjs(out, cache, arch, records, pyjs)
    skip = PROVIDED_BY_LOCAL_PYJS if pyjs else NOT_LOADED
    urls = []
    for url in sorted(r.url for name, r in records.items() if name not in skip):
        if url.startswith(FORGE):
            urls.append(url)
        elif url.startswith("file:"):
            urls.append(_package(out, url2pathname(urlparse(url).path)))
        else:
            urls.append(_package(out, _cached(url, cache)))

    # the app directory, unpacked at /app in the browser: an archive named by
    # its content (browsers cache it by url)
    with tarfile.open(out / "app.tar.zst", "w:zst", level=19) as tar:
        tar.add(code, arcname=".", filter=_normalized)
    app = f"app-{content_hash((out / 'app.tar.zst').read_bytes())}.tar.zst"
    (out / "app.tar.zst").rename(out / app)

    config = {"pyjs": pyjs_url, "urls": urls, "archives": [{"url": app, "path": "/app"}], "main": main}
    (out / "config.json").write_text(json.dumps(config, indent=2))
    print(f"page for {code.name} ({main}) written to {out}")


def main():
    parser = argparse.ArgumentParser(prog="kivy-webpacker", description=__doc__.splitlines()[0])
    parser.add_argument("code", type=Path, help="the app directory")
    parser.add_argument("--out", type=Path, required=True, help="the page directory (recreated)")
    parser.add_argument("--title", help="the page title (default: the app directory's name)")
    parser.add_argument("--main", default="main.py", help="the file to start (default: main.py)")
    parser.add_argument("--packages", nargs="*", default=[],
                        help='more packages, as conda specs: numpy "scipy >=1.15"')
    parser.add_argument("--arch", choices=["wasm32", "wasm64"], default="wasm32", help="the WebAssembly architecture")
    parser.add_argument("--kivy", type=Path,
                        help="a local Kivy: a conda channel dir (e.g. a rattler-build output dir), used first "
                        "(default: Kivy from emscripten-forge)")
    parser.add_argument("--pyjs", type=Path,
                        help="the npm package dir of a local pyjs build (default: pyjs from emscripten-forge)")
    parser.add_argument("--cache", type=Path, help="download cache (default: ~/.cache/kivy-webpacker)")
    args = vars(parser.parse_args())
    build(args.pop("code"), args.pop("out"), **args)


if __name__ == "__main__":
    main()
