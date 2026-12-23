# Third-party notices

The checked-in Python and npm lockfiles pin exact dependency versions. [Dependency inventory](docs/DEPENDENCIES.json) lists package metadata recorded from the installed Python distributions and npm lockfile. Packages retain their own copyright and licence terms.

- FastAPI, SQLAlchemy, Alembic, Uvicorn, pwdlib and Pydantic use MIT licences.
- Psycopg and its binary wheel use LGPL-3.0-only. PostgreSQL uses the PostgreSQL License. The portable npm wrapper used during Windows testing uses MIT. PostgreSQL and the wrapper are installed separately.
- HTTPX uses BSD-3-Clause. Pytest uses MIT. Playwright uses Apache-2.0. Browser binaries have separate licences and are installed separately.
- React and Vite use MIT. TypeScript uses Apache-2.0.
- Manrope, Space Grotesk and Space Mono use SIL Open Font License 1.1. Fontsource provides the packaged fonts. Original Odysseon logo assets were unavailable, so the UI uses a text wordmark.
- [Model provenance](docs/MODEL_PROVENANCE.md) records the separately obtained MIT llama.cpp executable and Apache-2.0 Qwen checkpoint. No model weight or runtime binary is redistributed in the repository.

- [Grapht](https://github.com/lenskit/grapht) is pinned at 96483d4518b964ddc259e989947dcaa33577778d as vendored source under [third_party/grapht](third_party/grapht). It is MIT-licensed and used by the optional Java health probe. The upstream license is included with the source.
