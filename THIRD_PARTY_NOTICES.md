# Third-party notices

Actio's own code is [MIT-licensed](LICENSE). Its dependencies are declared in the `pyproject.toml` files and `uv.lock` (Python), and in the `package.json` files and `pnpm-lock.yaml` (JavaScript). They are installed from the package registries: none of their code is copied into this repository.

This file records what Actio's three container images ship: the API's, the web app's, and the proxy's; the program that runs beside them under the AGPL, SearXNG, whose image Actio pulls and never builds (below); and, at its end, the tools under the MPL-2.0 that the build, the checks and the tests run, and that no image ships. The API image was checked on 2026-11-11, on 2026-11-14 for the one package it gained since (`tzdata`), and on 2026-11-18 for the seven that came with the job queue, and on 2026-12-06 for the one that came with the counts at `/metrics` (`prometheus-client`), and on 2026-12-10 for the one that came with the reading of documents (`pypdfium2`), and on 2026-12-18 for the two that came with the drawing of an answer's Markdown in a Telegram chat (`markdown-it-py`, `mdurl`); the web image on 2026-11-14, and on 2026-11-21 for the one package it lost (`@streamdown/code`, whose work a plugin written here does, with Shiki, which the image had already); the proxy image on 2026-11-18. Each check read the installed packages' own metadata, inside the built image.

## Components under the LGPL

Actio allows LGPL libraries that are used unmodified, as separate libraries ([ADR 0008](docs/adr/0008-postgres-through-sqlalchemy-and-psycopg.md)). There are three:

| Component | License | Shipped in | What it does | Source |
|---|---|---|---|---|
| psycopg and psycopg-binary 3.3 | LGPL-3.0-only | The API image | The Postgres driver | <https://github.com/psycopg/psycopg> |
| psycopg-pool 3.3 | LGPL-3.0-only | The API image | The worker's pool of connections to Postgres, through Procrastinate ([ADR 0024](docs/adr/0024-background-jobs-in-a-queue-in-postgres.md)) | <https://github.com/psycopg/psycopg> |
| libvips 8.18, as `@img/sharp-libvips-*` | LGPL-3.0-or-later | The web image | Image processing for Next.js's image optimizer, through `sharp` | <https://github.com/libvips/libvips> |

- All three are used exactly as their projects publish them, and Actio links to none of them statically.
- You can replace any of them with a build of your own, by installing it over the one in the image: psycopg and psycopg-pool into the API image's virtual environment (`/app/.venv`), libvips into the web image's `node_modules`.
- The license text is at <https://www.gnu.org/licenses/lgpl-3.0.html>. Each package also carries its own copy.

`psycopg-binary` bundles the libraries it needs to talk to Postgres, among them libpq (PostgreSQL License) and OpenSSL (Apache-2.0).

## Everything else the images ship

**The API image** (Python, 50 packages besides Actio's own three): MIT, BSD-3-Clause, Apache-2.0, BSD-2-Clause, ISC and PSF-2.0 licenses, and one public-domain dedication.

| License | Packages |
|---|---|
| MIT | alembic, annotated-doc, annotated-types, anyio, argon2-cffi, argon2-cffi-bindings, attrs, croniter, fastapi, h11, httptools, mako, markdown-it-py, mdurl, procrastinate, pydantic, pydantic-core, pydantic-settings, pyyaml, sqlalchemy, truststore, typing-inspection, valkey, watchfiles |
| MIT-0 | cffi |
| MIT and PSF-2.0 | greenlet |
| MIT or Apache-2.0 | uvloop |
| BSD-3-Clause | asgiref, click, httpcore2, httpx2, idna, markupsafe, pycparser, python-dateutil, python-dotenv, starlette, uvicorn, websockets |
| Apache-2.0 | opentelemetry-api, tzdata |
| Apache-2.0 or BSD-2-Clause | packaging |
| Apache-2.0 and BSD-2-Clause | prometheus-client |
| BSD-3-Clause, Apache-2.0, dependency licenses | pypdfium2 |
| ISC | dnspython |
| PSF-2.0 | typing-extensions |
| The Unlicense (public domain) | email-validator |

`pypdfium2` bundles PDFium (159.0.8149.0, BSD-3-Clause and Apache-2.0) with the libraries PDFium is built from, each under a permissive license of its own, whose texts the package carries beside its metadata (`licenses/BUILD_LICENSES`): the Apache-2.0, MIT, BSD, Boost, Unicode, zlib, libpng, libtiff, FreeType and IJG licenses among them. Two of those ask to be named where their code is shipped without its source. Portions of this software are copyright © The FreeType Project (<https://www.freetype.org>). All rights reserved. This software is based in part on the work of the Independent JPEG Group.

**The web image** (JavaScript, production dependencies only) ships its server's packages, and the scripts it serves to browsers, which are built from the same dependencies. Those are about 330 packages, most of them brought in by what shows answers as markdown ([ADR 0016](docs/adr/0016-answers-shown-as-markdown.md)):

| License | Packages |
|---|---|
| MIT | 260, including Next.js, React, Shiki, KaTeX and Mermaid |
| ISC | 41, most of them D3's |
| Apache-2.0 | 18, including the AI SDK (`ai`, `@ai-sdk/react`) and Streamdown |
| BSD-3-Clause | 7 |
| BSD-2-Clause | `entities` |
| 0BSD | `tslib` |
| The Unlicense (public domain) | `robust-predicates` |

- `dompurify`, which Mermaid cleans its diagrams with, is offered under MPL-2.0 or Apache-2.0, and is used under Apache-2.0.
- `json-schema` is offered under AFL-2.1 or BSD-3-Clause, and is used under BSD-3-Clause.
- `caniuse-lite`, the browser-support data used at build time, is under CC-BY-4.0.

**The proxy image** (`deploy/caddy/Dockerfile`) is the official Caddy image, `caddy:2.11.9-alpine`, unmodified, with Actio's config file added. It ships Caddy 2.11.9, under Apache-2.0, as its project builds it.

## A program beside Actio, under the AGPL: SearXNG

The chat's web search is SearXNG, a metasearch engine, which runs beside Actio as a program of its own, in a container of its own ([ADR 0070](docs/adr/0070-the-chats-tool-that-searches-the-web-through-a-searxng-beside-actio.md)). None of Actio's code includes, links or builds any of it: the API asks it over its HTTP API alone, for answers in JSON. Actio's own code stays MIT-licensed. The maintainer said yes to it on 2026-12-10, for this use alone (the root `AGENTS.md`, "Written from scratch").

| Component | Version | License | Source |
|---|---|---|---|
| SearXNG | 2026.12.12-24d2ed53d, revision `24d2ed53d4df3d2693700beae5c2db3a610e67e3` | AGPL-3.0-or-later | <https://github.com/searxng/searxng> |

- `compose.yaml` pulls its project's own image from its project's registry, `searxng/searxng:2026.12.12-24d2ed53d`, pinned by its digest, `sha256:2c7656ab9a5f6d50783c9345174d126c070de859ac784045b603b90db7effcd0`, and runs it unmodified. None of Actio's images holds any of it, and no file of SearXNG's is in this repository: the one file of Actio's it reads is its settings, `deploy/searxng/settings.yml`, mounted read-only.
- The source of that version is the revision above: <https://github.com/searxng/searxng/tree/24d2ed53d4df3d2693700beae5c2db3a610e67e3>. The license's text is at <https://www.gnu.org/licenses/agpl-3.0.html>.
- Checked on 2026-12-14, from the image's own labels: its license, its version, its revision and its source.

## Not covered here

- **Development tools,** such as the test and lint tools, which no image ships. Those of them under the MPL-2.0 are listed all the same ([below](#tools-that-no-image-ships)). Among the others is Playwright (Apache-2.0), which downloads a Chromium browser to the machine that runs the end-to-end tests.
- **The fake model's image,** which only the end-to-end tests build and run (`packages/fakellm/Dockerfile`). Its packages are a subset of the API image's.
- **The base images' own operating systems:** Debian's packages in the API and web images, which start from the official Python and Node.js images, and Alpine's in the proxy image, which starts from the official Caddy image. They come with those images unmodified, under their distributions' licenses, some of them the GPL (such as BusyBox, in Alpine). Each base image is pinned by digest in its Dockerfile.
- **The language runtimes that come with those base images:** CPython and pip in the API image, Node.js and npm in the web image.
- **The Go modules compiled into Caddy's program,** in the proxy image. Its entry above names Caddy alone.
- **What SearXNG's image holds besides SearXNG:** its Python packages and its operating system's, which come with its project's image unmodified, under their own licenses.
- **Models.** Model weights are not part of this repository or of its images. You download them yourself, with Ollama, under each model's own license.

## Tools that no image ships

The build, the checks and the tests run a few tools under the MPL-2.0, each as its project publishes it ([ADR 0103](docs/adr/0103-an-accessibility-checker-walks-the-pages-places-in-the-end-to-end-tests.md)). None of their code is among what Actio puts into an image, or in what a page is sent: the API image's own packages hold none of them, and the web image none. The one copy of any of them in an image is the base Python image's own: its pip carries `certifi` with it, as that image ships it (above, "Not covered here"). Checked on 2027-01-01, from the installed packages' own metadata, and by looking for them in the API's image and the web app's.

| Tool | Version | What it does here | What brings it |
|---|---|---|---|
| `hypothesis` | 6.170.15 | Writes the examples of the Python property tests | The workspace's development tools |
| `pathspec` | 1.1.1 | Matches files against patterns | `mypy` and Zensical, the documentation site's builder |
| `certifi` | 2026.10.23 | The list of certificate authorities a client trusts | `httpx`, the client of the older test fixtures |
| `axe-core` | 4.14.1 | The accessibility checker that the end-to-end tests run on the page | The web app's development tools, and `eslint-plugin-jsx-a11y`, which `eslint-config-next` brings |
| `@axe-core/playwright` | 4.14.1 | Runs `axe-core` in a page that Playwright drives | The web app's development tools |
| `lightningcss` | 1.33.0 | Writes the page's stylesheet as the build needs it | Tailwind's and Vite's builds |

The license's text is at <https://www.mozilla.org/MPL/2.0/>. Each package also carries its own copy.
