.PHONY: sync test lint fmt check demo clean

SYNC_ENV := UV_CACHE_DIR=.velo/cache/uv CARGO_HOME=.velo/cache/cargo \
	CCACHE_DIR=.velo/cache/ccache XDG_CACHE_HOME=.velo/cache/xdg \
	XDG_DATA_HOME=.velo/cache/xdg-data XDG_CONFIG_HOME=.velo/cache/xdg-config

sync:
	$(SYNC_ENV) uv sync

test:
	$(SYNC_ENV) uv run pytest

lint:
	$(SYNC_ENV) uv run ruff check .

fmt:
	$(SYNC_ENV) uv run black --line-length 80 .

check: lint test

demo:
	$(SYNC_ENV) uv run velo campaign --manifest examples/cbench/velo.toml \
		--suite suite.rc --ref-a HEAD --ref-b HEAD --rounds 2 --reps 2

clean:
	rm -rf .velo dist .venv
