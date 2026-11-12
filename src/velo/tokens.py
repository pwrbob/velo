"""Expansion of ``@TOKEN@`` placeholders in suite rows and commands.

Tokens are literal placeholders between ``@`` signs. A manifest's
``[run].tokens`` table adds arbitrary project tokens on top of the
built-ins.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

TOKEN_RE = re.compile(r"@([A-Za-z_][A-Za-z0-9_:-]*)@")


class TokenError(ValueError):
    """Raised for an unknown or unset token."""


def expand(
    text: str,
    *,
    threads: int | None = None,
    src: str | None = None,
    build: str | None = None,
    scratch: str | None = None,
    inputs: Mapping[str, str] | None = None,
    current_input: str | None = None,
    fixtures: Mapping[str, str] | None = None,
    env: Mapping[str, str] | None = None,
    extra: Mapping[str, str] | None = None,
) -> str:
    """Expand every token in ``text``.

    Built-in tokens:
        ``@THREADS@``, ``@SRC@``, ``@BUILD@``, ``@SCRATCH@``,
        ``@INPUT@``, ``@INPUT:<id>@``, ``@FIXTURE:<name>@``,
        ``@ENV:<name>@``.

    Args:
        text: String with zero or more tokens.
        threads: Value for ``@THREADS@``.
        src: Value for ``@SRC@``.
        build: Value for ``@BUILD@``.
        scratch: Value for ``@SCRATCH@``: a writable directory that is
            correct in both modes (a row that drops a temporary file
            cannot use ``@ENV:TMPDIR@``, which is a host path).
        inputs: Map of input ids to paths for ``@INPUT:<id>@``.
        current_input: Value for ``@INPUT@``, the input of the run in
            progress (pipeline mode).
        fixtures: Map of fixture names to paths for ``@FIXTURE:<name>@``.
        env: Map of variable names for ``@ENV:<name>@``.
        extra: Project-defined tokens (without the surrounding ``@``).

    Returns:
        The expanded string.

    Raises:
        TokenError: If a token has no value.
    """

    def replace(match: re.Match[str]) -> str:
        token = match.group(1)
        if extra and token in extra:
            return extra[token]
        if token == "THREADS":
            if threads is None:
                raise TokenError("@THREADS@ used but no thread count is set")
            return str(threads)
        if token == "SRC":
            if src is None:
                raise TokenError("@SRC@ used but no source tree is set")
            return src
        if token == "BUILD":
            if build is None:
                raise TokenError("@BUILD@ used but no build tree is set")
            return build
        if token == "SCRATCH":
            if scratch is None:
                raise TokenError("@SCRATCH@ used but no scratch dir is set")
            return scratch
        if token == "INPUT":
            if current_input is None:
                raise TokenError("@INPUT@ used but no input is set")
            return current_input
        if token.startswith("INPUT:"):
            key = token[len("INPUT:") :]
            if not inputs or key not in inputs:
                raise TokenError(f"no value for @INPUT:{key}@")
            return inputs[key]
        if token.startswith("FIXTURE:"):
            key = token[len("FIXTURE:") :]
            if not fixtures or key not in fixtures:
                raise TokenError(f"no value for @FIXTURE:{key}@")
            return fixtures[key]
        if token.startswith("ENV:"):
            key = token[len("ENV:") :]
            if not env or key not in env:
                raise TokenError(f"no value for @ENV:{key}@")
            return env[key]
        raise TokenError(f"unknown token @{token}@")

    return TOKEN_RE.sub(replace, text)


def expand_all(texts: tuple[str, ...], **kwargs: object) -> tuple[str, ...]:
    """Expand tokens in every string of a sequence."""
    return tuple(expand(text, **kwargs) for text in texts)  # type: ignore[arg-type]
