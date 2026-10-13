"""
title: TD Knowledge Retrieval Filter
author: RGB club
version: 1.3.0
file_handler: true
description: >
  Full knowledge-retrieval path for chat via the knowledge gateway.

  `file_handler = True` → Open WebUI skips its built-in RAG entirely. This
  filter owns BOTH file handling and knowledge retrieval:

  - Knowledge retrieval (RETRIEVAL_MODE):
      "always"        → query the gateway on every message (the platform
                         assistant experience; recommended default)
      "attached_only" → query only when a knowledge collection is attached
    The gateway path is the SAME one the knowledge MCP and REST clients use —
    hybrid dense+BM25 fusion, platform-version preference, recency bias,
    optional cross-encoder rerank, direct attribution (contributors come back
    in the query response).

  - Follow-up handling: short messages and continuation markers ("it",
    "and how…", "what about…") are detected and the previous user question is
    folded into the retrieval query (deterministic — no LLM in the loop).

  - Multi-turn requery skip (REQUERY_DECISION=auto): asks the gateway
    POST /v1/requery whether the conversation already answers the latest
    message and skips the forum query on acknowledgment-style turns
    (deterministic or Jev — provider chosen server-side).

  - Account-aware options: queries carry the OWUI user id so the gateway can
    apply per-account reranker/requery preferences (see the gateway admin
    API).

  - User files: attached uploads (e.g. the patch you are working on) are read
    and injected as context — with file_handler=True Open WebUI would
    otherwise silently drop them. Binary files (.tox/.toe) are noted instead
    of injected; .network.json sidecar exports are rendered structure-first.

  - Live patch snapshot (self-hosted only): PATCH_BRIDGE_URL probes the
    ChopChat bridge on the user's machine and injects a compact live
    snapshot for first-turn patch awareness.

  - Attribution: a "Contributors (N)" citation chip is emitted in the outlet
    directly from the /v1/query response. No passthrough, no pending-join.

  - Degradation notices: when the configured reranker/requery provider
    fails (e.g. TypeSafe out of credit) and a local fallback or fusion
    order serves instead, a notification event says so — silent quality
    loss is worse than a visible one. Disable via DEGRADATION_NOTICES.

  Version awareness: VERSION_DEFAULT (e.g. "2025.19830") prefers
  version-matching content; a build number stated in the user's message
  overrides the valve automatically.

  Install: Admin → Functions → New → paste → Save → toggle ON, or attach per
  model (Model Editor → Filters) for "TD Assistant" style models.
  Replaces the TD Knowledge Attribution Filter (v3) — remove it.
"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

_CITATION_META_KEY = "attribution_citation"
# TD build numbers: must stay aligned with td_platform/build_classifier.py
# (which classifies builds at ingestion time) — same shape both sides.
_BUILD_RE = re.compile(r"\b(?:20\d\d|099|088)\.\d{3,5}\b")
_GAMMA_RE = re.compile(r"\bgamma\b", re.IGNORECASE)
_BETA_RE = re.compile(r"\bvvvv beta\b|\bbeta\b", re.IGNORECASE)

_CONTINUATION_RE = re.compile(
    r"\b(?:it|its|this|that|these|those|them|the same|also|"
    r"and (?:how|what|why|can|does|is|do)|what about|how about|"
    r"does it|can i (?:use|do|make)|anyway|instead)\b",
    re.IGNORECASE,
)


# ── Degradation notices ───────────────────────────────────────────────────────
# The gateway reports which reranker/requery provider actually served in its
# response diagnostics. When the configured (usually hosted) provider failed
# and a local fallback or fusion order served instead, the user gets one
# notification — silent quality degradation is worse than a visible one.

def _rerank_notice(reranker: Dict[str, Any]) -> Optional[str]:
    """User-facing note from the /v1/query retrieval diagnostics; None when
    the configured reranker served normally."""
    if not reranker:
        return None
    if reranker.get("fallback_provider"):
        return ("Hosted reranker unavailable — using the local reranker "
                f"({reranker.get('model') or reranker['fallback_provider']})")
    if reranker.get("failed"):
        return ("Reranking unavailable — using unfiltered retrieval order "
                "(knowledge quality may be lower)")
    return None


def _requery_notice(decision: Dict[str, Any]) -> Optional[str]:
    """User-facing note for a failed requery decision; None when the
    configured provider decided normally."""
    if not decision.get("failed"):
        return None
    fallback = decision.get("fallback_provider")
    if fallback:
        return (f"Requery decision fell back to {fallback} "
                "(hosted provider unavailable)")
    return "Requery decision failed — retrieving knowledge this turn"


async def _emit_notice(event_emitter, valves, message: Optional[str]) -> None:
    """Best-effort OWUI notification (toast). Older OWUI builds may not know
    the event type — a notice must never break the chat turn."""
    if not event_emitter or not message or not valves.DEGRADATION_NOTICES:
        return
    try:
        await event_emitter({
            "type": "notification",
            "data": {"type": "warning", "content": message},
        })
    except Exception as exc:  # notification events are best-effort
        logger.warning("retrieval filter: notification emit failed: %s", exc)


class Filter:
    class Valves(BaseModel):
        KNOWLEDGE_GATEWAY_URL: str = Field(
            default="http://td-attribution:8001",
            description="Knowledge gateway base URL (REST /v1/query)",
        )
        KNOWLEDGE_API_KEY: str = Field(
            default="",
            description="Gateway API key (sent as X-API-Key)",
        )
        COLLECTION: str = Field(
            default="td_knowledge",
            description="Qdrant collection backing the gateway",
        )
        RETRIEVAL_MODE: str = Field(
            default="always",
            description="'always' = retrieve on every message (assistant models); "
            "'attached_only' = retrieve only when a knowledge collection is attached",
        )
        REQUERY_DECISION: str = Field(
            default="off",
            description="Multi-turn retrieval skip (Phase 3): 'off' = always "
            "retrieve (current behavior); 'auto' = ask the gateway "
            "POST /v1/requery whether the conversation already answers the "
            "latest message — skips the forum query on acknowledgment-style "
            "turns. Provider (heuristic/Jev/classifier) is chosen server-side.",
        )
        VERSION_DEFAULT: str = Field(
            default="",
            description="Platform version to prefer (e.g. 2025.19830); empty = none",
        )
        TOP_K: int = Field(default=8, description="Chunks to retrieve per query")
        FOLLOWUP_EXPANSION: bool = Field(
            default=True,
            description="Fold the previous user question into the retrieval query "
            "for short continuation-style messages (deterministic, no LLM)",
        )
        SHOW_SOURCES_IN_UI: bool = Field(
            default=True, description="Emit the Contributors citation chip"
        )
        FORUM_BASE_URL: str = Field(
            default="https://forum.derivative.ca",
            description="TD forum base URL for citation links",
        )
        API_TIMEOUT_SECONDS: int = Field(default=15, description="Gateway timeout")
        CONTEXT_MAX_CHARS: int = Field(
            default=24000,
            description="Total budget for the injected knowledge context "
            "(~6k tokens) — prevents context-window overflow",
        )
        FILE_CONTEXT_MAX_CHARS: int = Field(
            default=12000,
            description="Per-file cap for injected user-attached file content",
        )
        INJECT_USER_FILES: bool = Field(
            default=True,
            description="Read and inject user-attached file content (patches, "
            "notes) as context — with file_handler=True Open WebUI would "
            "otherwise drop them",
        )
        PATCH_BRIDGE_URL: str = Field(
            default="",
            description="Optional live patch bridge base URL (e.g. "
            "http://host.docker.internal:7124) — fetches a compact snapshot "
            "(project state, network depth 2, errors) and injects it as "
            "context. Self-hosted only: the filter must run on the user's "
            "machine to reach localhost. Empty = off.",
        )
        PATCH_SNAPSHOT_MAX_CHARS: int = Field(
            default=6000,
            description="Budget for the injected live patch snapshot",
        )
        FAIL_OPEN: bool = Field(
            default=True,
            description="On gateway failure: continue without knowledge (True) "
            "or fail the request (False)",
        )
        DEGRADATION_NOTICES: bool = Field(
            default=True,
            description="Show a notification when a hosted reranker/requery "
            "provider fails and a local fallback (or fusion order) serves "
            "instead",
        )

    def __init__(self):
        self.valves = self.Valves()

    # ── inlet: replace OWUI's built-in RAG with the gateway query ───────────
    async def inlet(
        self,
        body: Dict[str, Any],
        __user__: Optional[Dict[str, Any]] = None,
        __metadata__: Optional[Dict[str, Any]] = None,
        __event_emitter__=None,
        __files__: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        messages = body.get("messages", [])
        query = _extract_last_user_message(messages)

        # ── User-attached files (patches, notes) — always injected ──────────
        # With file_handler=True Open WebUI does NOT process uploads itself;
        # without injection their content would silently never reach the model.
        if self.valves.INJECT_USER_FILES:
            try:
                file_context = _read_user_files(__files__ or [], self.valves)
                if file_context:
                    messages.insert(
                        len(messages) - 1 if messages else 0,
                        {"role": "system", "content": file_context},
                    )
            except Exception as exc:  # file injection is best-effort
                logger.warning("retrieval filter: user-file injection failed: %s", exc)

        # ── Live patch snapshot (self-hosted bridge probe) ──────────────────
        # The hosted filter cannot reach user localhost, so this valve stays
        # empty there. In self-hosted stacks the OWUI backend runs on the
        # user's machine and CAN reach the bridge — deterministic first-turn
        # patch awareness without any client-side work.
        bridge_url = self.valves.PATCH_BRIDGE_URL.strip().rstrip("/")
        if bridge_url:
            try:
                snapshot = await asyncio.to_thread(
                    _fetch_patch_snapshot,
                    bridge_url,
                    self.valves.PATCH_SNAPSHOT_MAX_CHARS,
                )
                if snapshot:
                    messages.insert(
                        len(messages) - 1 if messages else 0,
                        {"role": "system", "content": snapshot},
                    )
            except Exception as exc:  # snapshot is best-effort
                logger.warning("retrieval filter: patch snapshot failed: %s", exc)

        # ── Knowledge retrieval ─────────────────────────────────────────────
        mode = (self.valves.RETRIEVAL_MODE.strip().lower() or "always")
        # OWUI passes the file references via body["metadata"]["files"]; some
        # versions/hosts also mirror them into the __metadata__ arg — check both.
        meta_files = (__metadata__ or {}).get("files") or []
        body_meta_files = (body.get("metadata") or {}).get("files") or []
        knowledge_refs = _knowledge_refs(meta_files + body_meta_files,
                                         body.get("files") or [])
        if mode == "attached_only":
            retrieve = bool(knowledge_refs)
        else:  # "always" (also the fallback for unknown values)
            retrieve = True

        # ── Multi-turn requery decision (Phase 3) ─────────────────────────
        # In "always" mode, ask the gateway whether the conversation already
        # answers the latest message; skip the forum query when it does.
        # Files/patch snapshot above are already injected and unaffected.
        # Any decision failure fail-opens to retrieving.
        if retrieve and mode == "always" and \
                self.valves.REQUERY_DECISION.strip().lower() == "auto":
            prior_answer = _extract_last_assistant_message(messages)
            if prior_answer:
                decision = await asyncio.to_thread(
                    _requery_check,
                    gateway_url=self.valves.KNOWLEDGE_GATEWAY_URL.strip(),
                    api_key=self.valves.KNOWLEDGE_API_KEY.strip(),
                    query=query,
                    prior_user=_extract_previous_user_message(messages),
                    prior_answer=prior_answer,
                    account=str((__user__ or {}).get("id") or "") or None,
                    timeout=self.valves.API_TIMEOUT_SECONDS,
                )
                if decision is not None and decision.get("failed"):
                    logger.info(
                        "retrieval filter: requery decision degraded (%s)",
                        decision.get("fallback_provider") or "retrieve",
                    )
                    await _emit_notice(__event_emitter__, self.valves,
                                       _requery_notice(decision))
                if decision is not None and decision.get("requery") is False:
                    logger.info(
                        "retrieval filter: skipping forum query this turn (%s)",
                        decision.get("reason") or "conversation suffices",
                    )
                    return body

        if not query or not retrieve:
            return body

        # A version stated in the message wins over the valve default.
        version = _version_override(query) or self.valves.VERSION_DEFAULT.strip()

        # Follow-up construction: continuation-style messages fold the
        # previous user question into the retrieval query (deterministic —
        # no LLM). Otherwise the current message is used as-is.
        prev_user = (
            _extract_previous_user_message(messages)
            if self.valves.FOLLOWUP_EXPANSION else None
        )
        expanded = prev_user is not None and _looks_like_followup(query, prev_user)
        retrieval_query = f"{query} (context: {prev_user})" if expanded else query

        # Sync HTTP in a worker thread — the gateway round-trip (embed +
        # hybrid search + optional rerank) must not block the OWUI event loop.
        result = await asyncio.to_thread(
            _query_gateway,
            gateway_url=self.valves.KNOWLEDGE_GATEWAY_URL.strip(),
            api_key=self.valves.KNOWLEDGE_API_KEY.strip(),
            query=retrieval_query,
            top_k=self.valves.TOP_K,
            collection=self.valves.COLLECTION.strip() or None,
            version=version or None,
            timeout=self.valves.API_TIMEOUT_SECONDS,
            account=str((__user__ or {}).get("id") or "") or None,
        )

        chunks: List[Dict[str, Any]] = []
        contributors: List[Dict[str, Any]] = []
        retrieval_id = ""
        if result is not None:
            chunks = result.get("chunks") or []
            contributors = result.get("contributors") or []
            retrieval_id = str(result.get("retrieval_id") or "")
        elif not self.valves.FAIL_OPEN:
            raise RuntimeError(
                "knowledge gateway unreachable — FAIL_OPEN=false aborts the request"
            )

        if chunks:
            context = _format_context(
                chunks, version or "", self.valves.CONTEXT_MAX_CHARS
            )
            # Inject as a system message directly before the last user turn.
            insert_at = len(messages) - 1 if messages else 0
            messages.insert(insert_at, {"role": "system", "content": context})

        if __metadata__ is not None:
            __metadata__["_knowledge_session_id"] = str(
                (__metadata__ or {}).get("session_id")
                or (__metadata__ or {}).get("chat_id")
                or body.get("chat_id")
                or ""
            )
            if self.valves.SHOW_SOURCES_IN_UI:
                citation = _build_citation(
                    contributors, retrieval_id, self.valves.FORUM_BASE_URL
                )
                if citation:
                    __metadata__[_CITATION_META_KEY] = citation

        if __event_emitter__:
            reranker = ((result or {}).get("retrieval") or {}).get("reranker") or {}
            try:
                note = (
                    f"Searched knowledge: {len(chunks)} sources"
                    + (f" (version {version})" if version else "")
                ) if chunks else "Knowledge unavailable — answering from model knowledge"
                await __event_emitter__({
                    "type": "status",
                    "data": {"description": note, "done": True},
                })
            except Exception as exc:  # status events are best-effort
                logger.warning("retrieval filter: status emit failed: %s", exc)
            await _emit_notice(__event_emitter__, self.valves,
                               _rerank_notice(reranker))

        if not chunks:
            logger.warning("retrieval filter: no chunks (gateway error or empty corpus)")
        return body

    # ── outlet: emit the Contributors citation chip ─────────────────────────
    async def outlet(
        self,
        body: Dict[str, Any],
        __user__: Optional[Dict[str, Any]] = None,
        __metadata__: Optional[Dict[str, Any]] = None,
        __event_emitter__=None,
    ) -> Dict[str, Any]:
        if not __event_emitter__:
            return body
        citation = (__metadata__ or {}).get(_CITATION_META_KEY)
        if not citation:
            return body
        try:
            await __event_emitter__({"type": "citation", "data": citation})
        except Exception as exc:
            logger.warning("retrieval filter: citation emit failed: %s", exc)
        return body


# ── Helpers ───────────────────────────────────────────────────────────────────

def retrieval_query_text(retrieval_query: str) -> str:
    return retrieval_query


def _knowledge_refs(files_meta: List[Dict[str, Any]], body_files: List[Dict[str, Any]]) -> int:
    """Count knowledge/collection references (as opposed to user-uploaded
    files). Knowledge references carry a collection/knowledge type or an id
    without a file path."""
    count = 0
    for f in list(files_meta) + list(body_files):
        ftype = str(f.get("type", "")).lower()
        if ftype in ("collection", "knowledge"):
            count += 1
        elif ftype == "file" or "file" in f:
            continue
        elif f.get("id") and not f.get("url") and not f.get("path"):
            count += 1
    return count


def _extract_last_user_message(messages: List[Dict[str, Any]]) -> str:
    for msg in reversed(messages):
        if msg.get("role") == "user":
            content = msg.get("content", "")
            if isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text":
                        return part.get("text", "")
            return str(content)
    return ""


def _extract_previous_user_message(messages: List[Dict[str, Any]]) -> Optional[str]:
    """The user message before the current one (None when this is the first
    turn or nothing usable is found)."""
    seen_current = False
    for msg in reversed(messages):
        if msg.get("role") != "user":
            continue
        content = msg.get("content", "")
        if isinstance(content, list):
            text = ""
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    text += part.get("text", "")
            content = text
        if not seen_current:
            seen_current = True  # skip the message we are answering
            continue
        return str(content).strip() or None
    return None


def _looks_like_followup(query: str, prev_user: str) -> bool:
    """Deterministic continuation detection (no LLM): short messages,
    pronoun/reference markers, conjunction openers."""
    words = query.split()
    if len(words) <= 12:
        return True
    if _CONTINUATION_RE.search(query):
        return True
    # reference to previously retrieved content without own subject
    if query.rstrip().endswith(("?", "…", "...")) and len(words) <= 25 and prev_user:
        return True
    return False


def _extract_last_assistant_message(messages: List[Dict[str, Any]]) -> Optional[str]:
    """The most recent assistant reply before the current user turn (None on
    the first turn) — the conversation evidence for the requery decision."""
    for msg in reversed(messages):
        if msg.get("role") == "assistant":
            content = msg.get("content", "")
            if isinstance(content, list):
                text = ""
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text":
                        text += part.get("text", "")
                content = text
            text = str(content).strip()
            return text or None
    return None


def _requery_check(
    gateway_url: str,
    api_key: str,
    query: str,
    prior_user: Optional[str],
    prior_answer: Optional[str],
    account: Optional[str],
    timeout: int,
) -> Optional[Dict[str, Any]]:
    """POST /v1/requery — should this turn query the forum knowledge again?

    Returns the decision dict, or None on failure (fail-open: caller
    retrieves). Digests are capped client-side; the gateway caps again."""
    if not gateway_url:
        return None
    payload: Dict[str, Any] = {"query": query}
    if prior_user:
        payload["prior_user_message"] = prior_user[:1000]
    if prior_answer:
        payload["prior_answer_digest"] = prior_answer[:2000]
    if account:
        payload["account"] = account
    headers = {"X-API-Key": api_key} if api_key else {}
    try:
        r = requests.post(
            f"{gateway_url}/v1/requery", json=payload, headers=headers, timeout=timeout
        )
        r.raise_for_status()
        return r.json()
    except Exception as exc:
        logger.warning("retrieval filter: requery check failed: %s", exc)
        return None


def _fetch_patch_snapshot(bridge_url: str, max_chars: int) -> str:
    """Fetch a compact live patch snapshot from the ChopChat/vvvvibe bridge.

    GETs /api/state, /api/network (depth 2) and /api/errors — the same read
    surface the model's bridge tools expose, so this is only a bootstrap
    snapshot; the model refreshes via tools when it needs fresh state.
    Returns "" when the bridge is unreachable or reports no operators."""
    def _get(path: str):
        try:
            r = requests.get(f"{bridge_url}{path}", timeout=4)
            r.raise_for_status()
            return r.json()
        except Exception:
            return None

    state = _get("/api/state")
    net = _get("/api/network?path=/&depth=2")
    errors = _get("/api/errors?recursive=true") or []

    ops = (net or {}).get("operators") or []
    if not ops:
        return ""

    def _cap(seq, n):
        return list(seq)[:n]

    lines = ["[LIVE PATCH SNAPSHOT — may be stale; bridge tools are available "
             "for fresh reads]"]
    if isinstance(state, dict) and state.get("name"):
        lines.append(f"Project: {state.get('name')}"
                     + (f" ({state.get('fps')} fps)" if state.get("fps") else ""))
    root = (net or {}).get("path", "/")
    lines.append(f"{root}: {len(ops)} operators: "
                 + ", ".join(f"{o.get('name')} ({o.get('type')})"
                             for o in _cap(ops, 40))
                 + (f" … +{len(ops) - 40} more" if len(ops) > 40 else ""))
    conns = [f"{c.get('from')}→{c.get('to')}"
             for c in ((net or {}).get("connections") or []) if c.get("from")]
    if conns:
        lines.append("Connections: " + ", ".join(_cap(conns, 60))
                     + (f" … +{len(conns) - 60} more" if len(conns) > 60 else ""))
    errs = [e for e in errors if isinstance(e, dict) and (e.get("error") or e.get("warning"))]
    if errs:
        lines.append("Errors/warnings:")
        for e in _cap(errs, 10):
            lines.append(f"  {e.get('path', '?')}: {e.get('error') or e.get('warning')}")
        if len(errs) > 10:
            lines.append(f"  … +{len(errs) - 10} more")
    else:
        lines.append("Errors: none")
    return "\n".join(lines)[:max_chars]


def _render_network_sidecar(raw: str, budget: int) -> str:
    """Render a TD `.network.json` sidecar (same schema the RAG pipeline
    ingests from forum .tox files) with truncation that prefers structure:
    operators + connections + parameters first, code sections last."""
    import json as _json
    try:
        data = _json.loads(raw)
    except Exception:
        return raw[:budget]
    if not isinstance(data, dict) or "operators" not in data:
        return raw[:budget]
    ops = data.get("operators") or []
    conns = data.get("connections") or []
    pars = data.get("parameters") or []
    header = (f"TouchDesigner network export: {len(ops)} operators, "
              f"{len(conns)} connections")
    parts = [header]
    used = len(header) + 2

    def _add(label: str, rows: List[str]) -> None:
        nonlocal used
        if not rows:
            return
        block = f"{label}:\n" + "\n".join(rows)
        if used + len(block) > budget:
            block = block[: max(0, budget - used)] + "\n… (truncated)"
        parts.append(block)
        used += len(block) + 2

    _add("Operators", [f"{o.get('path') or o.get('name')} ({o.get('type')})"
                       for o in ops])
    _add("Connections", [f"{c.get('from')} → {c.get('to')} [{c.get('connector', 0)}]"
                         for c in conns])
    _add("Parameters", [f"{p.get('op')}.{p.get('param')} = "
                        f"{p.get('expr') or p.get('value')}" for p in pars])
    if used < budget:
        _add("Python sources", [f"{c.get('path')}:\n{c.get('content')}"
                                for c in (data.get("python_code") or [])])
    if used < budget:
        _add("GLSL sources", [f"{c.get('path')}:\n{c.get('content')}"
                              for c in (data.get("glsl_code") or [])])
    return "\n\n".join(parts)


def _read_user_files(entries: List[Dict[str, Any]], valves: "Filter.Valves") -> str:
    """Read user-attached files and render them as context blocks.

    Uses the OWUI ``__files__`` reserved arg (each entry carries
    ``file.path`` — a local path for local storage, a bucket URL on S3).
    Text files (.vl/.xml/.py/.md/…) are injected; binaries (.tox/.toe) are
    reported by name only; .network.json sidecar exports are rendered
    structure-first.  Total injected content is capped by
    ``FILE_CONTEXT_MAX_CHARS`` (shared budget across files)."""
    blocks: List[str] = []
    remaining = valves.FILE_CONTEXT_MAX_CHARS
    for entry in entries[:4]:
        if remaining <= 0:
            blocks.append("(more attached files omitted: context budget reached)")
            break
        try:
            path_str = ((entry.get("file") or {}).get("path")) or ""
            if not path_str:
                continue
            p = Path(path_str)
            if not p.exists():
                continue
            name = p.name
            meta = (entry.get("file") or {}).get("meta") or {}
            declared = meta.get("name") or name
            raw = p.read_bytes()
            if b"\x00" in raw[:4096]:
                blocks.append(f"[Attached file: {declared}] (binary file — "
                              "not readable as text; describe what you need "
                              "or attach a .network.json sidecar export)")
                continue
            text = raw.decode("utf-8", errors="replace")
            if declared.lower().endswith(".network.json"):
                text = _render_network_sidecar(text, remaining)
            else:
                text = text[:remaining]
            remaining -= len(text)
            blocks.append(f"[Attached file: {declared}]\n```\n{text}\n```")
        except Exception as exc:
            logger.warning("retrieval filter: could not read attached file: %s", exc)
    if not blocks:
        return ""
    header = (
        "The user attached the following file(s) to this message. Treat them "
        "as the material the question refers to."
    )
    return header + "\n\n" + "\n\n".join(blocks)


def _version_override(question: str) -> str:
    """A build number stated in the user's message overrides the valve
    (TD: "on 2025.19830", also legacy 099/088 builds)."""
    m = _BUILD_RE.search(question)
    if m:
        return m.group(0)
    if _BETA_RE.search(question):
        return "beta"
    if _GAMMA_RE.search(question):
        return "gamma"
    return ""


def _query_gateway(
    gateway_url: str,
    api_key: str,
    query: str,
    top_k: int,
    collection: Optional[str],
    version: Optional[str],
    timeout: int,
    account: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """POST /v1/query — returns the full response dict, or None on failure."""
    if not gateway_url:
        return None
    payload: Dict[str, Any] = {"query": query, "top_k": top_k}
    if collection:
        payload["collection"] = collection
    if version:
        payload["version"] = version
    if account:
        # Chat-user identity — lets the gateway resolve an account-level
        # reranker preference (hosted Jev opt-in). Ignored otherwise.
        payload["account"] = account
    headers = {"X-API-Key": api_key} if api_key else {}
    try:
        r = requests.post(
            f"{gateway_url}/v1/query", json=payload, headers=headers, timeout=timeout
        )
        r.raise_for_status()
        return r.json()
    except Exception as exc:
        logger.warning("retrieval filter: gateway query failed: %s", exc)
        return None


def _format_context(chunks: List[Dict[str, Any]], version: str, max_chars: int = 24000) -> str:
    """Build the injected context with a hard total-size budget: gateway
    chunks can carry up to ~16k chars each, so TOP_K chunks would otherwise
    overflow the model's context window. Chunks are truncated and later
    chunks dropped once the budget is spent."""
    parts: List[str] = []
    used = 0
    for i, c in enumerate(chunks, 1):
        source = c.get("source", "forum")
        title = c.get("thread_title") or ""
        url = c.get("source_url") or ""
        head = f"[{i}] ({source}) {title}"
        if c.get("is_official"):
            head = f"[{i}] (official docs) {title}"
        if url:
            head += f" — {url}"
        text = c.get("text", "")
        remaining = max_chars - used
        if remaining <= len(head) + 40:
            parts.append(f"[{i}] (truncated from response: context budget reached)")
            break
        if len(text) > remaining:
            text = text[:remaining]
        parts.append(f"{head}\n{text}")
        used += len(head) + len(text) + 2
    context = "\n\n".join(parts)
    header = (
        "You are a TouchDesigner expert. Answer using the knowledge-base "
        "excerpts below; cite them as [1], [2] … when used. If they do not "
        "contain the answer, say what is missing."
    )
    if version:
        header += f" The user is on platform version {version} — prefer matching content."
    return f"{header}\n\n{context}"


def _build_citation(
    contributors: List[Dict[str, Any]],
    retrieval_id: str,
    forum_base: str,
    max_show: int = 10,
) -> Optional[Dict[str, Any]]:
    """One document = one source chip with one popup (same shape the
    attribution filter v3 rendered — OWUI displays it identically)."""
    if not contributors:
        return None

    lines: List[str] = []
    total = len(contributors)
    for c in contributors[:max_show]:
        username = c.get("username", "?")
        role = c.get("role", "contributor")
        score = round(float(c.get("score", 0.0)) * 10, 1)
        source = c.get("source", "forum")
        thread_id = str(c.get("thread_id", "") or "")
        thread_title = c.get("thread_title", "") or ""

        if c.get("is_official") or str(thread_id).startswith("docs:") or source == "official_docs":
            lines.append(f"{username} ({role}): {score}pts\n  Official documentation")
        elif source == "forum" and thread_id:
            thread_num = thread_id.split(":")[-1]
            lines.append(
                f"{username} ({role}): {score}pts\n"
                f"  {forum_base}/u/{username}\n"
                f"  {thread_title}\n"
                f"  {forum_base}/t/{thread_num}"
            )
        elif source == "forum":
            lines.append(
                f"{username} ({role}): {score}pts\n  {forum_base}/u/{username}"
            )
        else:
            room = thread_title or (thread_id.split(":")[1] if ":" in str(thread_id) else "chat")
            lines.append(f"{username} ({role}): {score}pts\n  Chat · {room}")

    rest = total - max_show
    if rest > 0:
        lines.append(f"+{rest} more contributors")
    if retrieval_id:
        lines.append(f"retrieval: {retrieval_id[:8]}")

    return {
        "document": ["\n\n".join(lines)],
        "metadata": [{"source": f"Contributors ({total})", "url": forum_base}],
        "source": {"name": f"Contributors ({total})"},
    }
