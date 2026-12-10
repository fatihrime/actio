# Third-party notices

Actio's own code is [MIT-licensed](LICENSE). Its dependencies are declared in the `pyproject.toml` files and `uv.lock` (Python), and in the `package.json` files and `pnpm-lock.yaml` (JavaScript). They are installed from the package registries: none of their code is copied into this repository.

This file records what Actio's three container images ship: the API's, the web app's, and the proxy's. The API image was checked on 2026-11-11, on 2026-11-14 for the one package it gained since (`tzdata`), and on 2026-11-18 for the seven that came with the job queue, and on 2026-12-06 for the one that came with the counts at `/metrics` (`prometheus-client`), and on 2026-12-10 for the one that came with the reading of documents (`pypdfium2`); the web image on 2026-11-14, and on 2026-11-21 for the one package it lost (`@streamdown/code`, whose work a plugin written here does, with Shiki, which the image had already); the proxy image on 2026-11-18. Each check read the installed packages' own metadata, inside the built image.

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

**The API image** (Python, 48 packages besides Actio's own three): MIT, BSD-3-Clause, Apache-2.0, BSD-2-Clause, ISC and PSF-2.0 licenses, and one public-domain dedication.

| License | Packages |
|---|---|
| MIT | alembic, annotated-doc, annotated-types, anyio, argon2-cffi, argon2-cffi-bindings, attrs, croniter, fastapi, h11, httptools, mako, procrastinate, pydantic, pydantic-core, pydantic-settings, pyyaml, sqlalchemy, truststore, typing-inspection, valkey, watchfiles |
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

## Not covered here

- **Development tools,** such as the test and lint tools, which no image ships. Among them is Playwright (Apache-2.0), which downloads a Chromium browser to the machine that runs the end-to-end tests.
- **The fake model's image,** which only the end-to-end tests build and run (`packages/fakellm/Dockerfile`). Its packages are a subset of the API image's.
- **The base images' own operating systems:** Debian's packages in the API and web images, which start from the official Python and Node.js images, and Alpine's in the proxy image, which starts from the official Caddy image. They come with those images unmodified, under their distributions' licenses, some of them the GPL (such as BusyBox, in Alpine). Each base image is pinned by digest in its Dockerfile.
- **The language runtimes that come with those base images:** CPython and pip in the API image, Node.js and npm in the web image.
- **The Go modules compiled into Caddy's program,** in the proxy image. Its entry above names Caddy alone.
- **Models.** Model weights are not part of this repository or of its images. You download them yourself, with Ollama, under each model's own license.
