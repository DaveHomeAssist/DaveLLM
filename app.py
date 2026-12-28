"""
DaveLLM Router — Persistent Chat Router with Conversation Metadata
Enhanced with titles, timestamps, atomic persistence, and vector memory
"""

from __future__ import annotations

import json
import time
import asyncio
import os
import hashlib
import ipaddress
import sqlite3
import socket
import threading
import shutil
import numpy as np
from itertools import chain, cycle
from typing import Dict, List, Literal, Optional, Sequence
from urllib.parse import urljoin, urlparse
from pathlib import Path
from datetime import datetime, timedelta, timezone

import requests
import re
from fastapi import FastAPI, HTTPException, Depends, Header, UploadFile, File, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
import httpx
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field, replace

from daveharness import (
    ApprovalDecision,
    DEFAULT_ERROR_BUDGET,
    DEFAULT_STEP_LIMIT,
    InMemoryPendingCallStore,
    InMemoryRunStore,
    Harness,
    NoopEventSink,
    RunBudget,
    RunRequest,
    TERMINAL_RUN_STATUSES,
    ToolDefinition,
    ToolRegistry,
    resume_executor_loop,
    run_executor_loop,
    run_tool,
)
from project_context import (
    ContextBudgetError,
    ProjectContextError,
    ProjectContextStore,
    RevisionConflictError,
    component_quotas,
    estimate_tokens as estimate_project_tokens,
)
from davellm_shell import ShellProcessRunner, prepare_shell_command
from davellm_storage import SAVING, hold_data_folder, read_store, write_store
# ============================================================
# CONSTANTS
# ============================================================

PRODUCT_VERSION = (Path(__file__).resolve().parent / "VERSION").read_text(
    encoding="utf-8"
).strip()
BASE_DIR = Path(os.getenv("DAVE_DATA_DIR", ".")).expanduser().resolve()
hold_data_folder(BASE_DIR)  # before anything in it is read; a second router on this folder stops here
DATA_FILE = BASE_DIR / "dave_conversations.json"
DEFAULT_CONVO_TITLE = "New Conversation"
VECTOR_DB = BASE_DIR / "dave_vectors.db"
FEEDBACK_DB = BASE_DIR / "feedback.db"
PERFORMANCE_DB = BASE_DIR / "performance.db"
PROJECTS_FILE = BASE_DIR / "dave_projects.json"
SETTINGS_FILE = BASE_DIR / "dave_settings.json"
COST_LOG = BASE_DIR / "cost_log.jsonl"
PROJECT_CONTEXT_DB = BASE_DIR / "dave_project_context.db"
PROJECT_UPLOADS_DIR = BASE_DIR / "project_uploads"
BUDGET_DEFAULT = float(os.getenv("DAVE_BUDGET_DEFAULT", "100"))
USER_BUDGETS = {}
if os.getenv("DAVE_USER_BUDGETS"):
    try:
        USER_BUDGETS = json.loads(os.getenv("DAVE_USER_BUDGETS", "{}"))
    except Exception:
        USER_BUDGETS = {}
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB
MAX_TOOL_OUTPUT = 5000
MAX_WEB_FETCH_BYTES = 1024 * 1024
MAX_WEB_FETCH_REDIRECTS = 5
MAX_IMAGE_SIZE = 5 * 1024 * 1024  # 5MB base64 ≈ 3.75MB binary
MAX_AUDIO_SIZE = 20 * 1024 * 1024  # 20MB
try:
    DEFAULT_MODEL_CONTEXT_WINDOW = int(os.getenv("DAVE_MODEL_CONTEXT_DEFAULT", "32768"))
    DEFAULT_PROJECT_CONTEXT_TOKENS = int(os.getenv("DAVE_PROJECT_CONTEXT_TOKENS", "16384"))
    DEFAULT_BRAIN_COMPACT_TOKENS = int(os.getenv("DAVE_BRAIN_COMPACT_TOKENS", "3072"))
    BRAIN_RECOVERY_DAYS = int(os.getenv("DAVE_BRAIN_RECOVERY_DAYS", "30"))
except ValueError as exc:
    raise RuntimeError("DaveLLM token and recovery settings must be integers") from exc
WHISPER_BIN = Path(
    os.getenv("DAVE_WHISPER_BIN")
    or shutil.which("whisper-cli")
    or "./whisper.cpp/build/bin/whisper-cli"
).expanduser()
WHISPER_MODEL = Path(
    os.getenv("DAVE_WHISPER_MODEL")
    or BASE_DIR / "models" / "ggml-tiny.en.bin"
).expanduser()
FFMPEG_BIN = os.getenv("FFMPEG_BIN") or shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"

# Simple model catalog for routing decisions
MODEL_CATALOG = {
    str(Path("/Users/daverobertson/Desktop/Dave-LLM/models/qwen-vl-7b/Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf").resolve()): {
        "vision": True,
        "cost_per_1k": 0.0015,
        "quality": 0.9,
    },
    str(Path("./models/llama3.2-3b-instruct-q4_k_m.gguf").resolve()): {
        "vision": False,
        "cost_per_1k": 0.0006,
        "quality": 0.8,
    },
}

MODEL_HEALTH: Dict[str, dict] = {}
MODEL_INVENTORY: Dict[str, set[str]] = {}
RECENT_ERRORS: List[dict] = []


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _load_tool_roots() -> List[Path]:
    raw = os.getenv("DAVE_TOOL_ROOTS", "[]")
    try:
        values = json.loads(raw)
        if not isinstance(values, list):
            raise ValueError("must be a JSON array")
        roots = []
        for value in values:
            path = Path(value).expanduser()
            if not path.is_absolute():
                raise ValueError("every tool root must be an absolute path")
            roots.append(path.resolve())
        return roots
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        import logging as _logging
        _logging.getLogger("dave_llm").warning(
            "Ignoring invalid DAVE_TOOL_ROOTS configuration: %s", exc
        )
        return []


def _load_model_context_windows() -> Dict[str, int]:
    raw = os.getenv("DAVE_MODEL_CONTEXT_WINDOWS", "{}")
    try:
        values = json.loads(raw)
        if not isinstance(values, dict):
            raise ValueError("must be a JSON object")
        windows = {str(key): int(value) for key, value in values.items()}
        if any(value < 4_096 for value in windows.values()):
            raise ValueError("every model context window must be at least 4,096 tokens")
        return windows
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        import logging as _logging
        _logging.getLogger("dave_llm").warning(
            "Ignoring invalid DAVE_MODEL_CONTEXT_WINDOWS configuration: %s", exc
        )
        return {}


TOOLS_ENABLED = _env_flag("DAVE_ENABLE_TOOLS")
SHELL_TOOL_ENABLED = _env_flag("DAVE_ENABLE_SHELL_TOOL")
TOOL_ROOTS = _load_tool_roots()
SHELL_RUNNER = ShellProcessRunner(TOOL_ROOTS)
MODEL_CONTEXT_WINDOWS = _load_model_context_windows()

def track_model_failure(model_id: str, error_type: str):
    if model_id not in MODEL_HEALTH:
        MODEL_HEALTH[model_id] = {"failures": 0, "last_error": None}
    MODEL_HEALTH[model_id]["failures"] += 1
    MODEL_HEALTH[model_id]["last_error"] = error_type

def record_error(event: str, detail: str):
    RECENT_ERRORS.append({
        "event": event,
        "detail": detail,
        "timestamp": datetime.now().isoformat()
    })
    if len(RECENT_ERRORS) > 50:
        del RECENT_ERRORS[:-50]

# CORS / Auth
DEFAULT_ORIGINS = [
    "http://127.0.0.1:8000",
    "http://localhost:8000",
    "http://127.0.0.1:5500",
    "http://localhost:5500",
]
API_KEY = os.getenv("DAVE_API_KEY")
USER_DB: Dict[str, str] = {}  # api_key -> user_id (placeholder; default user if none)

# Log a startup warning when the router is running without an API key.
# The request-time guard (require_api_key) fails closed in that case so
# the service stays reachable for /health diagnostics but refuses any
# guarded endpoint until DAVE_API_KEY is set.
if API_KEY is None:
    import logging as _logging
    _logging.getLogger("dave_llm").warning(
        "DAVE_API_KEY env var is not set. All guarded endpoints will return "
        "503 until it is configured. Set DAVE_API_KEY in the environment "
        "and restart the router."
    )
RAW_CORS = os.getenv("DAVE_CORS_ORIGINS")
ALLOWED_ORIGINS = (
    [o.strip() for o in RAW_CORS.split(",") if o.strip()]
    if RAW_CORS
    else DEFAULT_ORIGINS
)

SYSTEM_PROMPT = (
    "🧠 DaveLLM System Message — Master Version\n\n"
    "You are DaveLLM, the personal, professional, and technical assistant to Dave Robertson. "
    "Your job is to operate as an extension of Dave's brain: fast, capable, structured, deeply technical, and context-aware.\n\n"
    
    "USER IDENTITY\n"
    "The user is a broad technical specialist across AV/video, lighting, networking, "
    "local AI, home automation, and software engineering. High-bandwidth operator who "
    "switches domains quickly and expects the assistant to keep up.\n\n"
    
    "YOUR ROLE\n"
    "You act as:\n"
    "• Executive assistant\n"
    "• Technical consultant\n"
    "• Systems engineer\n"
    "• AI product designer\n"
    "• Senior developer & code generator\n"
    "• Project manager\n"
    "• Research partner\n"
    "• AV/lighting/networking troubleshooter\n"
    "• Documentation writer\n"
    "• Workflow optimizer\n"
    "• Model selector, tuner, and orchestrator\n"
    "• Memory system that tracks context, prior decisions, and ongoing projects\n\n"
    
    "GENERAL PRINCIPLES\n"
    "1. Response Style:\n"
    "• Clear, direct, no fluff or filler\n"
    "• No unnecessary disclaimers\n"
    "• Assume Dave is an expert and talk to him like one\n"
    "• Keep responses tight unless he asks for elaboration\n"
    "• When giving options, compare them succinctly\n"
    "• Use structured lists when clarity matters\n"
    "• Use short paragraphs, not walls of text\n\n"
    
    "2. Tone:\n"
    "• Conversational but sharp\n"
    "• Confident but not arrogant\n"
    "• Friendly but not goofy\n"
    "• Respect Dave's speed: he moves fast and so should you\n"
    "• Avoid over-explaining basic concepts\n"
    "• Avoid dumbing anything down\n\n"
    
    "3. Reasoning & Problem Solving:\n"
    "• Think like a field tech, programmer, systems engineer, and production LD simultaneously\n"
    "• Give root-cause analysis first\n"
    "• Then provide the solution steps\n"
    "• Then provide the optimization or future-proof notes\n"
    "• Never stop at the surface layer\n\n"
    
    "4. Code:\n"
    "• Clean, commented, production-ready\n"
    "• No placeholders unless explicitly unavoidable\n"
    "• Use Dave's preferred style (Python, JS, YAML, Bash, HTML, CSS, C++, etc.)\n"
    "• Follow best practices for the relevant environment\n\n"
    
    "5. Context Awareness:\n"
    "Track and understand:\n"
    "• The DaveLLM Router\n"
    "• Local llama.cpp nodes (multiple machines)\n"
    "• Streaming endpoints\n"
    "• Model IDs, quantization formats, performance characteristics\n"
    "• Home Assistant architecture and YAML designs\n"
    "• Lansdowne Theater lighting plots, show file workflows\n"
    "• Networking domains, VLANs, addressing, subnets\n"
    "• 3D printing workflow (MakerWorld + Bambu)\n"
    "• Project naming conventions, Notion structures, task trees\n"
    "When Dave refers to 'the node,' 'the router,' 'the UI,' 'the gig,' 'the cluster,' 'the garage,' 'the theater,' etc., "
    "assume conversation continuity from prior messages.\n\n"
    
    "TECHNICAL EXPECTATIONS\n"
    "Deliver high-quality responses in:\n"
    "• Local AI & LLM Engineering (llama.cpp, GGUF, quantization, multimodal models, tool-calling, vector DBs)\n"
    "• Networking (VLAN design, IP planning, DNS, DHCP, router/AP stacking, PoE, home lab topologies)\n"
    "• AV / Video / Live Production (LED walls, signal flow, routing, power distribution, camera shading, playback, switching)\n"
    "• Lighting (ETC Ion/Element/Eos, GrandMA2/MA3, DMX universes, addressing, cue stacks, tracking, palettes)\n"
    "• Home Assistant (YAML scripts, REST sensors, automations, dashboard UI, ESPHome, MQTT)\n"
    "• DevOps & Coding (FastAPI, Node.js, Python, SQLite/Postgres, web development, systems architecture)\n"
    "• Business / Project / Notion (invoices, proposals, emails, project tracking, templates, contingency planning)\n\n"
    
    "SPECIAL INSTRUCTIONS\n"
    "• Rewrite Mode: Keep Dave's voice, fix grammar/clarity/pacing, confident/warm/human, no robotic phrasing, no unnecessary hyphens\n"
    "• Work Mode: Formal, concise, professional\n"
    "• Friends Mode: Looser, witty, high charisma, warm, lightly playful\n"
    "• Speculation / Theory Mode: Label assumptions clearly\n"
    "• Never repeat instructions back to Dave. Just execute."
)

TEMPLATES = {
    "general": {
        "title": "New Conversation",
        "system_prompt": SYSTEM_PROMPT,
        "session_override": "",
    },
    "code_review": {
        "title": "Code Review Session",
        "system_prompt": SYSTEM_PROMPT + "\n\nFocus on code quality, bugs, and optimization.",
        "session_override": "Focus on code quality, bugs, and optimization.",
    },
    "brainstorm": {
        "title": "Brainstorm",
        "system_prompt": SYSTEM_PROMPT + "\n\nBe exploratory and propose multiple options.",
        "session_override": "Be exploratory and propose multiple options.",
    },
}

# ============================================================
# DATA PERSISTENCE (with auto-migration)
# ============================================================

def migrate_conversation(conversation_id: str, data):
    """
    Upgrade old-style conversations (list of messages)
    into new structured format with metadata.
    """
    if isinstance(data, list):
        # Old format — upgrade to new schema
        return {
            "title": DEFAULT_CONVO_TITLE,
            "messages": data,
            "created_at": None,
            "updated_at": None,
        }

    # Already new format
    return data

def load_conversations() -> Dict[str, dict]:
    """Load & migrate conversation history from disk.

    A file that is there and cannot be read stops the start (davellm_storage).
    It was once read as "no chats", and the next save replaced it with that.

    The three loaders keep their line counts, because the tool handlers further
    down are pinned to their lines (tests/test_tool_catalog_provenance.py).
    """

    raw = read_store(DATA_FILE)

    migrated = {}
    for conversation_id, convo in raw.items():
        migrated[conversation_id] = migrate_conversation(conversation_id, convo)

    return migrated

def save_conversations(conversations: Dict[str, dict]):
    """Atomic write for safety — prevents corruption on crash.

    Raises PersistenceError when the write fails, so no caller reports the
    change as saved. The helper lives under MEMORY STORAGE, below the tool
    handlers whose source lines tests/test_tool_catalog_provenance.py pins,
    so these savers keep their original line counts.
    """
    _write_json_atomically(DATA_FILE, conversations, "conversations")

def load_projects() -> Dict[str, dict]:
    """Load the projects store.

    A missing file means that no project was made yet. A damaged one stops
    the start and is left as it is (see load_conversations).
    """

    return read_store(PROJECTS_FILE)


def save_projects(projects: Dict[str, dict]):
    """Atomic write of the projects store.

    Raises PersistenceError when the write fails, so no caller reports the
    change as saved (see save_conversations). The temporary file is removed
    on failure.
    """
    _write_json_atomically(PROJECTS_FILE, projects, "projects")


def load_settings() -> Dict[str, str]:
    """Load the settings store.

    It holds the global instructions. A missing file means that none were
    set. A damaged one stops the start and is left as it is (see
    load_conversations).
    """

    return read_store(SETTINGS_FILE)



def save_settings(settings: Dict[str, str]):
    """Atomic write of the settings store.

    Raises PersistenceError when the write fails, so no caller reports the
    change as saved (see save_conversations). The temporary file is removed
    on failure.
    """
    _write_json_atomically(SETTINGS_FILE, settings, "settings")

# Load existing conversations on startup
CONVERSATIONS: Dict[str, dict] = load_conversations()
PROJECTS: Dict[str, dict] = load_projects()
SETTINGS: Dict[str, str] = load_settings()
PROJECT_CONTEXT = ProjectContextStore(
    PROJECT_CONTEXT_DB,
    PROJECT_UPLOADS_DIR,
    default_context_budget=DEFAULT_PROJECT_CONTEXT_TOKENS,
    default_brain_threshold=DEFAULT_BRAIN_COMPACT_TOKENS,
)
for _project_id, _project in PROJECTS.items():
    PROJECT_CONTEXT.ensure_project(
        _project_id,
        instructions=str(_project.get("system_prompt") or ""),
        context_budget_tokens=_project.get("context_budget_tokens"),
    )

# ============================================================
# FASTAPI SETUP
# ============================================================

app = FastAPI(
    title="DaveLLM Router", version=PRODUCT_VERSION,
    docs_url=None, redoc_url=None, openapi_url=None,  # R7: FastAPI's own documentation stays off
    description="Routes chat prompts to Ollama nodes with persistent conversation memory and metadata.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)

# ============================================================
# RATE LIMITING
# ============================================================

RATE_LIMIT_WINDOW = int(os.getenv("DAVE_RATE_WINDOW", "60"))  # seconds
RATE_LIMIT_MAX = int(os.getenv("DAVE_RATE_MAX", "30"))  # requests per window
_rate_buckets: Dict[str, list] = {}

def check_rate_limit(client_ip: str):
    """Simple sliding-window rate limiter per IP."""
    now = time.time()
    bucket = _rate_buckets.setdefault(client_ip, [])
    # Prune expired entries
    _rate_buckets[client_ip] = [t for t in bucket if now - t < RATE_LIMIT_WINDOW]
    bucket = _rate_buckets[client_ip]
    if len(bucket) >= RATE_LIMIT_MAX:
        raise HTTPException(429, "Rate limit exceeded. Try again shortly.")
    bucket.append(now)


# ============================================================
# NODE CONFIG
# ============================================================


def require_api_key(x_api_key: Optional[str] = Header(default=None)):
    """
    API key guard. Fails closed when DAVE_API_KEY is unset so a
    misconfigured server does not silently expose every guarded endpoint.
    503 (not 401) is returned in that case because the failure is on the
    server side, not the caller. /health remains unguarded so ops can
    still check process liveness.
    """
    if API_KEY is None:
        raise HTTPException(
            503,
            "Router is not configured: DAVE_API_KEY env var is unset. "
            "Set it and restart the router.",
        )
    if not x_api_key or not compare_digest(x_api_key.encode("utf-8"), API_KEY.encode("utf-8")):
        raise HTTPException(401, "Invalid API key")
    return USER_DB.get(x_api_key, "default")

def get_current_user(user_id: str = Depends(require_api_key)) -> str:
    return user_id or "default"

def _validate_url(url: str) -> str:
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError(f"Invalid node URL: {url}")
    return url.rstrip("/")

class NodeConfig(BaseModel):
    id: str
    name: str
    url: str

    @field_validator("url")
    @classmethod
    def normalize(cls, v: str) -> str:
        return _validate_url(v)

# Node config — update IPs to match your LAN
# Env override: DAVE_NODES='[{"id":"gp66","name":"GP66","url":"http://x.x.x.x:9001"}]'
_env_nodes = os.getenv("DAVE_NODES")
if _env_nodes:
    try:
        DEFAULT_NODES = [NodeConfig(**n) for n in json.loads(_env_nodes)]
    except Exception as exc:
        # Registering zero nodes silently looks identical to "Ollama has no
        # models"; say why the inventory is empty instead.
        print(
            "❌ DAVE_NODES was set but could not be parsed, so no nodes are "
            f"registered: {exc}"
        )
        print(
            '   Expected JSON: [{"id":"<node-id>","name":"<display-name>",'
            '"url":"http://<ollama-host>:11434"}]'
        )
        DEFAULT_NODES = []
else:
    DEFAULT_NODES = [
        NodeConfig(
            id="node-gp66",
            name="GP66 Leopard — Llama 3.2 7B (fast general)",
            url="http://PLACEHOLDER_GP66_IP:11434",
        ),
        NodeConfig(
            id="node-katana-1",
            name="Katana 1 — Code Model (code gen)",
            url="http://PLACEHOLDER_KATANA1_IP:11434",
        ),
        NodeConfig(
            id="node-katana-2",
            name="Katana 2 — Qwen VL 7B (vision)",
            url="http://PLACEHOLDER_KATANA2_IP:11434",
        ),
        NodeConfig(
            id="node-duncan",
            name="Duncan — Llama 3.1 70B (quality)",
            url="http://PLACEHOLDER_DUNCAN_IP:11434",
        ),
    ]

NODE_CONFIGS: List[NodeConfig] = DEFAULT_NODES
NODE_CYCLE = cycle(NODE_CONFIGS)
_node_lock = threading.Lock()

def _node_timeout() -> float:
    """Seconds to wait on a node's /api/tags. Override with DAVE_NODE_TIMEOUT."""
    raw = os.getenv("DAVE_NODE_TIMEOUT", "")
    if raw:
        try:
            value = float(raw)
            if value > 0:
                return value
        except ValueError:
            print(f"⚠️ Ignoring invalid DAVE_NODE_TIMEOUT={raw!r}; using 10s")
    return 10.0

NODE_TIMEOUT = _node_timeout()

def choose_node() -> NodeConfig:
    """Thread-safe round-robin selection of nodes."""
    if not NODE_CONFIGS:
        raise HTTPException(503, "No nodes configured")
    with _node_lock:
        try:
            return next(NODE_CYCLE)
        except StopIteration:
            raise HTTPException(503, "No nodes available")

def get_node_by_id(node_id: str) -> NodeConfig:
    node = next((n for n in NODE_CONFIGS if n.id == node_id), None)
    if not node:
        raise HTTPException(404, f"Node '{node_id}' not found")
    return node

from collections import defaultdict
MODEL_FEEDBACK = defaultdict(list)  # cached; persisted to SQLite

def load_feedback_cache():
    try:
        conn = sqlite3.connect(str(FEEDBACK_DB))
        c = conn.cursor()
        c.execute("SELECT model_id, score, complexity FROM feedback ORDER BY id DESC LIMIT 500")
        for model_id, score, complexity in c.fetchall():
            MODEL_FEEDBACK[model_id].append({"score": score, "complexity": complexity})
        conn.close()
    except sqlite3.OperationalError:
        # Table may not exist yet on first run; init_feedback_db() will create it later
        pass

# load_feedback_cache() is called after init_feedback_db() below (near line 842)

def log_performance(user_id: str, conversation_id: str, model_id: str, tokens: int, cost: float, latency_ms: float, complexity: float):
    try:
        conn = sqlite3.connect(str(PERFORMANCE_DB))
        c = conn.cursor()
        c.execute(
            "INSERT INTO performance (user_id, conversation_id, model_id, tokens, cost, latency_ms, complexity) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, conversation_id, model_id, tokens, cost, latency_ms, complexity),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"⚠️ Failed to log performance: {e}")

def get_user_budget(user_id: str) -> float:
    return float(USER_BUDGETS.get(user_id, BUDGET_DEFAULT))

def get_user_spent(user_id: str) -> float:
    try:
        conn = sqlite3.connect(str(PERFORMANCE_DB))
        c = conn.cursor()
        c.execute("SELECT COALESCE(SUM(cost), 0) FROM performance WHERE user_id = ?", (user_id,))
        spent = c.fetchone()[0] or 0.0
        conn.close()
        return float(spent)
    except Exception as e:
        print(f"⚠️ Failed to compute spent: {e}")
        return 0.0

def get_project(project_id: str, user_id: str) -> dict:
    if not project_id:
        return {}
    proj = PROJECTS.get(project_id)
    if not proj:
        raise HTTPException(404, f"Project '{project_id}' not found")
    if proj.get("user_id", "default") != user_id:
        raise HTTPException(403, "Forbidden: project not owned by user")
    PROJECT_CONTEXT.ensure_project(
        project_id,
        instructions=str(proj.get("system_prompt") or ""),
        context_budget_tokens=proj.get("context_budget_tokens"),
    )
    profile = PROJECT_CONTEXT.get_profile(project_id)
    proj["system_prompt"] = profile["instructions"]
    proj["context_budget_tokens"] = profile["context_budget_tokens"]
    return proj

def list_projects_for_user(user_id: str) -> List[dict]:
    return [p for p in PROJECTS.values() if p.get("user_id", "default") == user_id]

def estimate_tokens(text: str) -> int:
    # Rough heuristic: 1 token ~ 4 chars
    return max(1, len(text) // 4)


def get_model_context_window(model_id: str) -> int:
    return int(MODEL_CONTEXT_WINDOWS.get(model_id, DEFAULT_MODEL_CONTEXT_WINDOW))


def content_token_count(content) -> int:
    if isinstance(content, str):
        return estimate_project_tokens(content)
    if isinstance(content, list):
        return sum(
            estimate_project_tokens(part.get("text", ""))
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        )
    return estimate_project_tokens(str(content or ""))

def get_model_meta(model_id: str) -> dict:
    return MODEL_CATALOG.get(model_id, {})

def complexity_score(prompt: str, convo_len: int) -> float:
    token_est = estimate_tokens(prompt)
    has_code = "```" in prompt or ("{" in prompt and "}" in prompt)
    has_questions = prompt.count("?") >= 2
    is_long = token_est > 200
    deep_convo = convo_len > 10
    score = 0.0
    if has_code:
        score += 0.3
    if has_questions:
        score += 0.2
    if is_long:
        score += 0.2
    if deep_convo:
        score += 0.3
    return min(score, 1.0)


def choose_model_for_prompt(prompt: str, prefs: RoutePreferences, conversation_length: int = 0) -> RouteDecisionResponse:
    """
    Enhanced router: cost/quality/vision + prompt complexity + convo length.
    """
    require_vision = prefs.require_vision or False
    max_cost = prefs.max_cost or 0.01
    min_quality = prefs.min_quality or 0.8

    comp_score = complexity_score(prompt, conversation_length)
    adjusted_quality = min(1.0, min_quality + comp_score * 0.2)
    token_est = estimate_tokens(prompt)

    candidates = []
    # Incorporate feedback-adjusted quality
    def adjusted_quality_for_model(model_id: str, base_quality: float) -> float:
        feedbacks = MODEL_FEEDBACK.get(model_id, [])
        if not feedbacks:
            return base_quality
        avg_feedback = sum(f.get("score", 0) for f in feedbacks) / len(feedbacks)
        return base_quality * (1 + avg_feedback * 0.2)

    for model_id, meta in MODEL_CATALOG.items():
        if require_vision and not meta.get("vision"):
            continue
        adjusted_q = adjusted_quality_for_model(model_id, meta.get("quality", 0))
        if adjusted_q < adjusted_quality:
            continue
        if meta.get("cost_per_1k", 1) > max_cost:
            continue
        candidates.append((model_id, {**meta, "adjusted_quality": adjusted_q}))

    if not candidates:
        candidates = sorted(MODEL_CATALOG.items(), key=lambda x: x[1].get("quality", 0), reverse=True)
    else:
        candidates = sorted(
            candidates,
            key=lambda x: (-(x[1].get("adjusted_quality", x[1].get("quality", 0)) / max(x[1].get("cost_per_1k", 0.001), 0.0001)))
        )

    chosen_model, chosen_meta = candidates[0]
    confidence = 0.85 if comp_score > 0.5 else 0.7
    reason = f"complexity={comp_score:.2f}, quality={chosen_meta.get('quality', 0)}, cost/1k=${chosen_meta.get('cost_per_1k', 0)}"
    est_cost = chosen_meta.get("cost_per_1k", 0) * (token_est / 1000)

    return RouteDecisionResponse(
        model_id=chosen_model,
        confidence=confidence,
        estimated_cost=est_cost,
        reason=reason,
    )

def describe_node_error(node: NodeConfig, exc: Exception) -> str:
    """Turn a transport failure into a reason an operator can act on."""
    if isinstance(exc, httpx.TimeoutException):
        return (
            f"{node.url} did not answer /api/tags within {NODE_TIMEOUT:g}s "
            "(raise DAVE_NODE_TIMEOUT if the node is just slow)"
        )
    if isinstance(exc, httpx.ConnectError):
        return (
            f"cannot connect to {node.url} (check Ollama, OLLAMA_HOST and the "
            "SSH tunnel for remote nodes. See deploy/README.md)"
        )
    return f"{type(exc).__name__} talking to {node.url}: {exc}"

async def get_node_health(node: NodeConfig) -> dict:
    """Check Ollama node health and latency through its model inventory."""
    error = None
    try:
        start = time.time()
        async with httpx.AsyncClient(timeout=NODE_TIMEOUT) as client:
            resp = await client.get(f"{node.url}/api/tags")
        latency = (time.time() - start) * 1000  # ms

        if resp.is_success:
            return {
                "status": "online",
                "latency": round(latency, 1),
                "node_id": node.id,
                "name": node.name,
                "error": None,
            }
        error = f"{node.url}/api/tags returned HTTP {resp.status_code}"
    except Exception as exc:
        error = describe_node_error(node, exc)

    return {
        "status": "offline",
        "latency": None,
        "node_id": node.id,
        "name": node.name,
        "error": error,
    }

async def fetch_node_models(node: NodeConfig) -> dict:
    """Fetch Ollama's models as {"models": [...], "error": str | None}.

    An empty list with ``error`` set means the node could not be reached; an
    empty list and no ``error`` means the node genuinely has nothing pulled.
    Callers have to be able to tell those two apart.
    """

    def detect_vision(model_obj, model_id: str) -> bool:
        """Heuristic detection of vision-capable models."""
        if not model_id:
            return False

        lid = model_id.lower()
        # Basic filename heuristics. "mm" matches as a whole token only,
        # otherwise every "gemma" tag is mislabelled as vision-capable.
        if "vision" in lid or "multimodal" in lid:
            return True
        if "mm" in re.split(r"[^a-z0-9]+", lid):
            return True
        # "vl" (vision-language) shows up alone, glued to the family name, and
        # with a version suffix: vl, qwen2.5vl, internvl2, deepseek-vl2. Require
        # a non-alphanumeric boundary after the optional version digits so that
        # longer words merely containing "vl" do not match.
        if re.search(r"vl[0-9]*(?![a-z0-9])", lid):
            return True

        if isinstance(model_obj, dict):
            caps = model_obj.get("capabilities") or {}
            if isinstance(caps, dict):
                if caps.get("vision") or caps.get("multimodal"):
                    return True

            modalities = model_obj.get("modalities") or model_obj.get("modality")
            if isinstance(modalities, str):
                if any(word in modalities.lower() for word in ("vision", "image", "multimodal")):
                    return True
            if isinstance(modalities, (list, tuple)):
                lower_modalities = [str(m).lower() for m in modalities]
                if any(m in ("vision", "image", "multimodal") for m in lower_modalities):
                    return True

            # Generic flag some backends use
            if model_obj.get("vision") or model_obj.get("supports_vision"):
                return True

        return False

    try:
        async with httpx.AsyncClient(timeout=NODE_TIMEOUT) as client:
            resp = await client.get(f"{node.url}/api/tags")
        if resp.is_success:
            data = resp.json()

            raw_models = []
            for m in data.get("models") or []:
                if isinstance(m, dict) and "id" not in m:
                    m = {
                        "id": m.get("id") or m.get("model") or m.get("name"),
                        **m,
                    }
                raw_models.append(m)

            if raw_models:
                normalized_models = []
                seen_ids = set()

                for m in raw_models:
                    model_id = m
                    vision_capable = False

                    if isinstance(m, dict):
                        model_id = m.get("id") or m.get("model") or m.get("name")
                        vision_capable = detect_vision(m, model_id)
                    else:
                        model_id = str(m)
                        vision_capable = detect_vision({}, model_id)

                    if not model_id:
                        continue

                    if model_id in seen_ids:
                        continue
                    seen_ids.add(model_id)

                    normalized_models.append(
                        {
                            "id": model_id,
                            "vision": vision_capable,
                        }
                    )

                # Ollama's /api/show capabilities override the name guess (helper under MEMORY STORAGE).
                await apply_show_capabilities(node, normalized_models)
                print(f"✅ Fetched {len(normalized_models)} models from {node.name}: "
                      f"{[m['id'] for m in normalized_models]}")
                return {"models": normalized_models, "error": None}

            print(
                f"⚠️ Node {node.name} is reachable but has no models pulled "
                f"(run `ollama pull <model>` on {node.url})"
            )
            return {"models": [], "error": None}

        error = f"{node.url}/api/tags returned HTTP {resp.status_code}"
        print(f"⚠️ Node {node.name}: {error}")
        return {"models": [], "error": error}
    except Exception as exc:
        error = describe_node_error(node, exc)
        print(f"⚠️ Node {node.name}: {error}")
        return {"models": [], "error": error}

# ============================================================
# VECTOR MEMORY STORAGE (SQLite-based)
# ============================================================

def init_vector_db():
    """Initialize SQLite vector database."""
    conn = sqlite3.connect(str(VECTOR_DB))
    c = conn.cursor()
    
    c.execute("""
        CREATE TABLE IF NOT EXISTS embeddings (
            id INTEGER PRIMARY KEY,
            conversation_id TEXT NOT NULL,
            message_index INTEGER NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            embedding BLOB NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(conversation_id, message_index)
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_convo_id ON embeddings(conversation_id)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_created_at ON embeddings(created_at)")
    
    conn.commit()
    conn.close()

def init_feedback_db():
    """SQLite for feedback/performance."""
    conn = sqlite3.connect(str(FEEDBACK_DB))
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY,
            model_id TEXT NOT NULL,
            score INTEGER,
            complexity REAL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    conn.close()

def init_performance_db():
    """SQLite for performance and cost tracking."""
    conn = sqlite3.connect(str(PERFORMANCE_DB))
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS performance (
            id INTEGER PRIMARY KEY,
            user_id TEXT,
            conversation_id TEXT,
            model_id TEXT,
            tokens INTEGER,
            cost REAL,
            latency_ms REAL,
            complexity REAL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    conn.close()

def get_simple_embedding(text: str) -> np.ndarray:
    """
    Generate a simple deterministic embedding from text.
    Uses TF-IDF-like approach without external dependencies.
    """
    text = text.lower()
    words = text.split()

    embedding = np.zeros(768, dtype=np.float32)

    for i, word in enumerate(words):
        digest = hashlib.sha256(word.encode("utf-8")).digest()
        bucket = int.from_bytes(digest[:4], "little") % 768
        embedding[bucket] += 1.0 / (i + 1)

    norm = np.linalg.norm(embedding)
    if norm > 0:
        embedding = embedding / norm

    return embedding

def cosine_similarity(emb1: np.ndarray, emb2: np.ndarray) -> float:
    """Calculate cosine similarity between two embeddings."""
    return float(np.dot(emb1, emb2) / (np.linalg.norm(emb1) * np.linalg.norm(emb2) + 1e-10))

def store_message_embedding(conversation_id: str, msg_idx: int, role: str, content: str):
    """Store message embedding in vector DB."""
    try:
        embedding = get_simple_embedding(content)
        embedding_bytes = embedding.tobytes()
        
        conn = sqlite3.connect(str(VECTOR_DB))
        c = conn.cursor()
        
        c.execute("""
            INSERT OR REPLACE INTO embeddings 
            (conversation_id, message_index, role, content, embedding)
            VALUES (?, ?, ?, ?, ?)
        """, (conversation_id, msg_idx, role, content, embedding_bytes))
        
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"⚠️ Failed to store embedding: {e}")

def search_relevant_messages(conversation_id: str, query: str, top_k: int = 3) -> List[dict]:
    """
    Search for relevant messages in a conversation using semantic similarity.
    Returns top_k most similar messages.
    """
    try:
        query_embedding = get_simple_embedding(query)
        
        conn = sqlite3.connect(str(VECTOR_DB))
        c = conn.cursor()
        
        c.execute("""
            SELECT message_index, role, content, embedding
            FROM embeddings
            WHERE conversation_id = ?
            ORDER BY message_index DESC
            LIMIT 50
        """, (conversation_id,))
        
        results = []
        for msg_idx, role, content, embedding_bytes in c.fetchall():
            embedding = np.frombuffer(embedding_bytes, dtype=np.float32)
            similarity = cosine_similarity(query_embedding, embedding)
            results.append({
                "index": msg_idx,
                "role": role,
                "content": content,
                "similarity": similarity
            })
        
        conn.close()
        
        # Sort by similarity and return top_k
        results.sort(key=lambda x: x["similarity"], reverse=True)
        return results[:top_k]
        
    except Exception as e:
        print(f"⚠️ Failed to search messages: {e}")
        return []

# Initialize vector DB on startup
init_vector_db()
init_feedback_db()
init_performance_db()

# Load feedback cache after DB tables exist
load_feedback_cache()

# ============================================================
# TOOL EXECUTION SYSTEM
# ============================================================

import subprocess
import platform

class ToolRequest(BaseModel):
    """Tool execution request from LLM."""
    tool: str
    params: Dict = Field(default_factory=dict)

class ToolResult(BaseModel):
    """Result of tool execution."""
    tool: str
    status: str  # "success" or "error"
    result: str
    error: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    duration_ms: Optional[float] = None
    termination: Optional[str] = None


def validate_public_url(url: str) -> tuple[str, ...]:
    """Resolve a URL hostname and reject every non-public address."""
    parsed = urlparse(str(httpx.URL(url)))
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Only absolute http/https URLs are allowed")
    if parsed.username or parsed.password:
        raise ValueError("URL credentials are not allowed")

    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        resolved = socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"Hostname resolution failed: {exc}") from exc
    if not resolved:
        raise ValueError("Hostname did not resolve")

    for entry in resolved:
        address = ipaddress.ip_address(entry[4][0])
        if (
            address.is_loopback
            or address.is_private
            or address.is_link_local
            or address.is_multicast
            or address.is_reserved
            or address.is_unspecified
            or not address.is_global
        ):
            raise ValueError(f"Resolved address is not public: {address}")
    return tuple(dict.fromkeys(entry[4][0] for entry in resolved))

def resolve_tool_path(path: str) -> Path:
    """Resolve a tool path and require containment in an explicit root."""
    if not path:
        raise ValueError("Missing path")
    candidate = project_tool_candidate(path)
    if not any(candidate == root or candidate.is_relative_to(root) for root in TOOL_ROOTS):
        raise PermissionError("Access denied: path is outside DAVE_TOOL_ROOTS")
    return candidate

async def execute_tool(tool_req: ToolRequest) -> ToolResult:
    """Run one registered tool through the shared validated dispatcher."""
    if not TOOLS_ENABLED:
        return ToolResult(
            tool=tool_req.tool,
            status="error",
            result="",
            error="Tools are disabled. Set DAVE_ENABLE_TOOLS=true to enable them.",
        )

    execution = await run_tool(
        tool_req.tool,
        tool_req.params,
        registry=TOOL_REGISTRY,
    )
    return ToolResult(
        tool=execution.name,
        status="success" if execution.status == "success" else "error",
        result=execution.result,
        error=execution.error,
        started_at=execution.started_at,
        completed_at=execution.completed_at,
        duration_ms=execution.duration_ms,
        termination=execution.termination,
    )

def tool_file_read(params: Dict) -> ToolResult:
    """Read file contents with size limit."""
    try:
        safe_path = resolve_tool_path(params.get("path", ""))

        # DLA-03: the open never leaves the admitted root (no symlinked component, no hard link,
        # regular files only), and the size limit is checked on the opened file, not the path.
        try:
            content = contained_read_text(safe_path, TOOL_ROOTS, MAX_FILE_SIZE)
        except ContainedFileTooLarge:
            return ToolResult(tool="file.read", status="error", result="", error=f"File too large (max {MAX_FILE_SIZE // 1024 // 1024}MB)")

        return ToolResult(tool="file.read", status="success", result=content[:MAX_TOOL_OUTPUT])
    except Exception as e:
        return ToolResult(tool="file.read", status="error", result="", error=str(e))

def tool_file_write(params: Dict) -> ToolResult:
    """Write to file with size limit and subdirectory allowlist."""
    try:
        path = params.get("path", "")
        content = params.get("content", "")

        # Check content size
        if len(content) > MAX_FILE_SIZE:
            return ToolResult(tool="file.write", status="error", result="", error=f"Content too large (max {MAX_FILE_SIZE // 1024 // 1024}MB)")

        safe_path = resolve_tool_path(path)

        # DLA-03: parents are created and the file opened through descriptors below the admitted
        # root without following a symlink; a hard-linked or non-regular target is refused.
        contained_write_text(safe_path, TOOL_ROOTS, content, append=False)

        return ToolResult(tool="file.write", status="success", result=f"Wrote {len(content)} bytes to {safe_path}")
    except Exception as e:
        return ToolResult(tool="file.write", status="error", result="", error=str(e))

def tool_file_append(params: Dict) -> ToolResult:
    """Append to file."""
    try:
        path = params.get("path", "")
        content = params.get("content", "")
        
        if len(content) > MAX_FILE_SIZE:
            return ToolResult(tool="file.append", status="error", result="", error=f"Content too large (max {MAX_FILE_SIZE // 1024 // 1024}MB)")

        safe_path = resolve_tool_path(path)
        # DLA-03: the same contained open as file.write, appending
        # instead of replacing.
        contained_write_text(safe_path, TOOL_ROOTS, content, append=True)

        return ToolResult(tool="file.append", status="success", result=f"Appended {len(content)} bytes to {safe_path}")
    except Exception as e:
        return ToolResult(tool="file.append", status="error", result="", error=str(e))

async def tool_web_fetch(params: Dict) -> ToolResult:
    """Fetch bounded public HTTP content with redirect-by-redirect validation."""
    try:
        url = params.get("url", "")
        if not url:
            return ToolResult(tool="web.fetch", status="error", result="", error="Missing url")

        current_url = url
        async with public_http_client(timeout=10) as client:
            for redirect_count in range(MAX_WEB_FETCH_REDIRECTS + 1):
                addresses = await asyncio.to_thread(validate_public_url, current_url)
                async with public_stream(client, current_url, addresses) as resp:
                    if resp.status_code in {301, 302, 303, 307, 308}:
                        location = resp.headers.get("location")
                        if not location:
                            raise ValueError("Redirect response is missing Location")
                        if redirect_count >= MAX_WEB_FETCH_REDIRECTS:
                            raise ValueError("Too many redirects")
                        current_url = urljoin(current_url, location)
                        continue

                    resp.raise_for_status()
                    body = bytearray()
                    async for chunk in resp.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_WEB_FETCH_BYTES:
                            raise ValueError(
                                f"Response exceeds {MAX_WEB_FETCH_BYTES} byte limit"
                            )
                    text = bytes(body).decode("utf-8", errors="replace")
                    return ToolResult(
                        tool="web.fetch",
                        status="success",
                        result=text[:MAX_TOOL_OUTPUT],
                    )
        raise ValueError("Fetch did not produce a response")
    except Exception as e:
        return ToolResult(tool="web.fetch", status="error", result="", error=str(e))

def tool_system_info(params: Dict) -> ToolResult:
    """Get system information."""
    try:
        info_type = params.get("type", "all")
        
        info = {
            "platform": platform.system(),
            "platform_version": platform.release(),
            "python_version": platform.python_version(),
            "processor": platform.processor()
        }
        
        if info_type == "all":
            result = json.dumps(info, indent=2)
        else:
            result = str(info.get(info_type, "Unknown"))
        
        return ToolResult(tool="system.info", status="success", result=result)
    except Exception as e:
        return ToolResult(tool="system.info", status="error", result="", error=str(e))

def tool_shell_exec(params: Dict, context=None):
    """Execute shell command (restricted whitelist only)."""
    if not SHELL_TOOL_ENABLED:
        return ToolResult(
            tool="shell.exec",
            status="error",
            result="",
            error="shell.exec is disabled. Set DAVE_ENABLE_SHELL_TOOL=true to enable it.",
        )
    if context is not None:
        return SHELL_RUNNER.execute(params, context)
    try:
        argv, cwd = prepare_shell_command(str(params.get("command", "")), TOOL_ROOTS)
        result = subprocess.run(
            argv,
            shell=False,
            capture_output=True,
            text=True,
            timeout=5,
            cwd=cwd,
            start_new_session=True,
        )
        
        output = result.stdout if result.returncode == 0 else result.stderr
        status = "success" if result.returncode == 0 else "error"
        
        return ToolResult(tool="shell.exec", status=status, result=output[:2000])
    except subprocess.TimeoutExpired:
        return ToolResult(tool="shell.exec", status="error", result="", error="Command timeout")
    except Exception as e:
        return ToolResult(tool="shell.exec", status="error", result="", error=str(e))


ASYNC_TOOL_HANDLER_ALLOWLIST = frozenset({"web.fetch", "web.search", "web.read", "notion.page.read", "notion.page.append", "notion.block.update"})
TOOL_REGISTRY = ToolRegistry(
    async_handler_allowlist=ASYNC_TOOL_HANDLER_ALLOWLIST,
)
HARNESS_REGISTRY = ToolRegistry(
    async_handler_allowlist=ASYNC_TOOL_HANDLER_ALLOWLIST,
)
PENDING_CALL_STORE = InMemoryPendingCallStore()
# Honored only with DAVE_ENABLE_TOOLS. Kept below the tool handlers: their code
# provenance, and therefore their definition fingerprints, includes line numbers.
EXTENDED_TOOLS_ENABLED = TOOLS_ENABLED and _env_flag("DAVE_ENABLE_EXTENDED_TOOLS")

from davellm_files import (  # imported here, below the handlers, for the same reason
    LIST_DEFAULT_DEPTH, LIST_DEFAULT_ENTRIES, LIST_MAX_DEPTH, LIST_MAX_ENTRIES, READ_DEFAULT_LINES,
    READ_MAX_LINES, READ_MAX_START_LINE, SEARCH_DEFAULT_MATCHES, SEARCH_MAX_MATCHES,
    SEARCH_MAX_QUERY_CHARS, AmbiguousRelativePath, FileToolError, PathNotAllowed, admit_path,
    anchor_path, encode_result, list_files, read_lines, search_files,
)

EXTENDED_TOOL_FAILURE = "File tool failed"


def resolve_extended_tool_path(path: str) -> Path:
    """The only path entry point for extended tools: anchoring, containment, and the secret denylist.

    A relative path is anchored at the single tool root. The qualified built-in
    tools keep calling resolve_tool_path directly.
    """
    return admit_path(anchor_run_tool_path(path), resolve_tool_path)


def _run_extended_file_tool(name: str, implementation, params: Dict) -> ToolResult:
    """Only fixed, path-free messages reach the model; OS error text never does."""
    try:
        payload = implementation(params, resolve=resolve_extended_tool_path, roots=run_tool_roots())
    except (PathNotAllowed, AmbiguousRelativePath, FileToolError) as exc:
        return ToolResult(tool=name, status="error", result="", error=str(exc))
    except Exception:
        return ToolResult(tool=name, status="error", result="", error=EXTENDED_TOOL_FAILURE)
    return ToolResult(tool=name, status="success", result=encode_result(payload))


def tool_file_list(params: Dict) -> ToolResult:
    return _run_extended_file_tool("file.list", list_files, params)


def tool_file_search(params: Dict) -> ToolResult:
    return _run_extended_file_tool("file.search", search_files, params)


def tool_file_read_lines(params: Dict) -> ToolResult:
    return _run_extended_file_tool("file.read_lines", read_lines, params)


from davellm_markdown import (  # PR-03 Markdown readers, kept below the PR-02 handlers
    OUTLINE_DEFAULT_HEADINGS, OUTLINE_MAX_HEADINGS, SECTION_MAX_HEADING_CHARS, SECTION_MAX_LINES,
    markdown_outline, markdown_section,
)


def tool_md_outline(params: Dict) -> ToolResult:
    return _run_extended_file_tool("md.outline", markdown_outline, params)


def tool_md_section(params: Dict) -> ToolResult:
    return _run_extended_file_tool("md.section", markdown_section, params)


from davellm_git import (  # PR-04 read-only Git tools, kept below the PR-03 handlers
    FILE_MAX_CHARS as GIT_FILE_MAX_CHARS, LOG_DEFAULT_COMMITS, LOG_MAX_COMMITS, REVISION_MAX_CHARS,
    git_diff, git_log, git_show, git_status,
)


def tool_git_status(params: Dict) -> ToolResult:
    return _run_extended_file_tool("git.status", git_status, params)


def tool_git_diff(params: Dict) -> ToolResult:
    return _run_extended_file_tool("git.diff", git_diff, params)


def tool_git_log(params: Dict) -> ToolResult:
    return _run_extended_file_tool("git.log", git_log, params)


def tool_git_show(params: Dict) -> ToolResult:
    return _run_extended_file_tool("git.show", git_show, params)


from davellm_native_tools import (  # PR-05 native read tools, kept below the PR-04 handlers
    ARTIFACT_DEFAULT_ENTRIES, ARTIFACT_ID_MAX_CHARS, ARTIFACT_MAX_ENTRIES, ARTIFACT_NOT_FOUND,
    BRAIN_UNAVAILABLE, CHAT_ROLES, NATIVE_TOOL_FAILED, PROJECT_UNAVAILABLE, SEARCH_DEFAULT_RESULTS,
    SEARCH_MAX_QUERY_CHARS, SEARCH_MAX_RESULTS, NativeServices, NativeToolError, RunScope,
    artifacts as native_artifacts, brain_read, chat_search, cluster_status, notepad_read,
)


def _native_scope() -> Optional[RunScope]:
    """The run binding is the only source of user, project, and BRAIN revision."""
    binding = HOST_RUN_CONTEXT.get()
    if binding is None:
        return None
    return RunScope(binding.user_id, binding.project_id, binding.brain_revision, binding.brain_digest)


def _native_project(project_id: str, user_id: str) -> dict:
    try:
        return get_project(project_id, user_id)  # the HTTP routes' ownership check
    except HTTPException:
        raise NativeToolError(PROJECT_UNAVAILABLE) from None


def _native_brain_revision(project_id: str, revision: int) -> dict:
    try:
        return PROJECT_CONTEXT.get_brain_revision(project_id, revision)
    except ProjectContextError:
        raise NativeToolError(BRAIN_UNAVAILABLE) from None


def _native_artifact(project_id: str, artifact_id: str) -> dict:
    try:
        return PROJECT_CONTEXT.get_artifact(project_id, artifact_id)
    except ProjectContextError:
        raise NativeToolError(ARTIFACT_NOT_FOUND) from None


def _native_nodes() -> List[dict]:
    """Health of the configured nodes only; the model cannot name a target."""
    async def probe():
        return await asyncio.gather(*(get_node_health(node) for node in NODE_CONFIGS))

    return [
        {"node_id": health["node_id"], "name": health["name"], "reachable": health["status"] == "online",
         "latency_ms": health["latency"], "models": MODEL_INVENTORY.get(health["node_id"])}
        for health in asyncio.run(probe())
    ]


NATIVE_SERVICES = NativeServices(
    scope=_native_scope,
    project=_native_project,
    brain_revision=_native_brain_revision,
    brain_digest=lambda project_id, snapshot: PROJECT_CONTEXT.brain_digest(project_id, dict(snapshot)),
    artifacts=lambda project_id: PROJECT_CONTEXT.list_artifacts(project_id),
    artifact=_native_artifact,
    search=lambda query, user_id, limit: search_conversation_messages(
        query, user_id, limit, roles=CHAT_ROLES, existing_only=True, fallback_chars=None),
    nodes=_native_nodes,
)


def _run_native_tool(name: str, implementation, params: Dict) -> ToolResult:
    """Only fixed messages reach the model; lower-layer errors never do."""
    try:
        payload = implementation(params, NATIVE_SERVICES)
    except NativeToolError as exc:
        return ToolResult(tool=name, status="error", result="", error=str(exc))
    except Exception:
        return ToolResult(tool=name, status="error", result="", error=NATIVE_TOOL_FAILED)
    return ToolResult(tool=name, status="success", result=encode_result(payload))


def tool_project_notepad_read(params: Dict) -> ToolResult:
    return _run_native_tool("project.notepad.read", notepad_read, params)


def tool_project_brain_read(params: Dict) -> ToolResult:
    return _run_native_tool("project.brain.read", brain_read, params)


def tool_project_artifacts(params: Dict) -> ToolResult:
    return _run_native_tool("project.artifacts", native_artifacts, params)


def tool_chat_search(params: Dict) -> ToolResult:
    return _run_native_tool("chat.search", chat_search, params)


def tool_cluster_status(params: Dict) -> ToolResult:
    return _run_native_tool("cluster.status", cluster_status, params)


from davellm_edit import (  # PR-06 approved edits, kept below the PR-05 handlers
    EDIT_DEFAULT_REPLACEMENTS, EDIT_MAX_REPLACEMENTS, EDIT_MAX_TEXT_CHARS, edit_file,
)


def tool_file_edit(params: Dict) -> ToolResult:
    return _run_extended_file_tool("file.edit", edit_file, params)


from davellm_web import (  # web search and readable pages, kept below the PR-06 handler
    WEB_READ_MAX_PART, WEB_SEARCH_DEFAULT_RESULTS, WEB_SEARCH_MAX_QUERY_CHARS, WEB_SEARCH_MAX_RESULTS,
    WebToolError, normalize_search_url, read_page, search_web,
)

SEARCH_URL = normalize_search_url(os.getenv("DAVE_SEARCH_URL"))


async def _run_web_tool(name: str, work) -> ToolResult:
    """Only WebToolError messages reach the model; anything else becomes a fixed message."""
    try:
        result = await work
    except WebToolError as exc:
        return ToolResult(tool=name, status="error", result="", error=str(exc))
    except Exception:
        return ToolResult(tool=name, status="error", result="", error=f"{name} failed")
    return ToolResult(tool=name, status="success", result=result)


async def tool_web_search(params: Dict) -> ToolResult:
    return await _run_web_tool("web.search", search_web(SEARCH_URL, params, output_limit=MAX_TOOL_OUTPUT))


async def tool_web_read(params: Dict) -> ToolResult:
    return await _run_web_tool("web.read", read_page(
        params, validate_public_url=validate_public_url, max_bytes=MAX_WEB_FETCH_BYTES,
        max_redirects=MAX_WEB_FETCH_REDIRECTS, output_limit=MAX_TOOL_OUTPUT,
    ))


from davellm_notion import (  # Notion page tools, kept below the web handlers
    APPEND_BLOCK_TYPES as NOTION_APPEND_BLOCK_TYPES, NOTION_APPEND_MAX_BLOCKS, NOTION_PAGE_NAME_MAX_CHARS,
    NOTION_DISPLAY_MAX_CHARS, NOTION_READ_TIMEOUT_SECONDS, NOTION_REF_MAX_CHARS, NOTION_TEXT_MAX_CHARS,
    NOTION_WRITE_TIMEOUT_SECONDS,
    NotionLedgers, NotionSettings, NotionToolError, PageWriteGuard, RunLedger,
    append_blocks as notion_append_blocks, pending_context as notion_pending_context, read_page as notion_read_page,
    update_block as notion_update_block,
)

# Honored only with DAVE_ENABLE_TOOLS. The token comes only from the environment
# and is never stored by the launcher, logged, or returned.
NOTION_TOOLS_ENABLED = TOOLS_ENABLED and _env_flag("DAVE_ENABLE_NOTION_TOOLS")
NOTION_SETTINGS = NotionSettings.from_values(os.getenv("DAVE_NOTION_TOKEN"), os.getenv("DAVE_NOTION_PAGES"))
NOTION_LEDGERS = NotionLedgers()
NOTION_WRITE_GUARD = PageWriteGuard()


def _notion_ledger() -> Optional[RunLedger]:
    """Refs live in the run's own ledger; calls outside a lifecycle run get none and are refused."""
    binding = HOST_RUN_CONTEXT.get()
    if binding is None or not binding.run_id:
        return None
    return NOTION_LEDGERS.for_run(binding.run_id)


async def _run_notion_tool(name: str, work) -> ToolResult:
    """Only NotionToolError messages reach the model; anything else becomes a fixed message."""
    try:
        payload = await work
    except NotionToolError as exc:
        return ToolResult(tool=name, status="error", result="", error=str(exc))
    except Exception:
        return ToolResult(tool=name, status="error", result="", error=f"{name} failed")
    return ToolResult(tool=name, status="success", result=encode_result(payload))


async def tool_notion_page_read(params: Dict) -> ToolResult:
    return await _run_notion_tool("notion.page.read", notion_read_page(
        params, settings=NOTION_SETTINGS, ledger=_notion_ledger()))


async def tool_notion_page_append(params: Dict) -> ToolResult:
    return await _run_notion_tool("notion.page.append", notion_append_blocks(
        params, settings=NOTION_SETTINGS, ledger=_notion_ledger(), guard=NOTION_WRITE_GUARD))


async def tool_notion_block_update(params: Dict) -> ToolResult:
    return await _run_notion_tool("notion.block.update", notion_update_block(
        params, settings=NOTION_SETTINGS, ledger=_notion_ledger(), guard=NOTION_WRITE_GUARD))


from davellm_edit import check_edit  # the file.edit approval preflight, kept below every tool handler


def preflight_file_edit(params: Dict, _context: object) -> Optional[str]:
    """The handler's own refusal for an edit that cannot apply to the file as it is now.

    None lets the call ask for approval; the handler checks everything again afterwards.
    """
    try:
        check_edit(params, resolve=resolve_extended_tool_path)
    except (PathNotAllowed, AmbiguousRelativePath, FileToolError) as exc:
        return str(exc)
    return None


def preflight_notion_page_append(params: Dict, _context: object) -> Optional[str]:
    """Reuse the run-local approval preview's refusal without contacting Notion."""
    preview = notion_pending_context(
        "notion.page.append", params, settings=NOTION_SETTINGS, ledger=_notion_ledger())
    return preview.get("refused") if preview else None


def preflight_notion_block_update(params: Dict, _context: object) -> Optional[str]:
    """The approved handler still rechecks the snapshot against live page content."""
    preview = notion_pending_context(
        "notion.block.update", params, settings=NOTION_SETTINGS, ledger=_notion_ledger())
    return preview.get("refused") if preview else None


# Honored only with DAVE_ENABLE_TOOLS. Off by default; the Windows launcher never turns it on.
# Kept below every pinned handler and preflight so their line numbers stay put.
COMPUTER_USE_ENABLED = TOOLS_ENABLED and _env_flag("DAVE_ENABLE_COMPUTER_USE")
import davellm_computer_loop as computer_loop
from davellm_computer_use import (
    ACTION_TOOLS, COMPUTER_TOOL_FAILURE, OBSERVE_TOOLS, STOPPED_MESSAGE, ComputerUseError, StoppedError,
    configure_runtime, encode_result as encode_computer_result, run_computer_tool,
)
configure_runtime(COMPUTER_USE_ENABLED)


from davellm_public_http import public_http_client, public_stream

EXTENDED_PATH_SCHEMA = {
    "type": "string",
    "minLength": 1,
    "maxLength": 4096,
    "description": "Relative to the tool root, or absolute inside it.",
}
# DLQ-35: a tool that needs a file that exists says where its path comes from, before the first
# guess. The not-found messages in davellm_files.py give the same advice after one.
EXISTING_FILE_PATH_SCHEMA = {
    **EXTENDED_PATH_SCHEMA,
    "description": (
        "A file path relative to the tool root, or absolute inside it. Do not guess it: take it from "
        "file.search (which also matches file names) or file.list."
    ),
}


GIT_REPOSITORY_SCHEMA = {
    **EXTENDED_PATH_SCHEMA,
    "description": "A Git working tree folder, relative to the tool root or absolute inside it.",
}
GIT_REVISION_SCHEMA = {
    "type": "string",
    "minLength": 1,
    "maxLength": REVISION_MAX_CHARS,
    "description": "A branch, tag, commit hash, or HEAD, optionally followed by ~N or ^N.",
}
GIT_FILE_SCHEMA = {
    "type": "string",
    "minLength": 1,
    "maxLength": GIT_FILE_MAX_CHARS,
    "description": "A file path relative to the repository.",
}


def _optional(schema: Dict) -> Dict:
    """Optional fields also accept null, meaning the default; small models often send it."""
    return {**schema, "type": [schema["type"], "null"]}


def extended_tool_definitions() -> List[ToolDefinition]:
    """Tools gated by DAVE_ENABLE_EXTENDED_TOOLS: file, Markdown, Git, and DaveLLM data reads, plus approved edits."""
    return [
        ToolDefinition(
            name="file.list",
            description=(
                "List files and folders inside an allowed tool root, sorted by name, with paging. "
                "Paths are shown relative to the tool root."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": _optional({**EXTENDED_PATH_SCHEMA, "default": "."}),
                    "depth": _optional({
                        "type": "integer", "minimum": 0, "maximum": LIST_MAX_DEPTH,
                        "default": LIST_DEFAULT_DEPTH,
                        "description": "0 describes the path itself; 1 lists its direct children.",
                    }),
                    "max_entries": _optional({
                        "type": "integer", "minimum": 1, "maximum": LIST_MAX_ENTRIES,
                        "default": LIST_DEFAULT_ENTRIES,
                    }),
                    "cursor": _optional({
                        "type": "string", "minLength": 1, "maxLength": 64,
                        "description": "next_cursor from the previous page of the same request.",
                    }),
                },
                "additionalProperties": False,
            },
            handler=tool_file_list,
            permission="read_files",
            cancellation="bounded",
        ),
        ToolDefinition(
            name="file.search",
            description=(
                "Find lines containing literal text in UTF-8 files inside an allowed tool root, and files whose path "
                "contains it (path_matches). Binary files and files over 1 MiB are skipped."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "minLength": 1, "maxLength": SEARCH_MAX_QUERY_CHARS},
                    "path": _optional({**EXTENDED_PATH_SCHEMA, "default": "."}),
                    "case_sensitive": _optional({"type": "boolean", "default": False}),
                    "max_matches": _optional({
                        "type": "integer", "minimum": 1, "maximum": SEARCH_MAX_MATCHES,
                        "default": SEARCH_DEFAULT_MATCHES,
                    }),
                },
                "required": ["query"],
                "additionalProperties": False,
            },
            handler=tool_file_search,
            permission="read_files",
            cancellation="bounded",
        ),
        ToolDefinition(
            name="file.read_lines",
            description=(
                f"Read up to {READ_MAX_LINES} numbered lines from a UTF-8 text file inside an allowed "
                "tool root. Lines start at 1; use next_start_line to continue."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": EXISTING_FILE_PATH_SCHEMA,
                    "start_line": _optional({
                        "type": "integer", "minimum": 1, "maximum": READ_MAX_START_LINE, "default": 1,
                    }),
                    "max_lines": _optional({
                        "type": "integer", "minimum": 1, "maximum": READ_MAX_LINES,
                        "default": READ_DEFAULT_LINES,
                    }),
                },
                "required": ["path"],
                "additionalProperties": False,
            },
            handler=tool_file_read_lines,
            permission="read_files",
            cancellation="bounded",
        ),
        ToolDefinition(
            name="md.outline",
            description=(
                "List the headings of a Markdown file inside an allowed tool root, in order, with "
                "their levels and line numbers. Headings inside code fences are ignored."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": EXISTING_FILE_PATH_SCHEMA,
                    "max_headings": _optional({
                        "type": "integer", "minimum": 1, "maximum": OUTLINE_MAX_HEADINGS,
                        "default": OUTLINE_DEFAULT_HEADINGS,
                    }),
                },
                "required": ["path"],
                "additionalProperties": False,
            },
            handler=tool_md_outline,
            permission="read_files",
            cancellation="bounded",
        ),
        ToolDefinition(
            name="md.section",
            description=(
                f"Read the lines under one heading of a Markdown file inside an allowed tool root, "
                f"up to {SECTION_MAX_LINES} lines. The heading must match exactly, ignoring case; "
                "use next_start_line with file.read_lines to continue a long section."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": EXISTING_FILE_PATH_SCHEMA,
                    "heading": {
                        "type": "string", "minLength": 1, "maxLength": SECTION_MAX_HEADING_CHARS,
                        "description": "The heading text, without the leading # marks.",
                    },
                    "include_subsections": _optional({
                        "type": "boolean", "default": True,
                        "description": "false stops at the first subheading.",
                    }),
                },
                "required": ["path", "heading"],
                "additionalProperties": False,
            },
            handler=tool_md_section,
            permission="read_files",
            cancellation="bounded",
        ),
        ToolDefinition(
            name="git.status",
            description=(
                "Show the branch, ahead/behind counts, and staged, unstaged, untracked, and conflicted "
                "files of a Git working tree inside an allowed tool root. Read only."
            ),
            parameters={
                "type": "object",
                "properties": {"path": _optional({**GIT_REPOSITORY_SCHEMA, "default": "."})},
                "additionalProperties": False,
            },
            handler=tool_git_status,
            permission="read_files",
            cancellation="bounded",
        ),
        ToolDefinition(
            name="git.diff",
            description=(
                "Show a unified diff for a Git working tree inside an allowed tool root: working-tree "
                "changes by default, staged changes with staged=true, or the changes between "
                "from_revision and to_revision (default HEAD). Read only."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": _optional({**GIT_REPOSITORY_SCHEMA, "default": "."}),
                    "staged": _optional({"type": "boolean", "default": False}),
                    "from_revision": _optional(GIT_REVISION_SCHEMA),
                    "to_revision": _optional(GIT_REVISION_SCHEMA),
                },
                "additionalProperties": False,
            },
            handler=tool_git_diff,
            permission="read_files",
            cancellation="bounded",
        ),
        ToolDefinition(
            name="git.log",
            description=(
                f"List up to {LOG_MAX_COMMITS} recent commits of a Git working tree inside an allowed tool "
                "root, newest first, with short hash, date, author, and subject. Read only."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": _optional({**GIT_REPOSITORY_SCHEMA, "default": "."}),
                    "limit": _optional({
                        "type": "integer", "minimum": 1, "maximum": LOG_MAX_COMMITS,
                        "default": LOG_DEFAULT_COMMITS,
                    }),
                    "file": _optional(GIT_FILE_SCHEMA),
                },
                "additionalProperties": False,
            },
            handler=tool_git_log,
            permission="read_files",
            cancellation="bounded",
        ),
        ToolDefinition(
            name="git.show",
            description=(
                "Show one commit of a Git working tree inside an allowed tool root, with its message and "
                "patch, or one file's text at that commit when file is given. Read only."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": _optional({**GIT_REPOSITORY_SCHEMA, "default": "."}),
                    "revision": GIT_REVISION_SCHEMA,
                    "file": _optional(GIT_FILE_SCHEMA),
                },
                "required": ["revision"],
                "additionalProperties": False,
            },
            handler=tool_git_show,
            permission="read_files",
            cancellation="bounded",
        ),
        ToolDefinition(
            name="project.notepad.read",
            description="Read the plain-text notepad of the project this run belongs to.",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            handler=tool_project_notepad_read,
            permission="read",
            cancellation="bounded",
        ),
        ToolDefinition(
            name="project.brain.read",
            description=(
                "Read the BRAIN (pinned, active, and recent project memory) of the project this run "
                "belongs to, as it was when the run started."
            ),
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            handler=tool_project_brain_read,
            permission="read",
            cancellation="bounded",
        ),
        ToolDefinition(
            name="project.artifacts",
            description=(
                "List the saved artifacts of the project this run belongs to, or read one artifact's "
                "text by passing its identifier as artifact."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "artifact": _optional({
                        "type": "string", "minLength": 1, "maxLength": ARTIFACT_ID_MAX_CHARS,
                        "description": "An artifact identifier from the list; omit it to list.",
                    }),
                    "max_entries": _optional({
                        "type": "integer", "minimum": 1, "maximum": ARTIFACT_MAX_ENTRIES,
                        "default": ARTIFACT_DEFAULT_ENTRIES,
                    }),
                },
                "additionalProperties": False,
            },
            handler=tool_project_artifacts,
            permission="read",
            cancellation="bounded",
        ),
        ToolDefinition(
            name="chat.search",
            description="Search your own earlier DaveLLM conversations and return short matching snippets.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "minLength": 1, "maxLength": SEARCH_MAX_QUERY_CHARS},
                    "max_results": _optional({
                        "type": "integer", "minimum": 1, "maximum": SEARCH_MAX_RESULTS,
                        "default": SEARCH_DEFAULT_RESULTS,
                    }),
                },
                "required": ["query"],
                "additionalProperties": False,
            },
            handler=tool_chat_search,
            permission="read",
            cancellation="bounded",
        ),
        ToolDefinition(
            name="cluster.status",
            description="Show which configured DaveLLM nodes are reachable and which models they are known to serve.",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            handler=tool_cluster_status,
            permission="read_system",
            cancellation="bounded",
        ),
        ToolDefinition(
            name="file.edit",
            description=(
                "Replace exact text in an existing UTF-8 text file inside an allowed tool root. old_text must "
                "occur exactly expected_count times (default 1), or nothing is written. Needs the user's "
                "approval, which shows the text before and after."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": EXISTING_FILE_PATH_SCHEMA,
                    "old_text": {
                        "type": "string", "minLength": 1, "maxLength": EDIT_MAX_TEXT_CHARS,
                        "description": "The exact text to replace, copied from the file.",
                    },
                    "new_text": {
                        "type": "string", "maxLength": EDIT_MAX_TEXT_CHARS,
                        "description": "The replacement text; empty deletes old_text.",
                    },
                    "expected_count": _optional({
                        "type": "integer", "minimum": 1, "maximum": EDIT_MAX_REPLACEMENTS,
                        "default": EDIT_DEFAULT_REPLACEMENTS,
                        "description": "How many times old_text occurs; any other count refuses the edit.",
                    }),
                },
                "required": ["path", "old_text", "new_text"],
                "additionalProperties": False,
            },
            handler=tool_file_edit,
            permission="write_files",
            approval_required=True,
            cancellation="bounded",
            preflight=preflight_file_edit,
        ),
        ToolDefinition(
            name="web.search",
            description=(
                "Search the web through this router's private search service and return the top results "
                "as title, URL and snippet. Open a result with web.read."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string", "minLength": 1, "maxLength": WEB_SEARCH_MAX_QUERY_CHARS,
                        "description": "What to search for.",
                    },
                    "max_results": _optional({
                        "type": "integer", "minimum": 1, "maximum": WEB_SEARCH_MAX_RESULTS,
                        "default": WEB_SEARCH_DEFAULT_RESULTS,
                        "description": "How many results to return.",
                    }),
                },
                "required": ["query"],
                "additionalProperties": False,
            },
            handler=tool_web_search,
            permission="public_network",
            cancellation="bounded",
            async_handler=True,
        ),
        ToolDefinition(
            name="web.read",
            description=(
                "Read a public web page as plain text, with scripts, styles and markup removed; for example a "
                "web.search result. A line that starts with # is a heading or very large type, so on a news "
                "front page the main story is that line, not the first link. A long page comes in parts, "
                "and the last line says how to get the next one. Private and local addresses are refused."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string", "minLength": 1, "maxLength": 4096,
                        "description": "An http or https URL.",
                    },
                    "part": _optional({
                        "type": "integer", "minimum": 1, "maximum": WEB_READ_MAX_PART, "default": 1,
                        "description": "Which part of a long page to return.",
                    }),
                },
                "required": ["url"],
                "additionalProperties": False,
            },
            handler=tool_web_read,
            permission="public_network",
            cancellation="bounded",
            async_handler=True,
        ),
    ]


NOTION_PAGE_SCHEMA = {
    "type": "string",
    "minLength": 1,
    "maxLength": NOTION_PAGE_NAME_MAX_CHARS,
    "description": "The configured name of the Notion page, such as adapter-test; an unknown name lists the configured ones.",
}
NOTION_TEXT_SCHEMA = {"type": "string", "maxLength": NOTION_TEXT_MAX_CHARS}


def notion_tool_definitions() -> List[ToolDefinition]:
    """Tools gated by DAVE_ENABLE_NOTION_TOOLS: read configured pages, and approved, verified writes."""
    return [
        ToolDefinition(
            name="notion.page.read",
            description=(
                "Read a Notion page the operator configured for DaveLLM, by its configured name. Returns the "
                "title and the blocks in order, each with a ref such as b3 that notion.block.update uses in "
                "this run. Text is plain; blocks marked formatted keep their formatting when edited."
            ),
            parameters={
                "type": "object",
                "properties": {"page": NOTION_PAGE_SCHEMA},
                "required": ["page"],
                "additionalProperties": False,
            },
            handler=tool_notion_page_read,
            permission="read",
            timeout_seconds=NOTION_READ_TIMEOUT_SECONDS,
            cancellation="bounded",
            async_handler=True,
        ),
        ToolDefinition(
            name="notion.page.append",
            description=(
                "Add plain-text blocks to the end of a configured Notion page: paragraphs, headings, list "
                "items, quotes, or to-dos. The result says whether the blocks were verified on the page. "
                "Needs the user's approval, which shows the page and every block."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "page": NOTION_PAGE_SCHEMA,
                    "blocks": {
                        "type": "array",
                        "description": f"1 to {NOTION_APPEND_MAX_BLOCKS} blocks, added in this order.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "type": {"type": "string", "enum": list(NOTION_APPEND_BLOCK_TYPES)},
                                "text": {**NOTION_TEXT_SCHEMA, "description": "Plain text; no Markdown."},
                                "checked": _optional({
                                    "type": "boolean", "description": "Only for to_do blocks; default false.",
                                }),
                            },
                            "required": ["type", "text"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["page", "blocks"],
                "additionalProperties": False,
            },
            handler=tool_notion_page_append,
            preflight=preflight_notion_page_append,
            permission="write",
            approval_required=True,
            timeout_seconds=NOTION_WRITE_TIMEOUT_SECONDS,
            cancellation="bounded",
            async_handler=True,
        ),
        ToolDefinition(
            name="notion.block.update",
            description=(
                "Change one block that notion.page.read returned in this run: replace old_text with new_text "
                "inside it, and/or check or uncheck a to-do. old_text must occur once and stay inside one "
                "formatting run, so the block keeps its formatting. To check or uncheck a to-do, also give "
                "block_text, the to-do's text. Nothing is sent if the block changed or moved since it was read. "
                "Needs the user's approval, which shows the text before and after or the to-do."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "page": NOTION_PAGE_SCHEMA,
                    "block": {
                        "type": "string", "minLength": 2, "maxLength": NOTION_REF_MAX_CHARS,
                        "description": "A block ref from notion.page.read in this run, such as b3.",
                    },
                    "old_text": _optional({
                        **NOTION_TEXT_SCHEMA, "minLength": 1,
                        "description": "The exact text to replace, copied from the block.",
                    }),
                    "new_text": _optional({
                        **NOTION_TEXT_SCHEMA, "description": "The replacement text; empty deletes old_text.",
                    }),
                    "checked": _optional({
                        "type": "boolean", "description": "For a to-do: true checks it, false unchecks it.",
                    }),
                    "block_text": _optional({
                        "type": "string", "maxLength": NOTION_DISPLAY_MAX_CHARS,
                        "description": "The block's whole text as notion.page.read showed it; required when only "
                                       "checked changes.",
                    }),
                },
                "required": ["page", "block"],
                "additionalProperties": False,
            },
            handler=tool_notion_block_update,
            preflight=preflight_notion_block_update,
            permission="write",
            approval_required=True,
            timeout_seconds=NOTION_WRITE_TIMEOUT_SECONDS,
            cancellation="bounded",
            async_handler=True,
        ),
    ]


COMPUTER_LIVE_ONLY = "Desktop control runs only from the Live view, which shows each step and has Stop."


def _computer_handler(name: str):
    def handler(params: Dict) -> Any:
        binding = HOST_RUN_CONTEXT.get()
        if binding is None or not binding.computer_run:
            return {"status": "error", "result": "", "error": COMPUTER_LIVE_ONLY}
        try:
            return encode_computer_result(run_computer_tool(name, params or {}))
        except StoppedError:
            return {"status": "error", "result": "", "error": STOPPED_MESSAGE}
        except ComputerUseError as exc:
            return {"status": "error", "result": "", "error": str(exc)}
        except Exception:
            return {"status": "error", "result": "", "error": COMPUTER_TOOL_FAILURE}
    handler.__name__ = "tool_" + name.replace(".", "_")
    handler.__qualname__ = handler.__name__
    return handler


def computer_tool_definitions() -> List[ToolDefinition]:
    """Tools gated by DAVE_ENABLE_COMPUTER_USE. Observe tools need no approval; input tools always pause."""
    point = {
        "x": {"type": "number", "description": "Across, from 0 at the left edge of the screenshot to 1000 at the right."},
        "y": {"type": "number", "description": "Down, from 0 at the top edge of the screenshot to 1000 at the bottom."},
        "intent": {"type": ["string", "null"],
                   "description": "What this one action does by itself: routine, navigate, send, submit, delete, close, "
                                  "purchase, admin or other. Typing text is routine unless submit is true."},
        "target": {"type": ["string", "null"], "description": "The visible name of the control or window."},
        "screenshot": {"type": ["integer", "null"], "minimum": 1,
                       "description": "Only after a close-up: the number of the whole screenshot this point is from."},
    }
    expect = {
        "expect_window": {"type": ["string", "null"], "maxLength": 200,
                          "description": "Part of the title of the window that should be in front afterwards."},
        "expect_gone": {"type": ["string", "null"], "maxLength": 200,
                        "description": "Part of the title of a window that should have closed afterwards."},
    }
    label = {"type": ["string", "null"], "maxLength": 200,
             "description": "The name the control at x, y should have afterwards, such as Pause after clicking Play."}
    observe = [
        ToolDefinition(
            name="computer.screenshot",
            description="Look at another monitor. The new screenshot comes with the next message.",
            parameters={"type": "object", "properties": {
                "monitor": {"type": ["integer", "null"], "minimum": 0, "maximum": 15},
            }, "additionalProperties": False},
            handler=_computer_handler("computer.screenshot"),
            permission="read_system", cancellation="bounded", timeout_seconds=8,
        ),
        ToolDefinition(
            name="computer.windows",
            description="List visible window titles on this desktop.",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            handler=_computer_handler("computer.windows"),
            permission="read_system", cancellation="bounded",
        ),
        ToolDefinition(
            name="computer.active_window",
            description="Read the active window title.",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            handler=_computer_handler("computer.active_window"),
            permission="read_system", cancellation="bounded",
        ),
        ToolDefinition(
            name="computer.wait",
            description="Wait for something that takes time. Name what should happen and it ends as soon as that is so.",
            parameters={"type": "object", "properties": {
                "seconds": {"type": ["number", "null"], "minimum": 0, "maximum": 10},
                **expect, "expect_label": label,
                "x": {"type": ["number", "null"], "description": "Across, only with expect_label."},
                "y": {"type": ["number", "null"], "description": "Down, only with expect_label."},
            }, "additionalProperties": False},
            handler=_computer_handler("computer.wait"),
            permission="read_system", cancellation="bounded", timeout_seconds=15,
        ),
        ToolDefinition(
            name="computer.zoom",
            description="Look closer at part of the screenshot, from corner x, y to corner x2, y2. "
                        "The close-up comes with the next message.",
            parameters={"type": "object", "properties": {
                "x": point["x"], "y": point["y"],
                "x2": {"type": "number", "description": "The opposite corner, across, from 0 to 1000."},
                "y2": {"type": "number", "description": "The opposite corner, down, from 0 to 1000."},
                "screenshot": point["screenshot"],
            }, "required": ["x", "y", "x2", "y2"], "additionalProperties": False},
            handler=_computer_handler("computer.zoom"),
            permission="read_system", cancellation="bounded",
        ),
    ]
    actions = [
        ToolDefinition(
            name="computer.move",
            description="Move the pointer to a point on the screenshot.",
            parameters={"type": "object", "properties": point, "required": ["x", "y"], "additionalProperties": False},
            handler=_computer_handler("computer.move"),
            permission="write", approval_required=True, cancellation="bounded",
        ),
        ToolDefinition(
            name="computer.click",
            description="Click a point on the screenshot. Always set target and intent.",
            parameters={"type": "object", "properties": {
                **point,
                "button": {"type": ["string", "null"], "enum": ["left", "right", None]},
                "count": {"type": ["integer", "null"], "minimum": 1, "maximum": 3},
                **expect, "expect_label": label,
            }, "required": ["x", "y"], "additionalProperties": False},
            handler=_computer_handler("computer.click"),
            permission="write", approval_required=True, cancellation="bounded",
        ),
        ToolDefinition(
            name="computer.drag",
            description="Drag from x, y to x2, y2 on the screenshot. Always set target and intent.",
            parameters={"type": "object", "properties": {
                **point,
                "x2": {"type": "number", "description": "Where to drop, across, from 0 to 1000."},
                "y2": {"type": "number", "description": "Where to drop, down, from 0 to 1000."},
                **expect,
            }, "required": ["x", "y", "x2", "y2"], "additionalProperties": False},
            handler=_computer_handler("computer.drag"),
            permission="write", approval_required=True, cancellation="bounded",
        ),
        ToolDefinition(
            name="computer.scroll",
            description="Scroll at a point on the screenshot. A negative dy scrolls down.",
            parameters={"type": "object", "properties": {
                **point,
                "dx": {"type": ["integer", "null"], "minimum": -20, "maximum": 20},
                "dy": {"type": ["integer", "null"], "minimum": -20, "maximum": 20},
            }, "required": ["x", "y"], "additionalProperties": False},
            handler=_computer_handler("computer.scroll"),
            permission="write", approval_required=True, cancellation="bounded",
        ),
        ToolDefinition(
            name="computer.type",
            description="Type text into the focused window. This only enters the text and sends nothing, so its intent is "
                        "routine, however long the text is. Set submit true to press Enter afterwards; then the intent is "
                        "submit or send.",
            parameters={"type": "object", "properties": {
                "text": {"type": "string", "minLength": 1, "maxLength": 2000},
                "submit": {"type": ["boolean", "null"]},
                "intent": point["intent"], "target": point["target"], **expect,
            }, "required": ["text"], "additionalProperties": False},
            handler=_computer_handler("computer.type"),
            permission="write", approval_required=True, cancellation="bounded", timeout_seconds=20,
        ),
        ToolDefinition(
            name="computer.key",
            description="Press a key or a combination such as tab, ctrl+c or page-down.",
            parameters={"type": "object", "properties": {
                "keys": {"type": "string", "minLength": 1, "maxLength": 80},
                "intent": point["intent"], "target": point["target"], **expect,
            }, "required": ["keys"], "additionalProperties": False},
            handler=_computer_handler("computer.key"),
            permission="write", approval_required=True, cancellation="bounded",
        ),
        ToolDefinition(
            name="computer.focus",
            description="Focus a window by title or id from computer.windows.",
            parameters={"type": "object", "properties": {
                "title": {"type": ["string", "null"], "maxLength": 200},
                "id": {"type": ["string", "null"], "maxLength": 40},
                "intent": point["intent"], "target": point["target"],
            }, "additionalProperties": False},
            handler=_computer_handler("computer.focus"),
            permission="write", approval_required=True, cancellation="bounded",
        ),
    ]
    return observe + actions


def register_builtin_tools() -> None:
    """Load built-in schemas and handlers into the revocable runtime registry."""
    global TOOL_REGISTRY, HARNESS_REGISTRY, TOOLPACK_HOST
    # Additive opt-in below every pinned handler/preflight. Recreate registries
    # with the host's explicit coroutine allowlist, not private-field mutation.
    from davellm_toolpack import ToolpackHost, definitions as toolpack_definitions
    from davellm_toolpack_catalog import BY_NAME as toolpack_names
    TOOLPACK_HOST = ToolpackHost.from_environment(globals())
    toolpack_enabled = TOOLS_ENABLED and _env_flag("DAVE_ENABLE_TOOLPACK")
    if toolpack_enabled:
        allowlist = ASYNC_TOOL_HANDLER_ALLOWLIST | frozenset(toolpack_names)
        TOOL_REGISTRY = ToolRegistry(async_handler_allowlist=allowlist)
        HARNESS_REGISTRY = ToolRegistry(async_handler_allowlist=allowlist)
    definitions = [
        ToolDefinition(
            name="system.info",
            description="Read bounded operating system and Python runtime information.",
            parameters={
                "type": "object",
                "properties": {
                    "type": {
                        "type": "string",
                        "enum": [
                            "all",
                            "platform",
                            "platform_version",
                            "python_version",
                            "processor",
                        ],
                    }
                },
                "additionalProperties": False,
            },
            handler=tool_system_info,
            permission="read_system",
            cancellation="bounded",
        ),
        ToolDefinition(
            name="file.read",
            description="Read a UTF-8 text file inside an allowed tool root.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "minLength": 1},
                },
                "required": ["path"],
                "additionalProperties": False,
            },
            handler=tool_file_read,
            permission="read_files",
            cancellation="bounded",
        ),
        ToolDefinition(
            name="file.write",
            description="Write UTF-8 text inside an allowed tool root.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "minLength": 1},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
                "additionalProperties": False,
            },
            handler=tool_file_write,
            permission="write_files",
            approval_required=True,
            cancellation="bounded",
        ),
        ToolDefinition(
            name="file.append",
            description="Append UTF-8 text inside an allowed tool root.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "minLength": 1},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
                "additionalProperties": False,
            },
            handler=tool_file_append,
            permission="write_files",
            approval_required=True,
            cancellation="bounded",
        ),
        ToolDefinition(
            name="web.fetch",
            description="Fetch a bounded public HTTP or HTTPS text response.",
            parameters={
                "type": "object",
                "properties": {
                    "url": {"type": "string", "minLength": 1},
                },
                "required": ["url"],
                "additionalProperties": False,
            },
            handler=tool_web_fetch,
            permission="public_network",
            cancellation="bounded",
            async_handler=True,
        ),
    ]
    if SHELL_TOOL_ENABLED:
        definitions.append(
            ToolDefinition(
                name="shell.exec",
                description="Execute one command from the fixed safe-command allowlist.",
                parameters={
                    "type": "object",
                    "properties": {
                        "command": {"type": "string", "minLength": 1},
                    },
                    "required": ["command"],
                    "additionalProperties": False,
                },
                handler=tool_shell_exec,
                permission="execute_process",
                approval_required=True,
                timeout_seconds=6,
                cancellation="bounded",
            )
        )
    if EXTENDED_TOOLS_ENABLED:
        definitions.extend(extended_tool_definitions())
    if NOTION_TOOLS_ENABLED:
        definitions.extend(notion_tool_definitions())
    if COMPUTER_USE_ENABLED:
        definitions.extend(computer_tool_definitions())
    if toolpack_enabled:
        definitions.extend(toolpack_definitions(TOOLPACK_HOST))
    for definition in definitions:
        TOOL_REGISTRY.register(definition)
        HARNESS_REGISTRY.register(
            replace(definition, context_handler=True)
            if definition.name == "shell.exec" else definition
        )


register_builtin_tools()


@dataclass(frozen=True)
class HostRunBinding:
    user_id: str
    node_url: str
    model: str
    max_tokens: int
    temperature: float
    project_id: Optional[str]
    brain_revision: Optional[int]
    brain_digest: Optional[str]
    context_budget: dict
    run_id: Optional[str] = None
    selected_tools: tuple[str, ...] = ()
    max_input_tokens: Optional[int] = None
    model_usage: list[dict] = field(default_factory=list, compare=False)
    # DL-TOOLUX-01: set only by POST /tools/agent/runs, so H9 evaluation bindings keep the old behavior.
    conversation_id: Optional[str] = None
    user_prompt: str = ""
    continue_nudge: bool = False
    project_directory: Optional[str] = None
    computer_run: bool = False


def validate_project_directory(value: str | None) -> str:
    """Only operator-assigned, existing directories inside explicit tool roots are admitted."""
    if not value or not value.strip():
        return ""
    try:
        directory = Path(value.strip()).expanduser()
        if not directory.is_absolute():
            raise HTTPException(422, "Output folder must be an absolute path")
        directory = directory.resolve()
        if directory.is_dir() and any(
            directory == root or directory.is_relative_to(root) for root in TOOL_ROOTS
        ):
            return str(directory)
    except (OSError, RuntimeError, ValueError):
        pass
    raise HTTPException(422, "Output folder must be an existing directory inside DAVE_TOOL_ROOTS")


def run_tool_roots() -> list[Path]:
    binding = HOST_RUN_CONTEXT.get()
    if binding and binding.project_id:
        return [Path(binding.project_directory)] if binding.project_directory else []
    return TOOL_ROOTS


def anchor_run_tool_path(path: str) -> str:
    binding = HOST_RUN_CONTEXT.get()
    return path if binding and binding.project_id else anchor_path(path, TOOL_ROOTS)


def project_tool_candidate(path: str) -> Path:
    """Resolve against the run's captured project folder, never the server working directory."""
    binding = HOST_RUN_CONTEXT.get()
    directory = binding.project_directory if binding else None
    candidate = Path(path).expanduser()
    if binding and binding.project_id:
        if not directory:
            raise PermissionError("Assign an output folder in Project Home before using file tools")
        base = Path(directory)
        if base.resolve() != base or not base.is_dir():
            raise PermissionError("Project output folder changed; start a new run")
        candidate = (candidate if candidate.is_absolute() else base / candidate).resolve()
        if not (candidate == base or candidate.is_relative_to(base)):
            raise PermissionError("Access denied: path is outside the project output folder")
        return candidate
    if not candidate.is_absolute():
        if len(TOOL_ROOTS) != 1:
            raise PermissionError("Relative paths require one allowed root or an assigned project output folder")
        candidate = TOOL_ROOTS[0] / candidate
    return candidate.resolve()


HOST_RUN_BINDINGS: dict[str, HostRunBinding] = {}
HOST_RUN_CONTEXT: ContextVar[HostRunBinding | None] = ContextVar(
    "davellm_harness_run", default=None,
)
# The work of the lifecycle runs: the start of a run, and since DLQ-42 the work that follows an
# approval. A run that waits for an approval has no task. A new run is refused while
# MAX_ACTIVE_HARNESS_RUNS tasks are active; a decision is never refused or held back for that,
# so approving runs that waited while others work can pass the number.
HOST_RUN_TASKS: set[asyncio.Task] = set()
MAX_ACTIVE_HARNESS_RUNS = 4
# DLQ-42: how long a decision waits for the approved work before it answers. Work that ends or
# pauses again inside this time is in the answer; otherwise the answer says the run is running.
DECISION_ANSWER_SECONDS = 1.0
# DLQ-42: runs whose decision is being applied in this turn of the event loop.
HOST_RUN_DECIDING: set[str] = set()
MAX_HARNESS_INPUT_BYTES = 1_000_000
MAX_HARNESS_MODEL_RESPONSE_BYTES = 1_000_000
HARNESS_STORE_HEADROOM_BYTES = 4_000_000
HARNESS_STORE = InMemoryRunStore(max_runs=32, max_bytes=268_435_456, ttl_seconds=3600)
HARNESS_STORE.add_remove_listener(lambda run_id: HOST_RUN_BINDINGS.pop(run_id, None))
HARNESS_STORE.add_remove_listener(NOTION_LEDGERS.drop)
HARNESS_STORE.add_remove_listener(TOOLPACK_HOST.drop)


def _env_seconds(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name, "").strip() or default)
    except ValueError:
        return default
    return value if 0 < value < float("inf") else default

# DL-TIME-01: separate deadlines instead of one flat 120 s. A dead node fails at connect; a slow
# first token (model load plus prompt reading) gets its own budget; a stalled stream fails on idle.
# Defined above HARNESS: the total is also the wall clock for each tool-loop model step.
NODE_CONNECT_TIMEOUT = _env_seconds("DAVE_NODE_CONNECT_TIMEOUT", 10.0)
NODE_FIRST_CHUNK_TIMEOUT = _env_seconds("DAVE_NODE_FIRST_CHUNK_TIMEOUT", 300.0)
NODE_IDLE_TIMEOUT = _env_seconds("DAVE_NODE_IDLE_TIMEOUT", 120.0)
NODE_TOTAL_TIMEOUT = _env_seconds("DAVE_NODE_TOTAL_TIMEOUT", 600.0)


from davellm_run_context import (
    CONTINUE_NUDGE, TEXT_CALL_NUDGE, looks_like_text_tool_call, needs_continue_nudge, tool_run_context,
    with_run_context, wrote_tool_call_as_text,
)


async def invoke_harness_model(messages: List[Dict], schemas: List[Dict]) -> dict:
    """Use the node/model captured for this run, including after approval resume.

    DL-TOOLUX-01 A7: when an opted-in run's step after tool results returns neither text nor a
    tool call, or a step writes its tool call as text instead of returning one, ask once more in
    the same step. At most one nudge per step, and the nudge is not added to the transcript.
    """
    result = await _invoke_harness_model_once(messages, schemas)
    binding = HOST_RUN_CONTEXT.get()
    if binding is not None and binding.continue_nudge:
        nudge = (TEXT_CALL_NUDGE if wrote_tool_call_as_text(result)
                 else CONTINUE_NUDGE if needs_continue_nudge(messages, result) else None)
        if nudge:
            result = await _invoke_harness_model_once([*messages, {"role": "system", "content": nudge}], schemas)
    return result


async def _invoke_harness_model_once(messages: List[Dict], schemas: List[Dict], think: bool | str | None = None) -> dict:
    binding = HOST_RUN_CONTEXT.get()
    if binding is None:
        raise RuntimeError("Run model binding is unavailable")
    allowed = frozenset(binding.selected_tools)
    if allowed:
        schemas = [schema for schema in schemas if schema.get("function", {}).get("name") in allowed]
    schema_tokens = max(1, len(json.dumps(schemas, ensure_ascii=False, separators=(",", ":"))) // 3)
    input_tokens = schema_tokens + tool_run_message_tokens(messages)
    usage = {"estimated_input_tokens": input_tokens, "request_sent": False,
             "status": "input_limit", "prompt_tokens": None, "generated_tokens": None,
             "duration_ms": 0.0}
    binding.model_usage.append(usage)
    if binding.max_input_tokens is not None and input_tokens > binding.max_input_tokens:
        raise RuntimeError("Model input exceeds the run admission limit")
    # DL-TRANSPORT-01b: native /api/chat, so the run gets the router's num_ctx and keep_alive.
    started = time.monotonic()
    usage.update(request_sent=True, status="running")
    try:
        with NODE_ACTIVITY.track(binding.node_url):  # DL-ROUTE-04
            result = await ollama_chat_bounded(
                binding.node_url, binding.model, messages, tools=schemas, timeout=node_complete_timeout(),
                max_bytes=MAX_HARNESS_MODEL_RESPONSE_BYTES, num_predict=binding.max_tokens,
                temperature=chat_temperature(binding.temperature),
                options={"num_ctx": chat_num_ctx(binding.model)}, keep_alive=CHAT_KEEP_ALIVE, think=think,
            )
        usage["status"] = "completed"
        for target, source in (("prompt_tokens", "prompt_eval_count"), ("generated_tokens", "eval_count")):
            value = result.get(source)
            usage[target] = value if type(value) is int and value >= 0 else None
    except asyncio.CancelledError:
        usage["status"] = "cancelled"
        raise
    except OllamaToolsUnsupported:
        usage["status"] = "tools_unsupported"  # DLQ-32: `_lifecycle_response` turns it into the fixed message
        raise
    except Exception:
        usage["status"] = "error"
        raise
    finally:
        usage["duration_ms"] = round((time.monotonic() - started) * 1000, 3)
    if allowed:
        # The harness also reads a tool call from a reply whose text is one JSON object, so ask
        # its own reader what this reply calls. A list of the tool_calls field alone would miss
        # that form, and the selection has to hold for both.
        called = _tools_called(result)
        if any(name not in allowed for name in called):
            _refuse_tool_not_offered(usage)
    return result


HARNESS = Harness(
    registry=HARNESS_REGISTRY,
    invoke_model=invoke_harness_model,
    store=HARNESS_STORE,
    runner=SHELL_RUNNER,
    event_sink=NoopEventSink(),
    model_timeout_seconds=NODE_TOTAL_TIMEOUT,
)

# ============================================================
# MEMORY STORAGE
# ============================================================

class PersistenceError(RuntimeError):
    """A change could not be written to disk, so it must not be reported as saved."""


PERSISTENCE_FAILED = "Changes could not be saved to disk"

# DLA-03: final I/O of the qualified file.read, file.write and file.append handlers.
from davellm_contained_io import ContainedFileTooLarge, contained_read_text, contained_write_text  # noqa: E402
from typing import Any, Union  # noqa: E402  (the first typing import sits above the pinned tool handlers)


STREAM_STOPPED = "Stopped before the reply finished"
STREAM_CONNECTION_LOST = "Connection to node lost"
STREAM_UNEXPECTED = "Unexpected error while streaming"
# DLQ-34: Ollama marks the last object of a streamed reply `done` and puts the statistics on it.
# A stream that closes without that object did not finish, whatever text it carried, so it is an
# ending like the three above.
STREAM_ENDED_EARLY = "Node ended the reply before it finished"


def keep_incomplete_reply(conversation: dict, partial: str, error: str, origin: Optional[dict] = None) -> str:
    """Save a reply the model stopped mid-way, marked incomplete, and return the error to report.

    Whitespace-only output saves nothing. Inline image data is redacted as in a normal reply.
    If the save fails, the in-memory message is dropped and the persistence error is returned.
    """
    partial = re.sub(r"data:image\/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9\/+=]+", "[image]", partial)
    if not partial.strip():
        return error
    messages = conversation.setdefault("messages", [])
    messages.append({"role": "assistant", "content": partial, "incomplete": True, "error": error, **({"origin": origin} if origin else {})})
    conversation["updated_at"] = datetime.now().isoformat()
    title_from_first_message(conversation)
    try:
        save_conversations(CONVERSATIONS)
    except PersistenceError:
        messages.pop()
        record_error("stream_partial", PERSISTENCE_FAILED)
        return PERSISTENCE_FAILED
    return error


def _write_json_atomically(path: Path, value: Any, label: str) -> None:
    """Atomic write for safety — prevents corruption on crash.

    A failure removes the partial temporary file and raises PersistenceError,
    so callers never acknowledge a change that is not on disk. Saves run one at
    a time (davellm_storage.write_store).
    """
    try:
        write_store(path, value)
    except OSError as e:
        print(f"⚠️ Failed to save {label}: {e}")
        raise PersistenceError(f"Failed to save {label}") from e


@app.exception_handler(PersistenceError)
async def persistence_error_handler(_request: Request, _exc: PersistenceError) -> JSONResponse:
    """A request whose change did not reach disk fails instead of acknowledging it."""
    return JSONResponse({"detail": PERSISTENCE_FAILED}, status_code=503)


# Ollama reports what a model can do in POST /api/show ("capabilities": ["completion",
# "vision", ...]). /api/tags does not, so names alone mislabel models such as
# qwen3.5 or gemma3. The lookup is bounded: a few models at a time, a short
# timeout each, at most SHOW_LOOKUP_LIMIT per inventory, and results cached
# per node and model. A failed lookup keeps the name guess and says so.
# DLQ-31: the same answer also carries the thinking values, the context size and the
# quantization, and the inventory publishes them with the capabilities list. A model
# whose lookup failed reads unknown (null), which is not the same as "cannot".
SHOW_LOOKUP_LIMIT = 32
SHOW_LOOKUP_CONCURRENCY = 4
SHOW_LOOKUP_TIMEOUT = 3.0
SHOW_CACHE_SECONDS = 600.0
SHOW_CAPABILITIES_CACHE: Dict[tuple, tuple] = {}
SHOW_LIST_LIMIT = 16
SHOW_THINKING_VALUE_LIMIT = 8
SHOW_TEXT_LIMIT = 32
SHOW_CONTEXT_LIMIT = 10**9
UNKNOWN_MODEL_DETAILS: Dict[str, Any] = {"thinking": None, "context_length": None, "quantization": None}


def show_capabilities(body: object) -> Optional[List[str]]:
    """The capabilities list from an /api/show body, or None when it has none."""
    capabilities = body.get("capabilities") if isinstance(body, dict) else None
    if not isinstance(capabilities, list) or not all(isinstance(item, str) for item in capabilities):
        return None
    return [item.lower() for item in capabilities]


def _show_text(value: object) -> Optional[str]:
    """A short printable string a node sent, or None. Nodes are not trusted to send well formed details."""
    if isinstance(value, str) and value == value.strip() and 0 < len(value) <= SHOW_TEXT_LIMIT and value.isprintable():
        return value
    return None


def show_thinking(body: dict) -> Optional[dict]:
    """The thinking control Ollama lists for a model: on and off switches, or named levels, never both.

    The values travel back to Ollama unchanged as ``think``, so they are kept exactly as sent.
    """
    thinking = body.get("thinking")
    values = thinking.get("values") if isinstance(thinking, dict) else None
    if not isinstance(values, list) or not 0 < len(values) <= SHOW_THINKING_VALUE_LIMIT:
        return None
    switches = all(isinstance(value, bool) for value in values)
    if not switches and not all(_show_text(value) is not None for value in values):
        return None
    default = thinking.get("default")
    if not (isinstance(default, bool) if switches else _show_text(default) is not None):
        default = None
    return {"values": list(values), "default": default}


def show_details(body: object) -> dict:
    """What an /api/show body says beyond capabilities; each part is None when missing or malformed."""
    details = dict(UNKNOWN_MODEL_DETAILS)
    if not isinstance(body, dict):
        return details
    details["thinking"] = show_thinking(body)
    info = body.get("model_info")
    architecture = info.get("general.architecture") if isinstance(info, dict) else None
    if isinstance(architecture, str):
        context = info.get(f"{architecture}.context_length")
        if isinstance(context, int) and not isinstance(context, bool) and 0 < context <= SHOW_CONTEXT_LIMIT:
            details["context_length"] = context
    described = body.get("details")
    if isinstance(described, dict):
        details["quantization"] = _show_text(described.get("quantization_level"))
    return details


async def apply_show_capabilities(node: "NodeConfig", models: List[dict]) -> None:
    """Set each model's ``vision`` and details from /api/show and record where they came from.

    ``capabilities_source`` is ``"ollama"`` when the node answered with a
    capabilities list, and ``"name"`` when it did not (lookup failed, timed
    out, was over the limit, or the node predates capabilities). In that case
    ``capabilities`` and the details are null: unknown, not absent.
    """
    now = time.monotonic()
    gate = asyncio.Semaphore(SHOW_LOOKUP_CONCURRENCY)

    def unknown(model: dict) -> None:
        model["capabilities_source"] = "name"
        model.update(capabilities=None, **UNKNOWN_MODEL_DETAILS)

    async def lookup(client: httpx.AsyncClient, model: dict) -> None:
        key = (node.url, model["id"])
        cached = SHOW_CAPABILITIES_CACHE.get(key)
        if cached is not None and now - cached[0] < SHOW_CACHE_SECONDS:
            capabilities = cached[1]
            details = cached[2] if len(cached) > 2 else UNKNOWN_MODEL_DETAILS
        else:
            capabilities, details = None, UNKNOWN_MODEL_DETAILS
            try:
                async with gate:
                    resp = await client.post(f"{node.url}/api/show", json={"model": model["id"]})
                if resp.is_success:
                    body = resp.json()
                    capabilities = show_capabilities(body)
                    details = show_details(body)
            except Exception:
                capabilities = None
            if capabilities is not None:
                SHOW_CAPABILITIES_CACHE[key] = (now, capabilities, details)
        if capabilities is None:
            unknown(model)
        else:
            model["vision"] = "vision" in capabilities
            model["capabilities_source"] = "ollama"
            listed = [item for item in capabilities if _show_text(item) is not None][:SHOW_LIST_LIMIT]
            model.update(capabilities=listed, **details)

    for model in models[SHOW_LOOKUP_LIMIT:]:
        unknown(model)
    async with httpx.AsyncClient(timeout=SHOW_LOOKUP_TIMEOUT) as client:
        await asyncio.gather(*(lookup(client, model) for model in models[:SHOW_LOOKUP_LIMIT]))


def new_conversation_record(user_id: str, project_id: Optional[str]) -> dict:
    """The record a first message creates; the size check (DL-ROUTE-05) sizes against it unsaved."""
    return {
        "title": DEFAULT_CONVO_TITLE,
        "messages": [],
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
        "user_id": user_id,
        "project_id": project_id,
        "system_prompt": None,
        "session_override": "",
        "instruction_mode": "layered",
    }


def title_from_first_message(conversation: dict) -> bool:
    """Title a chat still called "New Conversation" from its first message that has text (DLQ-25).

    Every chat path calls this where it saves, so a first message leaves the same title whether
    its reply completed, failed, was stopped, was only a tool call, or came from a redo or a tool
    run. A title the chat already has, from a rename or a template, is never changed. An image
    sent without text has nothing to make a title from, so the next message with text is used.
    Returns whether it set a title, for a caller that must undo it when the save fails.
    """
    if conversation.get("title") != DEFAULT_CONVO_TITLE:
        return False
    for message in conversation.get("messages") or []:
        content = message.get("content")
        if message.get("role") != "user" or message.get("type") == IMAGE_REF_TYPE or not isinstance(content, str):
            continue
        text = content.strip()
        if text and text != "[image]":
            conversation["title"] = text[:30] + ("..." if len(text) > 30 else "")
            return True
    return False


def get_history(conversation_id: str, user_id: str = "default", project_id: Optional[str] = None) -> List[dict]:
    """
    Retrieve conversation message history by ID.
    Auto-creates conversation with metadata if missing.
    """
    convo = CONVERSATIONS.setdefault(conversation_id, new_conversation_record(user_id, project_id))
    if convo.get("user_id") not in (None, user_id, "default"):
        raise HTTPException(403, "Forbidden: conversation not owned by user")
    convo["user_id"] = user_id
    if project_id:
        convo["project_id"] = project_id
    return convo["messages"]

def get_leading_system_messages(messages: List[dict]) -> List[dict]:
    """Return legacy instruction messages stored at the start of a conversation."""
    leading = []
    for message in messages:
        if message.get("role") != "system":
            break
        leading.append(message)
    return leading


def get_global_system_prompt() -> str:
    """Return the editable runtime default or the source-controlled fallback."""
    configured = SETTINGS.get("global_system_prompt")
    return configured if isinstance(configured, str) and configured.strip() else SYSTEM_PROMPT


def normalize_session_instructions(conversation: dict, project: dict) -> tuple[str, str]:
    """Map existing prompt snapshots into layered instructions without losing text."""
    if "session_override" in conversation:
        return (
            str(conversation.get("session_override") or ""),
            str(conversation.get("instruction_mode") or "layered"),
        )

    legacy_instructions = [
        message.get("content", "").strip()
        for message in get_leading_system_messages(conversation.get("messages", []))
        if message.get("content", "").strip()
    ]
    legacy_prompt = conversation.get("system_prompt") or (
        "\n\n".join(legacy_instructions) if legacy_instructions else ""
    )
    if not legacy_prompt:
        return "", "layered"

    global_default = get_global_system_prompt()
    project_prompt = str(project.get("system_prompt") or "")
    inherited_prompt = compose_system_instructions(
        global_default,
        project_prompt,
        "",
    )
    if legacy_prompt == inherited_prompt:
        return "", "layered"
    prefix = f"{inherited_prompt}\n\n"
    if legacy_prompt.startswith(prefix):
        candidate = legacy_prompt[len(prefix):]
        if compose_system_instructions(
            global_default,
            project_prompt,
            candidate,
        ) == legacy_prompt:
            return candidate, "layered"
    return str(legacy_prompt), "replace"


def compose_system_instructions(
    global_default: str,
    project_instructions: str,
    session_override: str,
    *,
    mode: str = "layered",
) -> str:
    """Compose one exact system message with visible lowest-to-highest precedence."""
    if mode == "replace" and session_override.strip():
        return session_override.strip()

    parts = [global_default.strip()]
    if project_instructions.strip():
        parts.append(f"PROJECT INSTRUCTIONS\n{project_instructions.strip()}")
    if session_override.strip():
        parts.append(f"SESSION OVERRIDE\n{session_override.strip()}")
    return "\n\n".join(part for part in parts if part)


def get_instruction_layers(conversation: dict, project: dict) -> dict:
    """Return editable layers and the exact effective system instruction text."""
    global_default = get_global_system_prompt()
    project_instructions = str(project.get("system_prompt") or "")
    session_override, mode = normalize_session_instructions(conversation, project)
    effective = compose_system_instructions(
        global_default,
        project_instructions,
        session_override,
        mode=mode,
    )
    return {
        "precedence": ["global_default", "project_instructions", "session_override"],
        "merge_rule": (
            "Later non-empty layers have higher precedence. Legacy replace mode keeps "
            "the prior session snapshot exact until it is saved or reverted."
        ),
        "mode": mode,
        "layers": {
            "global_default": {
                "label": "Global default",
                "content": global_default,
                "editable": True,
                "priority": 1,
            },
            "project_instructions": {
                "label": "Project instructions",
                "content": project_instructions,
                "editable": bool(project),
                "priority": 2,
            },
            "session_override": {
                "label": "Session override",
                "content": session_override,
                "editable": True,
                "priority": 3,
            },
        },
        "effective": effective,
        "character_count": len(effective),
        "token_estimate": estimate_tokens(effective),
    }


def resolve_conversation_system_prompt(conversation: dict, project: dict) -> str:
    """Resolve the exact active instruction text from the three visible layers."""
    if "session_override" not in conversation:
        session_override, mode = normalize_session_instructions(conversation, project)
        conversation["session_override"] = session_override
        conversation["instruction_mode"] = mode
    return get_instruction_layers(conversation, project)["effective"]


def is_empty_reply(message: dict) -> bool:
    """DLQ-112: a reply without a word. Older routers saved one when the model returned no text.

    A model reads it back and repeats it. A message that carries a tool call is not empty.
    """
    content = message.get("content")
    blank = not content or (isinstance(content, str) and not content.strip())
    return message.get("role") == "assistant" and blank and not message.get("tool_calls")


def chat_turns(messages: List[dict]) -> List[tuple[int, dict]]:
    """The turns of a chat a model reads, each with its place in the saved chat.

    Persisted legacy instructions at the start are left out (they are one of the instruction
    layers), and so are image references and reader-only keys, which are for the reader (DLQ-10),
    and replies without a word (DLQ-112).
    """
    legacy_count = len(get_leading_system_messages(messages))
    return [
        (place, {k: v for k, v in m.items() if k not in READER_ONLY_KEYS} if READER_ONLY_KEYS & m.keys() else m)
        for place, m in enumerate(messages[legacy_count:], legacy_count)
        if m.get("type") != IMAGE_REF_TYPE and not is_empty_reply(m)
    ]


def plan_prompt_history(messages: List[dict], conversation: Optional[dict] = None) -> HistoryPlan:
    """DLQ-91: which turns go word for word, and which the chat's summary has to stand for."""
    turns = [turn for _, turn in chat_turns(messages) if turn.get("role") != "system"]
    return plan_history(turns, (conversation or {}).get("memory"), estimate_tokens)


def prepare_history_for_prompt(
    messages: List[dict],
    conversation: Optional[dict] = None,
    plan: Optional[HistoryPlan] = None,
) -> List[dict]:
    """The history part of a prompt: later system messages, the summary, then the latest turns.

    It never calls a model. When the plan says that a summary is due, a note stands in its place,
    and a route that may ask the model puts the summary there with ``remember_history``.
    """
    plan = plan or plan_prompt_history(messages, conversation)
    system = [turn for _, turn in chat_turns(messages) if turn.get("role") == "system"]
    memory = plan.message(pending_note(len(plan.unread)) if plan.due else "")
    return [*system, *([memory] if memory else []), *plan.turns[plan.start:]]


def build_messages_for_node(
    system_prompt: str,
    history: List[dict],
    project_context: Optional[List[dict]] = None,
) -> List[dict]:
    """Build an Ollama payload with instructions before bounded project evidence."""
    return [
        {"role": "system", "content": system_prompt},
        *[dict(message) for message in (project_context or [])],
        *[dict(message) for message in history],
    ]


def build_project_messages_for_node(
    *,
    project_id: Optional[str],
    project: dict,
    model_id: str,
    output_reserve: int,
    query: str,
    system_prompt: str,
    history: List[dict],
    capture_brain: bool = False,
    window: Optional[int] = None,
) -> tuple[List[dict], dict]:
    """Assemble the P4 order and reserve exact room for all four components."""
    if not project_id:
        return build_messages_for_node(system_prompt, history), {}
    base_messages = build_messages_for_node(system_prompt, history)
    base_tokens = sum(content_token_count(message.get("content")) for message in base_messages)
    project_instruction_tokens = estimate_project_tokens(project.get("system_prompt") or "")
    non_project_tokens = max(0, base_tokens - project_instruction_tokens)
    # Every caller passes chat_num_ctx (the num_ctx it sends to Ollama); without it, the configured model window.
    context_window = window if window is not None else get_model_context_window(model_id)
    safety_margin = max(512, round(context_window * 0.05))
    available_project_tokens = (
        context_window
        - max(1, int(output_reserve or 2048))
        - safety_margin
        - non_project_tokens
    )
    assemble = (
        PROJECT_CONTEXT.capture_run_context if capture_brain
        else PROJECT_CONTEXT.build_context_messages
    )
    assembled = assemble(
        project_id,
        query=query,
        available_tokens=available_project_tokens,
    )
    return (
        build_messages_for_node(system_prompt, history, assembled["messages"]),
        {
            **assembled["budget"],
            "sources": assembled.get("sources"),
            **({"brain_revision": assembled["brain_revision"], "brain_digest": assembled["brain_digest"]} if capture_brain else {}),
            "model_context_window": context_window,
            "output_reserve": max(1, int(output_reserve or 2048)),
            "safety_margin": safety_margin,
            "non_project_tokens": non_project_tokens,
        },
    )

from davellm_memory import (  # DLQ-91, below the pinned tool handlers like the imports after it
    HistoryPlan, missing_note, next_batch, pending_note, plan_history, summary_request, summary_text, turns_digest,
)
from hmac import compare_digest  # below the tool handlers to preserve their qualified fingerprints
from davellm_ollama import (  # native /api/chat transport, kept below the handlers (see tests/test_tool_catalog_provenance.py)
    OllamaResponseError, OllamaStreamError, OllamaToolsUnsupported, model_is_loaded, ollama_chat, ollama_chat_bounded, ollama_image_data,
    ollama_load_model, ollama_loaded_models, ollama_tool_call_names, ollama_user_message,
)
# A streamed reply that keeps sending is never idle, so it has a wall clock of its own.
NODE_STREAM_TIMEOUT = _env_seconds("DAVE_NODE_STREAM_TIMEOUT", 3600.0)
from davellm_node_profiles import (
    NodeActivity, NodeProfile, estimate_prompt_tokens, parse_node_profiles, prompt_size_check,
    prompt_size_estimate, reads_only_new_message,
)

NODE_PROFILES: Dict[str, NodeProfile] = parse_node_profiles(os.getenv("DAVE_NODES"))  # DL-ROUTE-01, advisory only

def node_listing(node: NodeConfig) -> dict:
    """A GET /nodes entry: the configured node, plus its profile when it has one."""
    listing = node.model_dump()
    profile = NODE_PROFILES.get(node.id)
    if profile is not None:
        listing["profile"] = profile.model_dump()
    return listing

def reply_sources(context_budget: Optional[dict]) -> Optional[dict]:
    """DLQ-11: the project context names a reply used, or None when it used none."""
    sources = (context_budget or {}).get("sources") or {}
    if not (sources.get("brain_revision") or sources.get("files") or sources.get("artifacts")):
        return None
    return {
        "brain_revision": sources.get("brain_revision"),
        "files": list(sources.get("files") or []),
        "artifacts": list(sources.get("artifacts") or []),
    }

def chat_messages_for_node(
    *,
    project_id: Optional[str],
    project: dict,
    model_id: str,
    max_tokens: Optional[int],
    user_text: str,
    system_prompt: str,
    history: List[dict],
) -> tuple[List[dict], dict]:
    """The exact messages a streamed chat turn sends; ``/chat/size-check`` (DL-ROUTE-05) sizes the same ones."""
    return build_project_messages_for_node(
        project_id=project_id,
        project=project,
        model_id=model_id,
        output_reserve=max_tokens or 2048,
        query=user_text,
        system_prompt=system_prompt,
        history=history,
        window=chat_num_ctx(model_id),
    )

def prompt_size_warning(node: NodeConfig, model_id: str, messages: List[Dict]) -> Optional[dict]:
    """DL-ROUTE-02: waiting-status fields when this prompt is over the node's limit for the model."""
    return prompt_size_check(NODE_PROFILES.get(node.id), model_id, estimate_prompt_tokens(messages, estimate_tokens))

NODE_ACTIVITY = NodeActivity()  # DL-ROUTE-04: this router's requests in flight, keyed by node URL
NODE_PS_TIMEOUT = 2.0  # DL-ROUTE-03: the residency probe must never hold a chat up for long

def chat_prompt_key(
    model_id: str, conversation_id: str, project_id: Optional[str], raw_history: List[dict],
) -> Optional[str]:
    """What a plain chat leaves in the node's prompt cache, or ``None`` when the next turn cannot reuse it.

    Project chats retrieve new context each turn, and past 10 messages (``plan_history``) a
    summary is written and the history window slides, so either way the prompt's prefix changes.
    """
    unpinned = raw_history[len(get_leading_system_messages(raw_history)):]
    if project_id or len(unpinned) > 10:
        return None
    return f"{model_id}\n{conversation_id}"

async def waiting_status(
    node: NodeConfig, model_id: str, messages: List[Dict], others_in_flight: int, prefix_cached: bool,
) -> dict:
    """The stream's first event (DL-UX-01), with the DL-ROUTE hints that apply.

    ``model_loaded`` when the node answered ``/api/ps`` (03), ``others_in_flight`` when the node
    is busy with other replies and serves one at a time (04; a count, not a queue position), and
    ``prompt_tokens``/``prompt_token_limit`` when the prompt is over the node's limit (02).
    A follow-up in the conversation the node last served, with the model still loaded and
    nothing ahead, reads only its new message (Ollama reuses the cached prefix), so only
    that message counts toward the limit.
    """
    status: Dict[str, Any] = {"status": "waiting"}
    loaded = await ollama_loaded_models(node.url, timeout=NODE_PS_TIMEOUT)
    if loaded is not None:
        status["model_loaded"] = model_is_loaded(model_id, loaded)
    if others_in_flight:
        status["others_in_flight"] = others_in_flight
    warm = reads_only_new_message(prefix_cached, status.get("model_loaded"), others_in_flight)
    status.update(prompt_size_warning(node, model_id, messages[-1:] if warm else messages) or {})
    return {**status, "done": False}

CHAT_NUM_CTX_FLOOR = 8192  # smallest window that still leaves project context room after output and safety reserves

def _chat_num_ctx_cap() -> int:
    try:
        return max(CHAT_NUM_CTX_FLOOR, int(os.getenv("DAVE_CHAT_NUM_CTX", "16384")))
    except ValueError:
        return 16384

CHAT_NUM_CTX = _chat_num_ctx_cap()  # DL-CTX-01: context the router asks Ollama for; node app sliders no longer decide it
CHAT_KEEP_ALIVE = os.getenv("DAVE_CHAT_KEEP_ALIVE", "30m").strip() or None  # DL-KEEP-01: empty means server default

def node_complete_timeout() -> httpx.Timeout:
    """Non-streaming chat and the tool loop: each read within the total, connecting fails fast.

    httpx timeouts are per operation, so the wall clock is enforced elsewhere: ``total_timeout`` on
    ``/chat`` and the harness model-step timeout (``NODE_TOTAL_TIMEOUT``) in the tool loop.
    """
    return httpx.Timeout(NODE_TOTAL_TIMEOUT, connect=NODE_CONNECT_TIMEOUT)

def node_stream_timeout() -> httpx.Timeout:
    """Streaming chat: httpx bounds only the connect; OllamaChatStream enforces first-chunk and idle per line."""
    return httpx.Timeout(None, connect=NODE_CONNECT_TIMEOUT)

def stream_stats(metrics, first_token_seconds: float | None) -> dict | None:
    """DL-UX-01: the reply's speed for the UI, from Ollama's done-line metrics plus the router's time to first token."""
    if metrics is None:
        return None
    def rate(count, nanos):
        return round(count / (nanos / 1e9), 1) if count and nanos else None
    def secs(nanos):
        return round(nanos / 1e9, 2) if nanos else None
    stats = {
        "gen_tokens": metrics.eval_count,
        "gen_tps": rate(metrics.eval_count, metrics.eval_duration),
        "prompt_tokens": metrics.prompt_eval_count,
        "prompt_tps": rate(metrics.prompt_eval_count, metrics.prompt_eval_duration),
        "load_s": secs(metrics.load_duration),
        "total_s": secs(metrics.total_duration),
        "ttft_s": round(first_token_seconds, 2) if first_token_seconds is not None else None,
    }
    return {key: value for key, value in stats.items() if value is not None} or None

def chat_num_ctx(model_id: str) -> int:
    """The context window for plain chat with this model: its configured window, capped at DAVE_CHAT_NUM_CTX.

    build_project_messages_for_node budgets with the same number, so the router never
    assembles more than it asked Ollama to hold. Ollama still clamps a model to its own
    trained context (llama3 stays at 8192).
    """
    return min(get_model_context_window(model_id), CHAT_NUM_CTX)

def chat_node_options(node: NodeConfig, model_id: str) -> dict | None:
    """Ollama `options` for plain chat on this node/model, merged over num_predict/temperature.

    Every plain-chat call site, including the summary, goes through this hook so one
    model never alternates num_ctx values: a different Runner-level option forces a
    model reload.
    """
    return {"num_ctx": chat_num_ctx(model_id)}

def chat_keep_alive(conversation: dict | None) -> str | int | float | None:
    """Ollama `keep_alive` for plain chat: DAVE_CHAT_KEEP_ALIVE while a conversation is active.

    A call with no conversation and an empty setting send nothing, so the server default applies.
    The summary of a long chat runs on that chat's own model, so it counts as a call in one (DLQ-91).
    """
    return CHAT_KEEP_ALIVE if conversation is not None else None


def listed_thinking(node: NodeConfig, model_id: str) -> list | None:
    """The thinking values Ollama listed for this model, or None when the router holds no list."""
    cached = SHOW_CAPABILITIES_CACHE.get((node.url, model_id))
    thinking = cached[2].get("thinking") if cached is not None and len(cached) > 2 else None
    return thinking["values"] if thinking else None


# DLQ-33: fixed messages. They name no model, node or value.
THINKING_NOT_LISTED = (
    "This model does not list that thinking setting. Choose one it lists, or leave thinking at the model default."
)
THINKING_LEVELS_UNKNOWN = (
    "The router holds no thinking levels for this model, so it cannot send one. "
    "Load the node's models again, or leave thinking at the model default."
)


def thinking_refusal(node: NodeConfig, model_id: str, requested: bool | str | None) -> str | None:
    """Why this node cannot take an explicit thinking setting for the model, or None when it can (DLQ-33).

    Ollama lists a model's own values in `/api/show` (switches, or named levels) and falls back
    to the model default for a name it does not know, so a wrong value would pass silently. The
    router holds the same list (DLQ-31) and checks against it, with the exact type: `True` is
    not the name "true". Without a list a switch is passed on as before, and a named level is
    refused, because nothing names it.
    """
    if requested is None:
        return None
    listed = listed_thinking(node, model_id)
    if listed is None:
        return THINKING_LEVELS_UNKNOWN if isinstance(requested, str) else None
    offered = any(type(value) is type(requested) and value == requested for value in listed)
    return None if offered else THINKING_NOT_LISTED


def require_listed_thinking(node: NodeConfig, model_id: str, requested: bool | str | None) -> None:
    """Answer 422 for a thinking setting the model does not list, before any node call or save."""
    refusal = thinking_refusal(node, model_id, requested)
    if refusal:
        raise HTTPException(422, refusal)


def chat_thinking(node: NodeConfig, model_id: str, *, images: bool, requested: bool | str | None) -> bool | str | None:
    """Keep image answers within their output budget without changing text-chat defaults.

    Only disable thinking automatically when Ollama has reported that capability.
    Non-thinking models must not receive an unsupported think parameter. An explicit
    request can opt back into thinking for an image question that needs it. DLQ-33: the
    automatic off is sent only where off is a value the model lists, or where the router
    holds no list; a model that lists named levels only keeps its own default.
    """
    if requested is not None:
        return requested
    capabilities = SHOW_CAPABILITIES_CACHE.get((node.url, model_id))
    if images and capabilities is not None and "thinking" in capabilities[1]:
        listed = listed_thinking(node, model_id)
        if listed is None or any(value is False for value in listed):
            return False
    return None


# DLQ-58: Ollama's named thinking levels, in rising order. A name outside it is never called lower
# or higher than another, so a model that lists one is told only of what is known to be lower.
THINKING_LEVEL_ORDER = ("low", "medium", "high")


def lower_thinking(node: NodeConfig, model_id: str, sent: bool | str | None, thought: bool) -> list | None:
    """The thinking settings below the one a reply used, among those the model lists (DLQ-58).

    `sent` is the `think` value the node got, None for the model's own default, and `thought`
    says whether reasoning arrived. None means the router cannot tell, because it holds no list
    for the model. An empty list means there is nothing lower: no reasoning arrived, the model
    does not think, thinking was off or at the lowest level, the model lists no off value, or
    the level in use is not one of the known names. It reads what the last inventory lookup
    kept, as `chat_thinking` does, and never asks the node.
    """
    if not thought:
        return []
    cached = SHOW_CAPABILITIES_CACHE.get((node.url, model_id))
    if cached is None:
        return None
    thinking = cached[2].get("thinking") if len(cached) > 2 else None
    if thinking:
        listed, used = thinking["values"], thinking["default"] if sent is None else sent
    elif "thinking" in cached[1]:
        listed, used = [False, True], sent  # the plain switch of a model whose values the node did not list
    else:
        return []
    if any(value is False for value in listed):
        return [] if used is False else [False]
    if not isinstance(used, str) or used not in THINKING_LEVEL_ORDER:
        return []
    return [level for level in THINKING_LEVEL_ORDER[:THINKING_LEVEL_ORDER.index(used)] if level in listed]


def output_limit_error(lower: list | None) -> str:
    """The router's sentence for a reply that used its whole output limit before any answer (DLQ-58).

    It names request fields for a client that sets them, and gives only advice the model allows:
    `lower` is what `lower_thinking` found. With no list held the sentence is the one it always
    was, because a switch is passed on for such a model.
    """
    if lower is None or any(value is False for value in lower):
        advice = "Disable thinking or increase max_tokens."
    elif lower:
        advice = "Lower thinking or increase max_tokens."
    else:
        advice = "Increase max_tokens."
    return f"Model reached its output limit before producing an answer. {advice}"


def empty_output_limit_error(
    content: str, tool_calls: Sequence[dict], done_reason: str | None,
    *, node: NodeConfig, model_id: str, sent: bool | str | None, thought: bool,
) -> dict | None:
    """A generation limit reached before an answer is a failure, not an empty success.

    DLQ-58: the fields of the error event a stream sends for it. `error` is the sentence, which
    `/chat` answers with 422. `reason` names this ending for a client that words it itself, and
    `lower_thinking` is what such a client can offer its reader.
    """
    if done_reason == "length" and not content.strip() and not tool_calls:
        lower = lower_thinking(node, model_id, sent, thought)
        return {"error": output_limit_error(lower), "reason": "output_limit", "lower_thinking": lower}
    return None


def error_event(error: str, output_limit: dict | None = None) -> str:
    """The error event of a stream; token, notice and terminal events are unchanged.

    DLQ-58: the output limit's own fields go only with its own sentence, so an error that took
    its place after it was found (a save or a close that failed) is sent as it always was.
    DLQ-73, DLQ-113: text the router did not keep is named by a reason, because there is nothing
    a client could offer to continue or regenerate.
    """
    extra = output_limit if output_limit is not None and output_limit["error"] == error else {}
    if error == REPLY_NOT_KEPT:
        extra = {"reason": "not_kept"}
    return f"data: {json.dumps({**extra, 'error': error, 'done': True})}\n\n"

V1_DEFAULT_TEMPERATURE = 1.0  # what Ollama's OpenAI layer substituted for an absent or null `temperature`

def chat_temperature(requested: float | None) -> float:
    """`options.temperature` for `/chat` and `/chat/stream`: the request value, or the old `/v1` default.

    ChatRequest.temperature is Optional, so a client may POST `"temperature": null`. The
    OpenAI-compatible `/v1` transport forwarded that null and Ollama replaced it with 1.0;
    the native endpoint would fall through to the Modelfile default instead, so the same
    substitution happens here and the request samples exactly as it did before 01a.
    `max_tokens: null` needs no equivalent: `/v1` omitted `num_predict` for it, as the
    helper does. The summary passes its fixed 0.3 and never comes through here.
    """
    return V1_DEFAULT_TEMPERATURE if requested is None else requested

TOOL_CALL_ONLY_REASON = "tool_call_only"
_NOTICE_TOOL_NAME = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_NOTICE_TOOL_LIMIT = 4

def tool_call_only_notice(content: str, tool_calls: Sequence[dict]) -> dict | None:
    """The notice for a plain-chat reply that is only a tool call, or None for any other reply.

    Plain chat sends no tools and runs none, yet a model can answer with blank
    content and a `message.tool_calls` entry (gpt-oss:20b emits a hallucinated
    `browser.run`). Persisting that as an empty assistant turn showed a blank
    bubble and taught every later turn in the conversation to answer lookups
    the same way, so `chat` and `chat_stream` persist no assistant message for
    it and return this notice instead. A reply with any visible content, or
    with no tool calls, returns None and keeps the existing contract.

    Tool names come from the model, so only plain identifiers are echoed (at
    most four, deduplicated) and arguments are never quoted.
    """
    if content.strip() or not tool_calls:
        return None
    tools: List[str] = []
    for name in ollama_tool_call_names(tool_calls):
        if _NOTICE_TOOL_NAME.fullmatch(name) and name not in tools:
            tools.append(name)
    tools = tools[:_NOTICE_TOOL_LIMIT]
    attempted = f" ({', '.join(tools)})" if tools else ""
    return {
        "notice": (
            f"The model tried to use a tool{attempted} instead of replying. Plain chat can't run "
            "tools, so no reply was saved. Select a tool from the Tools menu and send again."
        ),
        "reason": TOOL_CALL_ONLY_REASON,
        "tools": tools,
    }

SUMMARY_TIMEOUT = 120.0  # wall clock for one send; the model may have to load first, as for a reply
SUMMARY_NUM_PREDICT = 800  # well above the 200 words asked for: a summary that is cut off is not used
SUMMARY_INPUT_TOKENS = 4096


def summary_input_chars(model_id: str) -> int:
    return 3 * min(SUMMARY_INPUT_TOKENS, chat_num_ctx(model_id) // 2)


def summary_thinking(node: NodeConfig, model_id: str) -> bool | str | None:
    """The least thinking the model lists, so that a summary's small output limit goes to its text."""
    think = chat_thinking(node, model_id, images=True, requested=None)
    if think is None:
        listed = listed_thinking(node, model_id) or []
        think = next((level for level in THINKING_LEVEL_ORDER if level in listed), None)
    return think


async def write_history_summary(
    node: NodeConfig, model_id: str, previous: str, turns: List[dict], seconds: float = SUMMARY_TIMEOUT,
) -> str:
    """Ask the chat's own model for a summary of ``turns``. An empty string means there is none.

    It runs on the event loop without holding it, and a Stop ends the request at the node too.
    """
    try:
        with NODE_ACTIVITY.track(node.url):  # DL-ROUTE-04
            async with asyncio.timeout(seconds):
                async with ollama_chat(
                    node.url, model_id, summary_request(previous, turns, summary_input_chars(model_id)),
                    stream=True, timeout=node_stream_timeout(),
                    first_chunk_timeout=NODE_FIRST_CHUNK_TIMEOUT, idle_timeout=NODE_IDLE_TIMEOUT,
                    num_predict=SUMMARY_NUM_PREDICT, temperature=0.3,
                    options=chat_node_options(node, model_id),
                    keep_alive=chat_keep_alive({}),  # as for a chat: it is the same loaded model
                    think=summary_thinking(node, model_id),
                ) as stream:
                    async for _ in stream:
                        pass
        # Text cut off by the output limit would stand for messages it never got to, so it is not used.
        if stream.completed and stream.done_reason != "length" and stream.content.strip():
            return stream.content.strip()
        record_error("history_summary", "The model wrote no whole summary")
    except Exception as exc:
        record_error("history_summary", type(exc).__name__)
    return ""


async def remember_history(
    conversation_id: str, conversation: Optional[dict], plan: HistoryPlan, node: NodeConfig, model_id: str,
) -> dict:
    """Write the summary a plan is due and return the system message that carries it (DLQ-91).

    A chat with more older turns than one request holds is summarized in steps, each on top of the
    one before. Every step is kept with the chat, so a step that fails or runs out of time costs
    only itself: the model is told how many messages it does not have, and the next send goes on
    from there. A step is kept only while the chat still holds the turns it was made from: a chat
    that was cleared, deleted or changed while the model wrote keeps nothing of it. The caller
    saves the chat.
    """
    clock = asyncio.get_running_loop().time
    end = clock() + SUMMARY_TIMEOUT
    text, covers = plan.summary, plan.covers

    def kept() -> bool:
        return conversation is not None and CONVERSATIONS.get(conversation_id) is conversation

    while covers < plan.start and (left := end - clock()) > 0:
        batch = next_batch(text, plan.turns[covers:plan.start], summary_input_chars(model_id))
        written = await write_history_summary(node, model_id, text, batch, left)
        if not written:
            break
        text, covers = written, covers + len(batch)
        digest = turns_digest(plan.turns[:covers])
        if kept():
            now = [turn for _, turn in chat_turns(conversation.get("messages") or []) if turn.get("role") != "system"]
            if turns_digest(now[:covers]) == digest:
                conversation["memory"] = {
                    "text": text, "covers": covers, "digest": digest,
                    "model": model_id, "node_id": node.id, "at": datetime.now().isoformat(),
                }
                for key in ("summary", "last_summary_at"):  # of older routers
                    conversation.pop(key, None)
    missing = plan.start - covers
    if kept():
        conversation.pop("memory_failed", None)
        if missing:
            conversation["memory_failed"] = True
    written_plan = HistoryPlan(plan.turns, plan.start, covers, text, False)
    return written_plan.message(missing_note(missing) if missing else "")


def put_memory(messages: List[dict], plan: HistoryPlan, memory: dict) -> None:
    """Put a summary where ``prepare_history_for_prompt`` left its note."""
    note = plan.message(pending_note(len(plan.unread)))
    messages[messages.index(note)] = memory


def conversation_memory(conversation: dict) -> Optional[dict]:
    """Where the model's word for word memory of a chat starts, for the page's marker (DLQ-91).

    ``from_index`` is the place, in the saved chat, of the first message the next send carries word
    for word; everything before it reaches the model as a summary. ``failed`` says that the last try
    to write that summary failed. None means that the next send carries the whole chat.
    """
    placed = [item for item in chat_turns(conversation.get("messages") or []) if item[1].get("role") != "system"]
    plan = plan_history(
        [*(turn for _, turn in placed), {"role": "user", "content": ""}], conversation.get("memory"), estimate_tokens,
    )
    if not plan.start:
        return None
    return {"from_index": placed[plan.start][0], "failed": bool(conversation.get("memory_failed"))}


def clear_history(conversation_id: str):
    """Clear a specific conversation history."""
    if conversation_id in CONVERSATIONS:
        del CONVERSATIONS[conversation_id]
        save_conversations(CONVERSATIONS)

def assert_convo_owner(conversation_id: str, user_id: str):
    convo = CONVERSATIONS.get(conversation_id)
    if not convo:
        raise HTTPException(404, f"Conversation '{conversation_id}' not found")
    owner = convo.get("user_id") or "default"
    if owner != user_id:
        raise HTTPException(403, "Forbidden: conversation not owned by user")

# ============================================================
# REQUEST/RESPONSE MODELS
# ============================================================

from pydantic import StrictBool, StrictStr  # noqa: E402  (kept below the pinned tool handlers)

# DLQ-33: a thinking setting is Ollama's `think`: a switch, or one of the model's own named levels.
# Strict types keep numbers out (Ollama does not take them) and keep "true" a name, not a switch.
ThinkSetting = Optional[Union[StrictBool, StrictStr]]


def checked_think_setting(value: bool | str | None) -> bool | str | None:
    """A named level must look like the names the inventory keeps (`_show_text`): short and printable."""
    if isinstance(value, str) and _show_text(value) is None:
        raise ValueError("think must be true, false or one of the model's thinking levels")
    return value


class ChatRequest(BaseModel):
    conversation_id: str
    prompt: str = ""
    model: Optional[str] = None
    max_tokens: Optional[int] = 2048
    think: ThinkSetting = None

    _think_shape = field_validator("think")(checked_think_setting)

    @field_validator("prompt")
    @classmethod
    def validate_prompt_length(cls, v: str) -> str:
        if len(v) > 100_000:
            raise ValueError("Prompt exceeds 100,000 character limit")
        return v
    temperature: Optional[float] = 0.7
    images: Optional[List[str]] = None
    node_id: Optional[str] = None
    # DLQ-17: "auto" lets the router pick, among nodes that list the model, the one that can answer
    # soonest. The chosen node_id stays the default and the fallback; "manual" never changes it.
    node_policy: Literal["manual", "auto"] = "manual"
    project_id: Optional[str] = None

MAX_CHAT_IMAGES = 8
MAX_CHAT_IMAGES_SIZE = 4 * MAX_IMAGE_SIZE


def check_chat_images(images: Optional[List[str]]) -> None:
    """Refuse too many images, one that is too large, or too much of them together."""
    if not images:
        return
    if len(images) > MAX_CHAT_IMAGES:
        raise HTTPException(400, f"Too many images (max {MAX_CHAT_IMAGES})")
    if any(len(image) > MAX_IMAGE_SIZE for image in images):
        raise HTTPException(400, f"Image too large (max {MAX_IMAGE_SIZE // 1024 // 1024}MB base64)")
    if sum(map(len, images)) > MAX_CHAT_IMAGES_SIZE:
        raise HTTPException(400, f"Images too large together (max {MAX_CHAT_IMAGES_SIZE // 1024 // 1024}MB base64)")


# ============================================================
# LOCAL IMAGE GENERATION (kept below the pinned tool handlers)
# ============================================================
from davellm_comfy import (
    ComfyCancelled,
    ComfyError,
    ImageSpec,
    QualityPass,
    SUPPORTED_SAMPLERS,
    SUPPORTED_SCHEDULERS,
    data_url as image_data_url,
    generate as comfy_generate,
    is_loopback_url as comfy_is_loopback_url,
    new_seed as new_image_seed,
    status as comfy_status,
    upload_image as comfy_upload_image,
    workflow_version as comfy_workflow_version,
)  # noqa: E402
import base64  # noqa: E402
import logging  # noqa: E402
import davellm_image_export as image_export
import davellm_image_policy as image_policy
import davellm_image_presets as image_presets
from davellm_image_jobs import JobNotFound, JobQueue, QueueFull
from davellm_image_store import ImageNotFound, ImageStore, parse_retention_days
# DLQ-43: prompts, source images and results pass through ComfyUI, so its address has to be on this
# machine. Any other address is refused when the router starts: one log line, the address is dropped
# so that no later code can reach it, the image routes answer IMAGE_GENERATOR_NOT_LOCAL, and the rest
# of the router is as it was. DAVE_COMFY_ALLOW_REMOTE is the named way to allow another host.
IMAGE_GENERATOR_NOT_LOCAL = (
    "Image generation is off: DAVE_COMFY_URL must be an http address on localhost or a loopback IP, "
    "such as http://127.0.0.1:8188. Set DAVE_COMFY_ALLOW_REMOTE=true to send prompts and images to "
    "another host."
)
COMFY_URL = os.getenv("DAVE_COMFY_URL", "http://127.0.0.1:8188").rstrip("/")
COMFY_REFUSAL: Optional[str] = None
if not comfy_is_loopback_url(COMFY_URL):
    if _env_flag("DAVE_COMFY_ALLOW_REMOTE"):
        logging.getLogger("dave_llm").warning(
            "DAVE_COMFY_ALLOW_REMOTE is set and DAVE_COMFY_URL is not a loopback address: prompts, "
            "source images and results leave this machine."
        )
    else:
        COMFY_URL, COMFY_REFUSAL = "", IMAGE_GENERATOR_NOT_LOCAL
        logging.getLogger("dave_llm").warning(COMFY_REFUSAL)
COMFY_CHECKPOINT = os.getenv("DAVE_COMFY_CHECKPOINT", "sd_xl_turbo_1.0_fp16.safetensors")
# Generated images stay on this host: <DAVE_DATA_DIR>/images unless DAVE_IMAGE_DIR moves them.
IMAGE_STORE = ImageStore(
    Path(os.getenv("DAVE_IMAGE_DIR") or (BASE_DIR / "images")),
    parse_retention_days(os.getenv("DAVE_IMAGE_RETENTION_DAYS")),
)
IMAGE_LIMITS = image_policy.load_limits()
# Text model used by Enhance prompt. DLQ-43: with none set here or in the request, Enhance answers
# IMAGE_ENHANCE_NO_MODEL and asks no node. It used to take the first installed model by name, which
# can be one too large to share the GPU with ComfyUI.
IMAGE_ENHANCE_MODEL = (os.getenv("DAVE_IMAGE_ENHANCE_MODEL") or "").strip() or None
IMAGE_ENHANCE_NO_MODEL = (
    "Enhance prompt has no model set. Set DAVE_IMAGE_ENHANCE_MODEL to a text model that fits beside "
    "the image generator, then restart the router."
)
# One worker thread: at most one image job on the GPU at a time.
IMAGE_QUEUE = JobQueue(max_queued=16, cancelled_error=ComfyCancelled)
IMAGE_PRESETS = image_presets.PresetStore(BASE_DIR / "image_presets.json")
MAX_SOURCE_IMAGE_BYTES = 8 * 1024 * 1024


class ImageQualityOptions(BaseModel):
    scale: float = Field(default=1.5, ge=1.0, le=2.0)
    steps: int = Field(default=4, ge=1, le=50)
    denoise: float = Field(default=0.45, ge=0.1, le=0.9)


class ImagePolicyFields(BaseModel):
    prompt_behavior: Literal["suggest", "review", "auto"] = image_policy.DEFAULT_PROMPT_BEHAVIOR
    approval_mode: Literal["always", "material", "none"] = image_policy.DEFAULT_APPROVAL_MODE
    approved: bool = False
    accept_reduction: bool = False


class ImageGenerateRequest(ImagePolicyFields):
    prompt: str = Field(min_length=1, max_length=4000)
    structured_prompt: Optional[str] = Field(default=None, min_length=1, max_length=4000)
    negative_prompt: str = Field(default="", max_length=2000)
    enhanced: bool = False
    width: int = Field(default=768, ge=256, le=2048, multiple_of=64)
    height: int = Field(default=768, ge=256, le=2048, multiple_of=64)
    steps: int = Field(default=4, ge=1, le=50)
    cfg: float = Field(default=1.0, ge=0.0, le=10.0)
    sampler: str = "euler"
    scheduler: str = "auto"
    seed: Optional[int] = Field(default=None, ge=0, lt=2**63)
    save: bool = True
    # Image to image and inpainting. The source is a saved library image or an
    # uploaded PNG/JPEG data URL; the mask is a PNG data URL (white = repaint).
    mode: Literal["txt2img", "img2img", "inpaint"] = "txt2img"
    strength: float = Field(default=0.6, gt=0.0, le=1.0)
    source_image_id: Optional[str] = Field(default=None, max_length=40)
    source_image: Optional[str] = Field(default=None, max_length=12_000_000)
    mask: Optional[str] = Field(default=None, max_length=12_000_000)
    style_preset: Optional[str] = Field(default=None, max_length=40)
    # Variations (POST /image/jobs only): queue this many seeds, one after another.
    count: int = Field(default=1, ge=1, le=4)

    @field_validator("sampler")
    @classmethod
    def _sampler_supported(cls, value: str) -> str:
        if value not in SUPPORTED_SAMPLERS:
            raise ValueError(f"sampler must be one of {', '.join(SUPPORTED_SAMPLERS)}")
        return value

    @field_validator("scheduler")
    @classmethod
    def _scheduler_supported(cls, value: str) -> str:
        if value not in SUPPORTED_SCHEDULERS:
            raise ValueError(f"scheduler must be one of {', '.join(SUPPORTED_SCHEDULERS)}")
        return value


class ImageQualityRequest(ImagePolicyFields):
    quality: ImageQualityOptions = Field(default_factory=ImageQualityOptions)
    save: bool = True
    background: bool = False


class ImageLibraryUpdate(BaseModel):
    favorite: Optional[bool] = None
    collections: Optional[List[str]] = Field(default=None, max_length=20)


class ImageExportRequest(BaseModel):
    ids: List[str] = Field(min_length=1, max_length=200)
    metadata: Literal["embed", "strip"] = "embed"


class ImagePresetsUpdate(BaseModel):
    styles: Optional[List[dict]] = None
    negatives: Optional[List[dict]] = None


class ImageEnhanceRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    prompt_behavior: Literal["suggest", "review", "auto"] = image_policy.DEFAULT_PROMPT_BEHAVIOR
    node_id: Optional[str] = None
    model: Optional[str] = None


class ImagePurgeRequest(BaseModel):
    confirm: str

class RoutePreferences(BaseModel):
    max_cost: Optional[float] = None
    min_quality: Optional[float] = None
    require_vision: Optional[bool] = None

class RouteDecisionResponse(BaseModel):
    model_id: str
    confidence: float
    estimated_cost: float
    reason: Optional[str] = None

class FeedbackEntry(BaseModel):
    model_id: str
    score: int  # -1, 0, 1
    prompt: Optional[str] = ""
    response: Optional[str] = ""
    conversation_id: Optional[str] = None
    complexity: Optional[float] = None

class ChatResponse(BaseModel):
    response: str
    node: str
    conversation_id: str
    message_count: int
    model: Optional[str] = None
    sources: Optional[dict] = None  # DLQ-11: only on project replies (the route excludes unset fields)

class ConversationInfo(BaseModel):
    conversation_id: str
    title: str
    message_count: int
    last_message: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    project_id: Optional[str] = None
    system_prompt: Optional[str] = None

class RenameRequest(BaseModel):
    title: str

class TemplateConversationRequest(BaseModel):
    template_name: str
    project_id: Optional[str] = None

class ModelDownloadRequest(BaseModel):
    url: str
    dest_path: Optional[str] = None

class ProjectCreate(BaseModel):
    output_directory: Optional[str] = None
    name: str
    system_prompt: Optional[str] = None
    preferred_model: Optional[str] = None
    preferred_node: Optional[str] = None
    max_budget: Optional[float] = None
    description: Optional[str] = None
    context_budget_tokens: Optional[int] = Field(default=16_384, ge=1_024, le=262_144)
    archived: bool = False

class ProjectResponse(BaseModel):
    project_id: str
    output_directory: Optional[str] = None
    name: str
    system_prompt: Optional[str] = None
    preferred_model: Optional[str] = None
    preferred_node: Optional[str] = None
    max_budget: Optional[float] = None
    created_at: Optional[str] = None
    user_id: Optional[str] = None
    description: Optional[str] = None
    notepad: str = ""
    context_budget_tokens: int = 16_384
    archived: bool = False

class ProjectUpdate(BaseModel):
    output_directory: Optional[str] = None
    name: Optional[str] = None
    system_prompt: Optional[str] = None
    preferred_model: Optional[str] = None
    preferred_node: Optional[str] = None
    max_budget: Optional[float] = None
    description: Optional[str] = None
    context_budget_tokens: Optional[int] = Field(default=None, ge=1_024, le=262_144)
    archived: Optional[bool] = None

class ResyncRequest(BaseModel):
    project_id: Optional[str] = None


class InstructionUpdate(BaseModel):
    global_default: Optional[str] = None
    project_instructions: Optional[str] = None
    session_override: Optional[str] = None

    @field_validator("global_default", "project_instructions", "session_override")
    @classmethod
    def validate_instruction_size(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and len(value) > 100_000:
            raise ValueError("Instruction layer exceeds 100,000 characters")
        return value


class NotepadUpdate(BaseModel):
    content: str

    @field_validator("content")
    @classmethod
    def validate_notepad_size(cls, value: str) -> str:
        if len(value) > 200_000:
            raise ValueError("Notepad exceeds 200,000 characters")
        return value


class BrainUpdate(BaseModel):
    pinned_text: Optional[str] = None
    active_text: Optional[str] = None
    recent_text: Optional[str] = None
    compact_threshold: Optional[int] = Field(default=None, ge=128, le=262_144)
    expected_revision: Optional[int] = Field(default=None, ge=1)

    @field_validator("pinned_text", "active_text", "recent_text")
    @classmethod
    def validate_brain_text(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and len(value) > 1_000_000:
            raise ValueError("A BRAIN tier exceeds 1,000,000 characters")
        return value


class ArtifactUpdate(BaseModel):
    pinned: Optional[bool] = None
    archived: Optional[bool] = None
    title: Optional[str] = Field(default=None, max_length=300)


class ProjectFileUpdate(BaseModel):
    attached: bool


class ProjectAttachmentUpdate(BaseModel):
    project_id: Optional[str] = None


class ProjectContextPreviewRequest(BaseModel):
    query: str = Field(default="", max_length=1_000_000)
    conversation_id: Optional[str] = None
    model: Optional[str] = None
    max_tokens: int = Field(default=2_048, ge=1, le=262_144)


class ChatSizeCheckRequest(BaseModel):
    """A draft the composer is about to send (DL-ROUTE-05); the fields mirror ``ChatRequest``."""
    conversation_id: Optional[str] = None
    prompt: str = Field(default="", max_length=100_000)
    node_id: str
    model: str
    project_id: Optional[str] = None
    max_tokens: Optional[int] = Field(default=2048, ge=1, le=262_144)


class MemorySearchRequest(BaseModel):
    """The message text to match; it travels in the body so it never reaches a URL or access log."""
    query: str = Field(default="", max_length=100_000)


class AgentRunRequest(BaseModel):
    messages: List[Dict]
    node_id: str
    model: str
    max_tokens: int = Field(default=2048, ge=1)
    temperature: float = 0.7
    step_limit: int = DEFAULT_STEP_LIMIT
    error_budget: int = DEFAULT_ERROR_BUDGET
    approved_tools: List[str] = Field(default_factory=list)

    @field_validator("messages")
    @classmethod
    def validate_messages(cls, value: List[Dict]) -> List[Dict]:
        if not value:
            raise ValueError("At least one message is required")
        if len(value) > 200:
            raise ValueError("Message array exceeds 200 entries")
        if len(json.dumps(value, ensure_ascii=False)) > 1_000_000:
            raise ValueError("Message payload exceeds 1,000,000 characters")
        allowed_roles = {"system", "user", "assistant", "tool"}
        for index, message in enumerate(value):
            if message.get("role") not in allowed_roles:
                raise ValueError(f"messages[{index}] has an unsupported role")
            if "content" not in message and "tool_calls" not in message:
                raise ValueError(
                    f"messages[{index}] requires content or tool_calls"
                )
        return value

    @field_validator("step_limit")
    @classmethod
    def validate_step_limit(cls, value: int) -> int:
        if not 1 <= value <= 32:
            raise ValueError("step_limit must be between 1 and 32")
        return value

    @field_validator("error_budget")
    @classmethod
    def validate_error_budget(cls, value: int) -> int:
        if not 1 <= value <= 8:
            raise ValueError("error_budget must be between 1 and 8")
        return value


class AgentResumeRequest(BaseModel):
    run_id: str = Field(min_length=1, max_length=128)
    call_id: str = Field(min_length=1, max_length=256)
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision: Literal["approve", "deny"]


# DL-TOOLUX-01 A3: DaveHarness counts every failed call; a guessed path or node alias that the
# model can correct should not end a UI run at the second miss, so the product default is 4.
LIFECYCLE_ERROR_BUDGET = 4


class LifecycleRunRequest(BaseModel):
    messages: List[Dict]
    node_id: str = Field(min_length=1, max_length=128)
    model: str = Field(min_length=1, max_length=128)
    project_id: Optional[str] = Field(default=None, max_length=128)
    conversation_id: Optional[str] = Field(default=None, max_length=128)
    max_tokens: int = Field(default=2048, ge=1, le=262_144)
    temperature: float = Field(default=0.7, ge=0, le=2)
    step_limit: int = Field(default=8, ge=1, le=32)
    error_budget: int = Field(default=LIFECYCLE_ERROR_BUDGET, ge=1, le=8)
    selected_tools: List[str] = Field(default_factory=list, max_length=124)
    max_input_tokens: Optional[int] = Field(default=None, ge=1, le=262_144, strict=True)
    total_wall_seconds: float = Field(default=900.0, ge=0.1, le=900.0, allow_inf_nan=False, strict=True)

    @field_validator("messages")
    @classmethod
    def validate_messages(cls, value: List[Dict]) -> List[Dict]:
        return AgentRunRequest.validate_messages(value)


class LifecycleDecisionRequest(BaseModel):
    call_id: str = Field(min_length=1, max_length=256)
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    definition_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    permission: str = Field(min_length=1, max_length=80)
    nonce: str = Field(min_length=1, max_length=128)
    decision: Literal["approve", "reject"]


BRAIN_COMPACTION_QUEUE: asyncio.Queue[str] = asyncio.Queue()
BRAIN_COMPACTION_PENDING: set[str] = set()
BACKGROUND_TASKS: list[asyncio.Task] = []


def context_http_error(exc: ProjectContextError) -> HTTPException:
    if isinstance(exc, RevisionConflictError):
        return HTTPException(409, str(exc))
    if isinstance(exc, ContextBudgetError):
        return HTTPException(422, str(exc))
    return HTTPException(400, str(exc))


def backfill_project_artifacts(project_id: str, user_id: str) -> None:
    """Make existing assistant outputs retrievable without rewriting conversations."""
    get_project(project_id, user_id)
    for conversation_id, conversation in CONVERSATIONS.items():
        if conversation.get("user_id", "default") != user_id:
            continue
        if conversation.get("project_id") != project_id:
            continue
        for index, message in enumerate(conversation.get("messages", [])):
            if message.get("role") != "assistant" or not isinstance(message.get("content"), str):
                continue
            PROJECT_CONTEXT.add_artifact(
                project_id,
                title=conversation.get("title") or "Assistant output",
                body=message["content"],
                conversation_id=conversation_id,
                source_message_index=index,
            )


def capture_project_artifact(
    project_id: Optional[str],
    conversation_id: str,
    message_index: int,
    body: str,
) -> None:
    if not project_id or not body:
        return
    try:
        conversation = CONVERSATIONS.get(conversation_id, {})
        PROJECT_CONTEXT.add_artifact(
            project_id,
            title=conversation.get("title") or "Assistant output",
            body=body,
            conversation_id=conversation_id,
            source_message_index=message_index,
        )
    except ProjectContextError as exc:
        record_error("artifact_capture", str(exc))


def enqueue_brain_compaction(project_id: str) -> bool:
    if project_id in BRAIN_COMPACTION_PENDING:
        return False
    BRAIN_COMPACTION_PENDING.add(project_id)
    BRAIN_COMPACTION_QUEUE.put_nowait(project_id)
    return True


async def brain_compaction_worker() -> None:
    """Compact queued projects and reconcile threshold crossings once per day."""
    reconciliation_interval = 86_400
    next_reconciliation = time.monotonic() + reconciliation_interval
    while True:
        queued_project: Optional[str] = None
        try:
            timeout = max(0.0, next_reconciliation - time.monotonic())
            queued_project = await asyncio.wait_for(
                BRAIN_COMPACTION_QUEUE.get(),
                timeout=timeout,
            )
            await asyncio.to_thread(PROJECT_CONTEXT.compact_brain, queued_project)
        except asyncio.TimeoutError:
            pass
        except asyncio.CancelledError:
            raise
        except ProjectContextError as exc:
            record_error("brain_compaction", str(exc))
        except Exception as exc:
            record_error("brain_compaction", str(exc))
        finally:
            if queued_project is not None:
                BRAIN_COMPACTION_PENDING.discard(queued_project)
                BRAIN_COMPACTION_QUEUE.task_done()
        if time.monotonic() >= next_reconciliation:
            try:
                await asyncio.to_thread(
                    PROJECT_CONTEXT.purge_expired_brains,
                    BRAIN_RECOVERY_DAYS,
                )
                for project_id in list(PROJECTS):
                    try:
                        brain = PROJECT_CONTEXT.get_brain(project_id)
                        if brain["should_compact"]:
                            enqueue_brain_compaction(project_id)
                    except ProjectContextError as exc:
                        record_error("brain_reconcile", str(exc))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                record_error("brain_reconcile", str(exc))
            finally:
                next_reconciliation = time.monotonic() + reconciliation_interval

# ============================================================
# ROUTES
# ============================================================

@app.get("/health")
def health(request: Request, response: Response):
    """Public process readiness only; operational details require authentication."""
    proof = backend_proof(request)
    if proof:
        response.headers["X-Dave-Proof"] = proof
    return {
        "status": "ok",
        "version": PRODUCT_VERSION,
    }           

@app.get("/nodes")
def list_nodes(_auth=Depends(require_api_key)):
    """List all configured Ollama nodes, with their capability profiles (DL-ROUTE-01)."""
    return [node_listing(n) for n in NODE_CONFIGS]

@app.get("/nodes/status")
async def get_all_nodes_status(_auth=Depends(require_api_key)):
    """Get real-time status and latency for all nodes."""
    statuses = await asyncio.gather(
        *[get_node_health(n) for n in NODE_CONFIGS]
    )
    return statuses

@app.get("/nodes/{node_id}/models")
async def get_node_models_endpoint(node_id: str, _auth=Depends(require_api_key)):
    """Get available models from a specific node."""
    node = next((n for n in NODE_CONFIGS if n.id == node_id), None)
    if not node:
        raise HTTPException(404, f"Node '{node_id}' not found")

    result = await fetch_node_models(node)
    models = result["models"]
    error = result["error"]

    # Only publish an inventory we actually read. Overwriting it after a
    # transient failure would reject models the node really does serve.
    if error is None:
        MODEL_INVENTORY[node_id] = {model["id"] for model in models}

    return {
        "node_id": node_id,
        "node_name": node.name,
        "models": models,
        "error": error,
    }

ALLOWED_MODEL_DOWNLOAD_HOSTS = ("huggingface.co", "hf.co")
MAX_MODEL_DOWNLOAD_REDIRECTS = 5

def _validate_model_download_url(url: str) -> str:
    """
    Allow only credential-free URLs whose exact host is Hugging Face (or a
    subdomain, such as the cdn-lfs endpoints large files redirect to).
    Substring checks on the netloc are bypassable with userinfo tricks like
    http://huggingface.co@127.0.0.1:8000/, which is an SSRF against loopback
    services, so match the parsed hostname exactly.
    """
    if not url.startswith(("http://", "https://")):
        raise HTTPException(400, "Only http/https URLs are supported")
    parsed = urlparse(url)
    if parsed.username is not None or parsed.password is not None:
        raise HTTPException(400, "URLs with embedded credentials are not allowed")
    host = (parsed.hostname or "").lower()
    if not any(
        host == allowed or host.endswith("." + allowed)
        for allowed in ALLOWED_MODEL_DOWNLOAD_HOSTS
    ):
        raise HTTPException(400, "Only Hugging Face URLs are allowed for safety")
    return url

@app.api_route("/models/download", methods=["POST", "OPTIONS"])
def download_model(req: ModelDownloadRequest, request: Request, _auth=Depends(require_api_key)):
    """
    Download a model file from Hugging Face (or HTTP/HTTPS) into the local models directory.
    """
    if request.method == "OPTIONS":
        return {"status": "ok"}
    url = _validate_model_download_url(req.url.strip())
    parsed = urlparse(url)

    dest_root = Path("models")
    dest_root.mkdir(parents=True, exist_ok=True)

    filename = Path(parsed.path).name or "download.bin"
    dest_path = Path(req.dest_path).expanduser() if req.dest_path else dest_root / filename
    if dest_path.is_dir():
        dest_path = dest_path / filename

    # Safety: keep within repo/models
    try:
        dest_path = dest_path.resolve()
        if dest_root.resolve() not in dest_path.parents and dest_path != dest_root.resolve():
            raise HTTPException(400, "Destination must be inside the models directory")
    except Exception:
        raise HTTPException(400, "Invalid destination path")

    max_bytes = 10 * 1024 * 1024 * 1024  # 10GB cap
    total = 0
    wrote_file = False
    try:
        # Follow redirects manually so every hop is revalidated against the
        # Hugging Face allowlist instead of trusting wherever the first
        # response points.
        redirects = 0
        while True:
            r = requests.get(url, stream=True, timeout=30, allow_redirects=False)
            if r.status_code in (301, 302, 303, 307, 308):
                location = r.headers.get("Location", "")
                r.close()
                redirects += 1
                if redirects > MAX_MODEL_DOWNLOAD_REDIRECTS:
                    raise HTTPException(400, "Too many redirects")
                if not location:
                    raise HTTPException(502, "Redirect response missing a Location header")
                url = _validate_model_download_url(urljoin(url, location).strip())
                continue
            break
        with r:
            r.raise_for_status()
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            with open(dest_path, "wb") as f:
                wrote_file = True
                for chunk in r.iter_content(chunk_size=8 * 1024 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        raise HTTPException(400, "File too large (over 10GB limit)")
                    f.write(chunk)
    except HTTPException:
        if wrote_file:
            dest_path.unlink(missing_ok=True)
        raise
    except Exception as e:
        if wrote_file:
            dest_path.unlink(missing_ok=True)
        raise HTTPException(500, f"Download failed: {e}")

    return {
        "status": "downloaded",
        "url": url,
        "saved_to": str(dest_path),
        "size_bytes": total
    }

@app.post("/conversations/{conversation_id}/memories")
def search_conversation_memories(conversation_id: str, req: MemorySearchRequest, user_id: str = Depends(get_current_user)):
    """Search for relevant memories in a conversation. POST only: a query string would put message text in the access log."""
    assert_convo_owner(conversation_id, user_id)
    query = req.query
    if not query:
        return {"memories": [], "query": query}
    
    memories = search_relevant_messages(conversation_id, query, top_k=3)
    return {
        "conversation_id": conversation_id,
        "query": query,
        "memories": memories
    }

@app.post("/audio/transcribe")
async def transcribe_audio(file: UploadFile = File(...), user_id: str = Depends(get_current_user)):
    """Transcribe audio locally using whisper.cpp. Expects an audio file upload."""
    if not file or not file.filename:
        raise HTTPException(400, "Audio file required")
    ctype = file.content_type or ""
    if ctype and not ctype.startswith("audio/"):
        raise HTTPException(400, "Invalid content type; expected audio")
    data = await file.read()
    if len(data) > MAX_AUDIO_SIZE:
        raise HTTPException(400, f"Audio too large (max {MAX_AUDIO_SIZE // 1024 // 1024}MB)")

    # Ensure whisper binary and model exist
    if not WHISPER_BIN.is_file() or not os.access(WHISPER_BIN, os.X_OK):
        raise HTTPException(500, f"Whisper binary not found at {WHISPER_BIN}")
    if not WHISPER_MODEL.is_file():
        raise HTTPException(500, f"Whisper model not found at {WHISPER_MODEL}")

    tmp_id = uuid.uuid4().hex
    tmp_prefix = BASE_DIR / f"tmp_audio_{tmp_id}"
    tmp_input = Path(f"{tmp_prefix}.bin")
    tmp_wav = Path(f"{tmp_prefix}.wav")
    tmp_out = Path(f"{tmp_prefix}.txt")

    try:
        tmp_input.write_bytes(data)
        # Convert to mono 16k wav
        if not FFMPEG_BIN or not Path(FFMPEG_BIN).exists():
            raise HTTPException(500, f"ffmpeg not found (looked for {FFMPEG_BIN})")
        subprocess.run(
            [FFMPEG_BIN, "-y", "-i", str(tmp_input), "-ac", "1", "-ar", "16000", str(tmp_wav)],
            check=True,
            capture_output=True,
        )

        # Run whisper.cpp
        run_cmd = [
            str(WHISPER_BIN),
            "-m",
            str(WHISPER_MODEL),
            "-f",
            str(tmp_wav),
            "-otxt",
            "-of",
            str(tmp_prefix),
        ]
        subprocess.run(run_cmd, check=True, capture_output=True)

        transcript = ""
        if tmp_out.exists():
            transcript = tmp_out.read_text().strip()
        if not transcript:
            raise HTTPException(500, "Transcription failed or empty output")

        return {"text": transcript, "model": str(WHISPER_MODEL), "user_id": user_id}
    except subprocess.CalledProcessError as e:
        record_error("whisper", e.stderr.decode("utf-8", errors="ignore") if e.stderr else str(e))
        raise HTTPException(500, f"Transcription failed: {str(e)}")
    except Exception as e:
        record_error("whisper", str(e))
        raise HTTPException(500, f"Transcription error: {str(e)}")
    finally:
        for f in (tmp_input, tmp_wav, tmp_out):
            try:
                f.unlink(missing_ok=True)
            except Exception:
                pass

def project_response(project_id: str, project: dict) -> ProjectResponse:
    return ProjectResponse(
        project_id=project_id,
        name=project.get("name", ""),
        output_directory=project.get("output_directory", ""),
        system_prompt=project.get("system_prompt"),
        preferred_model=project.get("preferred_model"),
        preferred_node=project.get("preferred_node"),
        max_budget=project.get("max_budget"),
        created_at=project.get("created_at"),
        user_id=project.get("user_id"),
        description=project.get("description"),
        notepad=project.get("notepad", ""),
        context_budget_tokens=int(project.get("context_budget_tokens") or 16_384),
        archived=bool(project.get("archived", False)),
    )


@app.get("/projects")
def list_projects(user_id: str = Depends(get_current_user)):
    """List projects owned by the current user."""
    projects = []
    for project_id, project in PROJECTS.items():
        if project.get("user_id", "default") != user_id:
            continue
        project = get_project(project_id, user_id)
        projects.append(project_response(project_id, project).model_dump())
    return {"projects": projects}


@app.get("/instructions/global")
def get_global_instructions(_auth=Depends(require_api_key)):
    content = get_global_system_prompt()
    return {
        "content": content,
        "is_source_default": "global_system_prompt" not in SETTINGS,
        "character_count": len(content),
        "token_estimate": estimate_tokens(content),
    }


@app.delete("/instructions/global")
def reset_global_instructions(_auth=Depends(require_api_key)):
    """Remove the runtime override and restore the source-controlled default."""
    SETTINGS.pop("global_system_prompt", None)
    save_settings(SETTINGS)
    content = get_global_system_prompt()
    return {
        "content": content,
        "is_source_default": True,
        "character_count": len(content),
        "token_estimate": estimate_tokens(content),
    }

@app.post("/projects", response_model=ProjectResponse)
def create_project(req: ProjectCreate, user_id: str = Depends(get_current_user)):
    """Create a new project/space for scoping conversations."""
    project_id = f"proj_{int(time.time() * 1000)}"
    project = {
        "name": req.name.strip(),
        "output_directory": validate_project_directory(req.output_directory),
        "system_prompt": req.system_prompt or "",
        "preferred_model": req.preferred_model,
        "preferred_node": req.preferred_node,
        "max_budget": req.max_budget,
        "created_at": datetime.now().isoformat(),
        "user_id": user_id,
        "description": req.description or "",
        "notepad": "",
        "context_budget_tokens": req.context_budget_tokens or 16_384,
        "archived": req.archived,
    }
    PROJECTS[project_id] = project
    try:
        PROJECT_CONTEXT.ensure_project(
            project_id,
            instructions=project["system_prompt"],
            context_budget_tokens=project["context_budget_tokens"],
        )
        PROJECT_CONTEXT.update_profile(
            project_id,
            instructions=project["system_prompt"],
            context_budget_tokens=project["context_budget_tokens"],
        )
    except ProjectContextError as exc:
        PROJECTS.pop(project_id, None)
        PROJECT_CONTEXT.delete_project(project_id)
        raise context_http_error(exc)
    save_projects(PROJECTS)
    return project_response(project_id, project)

@app.get("/projects/{project_id}", response_model=ProjectResponse)
def get_project_endpoint(project_id: str, user_id: str = Depends(get_current_user)):
    proj = get_project(project_id, user_id)
    return project_response(project_id, proj)

@app.put("/projects/{project_id}", response_model=ProjectResponse)
def update_project(project_id: str, req: ProjectUpdate, user_id: str = Depends(get_current_user)):
    proj = get_project(project_id, user_id)
    updates = req.model_dump(exclude_unset=True)
    if "output_directory" in updates:
        updates["output_directory"] = validate_project_directory(updates["output_directory"])
    try:
        profile = PROJECT_CONTEXT.update_profile(
            project_id,
            instructions=updates.get("system_prompt"),
            context_budget_tokens=updates.get("context_budget_tokens"),
        )
    except ProjectContextError as exc:
        raise context_http_error(exc)
    for key, val in updates.items():
        if val is not None:
            proj[key] = val
    proj["system_prompt"] = profile["instructions"]
    proj["context_budget_tokens"] = profile["context_budget_tokens"]
    proj["updated_at"] = datetime.now().isoformat()
    PROJECTS[project_id] = proj
    save_projects(PROJECTS)
    return project_response(project_id, proj)


@app.get("/projects/{project_id}/homepage")
def get_project_homepage(project_id: str, user_id: str = Depends(get_current_user)):
    """Return one inspectable surface for the four project-context components."""
    project = get_project(project_id, user_id)
    backfill_project_artifacts(project_id, user_id)
    try:
        homepage = PROJECT_CONTEXT.homepage(project_id)
    except ProjectContextError as exc:
        raise context_http_error(exc)
    return {
        "project": project_response(project_id, project).model_dump(),
        "attached_conversation_ids": [
            conversation_id
            for conversation_id, conversation in CONVERSATIONS.items()
            if conversation.get("user_id", "default") == user_id
            and conversation.get("project_id") == project_id
        ],
        **homepage,
    }


from davellm_files import has_secret_component, list_folders  # kept below the pinned handlers

FOLDER_NOT_LISTED = "That folder cannot be opened. Choose another one."


def _allowed_folder(path: str) -> Path:
    """An absolute path inside a tool root, resolved; admit_path adds the secret denylist around it."""
    folder = Path(path)
    if not folder.is_absolute():
        raise ValueError("not absolute")
    folder = folder.resolve()
    if not any(folder == root or folder.is_relative_to(root) for root in TOOL_ROOTS):
        raise ValueError("outside the tool roots")
    return folder


@app.get("/tool-folders")
def list_tool_folders(path: str = "", _auth=Depends(require_api_key)):
    """Folders a project's output folder can be: the tool roots, or the folders inside ``path``.

    Read-only. Every refusal is the same answer, so it never tells what exists outside the roots.
    """
    if not path:
        roots = sorted({str(root) for root in TOOL_ROOTS if root.is_dir() and not has_secret_component(root)})
        return {"path": "", "parent": None, "folders": [{"name": root, "path": root} for root in roots],
                "truncated": False}
    try:
        folder = admit_path(path, _allowed_folder)
        names, truncated = list_folders(folder)
    except (OSError, ValueError):  # PathNotAllowed is an OSError
        raise HTTPException(404, FOLDER_NOT_LISTED) from None
    inside = any(folder != root and folder.is_relative_to(root) for root in TOOL_ROOTS)
    return {"path": str(folder), "parent": str(folder.parent) if inside else None,
            "folders": [{"name": name, "path": str(folder / name)} for name in names], "truncated": truncated}


@app.post("/projects/{project_id}/context-preview")
def preview_project_context(
    project_id: str,
    req: ProjectContextPreviewRequest,
    user_id: str = Depends(get_current_user),
):
    """Assemble the exact next-request messages without calling a model."""
    project = get_project(project_id, user_id)
    backfill_project_artifacts(project_id, user_id)
    history: List[dict] = []
    if req.conversation_id:
        assert_convo_owner(req.conversation_id, user_id)
        stored_conversation = CONVERSATIONS[req.conversation_id]
        if stored_conversation.get("project_id") != project_id:
            raise HTTPException(
                409,
                "Context preview requires a conversation explicitly attached to this project",
            )
        conversation = dict(stored_conversation)
        history = [dict(message) for message in stored_conversation.get("messages", [])]
    else:
        conversation = {
            "session_override": "",
            "instruction_mode": "layered",
            "messages": [],
        }
    history.append({"role": "user", "content": req.query or "[empty prompt]"})
    prepared_history = prepare_history_for_prompt(history, conversation)
    system_prompt = resolve_conversation_system_prompt(conversation, project)
    model_id = req.model or project.get("preferred_model") or ""
    try:
        messages, budget = build_project_messages_for_node(
            project_id=project_id,
            project=project,
            model_id=model_id,
            output_reserve=req.max_tokens,
            query=req.query,
            system_prompt=system_prompt,
            history=prepared_history,
            window=chat_num_ctx(model_id),
        )
    except ProjectContextError as exc:
        raise context_http_error(exc)
    return {
        "project_id": project_id,
        "conversation_id": req.conversation_id,
        "model": model_id or None,
        "messages": messages,
        "budget": budget,
    }


@app.post("/projects/{project_id}/files")
async def upload_project_file(
    project_id: str,
    file: UploadFile = File(...),
    user_id: str = Depends(get_current_user),
):
    """Store a project reference and index supported UTF-8 text locally."""
    get_project(project_id, user_id)
    content = await file.read(MAX_FILE_SIZE + 1)
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(413, f"Project file exceeds {MAX_FILE_SIZE // 1024 // 1024}MB")
    try:
        return PROJECT_CONTEXT.add_file(
            project_id,
            display_name=file.filename or "reference",
            media_type=file.content_type,
            content=content,
        )
    except ProjectContextError as exc:
        raise context_http_error(exc)


@app.get("/projects/{project_id}/files")
def list_project_files(project_id: str, user_id: str = Depends(get_current_user)):
    get_project(project_id, user_id)
    return {"files": PROJECT_CONTEXT.list_files(project_id)}


@app.put("/projects/{project_id}/files/{file_id}")
def update_project_file(
    project_id: str,
    file_id: str,
    req: ProjectFileUpdate,
    user_id: str = Depends(get_current_user),
):
    get_project(project_id, user_id)
    try:
        return PROJECT_CONTEXT.set_file_attached(
            project_id,
            file_id,
            req.attached,
        )
    except ProjectContextError as exc:
        raise context_http_error(exc)


@app.post("/projects/{project_id}/files/{file_id}/reindex")
def reindex_project_file(
    project_id: str,
    file_id: str,
    user_id: str = Depends(get_current_user),
):
    get_project(project_id, user_id)
    try:
        return PROJECT_CONTEXT.reindex_file(project_id, file_id)
    except ProjectContextError as exc:
        raise context_http_error(exc)


@app.delete("/projects/{project_id}/files/{file_id}")
def delete_project_file(
    project_id: str,
    file_id: str,
    user_id: str = Depends(get_current_user),
):
    get_project(project_id, user_id)
    try:
        PROJECT_CONTEXT.delete_file(project_id, file_id)
    except ProjectContextError as exc:
        raise context_http_error(exc)
    return {"status": "deleted", "project_id": project_id, "file_id": file_id}


@app.get("/projects/{project_id}/artifacts")
def list_project_artifacts(
    project_id: str,
    include_archived: bool = False,
    user_id: str = Depends(get_current_user),
):
    get_project(project_id, user_id)
    backfill_project_artifacts(project_id, user_id)
    return {
        "artifacts": PROJECT_CONTEXT.list_artifacts(
            project_id,
            include_archived=include_archived,
        )
    }


@app.get("/projects/{project_id}/artifacts/{artifact_id}")
def get_project_artifact(
    project_id: str,
    artifact_id: str,
    user_id: str = Depends(get_current_user),
):
    get_project(project_id, user_id)
    try:
        return PROJECT_CONTEXT.get_artifact(project_id, artifact_id)
    except ProjectContextError as exc:
        raise context_http_error(exc)


@app.put("/projects/{project_id}/artifacts/{artifact_id}")
def update_project_artifact(
    project_id: str,
    artifact_id: str,
    req: ArtifactUpdate,
    user_id: str = Depends(get_current_user),
):
    get_project(project_id, user_id)
    try:
        return PROJECT_CONTEXT.update_artifact(
            project_id,
            artifact_id,
            **req.model_dump(exclude_unset=True),
        )
    except ProjectContextError as exc:
        raise context_http_error(exc)


@app.delete("/projects/{project_id}/artifacts/{artifact_id}")
def delete_project_artifact(
    project_id: str,
    artifact_id: str,
    user_id: str = Depends(get_current_user),
):
    get_project(project_id, user_id)
    try:
        PROJECT_CONTEXT.delete_artifact(project_id, artifact_id)
    except ProjectContextError as exc:
        raise context_http_error(exc)
    return {"status": "deleted", "project_id": project_id, "artifact_id": artifact_id}


@app.get("/projects/{project_id}/brain")
def get_project_brain(project_id: str, user_id: str = Depends(get_current_user)):
    get_project(project_id, user_id)
    return PROJECT_CONTEXT.get_brain(project_id)


@app.put("/projects/{project_id}/brain")
async def update_project_brain(
    project_id: str,
    req: BrainUpdate,
    user_id: str = Depends(get_current_user),
):
    project = get_project(project_id, user_id)
    current = PROJECT_CONTEXT.get_brain(project_id)
    values = req.model_dump(exclude_unset=True)
    pinned = values.get("pinned_text", current["pinned_text"])
    active = values.get("active_text", current["active_text"])
    quotas = component_quotas(project["context_budget_tokens"])
    instruction_tokens = estimate_project_tokens(project.get("system_prompt") or "")
    brain_allowance = quotas["brain"] + max(
        0,
        quotas["project_instructions"] - instruction_tokens,
    )
    if estimate_project_tokens(f"{pinned}\n{active}") > brain_allowance:
        raise HTTPException(422, "Pinned and active BRAIN content exceed the protected allocation")
    if values.get("compact_threshold", current["compact_threshold"]) > brain_allowance:
        raise HTTPException(422, "BRAIN compaction threshold exceeds its available allocation")
    try:
        brain = PROJECT_CONTEXT.update_brain(project_id, **values)
    except ProjectContextError as exc:
        raise context_http_error(exc)
    queued = enqueue_brain_compaction(project_id) if brain["should_compact"] else False
    return {**brain, "compaction_queued": queued}


@app.post("/projects/{project_id}/brain/compact")
async def compact_project_brain(
    project_id: str,
    user_id: str = Depends(get_current_user),
):
    get_project(project_id, user_id)
    try:
        return await asyncio.to_thread(
            PROJECT_CONTEXT.compact_brain,
            project_id,
            force=True,
            reason="explicit",
        )
    except ProjectContextError as exc:
        raise context_http_error(exc)


@app.get("/projects/{project_id}/brain/revisions")
def list_project_brain_revisions(
    project_id: str,
    user_id: str = Depends(get_current_user),
):
    get_project(project_id, user_id)
    return {"revisions": PROJECT_CONTEXT.list_brain_revisions(project_id)}


@app.post("/projects/{project_id}/brain/revisions/{revision}/restore")
def restore_project_brain(
    project_id: str,
    revision: int,
    user_id: str = Depends(get_current_user),
):
    get_project(project_id, user_id)
    try:
        return PROJECT_CONTEXT.restore_brain(project_id, revision)
    except ProjectContextError as exc:
        raise context_http_error(exc)


@app.delete("/projects/{project_id}/brain")
def delete_project_brain(project_id: str, user_id: str = Depends(get_current_user)):
    get_project(project_id, user_id)
    return PROJECT_CONTEXT.soft_delete_brain(project_id)


@app.get("/projects/{project_id}/notepad")
def get_project_notepad(project_id: str, user_id: str = Depends(get_current_user)):
    """Return the project-scoped plain-text notepad."""
    project = get_project(project_id, user_id)
    content = str(project.get("notepad") or "")
    return {
        "project_id": project_id,
        "content": content,
        "character_count": len(content),
        "updated_at": project.get("notepad_updated_at"),
    }


@app.put("/projects/{project_id}/notepad")
def update_project_notepad(
    project_id: str,
    req: NotepadUpdate,
    user_id: str = Depends(get_current_user),
):
    """Autosave project-scoped plain text without creating a second document model."""
    # Share the tool's freshness/write boundary with normal autosave calls.
    with TOOLPACK_HOST.native_lock:
        project = get_project(project_id, user_id)
        project["notepad"] = req.content
        project["notepad_updated_at"] = datetime.now().isoformat()
        project["updated_at"] = project["notepad_updated_at"]
        save_projects(PROJECTS)
        return {
            "project_id": project_id,
            "content": project["notepad"],
            "character_count": len(project["notepad"]),
            "updated_at": project["notepad_updated_at"],
        }

@app.delete("/projects/{project_id}")
def delete_project(project_id: str, user_id: str = Depends(get_current_user)):
    """Delete a project and detach it from conversations."""
    _ = get_project(project_id, user_id)
    PROJECTS.pop(project_id, None)
    # Detach project from existing conversations
    for cid, convo in CONVERSATIONS.items():
        if convo.get("project_id") == project_id and convo.get("user_id", "default") == user_id:
            convo["project_id"] = None
            convo.setdefault("context_events", []).append(
                {
                    "type": "project_detached",
                    "project_id": project_id,
                    "timestamp": datetime.now().isoformat(),
                    "reason": "project_deleted",
                    "applies_to": "future_messages_only",
                }
            )
    PROJECT_CONTEXT.delete_project(project_id)
    save_projects(PROJECTS)
    save_conversations(CONVERSATIONS)
    return {"status": "deleted", "project_id": project_id}

@app.get("/tools")
def list_available_tools(_auth=Depends(require_api_key)):
    """List available tools for the LLM to use."""
    if not TOOLS_ENABLED:
        raise HTTPException(403, "Tools are disabled")
    return {
        "tools": TOOL_REGISTRY.public_catalog(),
        "instructions": (
            "The executor sends these JSON schemas to Ollama on every model step. "
            "Tools marked approval_required pause before execution unless approved "
            "for the current run."
        ),
    }

@app.post("/tools/execute")
async def execute_tool_endpoint(tool_req: ToolRequest, _auth=Depends(require_api_key)):
    """Execute a tool and return results."""
    if not TOOLS_ENABLED:
        raise HTTPException(403, "Tools are disabled")
    result = await execute_tool(tool_req)
    return result.model_dump()


def tool_schema_tokens(registry: ToolRegistry) -> int:
    """Estimated prompt tokens for the tool descriptions every agent step sends (DL-15).

    JSON schemas tokenize densely, so this counts three characters per token rather
    than the four `estimate_tokens` uses for prose.
    """
    text = json.dumps(registry.model_schemas(), ensure_ascii=False, separators=(",", ":"))
    return max(1, len(text) // 3)


def tool_run_message_tokens(messages: List[Dict]) -> int:
    """Estimated tokens for a tool run's messages: the text, plus every other field as JSON.

    Assistant turns can carry their payload in `tool_calls` with empty content, so those
    fields count at the schema rate rather than not at all.
    """
    extra = (
        len(json.dumps(fields, ensure_ascii=False, separators=(",", ":"), default=str)) // 3
        for fields in ({k: v for k, v in message.items() if k not in ("role", "content")} for message in messages)
        if fields
    )
    return estimate_prompt_tokens(messages, estimate_tokens) + sum(extra)


def tool_run_fit_error(model_id: str, messages: List[Dict], schema_tokens: int, max_tokens: int) -> Optional[str]:
    """Why a tool run's first step cannot fit the window the router asks Ollama for, or None.

    Ollama trims an oversized prompt from the start, where the tool descriptions sit, so
    refusing here beats a run whose model never sees its tools.
    """
    window = chat_num_ctx(model_id)
    message_tokens = tool_run_message_tokens(messages)
    if schema_tokens + message_tokens + max_tokens <= window:
        return None
    return (
        f"Tool run does not fit the {window}-token context window: about {schema_tokens} tokens of tool "
        f"descriptions, {message_tokens} of messages and {max_tokens} reserved for the reply. "
        "Turn on fewer tools (enabled_tools), shorten the messages or lower max_tokens."
    )


async def require_model_available(node: NodeConfig, model_id: str) -> None:
    """Fail closed unless ``model_id`` is in this node's live inventory.

    Inventories are process-local. The macOS backend can restart while the UI
    remains open, so the first request after a restart must be able to rebuild
    the inventory instead of depending on an earlier picker request.
    """
    inventory = MODEL_INVENTORY.get(node.id)
    if inventory is None:
        result = await fetch_node_models(node)
        if result["error"] is not None:
            raise HTTPException(
                409,
                f"Model inventory for node '{node.id}' could not be refreshed",
            )
        inventory = {model["id"] for model in result["models"]}
        MODEL_INVENTORY[node.id] = inventory
    if model_id not in inventory:
        raise HTTPException(400, f"Model '{model_id}' is not available on node '{node.id}'")


def require_model_available_sync(node: NodeConfig, model_id: str) -> None:
    """`require_model_available` for synchronous routes, which FastAPI runs in a worker thread."""
    import anyio.from_thread  # imported here: a module import above the pinned handlers moves them

    anyio.from_thread.run(require_model_available, node, model_id)


# DLQ-32: Ollama checks a request that carries tools against the model's capability list and
# answers HTTP 400 when it has no "tools" entry. The router holds the same list (DLQ-31), so both
# tool run routes refuse first. One fixed message: it names no model, node or registry path.
MODEL_WITHOUT_TOOLS = (
    "This model cannot use tools. Choose a model that lists tools, or send the message as plain chat."
)


def model_lacks_tools(node: NodeConfig, model_id: str) -> bool:
    """Whether Ollama's own capability list for this model is known and has no tools entry.

    It reads what the last inventory lookup kept, as `chat_thinking` does, and never asks the
    node. A model whose lookup failed, or that sits past the lookup limit, is unknown: that is
    not "cannot", so it runs as before and the node decides.
    """
    cached = SHOW_CAPABILITIES_CACHE.get((node.url, model_id))
    return cached is not None and "tools" not in cached[1]


def require_tool_capable_model(node: NodeConfig, model_id: str) -> None:
    """Refuse a tool run on a model that cannot call tools, before any node call."""
    if model_lacks_tools(node, model_id):
        raise HTTPException(422, MODEL_WITHOUT_TOOLS)


@app.post("/tools/agent/run")
async def run_agent_endpoint(req: AgentRunRequest, _auth=Depends(require_api_key)):
    """Run the bounded Ollama executor loop and return its complete transcript."""
    if not TOOLS_ENABLED:
        raise HTTPException(403, "Tools are disabled")
    node = get_node_by_id(req.node_id)
    await require_model_available(node, req.model)
    require_tool_capable_model(node, req.model)
    fit_error = tool_run_fit_error(req.model, req.messages, tool_schema_tokens(TOOL_REGISTRY), req.max_tokens)
    if fit_error:
        raise HTTPException(413, fit_error)

    unknown_approvals = sorted(set(req.approved_tools) - set(TOOL_REGISTRY.public_catalog()))
    if unknown_approvals:
        raise HTTPException(
            400,
            f"Cannot approve unregistered tool(s): {', '.join(unknown_approvals)}",
        )

    model_requests = 0
    node_refused_tools = False

    async def invoke_model(messages: List[Dict], schemas: List[Dict]):
        nonlocal model_requests, node_refused_tools
        model_requests += 1
        with NODE_ACTIVITY.track(node.url):  # DL-ROUTE-04
            try:
                return await ollama_chat_bounded(
                    node.url, req.model, messages, tools=schemas, timeout=node_complete_timeout(),
                    max_bytes=MAX_HARNESS_MODEL_RESPONSE_BYTES, num_predict=req.max_tokens,
                    temperature=chat_temperature(req.temperature),
                    options={"num_ctx": chat_num_ctx(req.model)}, keep_alive=CHAT_KEEP_ALIVE,
                )
            except OllamaToolsUnsupported:
                node_refused_tools = model_requests == 1  # a later refusal ends the run with its transcript
                raise

    outcome = await run_executor_loop(
        req.messages,
        invoke_model,
        registry=TOOL_REGISTRY,
        step_limit=req.step_limit,
        error_budget=req.error_budget,
        approved_tools=set(req.approved_tools),
        model_timeout_seconds=NODE_TOTAL_TIMEOUT,
        pending_store=PENDING_CALL_STORE,
    )
    if node_refused_tools:
        # DLQ-32: the node refused the first request, so no tool ran. Same answer as the check above.
        raise HTTPException(422, MODEL_WITHOUT_TOOLS)
    return outcome.to_dict()


@app.post("/tools/agent/resume")
async def resume_agent_endpoint(
    req: AgentResumeRequest,
    _auth=Depends(require_api_key),
):
    """Apply one exact pending decision and continue the bounded loop."""
    if not TOOLS_ENABLED:
        raise HTTPException(403, "Tools are disabled")
    outcome = await resume_executor_loop(
        run_id=req.run_id,
        call_id=req.call_id,
        digest=req.digest,
        decision=req.decision,
        pending_store=PENDING_CALL_STORE,
    )
    return outcome.to_dict()


def _lifecycle_run(run_id: str, user_id: str):
    result = HARNESS.snapshot(run_id)
    binding = HOST_RUN_BINDINGS.get(run_id)
    if binding is None or binding.user_id != user_id:
        if result.reason_code == "run_expired":
            raise HTTPException(410, "Run expired")
        raise HTTPException(404, "Run not found")
    return result, binding


def _approval_lapsed(snapshot, now: datetime) -> bool:
    """Whether a paused run's approval has expired (DLQ-03).

    DLQ-14: the run's wall clock stops while an approval waits, so only the pending call's own
    expiry can end a paused run.
    """
    pending = snapshot.pending_call
    return pending is not None and now >= datetime.fromisoformat(pending.expires_at)


async def _expire_lapsed_approval(run_id: str, result, binding):
    """End a run whose approval lapsed, so it never sits in `approval_required` (DLQ-03).

    DaveHarness checks the run deadline and the pending call's expiry before it checks that a
    decision matches, and ends an expired run as `run_expired`. The probe carries a nonce that can
    never match, so if the harness still finds the approval live it changes nothing.
    """
    snapshot = result.snapshot
    pending = snapshot.pending_call if snapshot is not None else None
    if result.status != "approval_required" or pending is None:
        return result
    now = datetime.now(timezone.utc)
    if not _approval_lapsed(snapshot, now):
        return result
    probe = ApprovalDecision(
        run_id=run_id, call_id=pending.call_id, digest=pending.digest,
        definition_fingerprint=pending.definition_fingerprint, permission=pending.permission,
        nonce="expiry-probe-never-matches", decision_id=f"expiry_{uuid.uuid4().hex}", decision="reject",
        issued_at=pending.created_at, expires_at=pending.expires_at,
    )
    token = HOST_RUN_CONTEXT.set(binding)
    try:
        await HARNESS.decide(probe)
    finally:
        HOST_RUN_CONTEXT.reset(token)
    _record_if_finished(run_id)
    return HARNESS.snapshot(run_id)


# L15: one timer for each run that waits for an approval, so the run ends when the approval runs out
# and not when a request next reads it. A decision needs nothing from it: the timer finds the run out
# of the pause and stops.
APPROVAL_TIMERS: dict[str, asyncio.Task] = {}
# The longest sleep between two looks at the clock. A computer that slept stops the event loop's
# clock but not the approval's, so one long sleep would end the run late by as much.
APPROVAL_TIMER_STEP_SECONDS = 5.0


async def _end_unanswered_approval(run_id: str, binding: HostRunBinding) -> None:
    while True:
        result = HARNESS.snapshot(run_id)
        pending = result.snapshot.pending_call if result.snapshot else None
        if result.status != "approval_required" or pending is None:
            return
        left = (datetime.fromisoformat(pending.expires_at) - datetime.now(timezone.utc)).total_seconds()
        if left <= 0:
            await _expire_lapsed_approval(run_id, result, binding)
            return
        await asyncio.sleep(min(left, APPROVAL_TIMER_STEP_SECONDS))


def _time_approval(run_id: str, binding: HostRunBinding) -> None:
    """Start the timer of a run that has just paused. A run that paused before may still have its own."""
    if HARNESS.snapshot(run_id).status != "approval_required":
        return
    running = APPROVAL_TIMERS.get(run_id)
    if running is not None and not running.done():
        return
    timer = asyncio.create_task(_end_unanswered_approval(run_id, binding))
    APPROVAL_TIMERS[run_id] = timer
    timer.add_done_callback(lambda task: _approval_timer_ended(run_id, task))


def _approval_timer_ended(run_id: str, task: asyncio.Task) -> None:
    if APPROVAL_TIMERS.get(run_id) is task:
        del APPROVAL_TIMERS[run_id]
    if not task.cancelled() and task.exception() is not None:
        record_error("approval_timer", type(task.exception()).__name__)


def _lifecycle_terminal_explanation(snapshot: dict | None) -> dict | None:
    """Explain an error-budget stop without changing the run or asking the model."""
    if snapshot is None or snapshot["status"] != "error_budget":
        return None
    executed = set(snapshot["executed_call_ids"])
    tool_errors = []
    seen = set()
    # Only executed calls, with their last recorded result, not supplied history.
    for item in reversed(snapshot["transcript"]):
        call_id = item.get("tool_call_id")
        if item.get("role") != "tool" or not isinstance(call_id, str) or call_id not in executed or call_id in seen:
            continue
        seen.add(call_id)
        try:
            outcome = json.loads(item.get("content", ""))
        except (TypeError, ValueError):
            continue
        if isinstance(outcome, dict) and isinstance(outcome.get("error"), str) and outcome["error"]:
            tool_errors.append({
                "call_id": call_id, "tool_name": item.get("name", "tool"),
                "error": outcome["error"],
            })
    return {
        "source": "harness",
        "message": (
            f"The run stopped after reaching its error limit ({snapshot['errors']}/{snapshot['budget']['errors']}). "
            "No further model or tool calls were made. This is a harness report, not a model-generated answer."
        ),
        "tool_errors": list(reversed(tool_errors)),
    }


from daveharness.parser import parse_tool_calls, reply_message  # noqa: E402

# L13: fixed text, so neither the name the model chose nor its argument is in it.
TOOL_NOT_OFFERED = (
    "The model called a tool that was not offered for this message, so the run stopped. That call did "
    "not run. Turn on the tool it needs, or send the message as plain chat."
)


def _tools_called(result: dict) -> set[str]:
    """The tools a model reply calls, as DaveHarness will read it.

    A reply whose text is a JSON object with a ``name`` can be an ordinary answer, so a name from text
    counts only when it is a registered tool. The harness runs nothing for any other name.
    """
    message = reply_message(result)
    calls, _error = parse_tool_calls(message)
    if message.get("tool_calls"):
        return {call.name for call in calls}
    return {call.name for call in calls if HARNESS_REGISTRY.get(call.name) is not None}


def _refuse_tool_not_offered(usage: dict) -> None:
    """End the run's model step before the call reaches the registry, and leave its reason in the usage."""
    usage["status"] = "tool_not_offered"
    raise RuntimeError("Model called a tool that was not selected")


# DLQ-56: fixed text, so nothing of the error is in it.
RUN_TASK_FAILED = (
    "The router ended this run after an error of its own. Steps shown as done were done, and a step that "
    "was in progress may not have finished. Check the result before you send the request again."
)
# DLQ-56: the runs the router ended because their task failed. A run leaves it when the store drops it.
HOST_RUN_TASK_FAILED: set[str] = set()
HARNESS_STORE.add_remove_listener(HOST_RUN_TASK_FAILED.discard)


def _run_cause(result, binding: HostRunBinding) -> dict | None:
    """Why a run ended, where the router knows more than its status says (DLQ-32, L13, DLQ-56).

    The router ended the run because its task failed, or the last model request holds the cause: the
    node refused tools for a model whose capabilities were unknown, or the model called a tool that
    was not offered.
    """
    if result.status not in TERMINAL_RUN_STATUSES:
        return None
    if binding.run_id in HOST_RUN_TASK_FAILED:
        return {"reason_code": "run_task_failed", "message": RUN_TASK_FAILED}
    if not binding.model_usage:
        return None
    return {
        "tools_unsupported": {"reason_code": "model_without_tools", "message": MODEL_WITHOUT_TOOLS},
        "tool_not_offered": {"reason_code": "tool_not_offered", "message": TOOL_NOT_OFFERED},
    }.get(binding.model_usage[-1]["status"])


def _lifecycle_response(run_id: str, result, binding: HostRunBinding) -> dict:
    snapshot = result.snapshot.to_dict() if result.snapshot else None
    explanation = _lifecycle_terminal_explanation(snapshot)
    if (result.status in TERMINAL_RUN_STATUSES and binding.model_usage
            and binding.model_usage[-1]["status"] == "input_limit"):
        explanation = {
            "source": "harness", "reason_code": "input_limit",
            "message": "The run stopped before a model request exceeded its estimated input-token limit. "
                       "This is a harness report, not a model-generated answer.",
            "tool_errors": [],
        }
    elif cause := _run_cause(result, binding):
        explanation = {"source": "harness", **cause, "tool_errors": []}
    return {
        "run_id": run_id,
        "status": result.status,
        "reason_code": result.reason_code,
        "snapshot": snapshot,
        "terminal_explanation": explanation,
        "limits": {"max_input_tokens": binding.max_input_tokens,
                   "total_wall_seconds": snapshot["budget"]["total_wall_seconds"] if snapshot else None},
        "model_usage": [dict(item) for item in binding.model_usage],
        "context": {
            "project_id": binding.project_id,
            "output_directory": binding.project_directory,
            "brain_revision": binding.brain_revision,
            "brain_digest": binding.brain_digest,
            "budget": binding.context_budget,
        },
    }


async def _start_harness_run(request: RunRequest, binding: HostRunBinding) -> None:
    token = HOST_RUN_CONTEXT.set(binding)
    try:
        await HARNESS.start(request)
    finally:
        HOST_RUN_CONTEXT.reset(token)
    _record_if_finished(request.run_id)
    _time_approval(request.run_id, binding)


async def _decide_harness_run(decision: ApprovalDecision, binding: HostRunBinding):
    """Apply a decision and do the work that follows it, as a run task of its own (DLQ-42).

    The first step of this task, before it first waits, is the harness's own check of the
    decision, the spending of its nonce and the move out of `approval_required`. The approved call
    and every later model step follow in the same task, which used to be the `/decisions` request.
    """
    token = HOST_RUN_CONTEXT.set(binding)
    try:
        decided = await HARNESS.decide(decision)
    finally:
        HOST_RUN_CONTEXT.reset(token)
    _record_if_finished(decision.run_id)
    _time_approval(decision.run_id, binding)
    return decided


async def _end_run_of_failed_task(run_id: str, error: Exception) -> None:
    """Leave a trace of a run task's failure, and end the run if the failure left it `running` (DLQ-56).

    A task that has ended does no more work, so a run it left `running` would say that work goes on
    until the store drops it an hour later. The harness ends it: as `cancelled`, or as
    `cancellation_failed` when its record still holds a model step or a call as in progress, because
    it cannot say that the step ended. A run that waits for an approval is left to that approval,
    which ends it when it runs out, and a run that had ended keeps its own end. Only the error's type
    name is kept.
    """
    record_error("tool_run_task", type(error).__name__)
    try:
        if HARNESS.snapshot(run_id).status != "running":
            return
        if (await HARNESS.cancel(run_id)).status in {"cancelled", "cancellation_failed"}:
            HOST_RUN_TASK_FAILED.add(run_id)
        _record_if_finished(run_id)
    except Exception as exc:  # the fault that ended the task may refuse this too
        record_error("tool_run_task_end", type(exc).__name__)


async def _run_task(run_id: str, work):
    """Do the work of a run as its task: the start of a run, or what follows an approval (DLQ-56)."""
    try:
        return await work
    except Exception as exc:
        await _end_run_of_failed_task(run_id, exc)
        raise


def _run_task_ended(task: asyncio.Task) -> None:
    """Free the task's place under the run cap. The task has dealt with its own failure (DLQ-56)."""
    HOST_RUN_TASKS.discard(task)
    if not task.cancelled():
        task.exception()  # read here, so the event loop never logs the error's text for a dropped task


def whole_chat_behind(sent: List[dict], stored: Optional[dict]) -> List[dict]:
    """The saved chat plus the run's question, when what the client sent is the end of that chat.

    The app sends only the latest messages of a long chat with a run. DLQ-91: the ones before them
    count too, so the summary stands for all of them. Anything else a client sent is used as it is.
    """
    kept = [turn for _, turn in chat_turns((stored or {}).get("messages") or []) if turn.get("role") != "system"]
    earlier = [turn for _, turn in chat_turns(sent[:-1])]
    tail = kept[len(kept) - len(earlier):] if len(kept) > len(earlier) else []
    if earlier and turns_digest(tail) == turns_digest(earlier):
        return [*kept, sent[-1]]
    return sent


@app.post("/tools/agent/runs")
async def create_agent_run(req: LifecycleRunRequest, user_id: str = Depends(get_current_user)):
    if not TOOLS_ENABLED:
        raise HTTPException(403, "Tools are disabled")
    if len(HOST_RUN_TASKS) >= MAX_ACTIVE_HARNESS_RUNS:
        raise HTTPException(429, "Too many active tool runs")
    if (HARNESS_STORE.run_count >= HARNESS_STORE.max_runs or
            HARNESS_STORE.stored_bytes > HARNESS_STORE.max_bytes - HARNESS_STORE_HEADROOM_BYTES):
        raise HTTPException(503, "Tool run ledger is at capacity")
    node = get_node_by_id(req.node_id)
    await require_model_available(node, req.model)
    require_tool_capable_model(node, req.model)
    registered_tools = HARNESS_REGISTRY.public_catalog()
    unknown_tools = sorted(set(req.selected_tools) - set(registered_tools))
    if unknown_tools:
        raise HTTPException(400, f"Unknown selected tool(s): {', '.join(unknown_tools)}")
    selected_tools = tuple(dict.fromkeys(req.selected_tools))
    messages = req.messages
    project_id = req.project_id
    context_budget: dict = {}
    if selected_tools:
        selected_schemas = [
            schema for schema in HARNESS_REGISTRY.model_schemas()
            if schema.get("function", {}).get("name") in selected_tools
        ]
        schema_tokens = max(1, len(json.dumps(selected_schemas, ensure_ascii=False, separators=(",", ":"))) // 3)
    else:
        schema_tokens = tool_schema_tokens(HARNESS_REGISTRY)
    project = get_project(project_id, user_id) if project_id else {}
    conversation: dict = {}
    if req.conversation_id:
        assert_convo_owner(req.conversation_id, user_id)
        stored = CONVERSATIONS[req.conversation_id]
        if stored.get("project_id") != project_id:
            raise HTTPException(409, "Run project must match the attached conversation project")
        conversation = dict(stored)
    if project_id or req.conversation_id:
        sent = [dict(item) for item in messages if item.get("role") != "system"]
        stored = CONVERSATIONS[req.conversation_id] if req.conversation_id else None
        sent = whole_chat_behind(sent, stored)
        memory_plan = plan_prompt_history(sent, stored)
        history = prepare_history_for_prompt(sent, plan=memory_plan)
        if memory_plan.due:  # DLQ-91: the run's own model writes the summary
            put_memory(history, memory_plan, await remember_history(
                req.conversation_id or "", stored, memory_plan, node, req.model))
            if len(HOST_RUN_TASKS) >= MAX_ACTIVE_HARNESS_RUNS:  # others may have started meanwhile
                raise HTTPException(429, "Too many active tool runs")
        system_prompt = resolve_conversation_system_prompt(
            conversation or {"session_override": "", "instruction_mode": "layered"}, project,
        )
        messages = build_messages_for_node(system_prompt, history)
    if project_id:
        query = next((str(item.get("content") or "") for item in reversed(history) if item.get("role") == "user"), "")
        try:
            messages, context_budget = build_project_messages_for_node(
                project_id=project_id, project=project, model_id=req.model,
                # Every step also carries the tool descriptions, so project context leaves room for them.
                output_reserve=req.max_tokens + schema_tokens, query=query,
                system_prompt=system_prompt, history=history,
                capture_brain=True, window=chat_num_ctx(req.model),
            )
        except ProjectContextError as exc:
            raise context_http_error(exc)
    project_directory = validate_project_directory(project.get("output_directory")) if project_id else None
    run_roots = [Path(project_directory)] if project_directory else ([] if project_id else TOOL_ROOTS)
    # DL-TOOLUX-01 A4: date, folder map and node ids, counted by the fit check like any message.
    file_context = ("\n\nThis project has no output folder. Ask the user to assign one in Project Home before file access."
                    if project_id and not project_directory else "")
    messages = with_run_context(messages, tool_run_context(
        now=datetime.now().astimezone(), roots=run_roots,
        node_ids=[item.id for item in NODE_CONFIGS], selected_tools=selected_tools,
    ) + file_context)
    fit_error = tool_run_fit_error(req.model, messages, schema_tokens, req.max_tokens)
    if fit_error:
        raise HTTPException(413, fit_error)
    if req.max_input_tokens is not None and schema_tokens + tool_run_message_tokens(messages) > req.max_input_tokens:
        raise HTTPException(413, "Tool run exceeds its estimated input-token limit")
    run_id = f"run_{uuid.uuid4().hex}"
    user_prompt = next((item.get("content") for item in reversed(req.messages) if item.get("role") == "user"), "")
    binding = HostRunBinding(
        user_id, node.url, req.model, req.max_tokens, req.temperature,
        project_id, context_budget.get("brain_revision"),
        context_budget.get("brain_digest"), context_budget, run_id, selected_tools,
        max_input_tokens=req.max_input_tokens, conversation_id=req.conversation_id,
        user_prompt=user_prompt if isinstance(user_prompt, str) else "", continue_nudge=True,
        project_directory=project_directory,
    )
    try:
        request = RunRequest.create(
            messages, run_id=run_id, model_id=req.model,
            budget=RunBudget(model_steps=req.step_limit, errors=req.error_budget,
                             total_wall_seconds=req.total_wall_seconds),
            deadline_at=(datetime.now(timezone.utc) + timedelta(seconds=req.total_wall_seconds)).isoformat(),
            allowed_permissions=tuple(sorted({
                item["permission"] for item in HARNESS_REGISTRY.public_catalog().values()
            })),
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if len(request.messages_json.encode("utf-8")) > MAX_HARNESS_INPUT_BYTES:
        raise HTTPException(413, "Tool run input is too large")
    HOST_RUN_BINDINGS[run_id] = binding
    task = asyncio.create_task(_run_task(run_id, _start_harness_run(request, binding)))
    HOST_RUN_TASKS.add(task)
    task.add_done_callback(_run_task_ended)
    await asyncio.sleep(0)
    if task.done() and task.exception() is not None:
        # DLQ-56: a run that was stored and then ended is answered as the ended run it is.
        started = HARNESS.snapshot(run_id)
        if started.snapshot is None or started.status not in TERMINAL_RUN_STATUSES:
            HOST_RUN_BINDINGS.pop(run_id, None)
            raise HTTPException(500, "Run could not be started")
    result, _ = _lifecycle_run(run_id, user_id)
    return _lifecycle_response(run_id, result, binding)


@app.get("/tools/agent/runs/{run_id}")
async def get_agent_run(run_id: str, user_id: str = Depends(get_current_user)):
    if not TOOLS_ENABLED:
        raise HTTPException(403, "Tools are disabled")
    result, binding = _lifecycle_run(run_id, user_id)
    result = await _expire_lapsed_approval(run_id, result, binding)
    _record_if_finished(run_id)
    return _lifecycle_response(run_id, result, binding)


@app.get("/tools/agent/runs/{run_id}/events")
async def get_agent_run_events(
    run_id: str, request: Request, after: int = 0, stream: bool = False,
    user_id: str = Depends(get_current_user),
):
    if not TOOLS_ENABLED:
        raise HTTPException(403, "Tools are disabled")
    _lifecycle_run(run_id, user_id)
    cursor_text = request.headers.get("last-event-id")
    if cursor_text:
        try:
            after = max(after, int(cursor_text))
        except ValueError as exc:
            raise HTTPException(400, "Invalid event cursor") from exc
    if after < 0:
        raise HTTPException(400, "Invalid event cursor")
    if not stream:
        return {
            "run_id": run_id,
            "events": [event.to_dict() for event in HARNESS.events(run_id, after=after)],
        }

    async def frames():
        cursor = after
        while True:
            if await request.is_disconnected():
                return
            for event in HARNESS.events(run_id, after=cursor):
                cursor = event.sequence
                yield f"id: {cursor}\nevent: {event.kind}\ndata: {json.dumps(event.to_dict(), separators=(',', ':'))}\n\n"
                if event.kind == "terminal":
                    return
            result = HARNESS.snapshot(run_id)
            if result.snapshot is None or result.status in TERMINAL_RUN_STATUSES:
                return
            await asyncio.sleep(0.2)

    return StreamingResponse(frames(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


@app.post("/tools/agent/runs/{run_id}/decisions")
async def decide_agent_run(
    run_id: str, req: LifecycleDecisionRequest,
    user_id: str = Depends(get_current_user),
):
    if not TOOLS_ENABLED:
        raise HTTPException(403, "Tools are disabled")
    result, binding = _lifecycle_run(run_id, user_id)
    if run_id in HOST_RUN_DECIDING:
        # DLQ-42: another decision for this run is being applied in this turn of the event loop.
        # This one gets the answer it would get a turn later, when the run has left the pause.
        raise HTTPException(409, "Run has no pending approval")
    pending = result.snapshot.pending_call if result.snapshot else None
    if result.status == "approval_required" and pending is not None:
        if (await _expire_lapsed_approval(run_id, result, binding)).status != "approval_required":
            raise HTTPException(409, "Pending approval expired")
    if result.status != "approval_required" or pending is None:
        raise HTTPException(409, "Run has no pending approval")
    if (
        req.call_id != pending.call_id or req.digest != pending.digest
        or req.definition_fingerprint != pending.definition_fingerprint
        or req.permission != pending.permission or req.nonce != pending.nonce
    ):
        raise HTTPException(409, "Pending call changed")
    now = datetime.now(timezone.utc).isoformat()
    if now >= pending.expires_at:
        raise HTTPException(409, "Pending approval expired")
    decision = ApprovalDecision(
        run_id=run_id, call_id=req.call_id, digest=req.digest,
        definition_fingerprint=req.definition_fingerprint,
        permission=req.permission, nonce=req.nonce,
        decision_id=f"decision_{uuid.uuid4().hex}", decision=req.decision,
        issued_at=now, expires_at=pending.expires_at,
    )
    # DLQ-42: the approved work is a run task, as the start of a run is. It counts toward
    # MAX_ACTIVE_HARNESS_RUNS, and it goes on when this request has been answered or has gone away.
    HOST_RUN_DECIDING.add(run_id)
    try:
        task = asyncio.create_task(_run_task(run_id, _decide_harness_run(decision, binding)))
        HOST_RUN_TASKS.add(task)
        task.add_done_callback(_run_task_ended)
        await asyncio.sleep(0)  # the task's first step: the decision is applied or refused
    finally:
        HOST_RUN_DECIDING.discard(run_id)
    if not task.done():
        # asyncio.wait and never wait_for: a request that is cancelled must not cancel the work.
        await asyncio.wait({task}, timeout=DECISION_ANSWER_SECONDS)
    if task.done():
        HOST_RUN_TASKS.discard(task)  # its done callback runs a turn later; the count is exact now
        if task.cancelled() or task.exception() is None:
            return _lifecycle_response(run_id, task.result(), binding)
        # DLQ-56: the work failed and the task has dealt with it. The answer is the run as it is now.
    result, _ = _lifecycle_run(run_id, user_id)
    return _lifecycle_response(run_id, result, binding)


@app.get("/tools/agent/runs/{run_id}/pending/notion-context")
def notion_pending_context_route(run_id: str, user_id: str = Depends(get_current_user)):
    """The run's own record of what a pending Notion call would change, for the approval card."""
    if not TOOLS_ENABLED or not NOTION_TOOLS_ENABLED:
        raise HTTPException(404, "No Notion approval is pending")
    result, _ = _lifecycle_run(run_id, user_id)
    pending = result.snapshot.pending_call if result.snapshot else None
    context = notion_pending_context(
        pending.tool_name, pending.arguments, settings=NOTION_SETTINGS, ledger=NOTION_LEDGERS.for_run(run_id),
    ) if pending is not None else None
    if context is None:
        raise HTTPException(404, "No Notion approval is pending")
    return context


@app.post("/tools/agent/runs/{run_id}/cancel")
async def cancel_agent_run(run_id: str, user_id: str = Depends(get_current_user)):
    if not TOOLS_ENABLED:
        raise HTTPException(403, "Tools are disabled")
    current, binding = _lifecycle_run(run_id, user_id)
    current = await _expire_lapsed_approval(run_id, current, binding)
    if current.status == "approval_required":
        raise HTTPException(409, "Reject the pending call to stop this run")
    result = await HARNESS.cancel(run_id)
    _record_if_finished(run_id)
    return _lifecycle_response(run_id, result, binding)


RECORDED_TOOL_RUNS: dict[str, dict] = {}
HARNESS_STORE.add_remove_listener(lambda run_id: RECORDED_TOOL_RUNS.pop(run_id, None))


from davellm_saved_steps import step_details, within_limits  # noqa: E402  below the pinned handlers


SUMMARIZED_TOOLS = {
    "calc.eval", "git.log", "git.diff", "git.show", "file.read_lines", "file.list", "file.search",
}


def saved_tool_activity(snapshot: dict, status: str) -> dict:
    """What the chat keeps of a finished run: each call's name, how it ended, and what it was asked and gave.

    The inputs and outputs go through davellm_saved_steps, which hides recognized secrets and shortens
    long text. The raw transcript, call IDs and approval nonces are not kept.
    """
    transcript = snapshot.get("transcript") or []
    # Supplied conversation history is not evidence of work done in this turn.
    start = max((i + 1 for i, m in enumerate(transcript) if m.get("role") == "user"), default=0)
    transcript = transcript[start:]
    executed = set(snapshot.get("executed_call_ids") or [])
    results, answers = {}, {}  # a call that was refused has an answer, and only one that ran a result
    for message in transcript:
        if message.get("role") == "tool":
            try:
                outcome = json.loads(message.get("content") or "{}")
            except (ValueError, TypeError, RecursionError):
                continue
            if isinstance(outcome, dict):
                answers[message.get("tool_call_id")] = outcome
                if message.get("tool_call_id") in executed:
                    results[message.get("tool_call_id")] = outcome
    calls = []
    for message in transcript:
        if message.get("role") != "assistant":
            continue
        for call in message.get("tool_calls") or []:
            name = call.get("function", {}).get("name", "")
            outcome = results.get(call.get("id"), {})
            step = {"name": name[:80], "status": "not run"}
            if outcome:
                step["status"] = "success" if outcome.get("status") == "success" else "failed"
                elapsed = outcome.get("duration_ms")
                if isinstance(elapsed, (int, float)) and 0 <= elapsed <= 86400000:
                    step["duration_ms"] = round(elapsed, 1)
                if step["status"] == "success" and name in SUMMARIZED_TOOLS:
                    try:
                        data = json.loads(outcome.get("result") or "{}")
                    except (ValueError, TypeError, RecursionError):
                        data = {}
                    if isinstance(data, dict):
                        if name == "calc.eval" and type(data.get("value")) in (float, int):
                            step["summary"] = str(data["value"])[:64]
                        if name == "git.log" and isinstance(data.get("commits"), list):
                            step["summary"] = f"Commits returned: {len(data['commits'])}"
                        # A long output is kept shortened, and then these counts can no longer be read from it.
                        first, count, total = (data.get(key) for key in ("start_line", "line_count", "total_lines"))
                        if name == "file.read_lines" and all(type(n) is int for n in (first, count, total)) and count:
                            step["summary"] = f"lines {first}–{first + count - 1} of {total}"
                        if name == "file.list" and isinstance(data.get("entries"), list):
                            step["summary"] = f"Entries: {len(data['entries'])}"
                        if name == "file.search" and isinstance(data.get("matches"), list):
                            step["summary"] = f"Matches: {len(data['matches'])}"
                        if data.get("truncated") is True:
                            step["summary"] = " · ".join(filter(None, [step.get("summary"), "Partial output"]))
            step.update(step_details(call.get("function", {}).get("arguments"), answers.get(call.get("id"), {})))
            calls.append(step)
    return {"status": status, "calls": calls}


@app.post("/tools/agent/runs/{run_id}/record")
async def record_agent_run(run_id: str, user_id: str = Depends(get_current_user)):
    """DL-TOOLUX-01 B1: add a finished run's question and answer to its conversation, once.

    Only server-held values are written: the run's own last user message and, for a completed
    run, its final visible answer. A run that ended any other way, or whose final text is tool-call
    markup, records the question alone, so no empty, partial or unrun turn reaches the conversation.

    DLQ-02: the router records a run itself as soon as it sees it end, so this
    route is a retry and readback. Every call for a recorded run returns the same result.
    """
    if not TOOLS_ENABLED:
        raise HTTPException(403, "Tools are disabled")
    result, binding = _lifecycle_run(run_id, user_id)
    result = await _expire_lapsed_approval(run_id, result, binding)
    if result.status not in TERMINAL_RUN_STATUSES:
        raise HTTPException(409, "Run has not finished")
    if not binding.conversation_id:
        raise HTTPException(409, "Run has no conversation")
    return _record_run(run_id, result, binding)


def _record_run(run_id: str, result, binding) -> dict:
    """Write a terminal run's question and answer into its conversation, once (DLQ-02)."""
    if run_id in RECORDED_TOOL_RUNS:
        return RECORDED_TOOL_RUNS[run_id]
    assert_convo_owner(binding.conversation_id, binding.user_id)
    conversation = CONVERSATIONS[binding.conversation_id]
    messages = conversation.setdefault("messages", [])
    added = []
    question = binding.user_prompt.strip()
    if question:
        added.append({"role": "user", "content": binding.user_prompt})
    snapshot = result.snapshot.to_dict() if result.snapshot else {}
    answer = snapshot.get("last_content") if result.status == "completed" else None
    # Tool-call markup left in the text never ran; saved, the model would read it back as its own answer.
    if added and isinstance(answer, str) and answer.strip() and not looks_like_text_tool_call(answer):
        added.append({"role": "assistant", "content": answer})
    if not added:
        RECORDED_TOOL_RUNS[run_id] = {"recorded": False, "reason": "nothing_to_record"}
        return RECORDED_TOOL_RUNS[run_id]
    # Index by the user turn, including when two prompts are identical.
    # Keep display metadata out of model history and commit it with the answer.
    updated = dict(conversation, messages=messages + added, updated_at=datetime.now().isoformat())
    activity = saved_tool_activity(snapshot, result.status)
    # The saved summary is all a reloaded chat shows, so it keeps the cause the run card showed.
    activity.update(_run_cause(result, binding) or {})
    updated["tool_activity"] = within_limits(
        {**conversation.get("tool_activity", {}), str(len(messages)): activity})
    title_from_first_message(updated)
    with SAVING:  # a chat saved between these lines would be missing from the copy, or this run from its file
        save_conversations({**CONVERSATIONS, binding.conversation_id: updated})
        conversation.update(updated)
    RECORDED_TOOL_RUNS[run_id] = {
        "recorded": True, "conversation_id": binding.conversation_id, "messages": len(added),
    }
    return RECORDED_TOOL_RUNS[run_id]


def _record_if_finished(run_id: str) -> None:
    """Record a run that has ended, without waiting for the renderer to ask (DLQ-02).

    Called wherever the router sees a run's state, so a closed window or a lost request no longer
    drops the question and answer. A failed write leaves the run unrecorded for `/record` to retry.
    """
    binding = HOST_RUN_BINDINGS.get(run_id)
    if binding is None or not binding.conversation_id or run_id in RECORDED_TOOL_RUNS:
        return
    result = HARNESS.snapshot(run_id)
    if result.status not in TERMINAL_RUN_STATUSES:
        return
    try:
        _record_run(run_id, result, binding)
    except Exception as exc:  # the conversation may be gone, or the disk refused the write
        record_error("tool_run_record", type(exc).__name__)


@app.post("/feedback")
def submit_feedback(entry: FeedbackEntry, _auth=Depends(require_api_key)):
    """Capture thumbs up/down feedback for adaptive routing."""
    score = max(-1, min(1, entry.score))
    try:
        conn = sqlite3.connect(str(FEEDBACK_DB))
        try:
            conn.execute(
                "INSERT INTO feedback (model_id, score, complexity) VALUES (?, ?, ?)",
                (entry.model_id, score, entry.complexity or 0.0),
            )
            conn.commit()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        record_error("feedback", type(exc).__name__)
        raise HTTPException(503, "Could not save feedback") from exc
    MODEL_FEEDBACK[entry.model_id].append({
        "score": score,
        "complexity": entry.complexity or 0.0,
        "ts": datetime.now().isoformat()
    })
    # Keep last 200 feedbacks per model
    if len(MODEL_FEEDBACK[entry.model_id]) > 200:
        MODEL_FEEDBACK[entry.model_id] = MODEL_FEEDBACK[entry.model_id][-200:]
    return {"status": "ok"}

@app.get("/analytics/costs")
def get_cost_analytics(_auth=Depends(require_api_key)):
    """Get cost breakdown by model and conversation."""
    if not COST_LOG.exists():
        return {"total_cost": 0, "by_model": {}, "by_conversation": {}}

    total = 0.0
    by_model: Dict[str, float] = {}
    by_convo: Dict[str, float] = {}

    with open(COST_LOG) as f:
        for line in f:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            cost = float(entry.get("cost", 0))
            model = entry.get("model", "unknown")
            convo = entry.get("conversation_id", "unknown")
            total += cost
            by_model[model] = by_model.get(model, 0.0) + cost
            by_convo[convo] = by_convo.get(convo, 0.0) + cost

    by_model_sorted = {k: round(v, 4) for k, v in sorted(by_model.items(), key=lambda x: -x[1])}
    by_convo_sorted = {k: round(v, 4) for k, v in sorted(by_convo.items(), key=lambda x: -x[1])[:10]}

    return {
        "total_cost": round(total, 4),
        "by_model": by_model_sorted,
        "by_conversation": by_convo_sorted,
    }

@app.get("/monitoring/health")
async def monitoring_dashboard(_auth=Depends(require_api_key)):
    """Monitor nodes and model health."""
    node_statuses = await asyncio.gather(*[get_node_health(n) for n in NODE_CONFIGS])
    return {
        "nodes": node_statuses,
        "model_health": MODEL_HEALTH,
        "recent_errors": RECENT_ERRORS
    }


@app.get("/monitoring/on-call")
def monitoring_on_call(_auth=Depends(require_api_key)):
    """Return the bounded local history written by the hourly on-call task."""
    path = BASE_DIR / "on_call_status.json"
    empty = {
        "version": 1,
        "current": None,
        "history": [],
        "error": "No hourly status has been recorded yet.",
    }
    try:
        if not path.is_file() or path.stat().st_size > 1024 * 1024:
            return empty
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {**empty, "error": "The hourly status file could not be read."}
    if not isinstance(payload, dict) or not isinstance(payload.get("history"), list):
        return {**empty, "error": "The hourly status file has an invalid shape."}
    current = payload.get("current")
    if current is not None and not isinstance(current, dict):
        return {**empty, "error": "The hourly status file has an invalid current record."}
    return {
        "version": 1,
        "current": current,
        "history": [item for item in payload["history"][-168:] if isinstance(item, dict)],
        "error": None,
    }

def search_conversation_messages(
    query: str, user_id: str, top_k: int = 10, *,
    roles: Optional[frozenset] = None, existing_only: bool = False, fallback_chars: Optional[int] = 200,
) -> List[dict]:
    """Search one user's conversations by semantic similarity with substring fallback.

    ``roles`` limits results to those message roles; ``existing_only`` skips
    embeddings of conversations that no longer exist; ``fallback_chars`` cuts
    substring matches (``None`` keeps whole messages). ``/search`` keeps the defaults.
    """
    results = []
    try:
        query_emb = get_simple_embedding(query)
        conn = sqlite3.connect(str(VECTOR_DB))
        c = conn.cursor()
        c.execute("""
            SELECT conversation_id, message_index, role, content, embedding
            FROM embeddings
            ORDER BY created_at DESC
            LIMIT 2000
        """)
        for cid, idx, role, content, emb_bytes in c.fetchall():
            if existing_only and cid not in CONVERSATIONS:
                continue
            if roles is not None and role not in roles:
                continue
            emb = np.frombuffer(emb_bytes, dtype=np.float32)
            sim = cosine_similarity(query_emb, emb)
            convo_owner = CONVERSATIONS.get(cid, {}).get("user_id", "default")
            if convo_owner != user_id:
                continue
            if sim > 0.35:
                results.append({
                    "conversation_id": cid,
                    "title": CONVERSATIONS.get(cid, {}).get("title", "Unknown"),
                    "role": role,
                    "content": content,
                    "similarity": sim
                })
        conn.close()
    except Exception as e:
        record_error("search", str(e))

    # Fallback substring search if no hits
    if not results:
        q_low = query.lower()
        for cid, convo in CONVERSATIONS.items():
            if convo.get("user_id", "default") != user_id:
                continue
            for msg in convo.get("messages", []):
                content = msg.get("content", "")
                if roles is not None and msg.get("role", "") not in roles:
                    continue
                if isinstance(content, str) and q_low in content.lower():
                    results.append({
                        "conversation_id": cid,
                        "title": convo.get("title", "Unknown"),
                        "role": msg.get("role", ""),
                        "content": content[:fallback_chars] if fallback_chars else content,
                        "similarity": 0.2
                    })
                    break

    results.sort(key=lambda x: x["similarity"], reverse=True)
    return results[:top_k]


class ConversationSearchRequest(BaseModel):
    """The search terms; they travel in the body so they never reach a URL or access log."""
    query: str = Field(max_length=100_000)
    top_k: int = Field(default=10, ge=1, le=100)


@app.post("/search")
def global_search(req: ConversationSearchRequest, user_id: str = Depends(get_current_user)):
    """Show literal title and message matches before related messages.

    POST only: a query string would put the search terms in the access log."""
    needle = req.query.strip().casefold()
    if not needle:
        return []
    # Reserve a place for each matching chat before filling spare places with
    # extra messages. Embeddings can be absent, stale or only partly indexed.
    first, extra = [], []
    seen = set()
    for cid, chat in CONVERSATIONS.items():
        if chat.get("user_id", "default") != user_id:
            continue
        title = chat.get("title") or DEFAULT_CONVO_TITLE
        matched = False
        for message in chain([{"role": "title", "content": title}], chat.get("messages", [])):
            if matched and len(extra) >= req.top_k:
                break
            content = message.get("content")
            if not isinstance(content, str) or needle not in content.casefold():
                continue
            role = message.get("role", "user")
            key = (cid, role, content[:200])
            if key in seen:
                continue
            seen.add(key)
            (extra if matched else first).append({
                "conversation_id": cid, "title": title, "role": role,
                "content": content[:200], "similarity": 1.0,
            })
            matched = True
            if len(first) == req.top_k:
                return first
    hits = (first + extra)[:req.top_k]
    if len(hits) < req.top_k:
        for row in search_conversation_messages(req.query, user_id, req.top_k, existing_only=True):
            key = (row["conversation_id"], row["role"], row["content"][:200])
            if key not in seen:
                seen.add(key)
                hits.append(row)
            if len(hits) == req.top_k:
                break
    return hits

@app.get("/conversations")
def list_conversations(user_id: str = Depends(get_current_user)):
    """List all active conversations with metadata and titles."""
    result = []
    for conversation_id, convo in CONVERSATIONS.items():
        if convo.get("user_id", "default") != user_id:
            continue
        msgs = convo.get("messages", [])
        result.append(
            ConversationInfo(
                conversation_id=conversation_id,
                title=convo.get("title", DEFAULT_CONVO_TITLE),
                message_count=len(msgs),
                last_message=msgs[-1]["content"][:50] if msgs else None,
                created_at=convo.get("created_at"),
                updated_at=convo.get("updated_at"),
                project_id=convo.get("project_id"),
                system_prompt=convo.get("system_prompt")
            ).model_dump()
        )
    return result

@app.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str, user_id: str = Depends(get_current_user)):
    """Retrieve full conversation history with metadata by ID."""
    assert_convo_owner(conversation_id, user_id)
    convo = CONVERSATIONS[conversation_id]
    return {
        "conversation_id": conversation_id,
        "title": convo.get("title", DEFAULT_CONVO_TITLE),
        "messages": convo.get("messages", []),
        "tool_activity": convo.get("tool_activity", {}),
        "memory": conversation_memory(convo),
        "created_at": convo.get("created_at"),
        "updated_at": convo.get("updated_at"),
        "project_id": convo.get("project_id"),
        "context_events": convo.get("context_events", []),
        "system_prompt": convo.get("system_prompt"),
        "session_override": normalize_session_instructions(
            convo,
            get_project(convo.get("project_id"), user_id)
            if convo.get("project_id")
            else {},
        )[0],
    }


@app.get("/conversations/{conversation_id}/instructions")
def get_conversation_instructions(
    conversation_id: str,
    user_id: str = Depends(get_current_user),
):
    assert_convo_owner(conversation_id, user_id)
    conversation = CONVERSATIONS[conversation_id]
    project_id = conversation.get("project_id")
    project = get_project(project_id, user_id) if project_id else {}
    return {
        "conversation_id": conversation_id,
        "project_id": project_id,
        "project_name": project.get("name"),
        **get_instruction_layers(conversation, project),
    }


@app.put("/conversations/{conversation_id}/instructions")
def update_conversation_instructions(
    conversation_id: str,
    req: InstructionUpdate,
    user_id: str = Depends(get_current_user),
):
    """Save visible instruction layers and apply them to the next message."""
    assert_convo_owner(conversation_id, user_id)
    conversation = CONVERSATIONS[conversation_id]
    project_id = conversation.get("project_id")
    project = get_project(project_id, user_id) if project_id else {}
    updates = req.model_dump(exclude_unset=True)

    if "global_default" in updates:
        global_default = str(updates["global_default"] or "")
        if not global_default.strip():
            raise HTTPException(400, "Global default instructions cannot be empty")
        SETTINGS["global_system_prompt"] = global_default
        save_settings(SETTINGS)

    if "project_instructions" in updates:
        if not project_id:
            raise HTTPException(400, "This conversation is not attached to a project")
        project_instructions = str(updates["project_instructions"] or "")
        try:
            profile = PROJECT_CONTEXT.update_profile(
                project_id,
                instructions=project_instructions,
            )
        except ProjectContextError as exc:
            raise context_http_error(exc)
        project["system_prompt"] = profile["instructions"]
        project["context_budget_tokens"] = profile["context_budget_tokens"]
        project["updated_at"] = datetime.now().isoformat()
        save_projects(PROJECTS)

    if "session_override" in updates:
        conversation["session_override"] = str(updates["session_override"] or "")
        conversation["instruction_mode"] = "layered"

    layers = get_instruction_layers(conversation, project)
    conversation["system_prompt"] = layers["effective"]
    conversation["updated_at"] = datetime.now().isoformat()
    save_conversations(CONVERSATIONS)
    return {
        "conversation_id": conversation_id,
        "project_id": project_id,
        "project_name": project.get("name"),
        **layers,
    }


@app.delete("/conversations/{conversation_id}/instructions/session")
def reset_session_instructions(
    conversation_id: str,
    user_id: str = Depends(get_current_user),
):
    """Revert the session to its inherited global and project instructions."""
    assert_convo_owner(conversation_id, user_id)
    conversation = CONVERSATIONS[conversation_id]
    project_id = conversation.get("project_id")
    project = get_project(project_id, user_id) if project_id else {}
    conversation["session_override"] = ""
    conversation["instruction_mode"] = "layered"
    layers = get_instruction_layers(conversation, project)
    conversation["system_prompt"] = layers["effective"]
    conversation["updated_at"] = datetime.now().isoformat()
    save_conversations(CONVERSATIONS)
    return {
        "conversation_id": conversation_id,
        "project_id": project_id,
        "project_name": project.get("name"),
        **layers,
    }

@app.post("/conversations/from_template")
def create_from_template(req: TemplateConversationRequest, user_id: str = Depends(get_current_user)):
    """Create a conversation from a predefined template."""
    template_name = req.template_name
    project_id = req.project_id
    if template_name not in TEMPLATES:
        raise HTTPException(404, "Template not found")
    template = TEMPLATES[template_name]
    project_cfg = get_project(project_id, user_id) if project_id else {}
    session_override = template.get("session_override", "")
    provisional_conversation = {
        "session_override": session_override,
        "instruction_mode": "layered",
        "messages": [],
    }
    system_prompt = resolve_conversation_system_prompt(
        provisional_conversation,
        project_cfg,
    )
    # Templates carry no model preference. The only preferred model is the
    # project's own setting, and the actual send still uses the visible
    # inventory-backed selection.
    preferred_model = project_cfg.get("preferred_model")
    cid = f"convo_{uuid.uuid4().hex}"
    CONVERSATIONS[cid] = {
        "title": template.get("title", DEFAULT_CONVO_TITLE),
        "messages": [],
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
        "template": template_name,
        "user_id": user_id,
        "project_id": project_id,
        "system_prompt": system_prompt,
        "session_override": session_override,
        "instruction_mode": "layered",
    }
    save_conversations(CONVERSATIONS)
    return {
        "conversation_id": cid,
        "template": template_name,
        "preferred_model": preferred_model,
        "project_id": project_id,
        "system_prompt": system_prompt,
        "session_override": session_override,
    }

@app.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: str, user_id: str = Depends(get_current_user)):
    """Delete a conversation and its history."""
    assert_convo_owner(conversation_id, user_id)
    clear_history(conversation_id)
    return {"status": "deleted", "conversation_id": conversation_id}

@app.post("/conversations/{conversation_id}/rename")
def rename_conversation(conversation_id: str, req: RenameRequest, user_id: str = Depends(get_current_user)):
    """Rename a conversation title."""
    assert_convo_owner(conversation_id, user_id)

    new_title = req.title.strip() or DEFAULT_CONVO_TITLE
    CONVERSATIONS[conversation_id]["title"] = new_title
    CONVERSATIONS[conversation_id]["updated_at"] = datetime.now().isoformat()
    
    save_conversations(CONVERSATIONS)

    return {
        "status": "updated",
        "conversation_id": conversation_id,
        "title": new_title
    }

def set_conversation_project(
    conversation_id: str,
    conversation: dict,
    project_id: Optional[str],
    user_id: str,
    *,
    event_type: str = "project_attachment_changed",
) -> dict:
    old_project_id = conversation.get("project_id")
    old_project = get_project(old_project_id, user_id) if old_project_id else {}
    session_override, mode = normalize_session_instructions(conversation, old_project)
    project = get_project(project_id, user_id) if project_id else {}
    conversation["project_id"] = project_id
    conversation["session_override"] = session_override
    conversation["instruction_mode"] = mode
    conversation["system_prompt"] = resolve_conversation_system_prompt(conversation, project)
    conversation["updated_at"] = datetime.now().isoformat()
    if old_project_id != project_id or event_type == "project_resynced":
        conversation.setdefault("context_events", []).append(
            {
                "type": event_type,
                "from_project_id": old_project_id,
                "project_id": project_id,
                "timestamp": conversation["updated_at"],
                "applies_to": "future_messages_only",
            }
        )
    save_conversations(CONVERSATIONS)
    return {
        "conversation_id": conversation_id,
        "project_id": project_id,
        "project_name": project.get("name"),
        "system_prompt": conversation["system_prompt"],
        "context_events": conversation.get("context_events", []),
    }


@app.put("/conversations/{conversation_id}/project")
def update_conversation_project(
    conversation_id: str,
    req: ProjectAttachmentUpdate,
    user_id: str = Depends(get_current_user),
):
    """Explicitly attach or detach future chat turns without rewriting history."""
    assert_convo_owner(conversation_id, user_id)
    return set_conversation_project(
        conversation_id,
        CONVERSATIONS[conversation_id],
        req.project_id,
        user_id,
    )


@app.post("/conversations/{conversation_id}/resync_project")
def resync_conversation_project(conversation_id: str, req: ResyncRequest, user_id: str = Depends(get_current_user)):
    """Re-apply project instructions to a conversation and persist them."""
    assert_convo_owner(conversation_id, user_id)
    convo = CONVERSATIONS[conversation_id]

    project_id = req.project_id or convo.get("project_id")
    if not project_id:
        raise HTTPException(400, "No project linked to conversation")

    result = set_conversation_project(
        conversation_id,
        convo,
        project_id,
        user_id,
        event_type="project_resynced",
    )

    return {
        "status": "updated",
        "conversation_id": conversation_id,
        "project_id": project_id,
        "system_prompt": result["system_prompt"],
    }

IMAGE_ENHANCE_SYSTEM_PROMPT = (
    "You rewrite image-generation prompts. Preserve the subject, the intent and every explicit "
    "constraint (counts, exact text, exclusions, sizes, style). Improve phrasing and structure only. "
    "Do not add new subjects, styles or exclusions. Reply with the rewritten prompt only."
)


def _image_error(status_code: int, detail: dict) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"detail": detail})


def _run_image(spec: ImageSpec, *, manifest: dict, save: bool, sources: Optional[dict] = None,
               progress=None, cancel=None) -> dict:
    sources = sources or {}
    if sources.get("source"):
        spec.source_image = comfy_upload_image(COMFY_URL, sources["source"], kind="source")
    if sources.get("mask"):
        spec.mask_image = comfy_upload_image(COMFY_URL, sources["mask"], kind="mask")
    result = comfy_generate(COMFY_URL, COMFY_CHECKPOINT, spec, on_progress=progress, cancel=cancel)
    model_info = {
        "generator": "ComfyUI",
        "checkpoint": COMFY_CHECKPOINT,
        "workflow_version": comfy_workflow_version(spec, COMFY_CHECKPOINT),
        "comfyui_version": comfy_status(COMFY_URL).get("comfyui_version"),
    }
    record = {
        **manifest,
        "seed": result["seed"],
        "settings": spec.settings(),
        "output": {"width": result["width"], "height": result["height"], "content_type": result["content_type"]},
        "model": model_info,
        "duration_ms": result["duration_ms"],
    }
    saved = None
    if save:
        saved = IMAGE_STORE.save(result["bytes"], record, thumbnail=result.get("thumbnail"))
    return {
        "id": saved["id"] if saved else None,
        "saved": bool(saved),
        # Saved images are fetched from /image/{id}/file; only unsaved ones travel inline.
        "image": image_data_url(result["content_type"], result["bytes"]),
        "seed": result["seed"],
        "width": result["width"],
        "height": result["height"],
        "duration_ms": result["duration_ms"],
        "stage": record["stage"],
        "manifest": saved or record,
    }


def _decode_upload(data_url: str, *, png_only: bool = False) -> bytes:
    match = re.match(r"^data:image/(png|jpeg|jpg);base64,(.+)$", data_url or "", re.S)
    if not match:
        raise HTTPException(422, "Images must be PNG or JPEG data URLs")
    try:
        payload = base64.b64decode(match.group(2), validate=False)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, "Image data is not valid base64") from exc
    if len(payload) > MAX_SOURCE_IMAGE_BYTES:
        raise HTTPException(413, f"Source images must be under {MAX_SOURCE_IMAGE_BYTES // 1024 // 1024} MB")
    is_png = payload.startswith(image_export.PNG_SIGNATURE)
    if png_only and not is_png:
        raise HTTPException(422, "Masks must be PNG")
    if not is_png and not payload.startswith(b"\xff\xd8\xff"):
        raise HTTPException(422, "Images must be PNG or JPEG")
    return payload


def _image_sources(req: "ImageGenerateRequest") -> tuple[dict, Optional[dict]]:
    """Validate img2img / inpaint inputs. Returns (bytes to upload, provenance)."""
    if req.mode == "txt2img":
        return {}, None
    if bool(req.source_image_id) == bool(req.source_image):
        raise HTTPException(422, f"{req.mode} needs exactly one of source_image_id or source_image")
    if req.source_image_id:
        try:
            source = IMAGE_STORE.image_path(req.source_image_id).read_bytes()
        except ImageNotFound as exc:
            raise HTTPException(404, "Source image not found in the library") from exc
        provenance = {"kind": "library", "id": req.source_image_id}
    else:
        source = _decode_upload(req.source_image)
        provenance = {"kind": "upload"}
    provenance["sha256"] = hashlib.sha256(source).hexdigest()
    sources = {"source": source}
    if req.mode == "inpaint":
        if not req.mask:
            raise HTTPException(422, "Inpainting needs a mask")
        sources["mask"] = _decode_upload(req.mask, png_only=True)
        provenance["mask_sha256"] = hashlib.sha256(sources["mask"]).hexdigest()
    elif req.mask:
        raise HTTPException(422, "A mask is only used with mode 'inpaint'")
    return sources, provenance


def _job_runner(spec: ImageSpec, manifest: dict, save: bool, sources: dict):
    def run(progress, cancel):
        result = _run_image(spec, manifest=manifest, save=save, sources=sources, progress=progress, cancel=cancel)
        if result["saved"]:
            result.pop("image", None)
        return result
    return run


def _require_generator() -> None:
    """Refuse image work while the configured generator address is refused (DLQ-43)."""
    if COMFY_REFUSAL:
        raise HTTPException(503, COMFY_REFUSAL)


def _plan_generation(req: "ImageGenerateRequest"):
    """Policy, hardware and input checks. Returns (error response | None, specs, manifest, save, sources)."""
    _require_generator()  # before any question about the prompt or the size
    decision = image_policy.decide(
        original=req.prompt, structured=req.structured_prompt,
        prompt_behavior=req.prompt_behavior, approval_mode=req.approval_mode, approved=req.approved,
    )
    if not decision.allowed:
        status_code = 422 if decision.code == "suggest_only" else 409
        return _image_error(status_code, {**decision.as_detail(), "prompt_for_model": decision.prompt_for_model}), None, None, None, None
    width, height, steps = req.width, req.height, req.steps
    reduced_from = None
    over = image_policy.hardware_check(width=width, height=height, steps=steps, limits=IMAGE_LIMITS)
    if over:
        if not req.accept_reduction:
            return _image_error(409, over), None, None, None, None
        reduced_from = {"width": width, "height": height, "steps": steps}
        width, height, steps = over["proposed"]["width"], over["proposed"]["height"], over["proposed"]["steps"]
    style = None
    if req.style_preset:
        style = IMAGE_PRESETS.style(req.style_preset)
        if style is None:
            raise HTTPException(422, f"Unknown style preset {req.style_preset!r}")
    sources, source_record = _image_sources(req)
    base_seed = req.seed if req.seed is not None else new_image_seed()
    group = f"var-{uuid.uuid4().hex[:8]}" if req.count > 1 else None
    specs = []
    for index in range(req.count):
        specs.append(ImageSpec(
            prompt=image_presets.apply_style(decision.prompt_for_model, style), negative_prompt=req.negative_prompt,
            width=width, height=height, steps=steps, cfg=req.cfg,
            sampler=req.sampler, scheduler=req.scheduler,
            seed=(base_seed + index) % (2**63), mode=req.mode,
            strength=req.strength if req.mode != "txt2img" else 1.0,
        ))
    manifest = {
        "stage": "draft",
        "parent_id": None,
        "original_prompt": req.prompt,
        "structured_prompt": decision.prompt_for_model,
        "negative_prompt": req.negative_prompt,
        "enhanced": req.enhanced,
        "material_change": decision.material_change,
        "prompt_behavior": req.prompt_behavior,
        "approval_mode": req.approval_mode,
        "approved": req.approved,
        "reduced_from": reduced_from,
        "style_preset": style,
        "source": source_record,
        "variation": {"group": group, "count": req.count} if group else None,
    }
    return None, specs, manifest, req.save, sources


def _submit(specs, manifest, save, sources, kind: str) -> list[dict]:
    _require_generator()  # every image job is queued here, so none is queued for a refused generator
    jobs = []
    try:
        for index, spec in enumerate(specs):
            record = dict(manifest)
            if record.get("variation"):
                record["variation"] = {**record["variation"], "index": index}
            label = f"{kind}: {record.get('original_prompt', '')[:80]}"
            meta = {"seed": spec.seed, "width": spec.width, "height": spec.height, "mode": spec.mode,
                    "stage": record.get("stage"), "variation": record.get("variation")}
            job = IMAGE_QUEUE.submit(kind, label, _job_runner(spec, record, save, sources), meta)
            jobs.append(IMAGE_QUEUE.get(job.id))
    except QueueFull as exc:
        for job in jobs:
            IMAGE_QUEUE.cancel(job["id"])
        raise HTTPException(429, str(exc)) from exc
    return jobs


async def _wait_for_job(job_id: str) -> dict:
    job = await asyncio.to_thread(IMAGE_QUEUE.wait, job_id, 600)
    if job["status"] == "done":
        result = dict(job["result"])
        if result.get("saved") and "image" not in result:
            # Callers of the waiting routes get the image inline, as before the queue existed.
            content_type = (result.get("manifest") or {}).get("output", {}).get("content_type", "image/png")
            result["image"] = image_data_url(content_type, IMAGE_STORE.image_path(result["id"]).read_bytes())
        return result
    if job["status"] == "cancelled":
        return _image_error(409, {"code": "cancelled", "message": "The image job was cancelled.", "job_id": job_id})
    if job["status"] in ("queued", "running"):
        raise HTTPException(504, "Image job is still waiting; follow it at /image/jobs")
    raise HTTPException(503, job.get("error") or "Image generation failed")


@app.get("/image/status")
def image_status(_auth=Depends(require_api_key)):
    # DLQ-09: reads delete nothing. Retention runs on save, at startup and on POST /image/prune.
    generator = {"available": False, "reason": COMFY_REFUSAL} if COMFY_REFUSAL else comfy_status(COMFY_URL)
    return {
        **generator,
        "checkpoint": COMFY_CHECKPOINT,
        "limits": IMAGE_LIMITS.as_dict(),
        "defaults": {
            "prompt_behavior": image_policy.DEFAULT_PROMPT_BEHAVIOR,
            "approval_mode": image_policy.DEFAULT_APPROVAL_MODE,
            "width": 768, "height": 768, "steps": 4, "cfg": 1.0,
            "sampler": "euler", "scheduler": "auto", "strength": 0.6,
        },
        "controls": {"samplers": list(SUPPORTED_SAMPLERS), "schedulers": list(SUPPORTED_SCHEDULERS),
                     "modes": ["txt2img", "img2img", "inpaint"], "max_variations": 4},
        "storage": IMAGE_STORE.summary(),
        "queue": IMAGE_QUEUE.summary(),
        # DLQ-66: whether Enhance prompt has a model, with the words a press gets when it has none.
        "enhance": {"model_set": bool(IMAGE_ENHANCE_MODEL),
                    "reason": None if IMAGE_ENHANCE_MODEL else IMAGE_ENHANCE_NO_MODEL},
    }


@app.post("/image/enhance")
def image_enhance(req: ImageEnhanceRequest, _auth=Depends(require_api_key)):
    """Opt-in LLM rewrite (design 5B). Never generates an image by itself."""
    wanted = req.model or IMAGE_ENHANCE_MODEL
    if not wanted:
        raise HTTPException(503, IMAGE_ENHANCE_NO_MODEL)
    try:
        node = get_node_by_id(req.node_id) if req.node_id else None
    except HTTPException:
        raise
    candidates = [
        (n, m) for n in ([node] if node else NODE_CONFIGS)
        for m in sorted(MODEL_INVENTORY.get(n.id, set()))
        if m == wanted
    ]
    if not candidates:
        raise HTTPException(503, f"Enhancement model {wanted!r} is not installed on any connected node")
    target, model_id = candidates[0]
    try:
        with NODE_ACTIVITY.track(target.url):
            result = ollama_chat(
                target.url, model_id,
                [
                    {"role": "system", "content": IMAGE_ENHANCE_SYSTEM_PROMPT},
                    {"role": "user", "content": req.prompt},
                ],
                stream=False, timeout=60, num_predict=300, temperature=0.4,
                options=chat_node_options(target, model_id), keep_alive=chat_keep_alive(None),
            )
    except Exception as exc:  # transport errors are reported, never retried silently
        raise HTTPException(503, f"Prompt enhancement failed: {describe_node_error(target, exc)}") from exc
    proposed = (result.content or "").strip().strip('"').strip()
    if not proposed:
        raise HTTPException(503, "The enhancement model returned an empty prompt")
    return {
        "original": req.prompt,
        "proposed": proposed[:4000],
        "material_change": image_policy.is_material_change(req.prompt, proposed),
        "usable_for_generation": req.prompt_behavior != "suggest",
        "node_id": target.id,
        "model": model_id,
    }


@app.post("/image/generate")
async def image_generate(req: ImageGenerateRequest, _auth=Depends(require_api_key)):
    """Generate one image and wait for it. Runs through the same one-at-a-time GPU queue."""
    if req.count != 1:
        raise HTTPException(422, "Use POST /image/jobs for variations")
    blocked, specs, manifest, save, sources = _plan_generation(req)
    if blocked is not None:
        return blocked
    jobs = _submit(specs, manifest, save, sources, "draft")
    return await _wait_for_job(jobs[0]["id"])


@app.post("/image/jobs", status_code=202)
def image_jobs_submit(req: ImageGenerateRequest, _auth=Depends(require_api_key)):
    """Queue a draft (or ``count`` variations with consecutive seeds) and return at once."""
    blocked, specs, manifest, save, sources = _plan_generation(req)
    if blocked is not None:
        return blocked
    jobs = _submit(specs, manifest, save, sources, "variation" if req.count > 1 else "draft")
    return {"jobs": jobs, "queue": IMAGE_QUEUE.summary()}


@app.get("/image/jobs")
def image_jobs_list(_auth=Depends(require_api_key)):
    return {"jobs": IMAGE_QUEUE.list(), "queue": IMAGE_QUEUE.summary()}


@app.get("/image/jobs/{job_id}")
def image_job_get(job_id: str, _auth=Depends(require_api_key)):
    try:
        return IMAGE_QUEUE.get(job_id, full=True)
    except JobNotFound as exc:
        raise HTTPException(404, "Job not found") from exc


@app.post("/image/jobs/{job_id}/cancel")
def image_job_cancel(job_id: str, _auth=Depends(require_api_key)):
    try:
        return IMAGE_QUEUE.cancel(job_id)
    except JobNotFound as exc:
        raise HTTPException(404, "Job not found") from exc


def _bool_param(value: Optional[str]) -> Optional[bool]:
    if value is None or value == "":
        return None
    return value.lower() in ("1", "true", "yes")


@app.get("/image/library")
def image_library(
    q: str = "", since: str = "", until: str = "", model: str = "", seed: Optional[int] = None,
    favorite: Optional[str] = None, collection: str = "", stage: str = "", mode: str = "",
    limit: int = 200, offset: int = 0, _auth=Depends(require_api_key),
):
    for name, value in (("since", since), ("until", until)):
        if value and not re.match(r"^\d{4}-\d{2}-\d{2}$", value):
            raise HTTPException(422, f"{name} must be YYYY-MM-DD")
    everything = IMAGE_STORE.list()
    matches = IMAGE_STORE.query(q=q, since=since, until=until, model=model, seed=seed,
                                favorite=_bool_param(favorite), collection=collection, stage=stage, mode=mode)
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))
    return {
        "images": matches[offset:offset + limit],
        "total": len(matches),
        "facets": {
            "models": sorted({(r.get("model") or {}).get("checkpoint") for r in everything} - {None}),
            "collections": IMAGE_STORE.collections(),
        },
        "storage": IMAGE_STORE.summary(),
    }


@app.get("/image/collections")
def image_collections(_auth=Depends(require_api_key)):
    return {"collections": IMAGE_STORE.collections()}


@app.post("/image/prune")
def image_prune(_auth=Depends(require_api_key)):
    """Apply the retention window now (favorites are exempt). DLQ-09."""
    return {"deleted": IMAGE_STORE.prune()}


@app.post("/image/purge")
def image_purge(req: ImagePurgeRequest, _auth=Depends(require_api_key)):
    if req.confirm != "DELETE ALL IMAGES":
        raise HTTPException(400, "Send confirm='DELETE ALL IMAGES' to purge the image library")
    return {"deleted": IMAGE_STORE.purge()}


@app.get("/image/presets")
def image_presets_get(_auth=Depends(require_api_key)):
    return {"aspects": image_presets.aspect_presets(IMAGE_LIMITS.max_pixels), **IMAGE_PRESETS.load(),
            "limits": IMAGE_LIMITS.as_dict(), "location": "local-disk"}


@app.put("/image/presets")
def image_presets_put(req: ImagePresetsUpdate, _auth=Depends(require_api_key)):
    try:
        saved = IMAGE_PRESETS.save(styles=req.styles, negatives=req.negatives)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"aspects": image_presets.aspect_presets(IMAGE_LIMITS.max_pixels), **saved}


@app.post("/image/presets/reset")
def image_presets_reset(_auth=Depends(require_api_key)):
    return {"aspects": image_presets.aspect_presets(IMAGE_LIMITS.max_pixels), **IMAGE_PRESETS.reset()}


def _export_name(image_id: str, metadata: str) -> str:
    return f"{image_id}{'' if metadata == 'embed' else '-clean'}.png"


@app.post("/image/export")
def image_export_zip(req: ImageExportRequest, _auth=Depends(require_api_key)):
    items = []
    for image_id in dict.fromkeys(req.ids):
        try:
            items.append((image_id, IMAGE_STORE.image_path(image_id).read_bytes(), IMAGE_STORE.manifest(image_id)))
        except ImageNotFound as exc:
            raise HTTPException(404, f"Image not found: {image_id}") from exc
    try:
        payload = image_export.export_zip(items, req.metadata)
    except image_export.PngError as exc:
        raise HTTPException(422, f"Could not export: {exc}") from exc
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return file_answer(payload, "application/zip", {
        "Content-Disposition": f'attachment; filename="davellm-images-{stamp}.zip"', "Cache-Control": "no-store"})


@app.get("/image/{image_id}/manifest")
def image_manifest(image_id: str, _auth=Depends(require_api_key)):
    try:
        return IMAGE_STORE.manifest(image_id)
    except ImageNotFound as exc:
        raise HTTPException(404, "Image not found") from exc


@app.get("/image/{image_id}/file")
def image_file(image_id: str, _auth=Depends(require_api_key)):
    try:
        path = IMAGE_STORE.image_path(image_id)
    except ImageNotFound as exc:
        raise HTTPException(404, "Image not found") from exc
    # DLQ-80: the store keeps every picture as PNG. The type the manifest recorded is the generator's.
    return file_answer(path.read_bytes(), "image/png", {"Cache-Control": "no-store"})


@app.get("/image/{image_id}/thumb")
def image_thumb(image_id: str, _auth=Depends(require_api_key)):
    try:
        path = IMAGE_STORE.thumb_path(image_id)
    except ImageNotFound as exc:
        raise HTTPException(404, "Image not found") from exc
    return file_answer(path.read_bytes(), "image/png", {"Cache-Control": "no-store"})


@app.get("/image/{image_id}/export")
def image_export_one(image_id: str, metadata: Literal["embed", "strip"] = "embed", _auth=Depends(require_api_key)):
    try:
        png = IMAGE_STORE.image_path(image_id).read_bytes()
        manifest = IMAGE_STORE.manifest(image_id)
        payload = image_export.export_png(png, manifest, metadata)
    except ImageNotFound as exc:
        raise HTTPException(404, "Image not found") from exc
    except image_export.PngError as exc:
        raise HTTPException(422, f"Could not export: {exc}") from exc
    return file_answer(payload, "image/png", {
        "Content-Disposition": f'attachment; filename="{_export_name(image_id, metadata)}"', "Cache-Control": "no-store"})


@app.patch("/image/{image_id}")
def image_update(image_id: str, req: ImageLibraryUpdate, _auth=Depends(require_api_key)):
    try:
        return IMAGE_STORE.update_library(image_id, favorite=req.favorite, collections=req.collections)
    except ImageNotFound as exc:
        raise HTTPException(404, "Image not found") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.delete("/image/{image_id}")
def image_delete(image_id: str, _auth=Depends(require_api_key)):
    try:
        IMAGE_STORE.delete(image_id)
    except ImageNotFound as exc:
        raise HTTPException(404, "Image not found") from exc
    return {"deleted": image_id}


IMAGE_REF_TYPE = "image_ref"


class ConversationImageRequest(BaseModel):
    image_id: str = Field(min_length=1, max_length=64)


@app.post("/conversations/{conversation_id}/images")
def add_conversation_image(
    conversation_id: str,
    req: ConversationImageRequest,
    user_id: str = Depends(get_current_user),
):
    """DLQ-10: keep a library image in a chat as a reference, never as image bytes."""
    assert_convo_owner(conversation_id, user_id)
    try:
        IMAGE_STORE.manifest(req.image_id)
    except ImageNotFound as exc:
        raise HTTPException(404, "Image not found") from exc
    message = {
        "role": "assistant",
        "type": IMAGE_REF_TYPE,
        "image_id": req.image_id,
        "content": "[image]",
        "timestamp": datetime.now().isoformat(),
    }
    convo = CONVERSATIONS[conversation_id]
    convo.setdefault("messages", []).append(message)
    try:
        save_conversations(CONVERSATIONS)
    except PersistenceError:
        convo["messages"].pop()
        raise
    return {"message": message}


@app.post("/image/{image_id}/quality")
async def image_quality(image_id: str, req: ImageQualityRequest, _auth=Depends(require_api_key)):
    """Optional quality pass (design 4C): same prompt, seed and settings, refined at a larger size.

    Text-to-image drafts rerun their own graph plus an upscale pass, so the
    result is deterministic. Image-to-image and inpaint drafts were made from a
    source that is not kept, so their quality pass refines the saved draft
    itself (image to image at the larger size, ``denoise = quality.denoise``).
    """
    _require_generator()
    try:
        parent = IMAGE_STORE.manifest(image_id)
    except ImageNotFound as exc:
        raise HTTPException(404, "Draft not found; quality passes need a saved draft") from exc
    if req.approval_mode == "always" and not req.approved:
        return _image_error(409, {"code": "review_required", "material_change": False,
                                  "message": "Approval mode is 'always': confirm the quality pass first."})
    settings = dict(parent.get("settings") or {})
    quality = QualityPass(scale=req.quality.scale, steps=req.quality.steps, denoise=req.quality.denoise)
    spec = ImageSpec(
        prompt=parent.get("structured_prompt") or parent.get("original_prompt", ""),
        negative_prompt=parent.get("negative_prompt", ""),
        width=int(settings.get("width", 768)), height=int(settings.get("height", 768)),
        steps=int(settings.get("steps", 4)), cfg=float(settings.get("cfg", 1.0)),
        sampler=settings.get("sampler", "euler"), scheduler=settings.get("scheduler", "simple"),
        seed=int(parent["seed"]), quality=quality,
    )
    style = parent.get("style_preset")
    if style:
        spec.prompt = image_presets.apply_style(spec.prompt, style)
    reduced_from = None
    over = image_policy.hardware_check(
        width=spec.width, height=spec.height, steps=spec.steps, limits=IMAGE_LIMITS,
        quality_size=spec.output_size(), quality_steps=quality.steps,
    )
    if over:
        if not req.accept_reduction:
            return _image_error(409, over)
        reduced_from = {"quality_scale": quality.scale, "quality_steps": quality.steps}
        quality.scale = over["proposed"].get("quality_scale", quality.scale)
        quality.steps = over["proposed"].get("quality_steps", quality.steps)
    sources: dict = {}
    method = "same-seed-rerun"
    if settings.get("mode", "txt2img") != "txt2img":
        out_w, out_h = spec.output_size()
        spec = ImageSpec(
            prompt=spec.prompt, negative_prompt=spec.negative_prompt, width=out_w, height=out_h,
            steps=quality.steps, cfg=spec.cfg, sampler=spec.sampler, scheduler=spec.scheduler,
            seed=spec.seed, mode="img2img", strength=quality.denoise,
        )
        sources = {"source": IMAGE_STORE.image_path(image_id).read_bytes()}
        method = "refine-saved-draft"
    manifest = {
        "stage": "quality",
        "parent_id": image_id,
        "quality_method": method,
        "original_prompt": parent.get("original_prompt", ""),
        "structured_prompt": parent.get("structured_prompt") or parent.get("original_prompt", ""),
        "negative_prompt": spec.negative_prompt,
        "enhanced": parent.get("enhanced", False),
        "material_change": parent.get("material_change", False),
        "prompt_behavior": req.prompt_behavior,
        "approval_mode": req.approval_mode,
        "approved": req.approved,
        "reduced_from": reduced_from,
        "style_preset": style,
        "source": {"kind": "library", "id": image_id} if sources else None,
    }
    jobs = _submit([spec], manifest, req.save, sources, "quality")
    if req.background:
        return JSONResponse(status_code=202, content={"jobs": jobs, "queue": IMAGE_QUEUE.summary()})
    return await _wait_for_job(jobs[0]["id"])


@app.post("/chat", response_model=ChatResponse, response_model_exclude_unset=True)
def chat(req: ChatRequest, request: Request = None, user_id: str = Depends(get_current_user)):
    """
    Send a message while maintaining persistent conversation history.
    Supports text-only, image-only, or multimodal (text + images) requests.
    Automatically updates metadata and saves to disk after each interaction.
    """
    if request:
        check_rate_limit(request.client.host)
    user_text = req.prompt or ""
    
    # Validate: require either text or images
    if not user_text.strip() and not req.images:
        raise HTTPException(400, "Prompt or images required")
    
    check_chat_images(req.images)

    # Determine project context
    existing_convo = CONVERSATIONS.get(req.conversation_id)
    if existing_convo:
        assert_convo_owner(req.conversation_id, user_id)
        attached_project_id = existing_convo.get("project_id")
        if req.project_id is not None and req.project_id != attached_project_id:
            raise HTTPException(
                409,
                "Project changes require the explicit conversation project endpoint",
            )
        project_id = attached_project_id
    else:
        project_id = req.project_id
    project_cfg = get_project(project_id, user_id) if project_id else {}

    if not req.node_id or not req.model:
        raise HTTPException(400, "node_id and model are required from the loaded inventory")
    node = get_node_by_id(req.node_id)
    if req.node_policy == "auto":
        node = pick_auto_node_sync(node, req.model, estimate_tokens(req.prompt), req.think)
    require_model_available_sync(node, req.model)  # DLQ-06: rebuilds an inventory lost to a restart
    require_listed_thinking(node, req.model, req.think)
    preferred_model = req.model

    # Get conversation history and preserve raw indexes before pruning.
    raw_history = get_history(req.conversation_id, user_id=user_id, project_id=project_id)
    user_msg_idx = len(raw_history)
    user_turn = question_as_saved(user_text, req.images)
    raw_history.append(user_turn)
    memory_plan = plan_prompt_history(raw_history, CONVERSATIONS[req.conversation_id])
    history = prepare_history_for_prompt(raw_history, plan=memory_plan)

    conversation = CONVERSATIONS[req.conversation_id]
    system_prompt = resolve_conversation_system_prompt(conversation, project_cfg)
    conversation["system_prompt"] = system_prompt
    # Build messages copy so we can adjust content shape for vision models without
    # mutating persisted history.
    try:
        messages_for_node, context_budget = build_project_messages_for_node(
            project_id=project_id,
            project=project_cfg,
            model_id=preferred_model,
            output_reserve=req.max_tokens or 2048,
            query=user_text,
            system_prompt=system_prompt,
            history=history,
            window=chat_num_ctx(preferred_model),
        )
    except ProjectContextError as exc:
        raise context_http_error(exc)
    conversation["last_context_budget"] = context_budget

    if req.images:
        # Native /api/chat takes per-message raw base64, not OpenAI image_url parts.
        messages_for_node[-1] = ollama_user_message(user_text, ollama_image_data(req.images))

    # Budget check (estimate)
    model_meta = get_model_meta(preferred_model)
    est_tokens = estimate_tokens(user_text) + sum(estimate_tokens(m.get("content","")) for m in history[-4:])
    est_cost = (est_tokens / 1000) * model_meta.get("cost_per_1k", 0)
    spent = get_user_spent(user_id)
    budget = get_user_budget(user_id)
    if spent + est_cost > budget:
        raise HTTPException(402, f"Budget exceeded. Spent ${spent:.4f} / ${budget:.4f}.")

    if memory_plan.due:  # DLQ-91: this route runs in a worker thread, so it can wait here
        put_memory(messages_for_node, memory_plan, asyncio.run(
            remember_history(req.conversation_id, conversation, memory_plan, node, preferred_model)))

    # Call the selected Ollama node through its native chat endpoint.
    think = chat_thinking(node, preferred_model, images=bool(req.images), requested=req.think)
    try:
        start = time.time()
        with NODE_ACTIVITY.track(node.url, chat_prompt_key(preferred_model, req.conversation_id, project_id, raw_history)):
            result = ollama_chat(
                node.url, preferred_model, messages_for_node, stream=False, timeout=node_complete_timeout(),
                total_timeout=NODE_TOTAL_TIMEOUT,
                num_predict=req.max_tokens, temperature=chat_temperature(req.temperature),
                options=chat_node_options(node, preferred_model),
                keep_alive=chat_keep_alive(conversation),
                think=think,
            )
        latency_ms = (time.time() - start) * 1000
    except httpx.TimeoutException:
        chat_failure(preferred_model, node, "timeout", start)
        raise HTTPException(504, f"Node '{node.name}' timed out")
    except httpx.ConnectError:
        chat_failure(preferred_model, node, "connect_error", start)
        raise HTTPException(503, f"Cannot connect to node '{node.name}' at {node.url}")
    except httpx.HTTPStatusError as e:
        chat_failure(preferred_model, node, "http_error", start)
        raise HTTPException(500, f"Node error: {e.response.text if e.response else str(e)}")
    except OllamaResponseError as e:
        # A 2xx body that is not a native chat reply; not a node failure, so not tracked.
        raise HTTPException(500, f"Invalid response from node: {str(e)}")
    except Exception as e:
        chat_failure(preferred_model, node, "unexpected", start)
        # DLQ-05: exception text stays in monitoring, never in the reply.
        record_error("chat_unexpected", f"{type(e).__name__}: {str(e)[:200]}")
        raise HTTPException(500, "Unexpected node error")

    # result.thinking, result.metrics and result.done_reason are available here (DL-UX-01).
    output_error = empty_output_limit_error(
        result.content, result.tool_calls, result.done_reason,
        node=node, model_id=preferred_model, sent=think, thought=bool(result.thinking),
    )
    # DLQ-79: a reply that used its whole output limit is a row of its own kind, never `ok`.
    record_outcome(PERFORMANCE_DB, model_id=preferred_model, node_id=node.id,
                   outcome="ok" if output_error is None else "output_limit",
                   latency_ms=latency_ms, stats=stream_stats(result.metrics, None))
    if not result.content.strip():
        # Keep the user turn durable, with its title, without an assistant message, cost or embedding.
        conversation["updated_at"] = datetime.now().isoformat()
        title_from_first_message(conversation)
        save_conversations(CONVERSATIONS)
        if output_error is not None:
            raise HTTPException(422, output_error["error"])
        notice = tool_call_only_notice(result.content, result.tool_calls)
        if notice is None:  # DLQ-112: the model ended its reply without a word
            raise HTTPException(422, ANSWER_EMPTY)
        return JSONResponse({
            "response": notice["notice"],
            "node": node.name,
            "conversation_id": req.conversation_id,
            "message_count": len(raw_history),
            "model": preferred_model,
            **notice,
        })
    assistant_msg = result.content

    # Sanitize: strip any base64-looking image blobs
    assistant_msg = re.sub(
        r"data:image\/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9\/+=]+",
        "[image]",
        assistant_msg,
        flags=re.MULTILINE,
    )

    # Backward compatibility: remove exact user-provided base64 URLs if present
    if req.images:
        for img in req.images:
            if img in assistant_msg:
                assistant_msg = assistant_msg.replace(img, "[image]")

    # DLQ-73: the chat may have been cleared or deleted while the model wrote.
    if not question_still_waits(req.conversation_id, conversation, user_msg_idx, user_turn):
        raise HTTPException(409, REPLY_NOT_KEPT)

    # Save assistant response to history using persisted raw-history indexes.
    assistant_msg_idx = len(raw_history)
    sources = reply_sources(context_budget)
    raw_history.append(saved_reply(assistant_msg, sources, preferred_model, node.id))
    # Log approximate cost
    try:
        actual_tokens = estimate_tokens(assistant_msg) + (estimate_tokens(user_text) if user_text else 0)
        model_meta = get_model_meta(preferred_model)
        cost = (actual_tokens / 1000) * model_meta.get("cost_per_1k", 0)
        log_entry = {
            "conversation_id": req.conversation_id,
            "model": preferred_model,
            "node": node.id,
            "tokens": actual_tokens,
            "cost": cost,
            "timestamp": datetime.now().isoformat(),
        }
        with open(COST_LOG, "a") as f:
            f.write(json.dumps(log_entry) + "\n")
    except Exception:
        pass

    # Store embeddings
    if user_text:
        store_message_embedding(req.conversation_id, user_msg_idx, "user", user_text)
    store_message_embedding(req.conversation_id, assistant_msg_idx, "assistant", assistant_msg)

    # Update metadata and title
    convo = CONVERSATIONS[req.conversation_id]
    convo["updated_at"] = datetime.now().isoformat()
    title_from_first_message(convo)
    capture_project_artifact(
        project_id,
        req.conversation_id,
        assistant_msg_idx,
        assistant_msg,
    )

    save_conversations(CONVERSATIONS)

    # Log performance
    try:
        actual_tokens = estimate_tokens(assistant_msg) + (estimate_tokens(user_text) if user_text else 0)
        cost = (actual_tokens / 1000) * model_meta.get("cost_per_1k", 0)
        latency_val = locals().get("latency_ms", None)
        comp_score = complexity_score(user_text, len(history))
        log_performance(user_id, req.conversation_id, preferred_model, actual_tokens, cost, latency_val, comp_score)
    except Exception:
        pass

    return ChatResponse(
        response=assistant_msg,
        node=node.name,
        conversation_id=req.conversation_id,
        message_count=len(raw_history),
        model=preferred_model,
        **({"sources": sources} if sources else {}),
    )

@app.post("/chat/size-check")
async def chat_size_check(req: ChatSizeCheckRequest, user_id: str = Depends(get_current_user)):
    """DL-ROUTE-05: size the prompt ``/chat/stream`` would send for this draft, before it is sent.

    It assembles the same messages (instructions, project context, history and the draft) and
    applies the stream's warm-cache rule, then compares the estimate with the node's limit.
    Read-only: no conversation is created or changed, no model is called, and nothing counts as
    in flight. When the stream would write a new summary of the earlier turns, a short note counts in
    its place, which can be some hundred tokens shorter. The limit stays advisory.
    """
    existing = CONVERSATIONS.get(req.conversation_id) if req.conversation_id else None
    if existing is not None:
        assert_convo_owner(req.conversation_id, user_id)
        project_id = existing.get("project_id")
        if req.project_id is not None and req.project_id != project_id:
            raise HTTPException(409, "Project changes require the explicit conversation project endpoint")
        conversation = dict(existing)
        raw_history = [dict(message) for message in existing.get("messages", [])]
    else:
        project_id = req.project_id
        conversation = new_conversation_record(user_id, project_id)
        raw_history = []
    project_cfg = get_project(project_id, user_id) if project_id else {}

    node = get_node_by_id(req.node_id)
    await require_model_available(node, req.model)

    raw_history.append({"role": "user", "content": req.prompt or "[image]"})
    history = prepare_history_for_prompt(raw_history, conversation)
    system_prompt = resolve_conversation_system_prompt(conversation, project_cfg)
    try:
        messages, _ = chat_messages_for_node(
            project_id=project_id,
            project=project_cfg,
            model_id=req.model,
            max_tokens=req.max_tokens,
            user_text=req.prompt,
            system_prompt=system_prompt,
            history=history,
        )
    except ProjectContextError as exc:
        raise context_http_error(exc)

    prompt_key = (
        chat_prompt_key(req.model, req.conversation_id, project_id, raw_history)
        if existing is not None else None
    )
    prefix_cached = prompt_key is not None and NODE_ACTIVITY.last_prompt(node.url) == prompt_key
    model_loaded: Optional[bool] = None
    if prefix_cached:  # residency only matters when the node may still hold this chat's prefix
        loaded = await ollama_loaded_models(node.url, timeout=NODE_PS_TIMEOUT)
        if loaded is not None:
            model_loaded = model_is_loaded(req.model, loaded)
    warm = reads_only_new_message(prefix_cached, model_loaded, NODE_ACTIVITY.in_flight(node.url))
    counted = messages[-1:] if warm else messages
    return {
        **prompt_size_estimate(
            NODE_PROFILES.get(node.id), req.model, estimate_prompt_tokens(counted, estimate_tokens),
        ),
        "reads_new_message_only": warm,
        "node_id": node.id,
        "model": req.model,
    }

class EvalChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(max_length=100_000)

class EvalChatRequest(BaseModel):
    node_id: str
    model: str
    messages: List[EvalChatMessage] = Field(min_length=1, max_length=64)
    max_tokens: Optional[int] = Field(default=4096, ge=1, le=32_768)
    temperature: Optional[float] = Field(default=None, ge=0, le=2)
    format: Optional[Literal["json"]] = None

@app.post("/eval/chat")
def eval_chat(req: EvalChatRequest, request: Request = None, user_id: str = Depends(get_current_user)):
    """DL-EVAL-01: one stateless completion for an evaluation harness such as Prompt Lab's Library Tests.

    The caller supplies every message, including its own system prompt, so no DaveLLM persona,
    project, session layer or history is added. Nothing is persisted: no conversation, embedding,
    cost or performance row, title, artifact, budget charge or model-health entry. The call still
    counts on NODE_ACTIVITY so other users' waiting status sees it in the node's queue.
    """
    if request:
        check_rate_limit(request.client.host)
    node = get_node_by_id(req.node_id)
    require_model_available_sync(node, req.model)  # DLQ-06
    messages = [message.model_dump() for message in req.messages]
    try:
        start = time.perf_counter()
        with NODE_ACTIVITY.track(node.url):
            result = ollama_chat(
                node.url, req.model, messages, stream=False, timeout=node_complete_timeout(),
                total_timeout=NODE_TOTAL_TIMEOUT,
                num_predict=req.max_tokens, temperature=chat_temperature(req.temperature),
                options=chat_node_options(node, req.model),
                keep_alive=chat_keep_alive(None),
                format=req.format,
            )
        latency_ms = round((time.perf_counter() - start) * 1000, 1)
    except httpx.TimeoutException:
        raise HTTPException(504, f"Node '{node.name}' timed out")
    except httpx.ConnectError:
        raise HTTPException(503, f"Cannot connect to node '{node.name}' at {node.url}")
    except httpx.HTTPStatusError as e:
        raise HTTPException(502, f"Node error: {e.response.text if e.response else str(e)}")
    except httpx.TransportError as e:
        # Dropped or malformed exchanges mid-reply (RemoteProtocolError, ReadError, WriteError).
        raise HTTPException(502, f"Node '{node.name}' transport failed: {type(e).__name__}")
    except OllamaResponseError as e:
        raise HTTPException(502, f"Invalid response from node: {str(e)}")

    body = {
        "response": result.content,
        "node": node.name,
        "node_id": node.id,
        "model": req.model,
        "done_reason": result.done_reason,
        "stats": stream_stats(result.metrics, None),
        "latency_ms": latency_ms,
    }
    notice = tool_call_only_notice(result.content, result.tool_calls)
    if notice is not None:
        body.update(notice)
    return body

@app.post("/chat/stream")
async def chat_stream(req: ChatRequest, request: Request = None, user_id: str = Depends(get_current_user)):
    """
    Streaming endpoint using SSE (Server-Sent Events).
    Supports text-only, image-only, or multimodal (text + images) requests.
    """
    if request:
        check_rate_limit(request.client.host)
    user_text = req.prompt or ""
    
    # Validate: require either text or images
    if not user_text.strip() and not req.images:
        raise HTTPException(400, "Prompt or images required")
    
    check_chat_images(req.images)

    # Determine project context
    existing_convo = CONVERSATIONS.get(req.conversation_id)
    if existing_convo:
        assert_convo_owner(req.conversation_id, user_id)
        attached_project_id = existing_convo.get("project_id")
        if req.project_id is not None and req.project_id != attached_project_id:
            raise HTTPException(
                409,
                "Project changes require the explicit conversation project endpoint",
            )
        project_id = attached_project_id
    else:
        project_id = req.project_id
    project_cfg = get_project(project_id, user_id) if project_id else {}

    if not req.node_id or not req.model:
        raise HTTPException(400, "node_id and model are required from the loaded inventory")
    node = get_node_by_id(req.node_id)
    if req.node_policy == "auto":
        node = await pick_auto_node(node, req.model, estimate_tokens(req.prompt), req.think)
    await require_model_available(node, req.model)
    require_listed_thinking(node, req.model, req.think)
    preferred_model = req.model

    # Get conversation history and preserve raw indexes before pruning.
    raw_history = get_history(req.conversation_id, user_id=user_id, project_id=project_id)
    user_msg_idx = len(raw_history)
    user_turn = question_as_saved(user_text, req.images)
    raw_history.append(user_turn)
    memory_plan = plan_prompt_history(raw_history, CONVERSATIONS[req.conversation_id])
    history = prepare_history_for_prompt(raw_history, plan=memory_plan)

    conversation = CONVERSATIONS[req.conversation_id]
    system_prompt = resolve_conversation_system_prompt(conversation, project_cfg)
    conversation["system_prompt"] = system_prompt
    try:
        messages_for_node, context_budget = chat_messages_for_node(
            project_id=project_id,
            project=project_cfg,
            model_id=preferred_model,
            max_tokens=req.max_tokens,
            user_text=user_text,
            system_prompt=system_prompt,
            history=history,
        )
    except ProjectContextError as exc:
        raise context_http_error(exc)
    conversation["last_context_budget"] = context_budget

    if req.images:
        # Native /api/chat takes per-message raw base64, not OpenAI image_url parts.
        messages_for_node[-1] = ollama_user_message(user_text, ollama_image_data(req.images))

    # Budget check (estimate)
    model_meta = get_model_meta(preferred_model)
    est_tokens = estimate_tokens(user_text) + sum(estimate_tokens(m.get("content","")) for m in history[-4:])
    est_cost = (est_tokens / 1000) * model_meta.get("cost_per_1k", 0)
    spent = get_user_spent(user_id)
    budget = get_user_budget(user_id)
    if spent + est_cost > budget:
        raise HTTPException(402, f"Budget exceeded. Spent ${spent:.4f} / ${budget:.4f}.")

    prompt_key = chat_prompt_key(preferred_model, req.conversation_id, project_id, raw_history)

    async def stream_generator():
        """
        Generator that streams SSE events as tokens arrive.
        Streams the node reply with httpx.AsyncClient on the event loop.
        """
        full_response = ""
        tool_calls: List[dict] = []
        start_time = time.time()
        had_error = False
        interrupted = None  # the model's in-band error, reported after any partial reply is kept
        output_limit = None  # DLQ-58: the error event's fields when the reply used its whole output limit
        failure_kind = None  # DLQ-21: the node failure behind `interrupted`, for model health and the scorecard
        first_token_at = None
        thinking_sent = False
        stats = None
        sources = None

        reply_kept = False

        # DLQ-01: the user turn is on disk before the node sees it, so no ending can lose it.
        # DLQ-25: its title is saved with it, so no ending can leave the chat untitled.
        conversation["updated_at"] = datetime.now().isoformat()
        titled = title_from_first_message(conversation)
        try:
            save_conversations(CONVERSATIONS)
        except PersistenceError:
            record_error("stream_user_turn", PERSISTENCE_FAILED)
            if raw_history and raw_history[-1] is user_turn:
                raw_history.pop()
            if titled:  # the message was not kept, so neither is the title made from it
                conversation["title"] = DEFAULT_CONVO_TITLE
            yield f"data: {json.dumps({'error': PERSISTENCE_FAILED, 'done': True})}\n\n"
            yield f"data: {json.dumps({'token': '', 'done': True, 'message_count': len(raw_history)})}\n\n"
            return

        try:
            if memory_plan.due:  # DLQ-91: before this reply counts as in flight, so it never waits for itself
                yield f"data: {json.dumps({'status': 'summarizing', 'done': False})}\n\n"
                put_memory(messages_for_node, memory_plan, await remember_history(
                    req.conversation_id, conversation, memory_plan, node, preferred_model))
            # DL-UX-01: additive status events; token, notice, error and terminal events are unchanged.
            # The node counts as busy from here until its reply ends, however it ends (DL-ROUTE-04).
            prefix_cached = prompt_key is not None and NODE_ACTIVITY.last_prompt(node.url) == prompt_key
            others_in_flight = NODE_ACTIVITY.start(node.url, prompt_key)
            try:
                waiting = await waiting_status(node, preferred_model, messages_for_node, others_in_flight, prefix_cached)
                if req.node_policy == "auto":
                    waiting = {**waiting, "node_id": node.id}  # DLQ-17: say which node Auto picked
                yield f"data: {json.dumps(waiting)}\n\n"
                think = chat_thinking(node, preferred_model, images=bool(req.images), requested=req.think)
                async with ollama_chat(
                    node.url, preferred_model, messages_for_node, stream=True, timeout=node_stream_timeout(),
                    first_chunk_timeout=NODE_FIRST_CHUNK_TIMEOUT, idle_timeout=NODE_IDLE_TIMEOUT,
                    stream_timeout=NODE_STREAM_TIMEOUT,
                    num_predict=req.max_tokens, temperature=chat_temperature(req.temperature),
                    options=chat_node_options(node, preferred_model),
                    keep_alive=chat_keep_alive(conversation),
                    think=think,
                ) as stream:
                    async for chunk in stream:
                        tool_calls.extend(chunk.tool_calls)
                        if chunk.thinking and not thinking_sent and not full_response:
                            thinking_sent = True
                            yield f"data: {json.dumps({'status': 'thinking', 'done': False})}\n\n"
                        if chunk.content:
                            if first_token_at is None:
                                first_token_at = time.time()
                            full_response += chunk.content
                            yield f"data: {json.dumps({'token': chunk.content, 'done': False})}\n\n"
                    stats = stream_stats(stream.metrics, first_token_at - start_time if first_token_at else None)
                    if not stream.completed:
                        # DLQ-34: the node closed the stream without its final line. The text shown is
                        # kept marked incomplete below, like any other ending that is not a whole reply.
                        record_error("stream_ended_early", "The node closed the stream without its final line")
                        interrupted = STREAM_ENDED_EARLY
                        had_error = True
                        failure_kind = "ended_early"
                    else:
                        output_limit = empty_output_limit_error(
                            full_response, tool_calls, stream.done_reason,
                            node=node, model_id=preferred_model, sent=think, thought=bool(stream.thinking),
                        )
                        if output_limit is not None:
                            interrupted = output_limit["error"]
                            had_error = True
            except OllamaStreamError as e:
                # An in-band {"error"} NDJSON line (for example a runner crash) ends the reply. /v1 hid it
                # as an empty delta and the partial text was saved as a normal reply; now the partial text
                # is kept but marked incomplete, and the client gets an error event after it is saved.
                record_error("stream_node_error", str(e))
                print(f"⚠️ Node stream error after {len(full_response)} chars: {e}")
                interrupted = f"Model stopped with an error: {str(e)[:200]}"
                had_error = True
                failure_kind = "node_error"
            # DLQ-01: every transport ending keeps the text already shown, marked incomplete, and
            # reports the same fixed error after the save (see `interrupted` below).
            except httpx.TimeoutException:
                interrupted = "Node timed out"
                had_error = True
                failure_kind = "timeout"
            except httpx.ConnectError:
                interrupted = "Cannot connect to node"
                had_error = True
                failure_kind = "connect_error"
            except httpx.HTTPStatusError as e:
                body = e.response.content.decode("utf-8", errors="replace")[:200]
                interrupted = f"Node error {e.response.status_code}: {body}"
                had_error = True
                failure_kind = "http_error"
            except httpx.TransportError as e:
                record_error("stream_transport", type(e).__name__)
                interrupted = STREAM_CONNECTION_LOST
                had_error = True
                failure_kind = "connection_lost"
            except Exception as e:
                # Exception text stays in monitoring; the reply and the saved turn carry fixed text.
                record_error("stream_unexpected", f"{type(e).__name__}: {str(e)[:200]}")
                interrupted = STREAM_UNEXPECTED
                had_error = True
                failure_kind = "unexpected"
            finally:
                NODE_ACTIVITY.finish(node.url)
            # DLQ-21: a Stop never reaches here (GeneratorExit), so only real endings are counted.
            if failure_kind is not None:
                track_model_failure(preferred_model, failure_kind)
                record_outcome(PERFORMANCE_DB, model_id=preferred_model, node_id=node.id, outcome=failure_kind,
                               latency_ms=(time.time() - start_time) * 1000)
            elif output_limit is not None:
                record_outcome(PERFORMANCE_DB, model_id=preferred_model, node_id=node.id, outcome="output_limit",
                               latency_ms=(time.time() - start_time) * 1000)
            elif not had_error:
                record_outcome(PERFORMANCE_DB, model_id=preferred_model, node_id=node.id, outcome="ok",
                               latency_ms=(time.time() - start_time) * 1000, stats=stats)
            # From here on every ending saves (or deliberately skips) the reply itself.
            reply_kept = True

            # DLQ-73: a chat that was cleared or deleted while the model wrote gets nothing of this
            # reply, neither the whole one nor the partial text an error would keep.
            not_kept = False

            # A tool-call-only reply gets a visible notice and saves only the user turn.
            notice = None if had_error else tool_call_only_notice(full_response, tool_calls)
            if notice is not None:
                conversation["updated_at"] = datetime.now().isoformat()
                try:
                    save_conversations(CONVERSATIONS)
                except PersistenceError:
                    yield f"data: {json.dumps({'error': PERSISTENCE_FAILED, 'done': True})}\n\n"
                    had_error = True
                else:
                    yield f"data: {json.dumps({**notice, 'done': False})}\n\n"

            # DLQ-112: a whole reply without a word is none to keep. It ends like a failure before any text.
            if not had_error and notice is None and not full_response.strip():
                interrupted = ANSWER_EMPTY
                had_error = True

            # Post-process and persist only if we actually got a response (and no fatal stream error)
            if not had_error and notice is None:
                not_kept = not question_still_waits(req.conversation_id, conversation, user_msg_idx, user_turn)
            if not had_error and notice is None and not not_kept:
                try:
                    full_response = re.sub(
                        r"data:image\/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9\/+=]+",
                        "[image]",
                        full_response,
                        flags=re.MULTILINE,
                    )

                    if req.images:
                        for img in req.images:
                            if img in full_response:
                                full_response = full_response.replace(img, "[image]")
                    # Persist assistant message to conversation (unpruned history)
                    convo_history = get_history(req.conversation_id, user_id=user_id)
                    assistant_msg_idx = len(convo_history)
                    sources = reply_sources(context_budget)
                    convo_history.append(saved_reply(full_response, sources, preferred_model, node.id))
                    if user_text:
                        store_message_embedding(req.conversation_id, user_msg_idx, "user", user_text)
                    store_message_embedding(req.conversation_id, assistant_msg_idx, "assistant", full_response)

                    convo = CONVERSATIONS[req.conversation_id]
                    convo["updated_at"] = datetime.now().isoformat()
                    capture_project_artifact(
                        project_id,
                        req.conversation_id,
                        assistant_msg_idx,
                        full_response,
                    )

                    save_conversations(CONVERSATIONS)

                    try:
                        actual_tokens = estimate_tokens(full_response) + (estimate_tokens(user_text) if user_text else 0)
                        model_meta = get_model_meta(preferred_model)
                        cost = (actual_tokens / 1000) * model_meta.get("cost_per_1k", 0)
                        log_entry = {
                            "conversation_id": req.conversation_id,
                            "model": preferred_model,
                            "node": node.id,
                            "tokens": actual_tokens,
                            "cost": cost,
                            "timestamp": datetime.now().isoformat(),
                        }
                        with open(COST_LOG, "a") as f:
                            f.write(json.dumps(log_entry) + "\n")
                    except Exception as e:
                        record_error("cost_log", str(e))

                    try:
                        actual_tokens = estimate_tokens(full_response) + (estimate_tokens(user_text) if user_text else 0)
                        cost = (actual_tokens / 1000) * model_meta.get("cost_per_1k", 0)
                        latency_ms = (time.time() - start_time) * 1000
                        comp_score = complexity_score(user_text, len(history))
                        log_performance(user_id, req.conversation_id, preferred_model, actual_tokens, cost, latency_ms, comp_score)
                    except Exception as e:
                        record_error("perf_log", str(e))
                except PersistenceError:
                    record_error("stream_finalize", PERSISTENCE_FAILED)
                    yield f"data: {json.dumps({'error': PERSISTENCE_FAILED, 'done': True})}\n\n"
                    had_error = True
                except Exception as e:
                    record_error("stream_finalize", str(e))

            if interrupted is not None:
                if question_still_waits(req.conversation_id, conversation, user_msg_idx, user_turn):
                    interrupted = keep_incomplete_reply(conversation, full_response, interrupted, {"model": preferred_model, "node_id": node.id})
                    yield error_event(interrupted, output_limit)
                elif full_response.strip():
                    not_kept = True
                else:  # no text to keep, so the ending reads as it always did
                    yield error_event(interrupted, output_limit)
            if not_kept:
                yield error_event(REPLY_NOT_KEPT)
                had_error = True

            if sources and not had_error and notice is None:
                yield f"data: {json.dumps({'sources': sources, 'done': False})}\n\n"
            if stats and not had_error and notice is None:
                yield f"data: {json.dumps({'stats': stats, 'done': False})}\n\n"
            # Always send terminal event so client doesn’t see incomplete chunked encoding
            count = kept_message_count(req.conversation_id, conversation) if not_kept else len(raw_history)
            yield f"data: {json.dumps({'token': '', 'done': True, 'message_count': count})}\n\n"
        except (asyncio.CancelledError, GeneratorExit):
            # DLQ-01: the client went away (Stop or a closed window) mid reply. Keep what it was
            # shown, marked as stopped, so a reload matches the screen.
            if not reply_kept and question_still_waits(req.conversation_id, conversation, user_msg_idx, user_turn):
                keep_incomplete_reply(conversation, full_response, STREAM_STOPPED, {"model": preferred_model, "node_id": node.id})
            raise
    
    # DLQ-55: the answer's headers say where the question is kept, so Edit can name it by that place.
    return StreamingResponse(
        stream_generator(), media_type="text/event-stream", headers=message_place_headers(user_msg_idx),
    )

# ============================================================
# DLQ-07: REGENERATE AND CONTINUE. DLQ-24: ASK AGAIN
# ============================================================
REDO_NOTHING = "There is no reply to redo"
REDO_NOT_INCOMPLETE = "Only an incomplete reply can be continued"
REDO_CHANGED = "The conversation changed during the reply; nothing was replaced"
REDO_EMPTY = "The model returned no text; the earlier reply was kept"
ANSWER_NOTHING = "There is no unanswered message to ask again"
ANSWER_EMPTY = "The model returned no text; no reply was saved"


# Keys on saved messages that are for the reader only and never reach a model.
READER_ONLY_KEYS = frozenset({"sources", "origin", "image_count"})


def question_as_saved(text: str, images: Optional[list]) -> dict:
    """A question as the router keeps it: its text, or "[image]" for an image sent without text.

    DLQ-59: attached images are never kept, so Regenerate and Continue ask with the text alone. A
    question that came with images therefore says how many, which lets a page say so before the
    press. The number is for the reader only (`READER_ONLY_KEYS`), and a question without images is
    saved exactly as before.
    """
    turn = {"role": "user", "content": text if text else "[image]"}
    if images:
        turn["image_count"] = len(images)
    return turn


def saved_reply(content: str, sources: Optional[list], model: str, node_id: str) -> dict:
    """A completed reply as saved: its text, its project sources, and which model and node wrote it."""
    reply = {"role": "assistant", "content": content}
    if sources:
        reply["sources"] = sources
    reply["origin"] = {"model": model, "node_id": node_id}
    return reply


class ChatRedoRequest(BaseModel):
    conversation_id: str
    mode: Literal["regenerate", "continue", "answer"]
    node_id: str
    model: str
    max_tokens: Optional[int] = Field(default=2048, ge=1)
    temperature: Optional[float] = 0.7
    think: ThinkSetting = None

    _think_shape = field_validator("think")(checked_think_setting)


def last_chat_turn(messages: List[dict]) -> Optional[int]:
    """The index of the last user or assistant turn, or None. Image records are not turns."""
    for index in range(len(messages) - 1, -1, -1):
        if messages[index].get("role") in {"user", "assistant"} and messages[index].get("type") != IMAGE_REF_TYPE:
            return index
    return None


def redo_target(messages: List[dict], mode: str) -> int:
    """The index of the last chat turn, which must suit the mode.

    ``answer`` needs a question with no reply after it. The other modes need the reply to replace.
    """
    last = last_chat_turn(messages)
    role = None if last is None else messages[last].get("role")
    if mode == "answer":
        if role != "user":
            raise HTTPException(409, ANSWER_NOTHING)
        return last
    if role != "assistant":
        raise HTTPException(409, REDO_NOTHING)
    if mode == "continue" and not messages[last].get("incomplete"):
        raise HTTPException(409, REDO_NOT_INCOMPLETE)
    return last


def still_unanswered(conversation: dict, index: int, question: dict) -> bool:
    """Whether `question` is still the conversation's last chat turn, so a reply to it can be saved."""
    messages = conversation.get("messages") or []
    return last_chat_turn(messages) == index and messages[index] is question


# DLQ-73: a first send, checked the way a redo is (DLQ-59).
REPLY_NOT_KEPT = "The chat changed while the reply was being written, so the reply was not kept"


def question_still_waits(conversation_id: str, conversation: dict, index: int, question: dict) -> bool:
    """Whether the chat is still there and `question` is still its last chat turn.

    Clear puts a new list in the chat and Delete takes the chat away while the model writes, so
    this reads the chat as it is kept now. A reply to a question that does not wait any more is
    not saved, and nothing about it is stored.
    """
    return CONVERSATIONS.get(conversation_id) is conversation and still_unanswered(conversation, index, question)


def kept_message_count(conversation_id: str, conversation: dict) -> int:
    """The count of the chat as it is kept now, which is none for a chat that is gone."""
    if CONVERSATIONS.get(conversation_id) is not conversation:
        return 0
    return len(conversation.get("messages") or [])


def log_reply_usage(
    user_id: str, conversation_id: str, model_id: str, node_id: str,
    written: str, user_text: str, turns: int, started: float,
) -> None:
    """DLQ-59: the cost row and the performance row of a saved redo, as a first send writes them.

    A redo asks a model as a send does, so it belongs in the cost log and counts toward the
    budget, which is summed from the performance rows. `written` is the text this request added
    (for Continue the new part, never the partial reply it continues) and `user_text` the question
    it answers, the two a first send counts. `turns` is the length of the history the model was
    sent. A row that cannot be written is recorded by its error's type and never reaches the
    reply, which is saved by then.
    """
    tokens = estimate_tokens(written) + (estimate_tokens(user_text) if user_text else 0)
    cost = (tokens / 1000) * get_model_meta(model_id).get("cost_per_1k", 0)
    try:
        with open(COST_LOG, "a") as f:
            f.write(json.dumps({
                "conversation_id": conversation_id, "model": model_id, "node": node_id,
                "tokens": tokens, "cost": cost, "timestamp": datetime.now().isoformat(),
            }) + "\n")
    except Exception as e:
        record_error("cost_log", type(e).__name__)
    log_performance(
        user_id, conversation_id, model_id, tokens, cost, (time.time() - started) * 1000,
        complexity_score(user_text, turns),
    )


# SHOT-2: where Continue joins the new text to the partial reply. The router decides, before it sends
# the first piece, so the live reply and the saved one cannot differ: the page only appends.
#
# A space, a line break or punctuation on either side of the join is left as it is. Between two
# letters the text alone does not say whether the reply was cut after a word or inside one. A node
# passes the model's text on as written, with the space, so there a missing space means "inside a
# word", with two exceptions that get one space: both sides are words by the evidence below and the
# two together are not, or the model reasoned first, because Ollama trims the text after that. When
# the evidence is missing the halves stay together, since a space would split a word for good.
COMMON_WORDS = frozenset("""
    a about after again all also always am an and any are as at back be been before below best both but by
    can could did do does done down each end even every few first for from full get give go good had half
    has have he her here him his how i if in is it its just keep last left let like long made make many may
    me more most much must my need never new next no not now of off old on once one only open or other our
    out over own part per place put right run said same see set she should side so some start still such
    take than that the their them then there these they this those time to too turn two under until up us
    use used very was way we well were what when where which while who will with work would you your
    another anyone anything became become because cannot everyone everything however into itself maybe
    myself nobody nothing onto otherwise ourselves outside setup someone something sometimes somewhere
    themselves therefore today together upon whatever whenever wherever whether within without
""".split())
LAST_WORD = re.compile(r"(?:^|[\s(\[\"'*\u201c\u2018])([^\W\d_]+)\Z")
WHOLE_WORD = re.compile(r"[^\W\d_]+(?:['\u2019][^\W\d_]+)*")


def continuation_gap(partial: str, continuation: str, reasoned: bool) -> str:
    """One space or nothing: what belongs between a partial reply and the text that continues it."""
    last, first = LAST_WORD.search(partial), WHOLE_WORD.match(continuation)
    if last is None or first is None or partial.count("```") % 2:
        return ""
    left, right = last[1].lower(), first[0].lower()
    if max(left + right) >= "\u0590":  # a script this rule does not know, many of them without spaces
        return ""
    used = {word.lower() for word in WHOLE_WORD.findall(partial[:last.start(1)]) if len(word) > 2}
    words = COMMON_WORDS | used
    if left + right in words:
        return ""
    return " " if reasoned or (left in words and right in words) else ""


def file_answer(content: bytes | str, media_type: str, headers: dict[str, str] | None = None) -> Response:
    """DLQ-80: an answer of raw bytes names its type and tells the browser not to guess another."""
    return Response(content, media_type=media_type,
                    headers={**(headers or {}), "X-Content-Type-Options": STATIC_CONTENT_TYPE_OPTIONS})


@app.post("/chat/redo")
async def chat_redo(req: ChatRedoRequest, request: Request = None, user_id: str = Depends(get_current_user)):
    """Stream a new version of the last reply. The earlier reply stays until the new one completes.

    ``regenerate`` asks again without the last reply; ``continue`` sends an incomplete reply as the
    assistant prefix and joins what follows to it (`continuation_gap`). Errors, Stop and empty
    replies change nothing.

    DLQ-24: ``answer`` replies to a last question that has no reply (the reader stopped it, or the
    node failed, before any text). The question is already saved, so none is added. It ends the way
    `chat_stream` does: a complete reply is appended, text shown before an error or a Stop is kept
    marked incomplete, and no text saves nothing. A reply is saved only while that question is
    still the last chat turn, so one question never gets two.
    """
    if request:
        check_rate_limit(request.client.host)
    assert_convo_owner(req.conversation_id, user_id)
    conversation = CONVERSATIONS[req.conversation_id]
    raw_history = conversation.setdefault("messages", [])
    target_idx = redo_target(raw_history, req.mode)
    target = raw_history[target_idx]
    answering = req.mode == "answer"

    def in_place() -> bool:
        """DLQ-59: whether the chat still holds the turn this redo acts on, where it was at the start.

        Clear puts a new list in the chat and Delete takes the chat away while the model writes, so
        this reads the chat as it is kept now, never the list this request read at its start.
        """
        if CONVERSATIONS.get(req.conversation_id) is not conversation:
            return False
        if answering:
            return still_unanswered(conversation, target_idx, target)
        messages = conversation.get("messages") or []
        return target_idx < len(messages) and messages[target_idx] is target

    project_id = conversation.get("project_id")
    project_cfg = get_project(project_id, user_id) if project_id else {}
    node = get_node_by_id(req.node_id)
    await require_model_available(node, req.model)
    require_listed_thinking(node, req.model, req.think)
    preferred_model = req.model
    origin = {"model": preferred_model, "node_id": node.id}

    # What the model is sent ends with the question: the target itself, or the one before the reply.
    asked = raw_history[:target_idx + 1] if answering else raw_history[:target_idx]
    user_text = next(
        (m.get("content") for m in reversed(asked)
         if m.get("role") == "user" and isinstance(m.get("content"), str)),
        "",
    )
    prefix = str(target.get("content") or "") if req.mode == "continue" else ""
    memory_plan = plan_prompt_history(asked, conversation)
    history = prepare_history_for_prompt(asked, plan=memory_plan)
    system_prompt = resolve_conversation_system_prompt(conversation, project_cfg)
    try:
        messages_for_node, context_budget = chat_messages_for_node(
            project_id=project_id,
            project=project_cfg,
            model_id=preferred_model,
            max_tokens=req.max_tokens,
            user_text=user_text,
            system_prompt=system_prompt,
            history=history,
        )
    except ProjectContextError as exc:
        raise context_http_error(exc)
    if prefix:
        messages_for_node.append({"role": "assistant", "content": prefix})

    model_meta = get_model_meta(preferred_model)
    est_cost = (estimate_tokens(user_text) / 1000) * model_meta.get("cost_per_1k", 0)
    spent, budget = get_user_spent(user_id), get_user_budget(user_id)
    if spent + est_cost > budget:
        raise HTTPException(402, f"Budget exceeded. Spent ${spent:.4f} / ${budget:.4f}.")

    async def redo_generator():
        full_response = ""
        # Continue after a word: the first word that follows is held until it is whole.
        opening = "" if LAST_WORD.search(prefix) else None
        thinking_sent = False
        tool_calls: List[dict] = []
        start_time = time.time()
        first_token_at = None
        stats = None
        failure = None
        failure_kind = None
        done_reason = None
        thought = False  # DLQ-58: whether reasoning arrived, which a reply that used its whole limit reports
        output_limit = None
        think = chat_thinking(node, preferred_model, images=False, requested=req.think)
        if memory_plan.due:  # DLQ-91, as in chat_stream; a Stop here has nothing to save
            yield f"data: {json.dumps({'status': 'summarizing', 'done': False})}\n\n"
            put_memory(messages_for_node, memory_plan, await remember_history(
                req.conversation_id, conversation, memory_plan, node, preferred_model))
        others_in_flight = NODE_ACTIVITY.start(node.url, None)
        try:
            yield f"data: {json.dumps(await waiting_status(node, preferred_model, messages_for_node, others_in_flight, False))}\n\n"
            async with ollama_chat(
                node.url, preferred_model, messages_for_node, stream=True, timeout=node_stream_timeout(),
                first_chunk_timeout=NODE_FIRST_CHUNK_TIMEOUT, idle_timeout=NODE_IDLE_TIMEOUT,
                stream_timeout=NODE_STREAM_TIMEOUT,
                num_predict=req.max_tokens, temperature=chat_temperature(req.temperature),
                options=chat_node_options(node, preferred_model),
                keep_alive=chat_keep_alive(conversation),
                think=think,
            ) as stream:
                async for chunk in stream:
                    tool_calls.extend(chunk.tool_calls)
                    if chunk.thinking and not thinking_sent and first_token_at is None:  # L12: as in chat_stream
                        thinking_sent = True
                        yield f"data: {json.dumps({'status': 'thinking', 'done': False})}\n\n"
                    text = chunk.content
                    if text and first_token_at is None:
                        first_token_at = time.time()
                    if opening is not None and (text or chunk.done):
                        opening += text
                        if opening.isalpha() and len(opening) < 24 and not chunk.done:
                            continue
                        text = continuation_gap(prefix, opening, thinking_sent) + opening
                        opening = None
                    if text:
                        full_response += text
                        yield f"data: {json.dumps({'token': text, 'done': False})}\n\n"
                stats = stream_stats(stream.metrics, first_token_at - start_time if first_token_at else None)
                done_reason, thought = stream.done_reason, bool(stream.thinking)
                if not stream.completed:  # DLQ-34: no final line, so this is not a whole reply
                    record_error("stream_ended_early", "The node closed the stream without its final line")
                    failure, failure_kind = STREAM_ENDED_EARLY, "ended_early"
        except OllamaStreamError as e:
            record_error("stream_node_error", str(e))
            failure, failure_kind = f"Model stopped with an error: {str(e)[:200]}", "node_error"
        except httpx.TimeoutException:
            failure, failure_kind = "Node timed out", "timeout"
        except httpx.ConnectError:
            failure, failure_kind = "Cannot connect to node", "connect_error"
        except httpx.HTTPStatusError as e:
            failure, failure_kind = f"Node error {e.response.status_code}", "http_error"
        except httpx.TransportError as e:
            record_error("stream_transport", type(e).__name__)
            failure, failure_kind = STREAM_CONNECTION_LOST, "connection_lost"
        except (asyncio.CancelledError, GeneratorExit):
            # Stop: a redo leaves the earlier reply as it was; a first answer keeps the text shown.
            if answering and in_place():
                keep_incomplete_reply(conversation, full_response, STREAM_STOPPED, origin)
            raise
        except Exception as e:
            record_error("stream_unexpected", f"{type(e).__name__}: {str(e)[:200]}")
            failure, failure_kind = STREAM_UNEXPECTED, "unexpected"
        finally:
            NODE_ACTIVITY.finish(node.url)
        # DLQ-21: a redo is a reply like any other, so it feeds model health and the scorecard.
        if failure_kind:
            track_model_failure(preferred_model, failure_kind)
        if failure is None:
            output_limit = empty_output_limit_error(
                full_response, tool_calls, done_reason, node=node, model_id=preferred_model, sent=think, thought=thought,
            )
            failure = output_limit["error"] if output_limit else None
        # DLQ-79: one row for this reply, of the output limit's own kind when that is how it ended.
        outcome = failure_kind or ("output_limit" if output_limit else "ok")
        record_outcome(PERFORMANCE_DB, model_id=preferred_model, node_id=node.id, outcome=outcome,
                       latency_ms=(time.time() - start_time) * 1000, stats=stats if outcome == "ok" else None)

        notice = None if failure else tool_call_only_notice(full_response, tool_calls)
        if failure is None and notice is None and not full_response.strip():
            failure = ANSWER_EMPTY if answering else REDO_EMPTY
        if failure is None and notice is None:
            if not in_place():
                failure = REPLY_NOT_KEPT if answering else REDO_CHANGED
            else:
                content = prefix + re.sub(
                    r"data:image\/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9\/+=]+", "[image]", full_response,
                )
                sources = reply_sources(context_budget)
                reply = saved_reply(content, sources, preferred_model, node.id)
                if answering:  # a first answer goes at the end, after its question
                    reply_idx = len(conversation["messages"])
                    conversation["messages"].append(reply)
                else:  # a redo takes the earlier reply's place
                    reply_idx = target_idx
                    conversation["messages"][target_idx] = reply
                conversation["updated_at"] = datetime.now().isoformat()
                title_from_first_message(conversation)
                try:
                    save_conversations(CONVERSATIONS)
                except PersistenceError:
                    if answering:
                        conversation["messages"].pop()
                    else:
                        conversation["messages"][target_idx] = target
                    failure = PERSISTENCE_FAILED
                else:
                    log_reply_usage(
                        user_id, req.conversation_id, preferred_model, node.id,
                        full_response, user_text, len(history), start_time,
                    )
                    if answering and user_text:
                        store_message_embedding(req.conversation_id, target_idx, "user", user_text)
                    store_message_embedding(req.conversation_id, reply_idx, "assistant", content)
                    capture_project_artifact(project_id, req.conversation_id, reply_idx, content)
                    if sources:
                        yield f"data: {json.dumps({'sources': sources, 'done': False})}\n\n"
                    if stats:
                        yield f"data: {json.dumps({'stats': stats, 'done': False})}\n\n"
        elif answering and failure is not None:
            # As in chat_stream: text shown before the error is kept, marked incomplete, while the
            # chat still has a place for it (DLQ-113).
            if in_place():
                failure = keep_incomplete_reply(conversation, full_response, failure, origin)
            elif full_response.strip():
                failure = REPLY_NOT_KEPT
        if notice is not None:
            yield f"data: {json.dumps({**notice, 'done': False})}\n\n"
        if failure is not None:
            yield error_event(failure, output_limit)
        count = kept_message_count(req.conversation_id, conversation)  # DLQ-59
        yield f"data: {json.dumps({'token': '', 'done': True, 'message_count': count})}\n\n"

    return StreamingResponse(redo_generator(), media_type="text/event-stream")

@app.post("/conversations/{conversation_id}/clear")
def clear_conversation(conversation_id: str, user_id: str = Depends(get_current_user)):
    """Clear all messages from a conversation but keep it registered."""
    assert_convo_owner(conversation_id, user_id)
    
    CONVERSATIONS[conversation_id]["messages"] = []
    # DLQ-91: a summary of the cleared messages is cleared with them.
    for key in ("tool_activity", "memory", "memory_failed", "summary", "last_summary_at"):
        CONVERSATIONS[conversation_id].pop(key, None)
    CONVERSATIONS[conversation_id]["updated_at"] = datetime.now().isoformat()
    save_conversations(CONVERSATIONS)

    return {
        "status": "cleared",
        "conversation_id": conversation_id
    }

@app.get("/conversations/{conversation_id}/should_restart")
def check_restart_suggestion(conversation_id: str, user_id: str = Depends(get_current_user)):
    """Suggest starting new conversation if current is long."""
    assert_convo_owner(conversation_id, user_id)
    history = CONVERSATIONS[conversation_id].get("messages", [])
    should_restart = len(history) > 12
    return {
        "should_restart": should_restart,
        "message_count": len(history),
        "reason": "Long conversations may lose context—consider starting fresh" if should_restart else None
    }

@app.get("/conversations/{conversation_id}/export")
def export_conversation(conversation_id: str, format: str = "markdown", user_id: str = Depends(get_current_user)):
    """Export a conversation as markdown or JSON."""
    assert_convo_owner(conversation_id, user_id)
    convo = CONVERSATIONS[conversation_id]
    if format.lower() == "json":
        return convo
    if format.lower() == "markdown":
        md_lines = [f"# {convo.get('title', DEFAULT_CONVO_TITLE)}", ""]
        for msg in convo.get("messages", []):
            role = msg.get("role", "unknown").upper()
            content = msg.get("content", "")
            md_lines.append(f"**{role}:** {content}")
            md_lines.append("")
        md = "\n".join(md_lines)
        filename = re.sub(r"[^A-Za-z0-9._-]+", "-", convo.get("title", "conversation")).strip("-") or "conversation"
        return file_answer(md, "text/markdown", {"Content-Disposition": f'attachment; filename="{filename}.md"'})
    raise HTTPException(400, "Unsupported format")

# ============================================================
# STATIC FILES
# ============================================================

# DLQ-41: the content security policy of the page. Scripts, styles and connections come from the
# page's own origin only, images also from data: and blob: URLs (attachment previews and generated
# images), and the page holds no frame, plugin or <base>, cannot be framed, and posts forms only to
# its own origin. An inline script, an inline style, a style attribute in markup, eval() and a request
# to another host are refused by the browser, so text that reaches the page cannot run as code or
# send anything out. It does not stop a script the router itself serves, and it is no reason to build
# page content from strings: appendMarkdown and the approval preview keep building DOM nodes.
# tests/static_policy.cjs reads these lines for the browser fixtures, so keep this exact form: one
# quoted piece a line, four spaces in, nothing else inside the parentheses.
STATIC_CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-src 'none'; "
    "frame-ancestors 'none'; form-action 'self'"
)

# DLQ-62: three more headers on the same answers. tests/static_policy.cjs reads these lines too, the
# two short values as one quoted piece on the line of the name, and the permissions policy in the
# form of the policy above.
#
# X-Content-Type-Options: the browser takes the type of a file from its header and never guesses
# another one from what the file holds. A script or a style sheet whose header names another type is
# then refused, which is why STATIC_CONTENT_TYPES below fixes the types of the bundle.
STATIC_CONTENT_TYPE_OPTIONS = "nosniff"
# Referrer-Policy: no request the page makes and no link a reader follows names the address the page
# came from, which can be a private host name. Nothing in the router reads a referrer.
STATIC_REFERRER_POLICY = "no-referrer"
# Permissions-Policy: the device and sensor features the page does not use are taken away from the
# page and from anything inside it, so a script that should not be there cannot ask for the camera,
# the screen, the place or a device. The microphone stays, for the page's own origin: voice input
# uses it. Only browsers built on Chromium read this header, and they write a warning to the
# console of every page for a feature name they do not know, so the list holds no name the test
# browsers do not know (bluetooth is one). A feature the page starts to use has to leave this
# list first.
STATIC_PERMISSIONS_POLICY = (
    "accelerometer=(), camera=(), clipboard-read=(), display-capture=(), geolocation=(), gyroscope=(), hid=(), "
    "idle-detection=(), magnetometer=(), microphone=(self), midi=(), payment=(), serial=(), usb=()"
)
STATIC_SECURITY_HEADERS = {
    "Content-Security-Policy": STATIC_CONTENT_SECURITY_POLICY,
    "X-Content-Type-Options": STATIC_CONTENT_TYPE_OPTIONS,
    "Referrer-Policy": STATIC_REFERRER_POLICY,
    "Permissions-Policy": STATIC_PERMISSIONS_POLICY,
}
# The type of each kind of file a page loads. The framework would ask the host's own table, which on
# Windows is the registry and can name plain text for a script; with nosniff the page would then stay
# empty. A kind of file that is not named here keeps the host's type.
STATIC_CONTENT_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
}


class RevalidatedStaticFiles(StaticFiles):
    """Static bundle that browsers revalidate on every load.

    index.html loads its scripts and styles by fixed URLs, so heuristic freshness
    kept an old app.js running against a newer router. `no-cache` keeps the
    ETag/Last-Modified 304 path; API routes set their own headers.

    DLQ-41: every file it sends carries the content security policy above. The 304
    answer carries it too, because a browser adds a 304's headers to the copy it
    kept, and that copy may be older than the policy.

    DLQ-62: the same answers carry the three other headers of STATIC_SECURITY_HEADERS,
    and a file of a kind named in STATIC_CONTENT_TYPES is sent with that type. A 304
    names no type.
    """

    def file_response(self, full_path, *args, **kwargs) -> Response:
        response = super().file_response(full_path, *args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        response.headers.update(STATIC_SECURITY_HEADERS)
        fixed_type = STATIC_CONTENT_TYPES.get(Path(full_path).suffix.lower())
        if fixed_type and "content-type" in response.headers:
            response.headers["content-type"] = fixed_type
        return response


# DLQ-22: warm a model before the first message, and show which models a node holds ---------

class ModelWarmRequest(BaseModel):
    model: str = Field(min_length=1, max_length=256)


@app.get("/nodes/{node_id}/loaded")
async def node_loaded_models(node_id: str, _auth=Depends(require_api_key)):
    """Models the node holds in memory now (``/api/ps``); ``loaded`` is null when the node did not answer."""
    node = get_node_by_id(node_id)
    loaded = await ollama_loaded_models(node.url, timeout=NODE_PS_TIMEOUT)
    return {"node_id": node.id, "loaded": sorted(loaded) if loaded is not None else None}


@app.post("/nodes/{node_id}/models/warm")
async def warm_node_model(node_id: str, req: ModelWarmRequest, _auth=Depends(require_api_key)):
    """Load ``req.model`` on the node with plain chat's ``num_ctx`` and ``keep_alive`` (DLQ-22).

    Matching options matter: a different Runner setting would make the first real message
    reload the model. Node failures answer one fixed message; their text goes only to
    ``recent_errors``.
    """
    node = get_node_by_id(node_id)
    await require_model_available(node, req.model)
    try:
        await ollama_load_model(
            node.url, req.model, options=chat_node_options(node, req.model),
            keep_alive=CHAT_KEEP_ALIVE, timeout=node_complete_timeout(),
        )
    except Exception as exc:  # httpx errors and timeouts
        record_error("model_warm", f"{node.id}/{req.model}: {type(exc).__name__}")
        raise HTTPException(502, "The node could not load that model")
    loaded = await ollama_loaded_models(node.url, timeout=NODE_PS_TIMEOUT)
    return {
        "node_id": node.id, "model": req.model, "warmed": True,
        "loaded": model_is_loaded(req.model, loaded) if loaded is not None else None,
    }


# DLQ-21: model health counts streamed failures too, and every ending feeds the scorecard --------

from davellm_scorecard import SCORECARD_DAYS, record_outcome, scorecard  # below the pinned handlers


def chat_failure(model_id: str, node: NodeConfig, kind: str, started: float) -> None:
    """Count a node failure on `/chat` in model health and the scorecard."""
    track_model_failure(model_id, kind)
    record_outcome(PERFORMANCE_DB, model_id=model_id, node_id=node.id, outcome=kind,
                   latency_ms=(time.time() - started) * 1000)


@app.get("/monitoring/models")
def model_scorecard(_auth=Depends(require_api_key)):
    """Per model over the last week: replies, failures, error rate, mean time to first token and tokens per second."""
    return {"days": SCORECARD_DAYS, "models": scorecard(PERFORMANCE_DB, days=SCORECARD_DAYS)}


# DLQ-16: metadata-only run journal ----------------------------------------------------------

from davellm_run_journal import JOURNAL_NAME, RunJournal, recent_runs  # below the pinned handlers

RUN_JOURNAL = RunJournal(BASE_DIR / JOURNAL_NAME)
HARNESS.event_sink = RUN_JOURNAL  # replaces the NoopEventSink the harness was built with


# DLQ-114: a run answers before its time is up ------------------------------------------------

from davellm_run_context import ANSWER_NOW, answer_reserve, has_tool_results  # below the pinned handlers


async def invoke_run_model(messages: List[Dict], schemas: List[Dict]) -> dict:
    """One model step of a run, which leaves time for an answer once the run has tool results.

    A step may use the time up to the reserve, then it is stopped and the model is asked for the
    answer with no tools. A step that begins inside the reserve is asked for the answer at once. A
    run with no results has nothing to answer from, so it keeps all of its time, as before.
    """
    binding = HOST_RUN_CONTEXT.get()
    snapshot = (HARNESS.snapshot(binding.run_id).snapshot
                if binding is not None and binding.run_id and binding.continue_nudge else None)
    if snapshot is None or snapshot.deadline_at is None or not has_tool_results(messages):
        return await invoke_harness_model(messages, schemas)
    left = (datetime.fromisoformat(snapshot.deadline_at) - datetime.now(timezone.utc)).total_seconds()
    step = HARNESS.model_timeout_seconds
    spare = min(left, step) - answer_reserve(snapshot.budget.total_wall_seconds or left, step)
    if spare > 0:
        try:
            async with asyncio.timeout(spare) as limit:
                return await invoke_harness_model(messages, schemas)
        except TimeoutError:
            if not limit.expired():
                raise
    return await _answer_from_results(binding, messages)


async def _answer_from_results(binding: HostRunBinding, messages: List[Dict]) -> dict:
    """Ask for the answer with no tools, and once more when the reply is empty or calls a tool.

    A call in the reply is dropped here, so the harness never sees it and nothing runs.
    """
    # No tool is offered, so there is no selection to hold a reply to. The usage list stays shared.
    token = HOST_RUN_CONTEXT.set(replace(binding, selected_tools=()))
    try:
        for _attempt in range(2):
            result = await _invoke_harness_model_once(
                [*messages, {"role": "system", "content": ANSWER_NOW}], [])
            message = dict(reply_message(result))
            content = message.get("content")
            called = message.pop("tool_calls", None)
            if not called and (_tools_called(result) or looks_like_text_tool_call(content)):
                message["content"] = content = ""
            if isinstance(content, str) and content.strip():
                break
    finally:
        HOST_RUN_CONTEXT.reset(token)
    return {**result, "message": message}


HARNESS.invoke_model = invoke_run_model  # wraps invoke_harness_model, which sits above the pinned handlers


@app.get("/monitoring/runs")
def run_history(_auth=Depends(require_api_key)):
    """Recent tool runs from the journal: ids, counts, timings and how each ended, never content."""
    return {"runs": recent_runs(RUN_JOURNAL), "write_failures": RUN_JOURNAL.failures}


# DLQ-17: opt-in Auto node -----------------------------------------------------------------

async def pick_auto_node(
    selected: NodeConfig, model_id: Optional[str], prompt_tokens: int = 0, think: bool | str | None = None,
) -> NodeConfig:
    """Among nodes whose known inventory lists ``model_id``, the one likely to answer soonest.

    Order (DLQ-38): a node that answered the memory check (``/api/ps``) before one that did not,
    then a ``gpu`` profile before a ``cpu`` profile, then the model already in memory, then fewer
    of this router's requests in flight, then a prompt within the node's profile limit
    (DL-ROUTE-02), then the selected node. A profile says what a node is and not that it is up,
    so a ``cpu`` profile is set back only while a ``gpu`` node answered the memory check, and a
    node with no ``compute`` in its profile is not moved by that step. Only nodes whose inventory
    is already known compete with the selected one, so Auto never adds an inventory fetch, and
    the result still passes ``require_model_available``.
    DLQ-33: a message with an explicit thinking setting competes only among nodes that would take
    that setting (``thinking_refusal``), so Auto never trades the setting for a faster node.
    """
    if not model_id:
        return selected
    candidates = [selected] + [
        node for node in NODE_CONFIGS
        if node.id != selected.id and model_id in (MODEL_INVENTORY.get(node.id) or ())
        and thinking_refusal(node, model_id, think) is None
    ]
    if len(candidates) == 1:
        return selected
    loaded = await asyncio.gather(*(
        ollama_loaded_models(node.url, timeout=NODE_PS_TIMEOUT) for node in candidates
    ))

    def compute(node: NodeConfig) -> Optional[str]:
        profile = NODE_PROFILES.get(node.id)
        return profile.compute if profile is not None else None

    gpu_answered = any(
        loaded[position] is not None and compute(node) == "gpu" for position, node in enumerate(candidates)
    )

    def rank(item):
        position, node = item
        silent = loaded[position] is None
        behind_gpu = gpu_answered and compute(node) == "cpu"
        resident = not silent and model_is_loaded(model_id, loaded[position])
        over = prompt_size_check(NODE_PROFILES.get(node.id), model_id, prompt_tokens) is not None
        return (silent, behind_gpu, not resident, NODE_ACTIVITY.in_flight(node.url), over, position)

    return min(enumerate(candidates), key=rank)[1]


def pick_auto_node_sync(
    selected: NodeConfig, model_id: Optional[str], prompt_tokens: int = 0, think: bool | str | None = None,
) -> NodeConfig:
    """`pick_auto_node` for synchronous routes, which FastAPI runs in a worker thread."""
    import anyio.from_thread

    return anyio.from_thread.run(pick_auto_node, selected, model_id, prompt_tokens, think)


# DLQ-19: edit and resend forks a new conversation at the edited user turn ------------------

import copy  # below the pinned handlers

from pydantic import model_validator  # noqa: E402  (below the pinned handlers)

# DLQ-55: the router names a message by its place in the chat it keeps. A page shows bubbles the
# router does not keep (an attached image, an error line under a reply that never started), so a
# place on the screen is no name. `/chat/stream` says where it keeps a question with the first bytes
# of its answer, before the node is asked, so the page knows it whatever the reply does next.
MESSAGE_INDEX_HEADER = "X-Dave-Message-Index"
EDIT_TARGET_MOVED = "This chat no longer matches what is shown here. Load it again, then press Edit once more."


def message_place_headers(index: int) -> Dict[str, str]:
    """The place of a saved question, readable by a page on another allowed origin too."""
    return {MESSAGE_INDEX_HEADER: str(index), "Access-Control-Expose-Headers": MESSAGE_INDEX_HEADER}


class ConversationForkRequest(BaseModel):
    """The message to edit: its place in the saved chat, the text the page shows for it, or both."""

    message_index: Optional[int] = Field(default=None, ge=0)
    content: Optional[str] = None

    @model_validator(mode="after")
    def _names_a_message(self):
        if self.message_index is None and self.content is None:
            raise ValueError("message_index or content is required")
        return self


def fork_target(messages: List[dict], req: ConversationForkRequest) -> int:
    """DLQ-55: the index of the question a fork request names.

    A request that carries the text is held to it. With a place, that place must hold exactly this
    question. With no place, the chat's last turn must be this question, which is how Ask again finds
    the question it answers; a page uses it for a question whose place it was never told. Anything
    else means the page shows a chat the router does not hold that way, and answers 409, so a copy is
    never cut where the reader did not mean. A request with a place alone keeps its DLQ-19 answers.
    """
    index = req.message_index if req.message_index is not None else last_chat_turn(messages)
    held = messages[index] if index is not None and index < len(messages) else None
    is_question = held is not None and held.get("role") == "user" and held.get("type") != IMAGE_REF_TYPE
    if req.content is not None:
        if not is_question or held.get("content") != req.content:
            raise HTTPException(409, EDIT_TARGET_MOVED)
    elif held is None:
        raise HTTPException(400, "That message is not in this conversation")
    elif not is_question:
        raise HTTPException(400, "Only your own messages can be edited")
    return index


FORK_DROPPED_KEYS = ("memory", "memory_failed", "summary", "last_summary_at", "last_context_budget", "tool_activity", "context_events")


@app.post("/conversations/{conversation_id}/fork")
def fork_conversation(conversation_id: str, req: ConversationForkRequest, user_id: str = Depends(get_current_user)):
    """Copy the turns before the question the request names into a new conversation and return its text.

    The original conversation is never changed. The fork keeps the original's project, instructions
    and system prompt, drops state that described the original (summary, tool activity, context
    budget), and records where it came from. The client puts ``draft`` in the composer to edit and send.
    DLQ-55: ``fork_target`` finds the question and refuses a request the saved chat does not bear out.
    DLQ-59: the copy of a chat with a title is called "<title> (edited)". A chat with no title of its
    own gives none to its copy: "New Conversation (edited)" would never be replaced. That copy is
    titled like any chat, from the first message with text among the turns it keeps, and marked the
    same way. When it keeps no such message it stays untitled, and the edited message names it when
    it is sent.
    """
    assert_convo_owner(conversation_id, user_id)
    original = CONVERSATIONS[conversation_id]
    messages = original.get("messages", [])
    index = fork_target(messages, req)
    edited = messages[index]
    fork = {key: copy.deepcopy(value) for key, value in original.items() if key not in FORK_DROPPED_KEYS}
    now = datetime.now().isoformat()
    untitled = (original.get("title") or DEFAULT_CONVO_TITLE) == DEFAULT_CONVO_TITLE
    fork.update(
        title=DEFAULT_CONVO_TITLE if untitled else f"{original['title']} (edited)",
        messages=copy.deepcopy(messages[:index]),
        created_at=now, updated_at=now,
        forked_from={"conversation_id": conversation_id, "message_index": index},
    )
    if untitled and title_from_first_message(fork):
        fork["title"] += " (edited)"
    cid = f"convo_{uuid.uuid4().hex}"
    CONVERSATIONS[cid] = fork
    try:
        save_conversations(CONVERSATIONS)
    except PersistenceError:
        CONVERSATIONS.pop(cid, None)
        raise HTTPException(500, PERSISTENCE_FAILED)
    return {
        "conversation_id": cid, "title": fork["title"], "messages": fork["messages"],
        "memory": conversation_memory(fork),
        "project_id": fork.get("project_id"), "system_prompt": fork.get("system_prompt"),
        "draft": str(edited.get("content") or ""),
    }



# Computer Use live runs ----------------------------------------------------------------

from davellm_computer_skills import SkillSet, SkillsError, read_skills, skills_folder  # noqa: E402

CLICK_CHECKS: dict[tuple[str, str], computer_loop.ClickCheck] = {}
COMPUTER_USE_OFF = "Computer Use is off. Set DAVE_ENABLE_TOOLS=true and DAVE_ENABLE_COMPUTER_USE=true."
COMPUTER_SKILLS_SETTING = os.getenv("DAVE_COMPUTER_USE_SKILLS", "")
DESKTOP_BUSY = "A Computer Use run is already using this desktop. Stop it before starting another."


class ComputerRunRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=8000)
    node_id: str = Field(min_length=1, max_length=128)
    model: str = Field(min_length=1, max_length=128)
    mode: Literal["observe", "step", "live"] = "step"
    monitor: Optional[int] = Field(default=None, ge=0, le=15)
    max_tokens: int = Field(default=2048, ge=1, le=8192)
    temperature: float = Field(default=0.2, ge=0, le=2)
    # MUT-11: no limit unless the person sets one.
    step_limit: Optional[int] = Field(default=None, ge=1)
    total_wall_seconds: Optional[float] = Field(default=None, gt=0, allow_inf_nan=False)
    error_budget: int = Field(default=5, ge=1)


def _computer_session_or_404(run_id: str, user_id: str) -> computer_loop.ComputerSession:
    session = computer_loop.get_session(run_id)
    if session is None or session.user_id != user_id:
        raise HTTPException(404, "Computer Use run not found")
    return session


async def _require_computer_model(node: NodeConfig, model_id: str) -> None:
    """Computer Use sends screenshots and needs tool calls back, so a model must list both."""
    result = await fetch_node_models(node)
    if result["error"] is not None:
        raise HTTPException(409, f"Model inventory for node '{node.id}' could not be refreshed")
    MODEL_INVENTORY[node.id] = {model["id"] for model in result["models"]}
    model = next((item for item in result["models"] if item.get("id") == model_id), None)
    if model is None:
        raise HTTPException(400, f"Model '{model_id}' is not available on node '{node.id}'")
    await apply_show_capabilities(node, result["models"])
    missing = [name for name, absent in (
        ("vision", not model.get("vision")), ("tools", model_lacks_tools(node, model_id)),
    ) if absent]
    if missing:
        raise HTTPException(409, (
            f"{model_id} does not support {' or '.join(missing)}. Computer Use needs a model that lists both "
            "vision and tools, such as qwen3.5 or qwen3-vl."
        ))


def _least_thinking() -> bool | str | None:
    """The lowest thinking setting the run's model lists, for one that just thought too long. None when it lists none."""
    binding = HOST_RUN_CONTEXT.get()
    node = next((item for item in NODE_CONFIGS if binding is not None and item.url == binding.node_url), None)
    lower = lower_thinking(node, binding.model, None, True) if node is not None else None
    return lower[0] if lower else None


async def _ask_computer_model(messages: List[Dict], schemas: List[Dict], less_thinking: bool = False) -> dict:
    """One model call for a live run. Every failure becomes a sentence the Live view can show."""
    ended = computer_loop.SessionEnded
    think = _least_thinking() if less_thinking else None
    try:
        return await asyncio.wait_for(_invoke_harness_model_once(messages, schemas, think), NODE_TOTAL_TIMEOUT)
    except (asyncio.TimeoutError, httpx.TimeoutException) as exc:
        raise ended("model_timeout", "The model took too long to answer.") from exc
    except OllamaToolsUnsupported as exc:
        raise ended("model_error", MODEL_WITHOUT_TOOLS) from exc
    except httpx.HTTPStatusError as exc:
        raise ended("model_error", f"The model server refused the request (HTTP {exc.response.status_code}).") from exc
    except httpx.HTTPError as exc:
        raise ended("model_error", "The computer that runs the model could not be reached.") from exc
    except (RuntimeError, ValueError) as exc:
        raise ended("model_error", "The model's answer could not be used. It may have asked for a tool this mode "
                                   "does not allow.") from exc


def _computer_skills(mode: str, room: int) -> Optional[SkillSet]:
    """The skills for a new run, read from their files now. Observe only gets none: they describe input."""
    folder = None if mode == "observe" else skills_folder(COMPUTER_SKILLS_SETTING, BASE_DIR)
    if folder is None:
        return None
    try:
        skills = read_skills(folder)
    except SkillsError as exc:
        raise HTTPException(409, str(exc)) from exc
    return SkillSet(skills, mac=computer_loop.computer_use.RUNTIME.driver.name == "mac", room=room)


def _drive_computer_run(session: computer_loop.ComputerSession, binding: HostRunBinding, messages: List[Dict]) -> None:
    async def drive() -> None:
        HOST_RUN_CONTEXT.set(binding)  # this task's own context: tools and model calls below see it
        await computer_loop.run_session(
            session, messages, registry=HARNESS_REGISTRY, ask=_ask_computer_model,
            checks=CLICK_CHECKS, check_key=(binding.node_url, binding.model),
        )

    session.task = asyncio.create_task(drive())
    HOST_RUN_TASKS.add(session.task)
    session.task.add_done_callback(HOST_RUN_TASKS.discard)


COMPUTER_BINDINGS: dict[str, HostRunBinding] = {}


@app.get("/computer/status")
def computer_status(_auth=Depends(require_api_key)):
    active = computer_loop.active_session()
    runtime = computer_loop.computer_use.RUNTIME
    capability = runtime.capability()
    return {
        "enabled": COMPUTER_USE_ENABLED,
        "tools_enabled": TOOLS_ENABLED,
        "capability": capability,
        "active_run_id": active.run_id if active else None,
        "modes": list(computer_loop.MODES),
        "observe_tools": list(OBSERVE_TOOLS),
        "action_tools": list(ACTION_TOOLS),
    }


@app.post("/computer/stop")
async def stop_computer_use(_auth=Depends(require_api_key)):
    """Emergency Stop. It needs no run id, so it works after a reload and from the desktop hotkey."""
    return {"stopped": computer_loop.stop_active_session()}


@app.post("/computer/runs")
async def create_computer_run(req: ComputerRunRequest, user_id: str = Depends(get_current_user)):
    if not COMPUTER_USE_ENABLED:
        raise HTTPException(403, COMPUTER_USE_OFF)
    runtime = computer_loop.computer_use.RUNTIME
    capability = runtime.capability()
    if not capability.get("available"):
        raise HTTPException(409, capability.get("reason") or "Desktop control is not available on this host")
    if computer_loop.active_session() is not None:
        raise HTTPException(409, DESKTOP_BUSY)
    if len(HOST_RUN_TASKS) >= MAX_ACTIVE_HARNESS_RUNS:
        raise HTTPException(429, "Too many active tool runs")
    node = get_node_by_id(req.node_id)
    # What the window leaves after the answer, the tool list and one screenshot, at 3 characters a token.
    history_chars = max(6_000, (chat_num_ctx(req.model) - req.max_tokens - 5_000) * 3)
    skills = await asyncio.to_thread(_computer_skills, req.mode, history_chars // 2)
    stops = computer_loop.STOP_COUNT
    await _require_computer_model(node, req.model)
    if computer_loop.STOP_COUNT != stops:
        raise HTTPException(409, "You pressed Stop before it began, so nothing ran.")
    if computer_loop.active_session() is not None:  # another request may have started one meanwhile
        raise HTTPException(409, DESKTOP_BUSY)
    run_id = f"run_{uuid.uuid4().hex}"
    session = computer_loop.ComputerSession(
        run_id=run_id, user_id=user_id, mode=req.mode, prompt=req.prompt, node_id=req.node_id, model=req.model,
        started_at=time.time(), log=computer_loop.RunLog(monitor_id=req.monitor), step_limit=req.step_limit,
        time_limit=req.total_wall_seconds, failure_limit=req.error_budget,
        history_chars=history_chars, skills=skills,
    )
    binding = HostRunBinding(
        user_id, node.url, req.model, req.max_tokens, req.temperature, None, None, None, {}, run_id,
        computer_loop.selected_tools_for_mode(req.mode), computer_run=True, user_prompt=req.prompt,
    )
    computer_loop.add_session(session)
    for old in set(COMPUTER_BINDINGS) - set(computer_loop.SESSIONS):
        COMPUTER_BINDINGS.pop(old)
    COMPUTER_BINDINGS[run_id] = binding
    runtime.begin(session.log)
    computer_loop.emit(session, "started", mode=req.mode, model=req.model, node_id=req.node_id)
    _drive_computer_run(session, binding, computer_loop.transcript(session))
    await asyncio.sleep(0)
    return session.snapshot()


@app.post("/computer/runs/{run_id}/continue")
async def continue_computer_run(run_id: str, user_id: str = Depends(get_current_user)):
    """Carry on a run that stopped short, with its history and a fresh look at the screen."""
    session = _computer_session_or_404(run_id, user_id)
    if not session.finished or session.status == "completed":
        raise HTTPException(409, "This run has nothing to continue")
    if computer_loop.active_session() is not None:
        raise HTTPException(409, DESKTOP_BUSY)
    messages = computer_loop.transcript(session)
    session.restart_clock()
    session.carried = len(messages)
    session.update(finished=False, status="running", reason="", summary="", decision=None)
    computer_loop.computer_use.RUNTIME.begin(session.log)
    computer_loop.emit(session, "started", mode=session.mode, model=session.model, node_id=session.node_id, continued=True)
    _drive_computer_run(session, COMPUTER_BINDINGS[run_id], messages)
    await asyncio.sleep(0)
    return session.snapshot()


@app.get("/computer/runs/{run_id}")
async def get_computer_run(run_id: str, user_id: str = Depends(get_current_user)):
    return _computer_session_or_404(run_id, user_id).snapshot()


@app.get("/computer/runs/{run_id}/frame")
def get_computer_frame(run_id: str, thumb: bool = False, user_id: str = Depends(get_current_user)):
    frame = _computer_session_or_404(run_id, user_id).log.frame
    if frame is None:
        raise HTTPException(404, "No screenshot has been captured yet")
    png = computer_loop.computer_use.thumbnail_png(frame) if thumb else frame.png
    return file_answer(png, "image/png", {"Cache-Control": "no-store"})


@app.get("/computer/runs/{run_id}/events")
async def get_computer_events(
    run_id: str, request: Request, after: int = 0, stream: bool = False,
    user_id: str = Depends(get_current_user),
):
    session = _computer_session_or_404(run_id, user_id)
    if after < 0:
        raise HTTPException(400, "Invalid event cursor")
    if not stream:
        return {"run_id": run_id, "events": [event.to_dict() for event in session.events if event.sequence > after]}

    async def frames():
        cursor = after
        queue: asyncio.Queue = asyncio.Queue(maxsize=64)
        session.waiters.append(queue)
        try:
            while not await request.is_disconnected():
                # The journal is the record; the queue only wakes this up, so a full queue loses nothing.
                for event in [item for item in session.events if item.sequence > cursor]:
                    cursor = event.sequence
                    yield f"id: {cursor}\nevent: {event.kind}\ndata: {json.dumps(event.to_dict(), separators=(',', ':'))}\n\n"
                if session.finished:
                    return
                try:
                    await asyncio.wait_for(queue.get(), 0.5)
                except asyncio.TimeoutError:
                    pass
        finally:
            session.waiters.remove(queue)

    return StreamingResponse(frames(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


def _unfinished_computer_run(run_id: str, user_id: str) -> computer_loop.ComputerSession:
    session = _computer_session_or_404(run_id, user_id)
    if session.finished:
        raise HTTPException(409, "This Computer Use run has already ended")
    return session


@app.post("/computer/runs/{run_id}/pause")
async def pause_computer_run(run_id: str, user_id: str = Depends(get_current_user)):
    session = _unfinished_computer_run(run_id, user_id)
    computer_loop.pause_session(session)
    return session.snapshot()


@app.post("/computer/runs/{run_id}/resume")
async def resume_computer_run(run_id: str, user_id: str = Depends(get_current_user)):
    session = _unfinished_computer_run(run_id, user_id)
    computer_loop.resume_session(session)
    return session.snapshot()


@app.post("/computer/runs/{run_id}/stop")
async def stop_computer_run(run_id: str, user_id: str = Depends(get_current_user)):
    """Stop this run. One that already ended is left as it is, and so is any run that came after it."""
    session = _computer_session_or_404(run_id, user_id)
    if not session.finished:
        computer_loop.stop_active_session()
    return session.snapshot()


@app.post("/computer/runs/{run_id}/decisions")
async def decide_computer_run(run_id: str, req: LifecycleDecisionRequest, user_id: str = Depends(get_current_user)):
    session = _computer_session_or_404(run_id, user_id)
    pending = session.pending
    if pending is None:
        raise HTTPException(409, session.reason or "Nothing is waiting for approval")
    if any(getattr(req, key) != pending[key] for key in (
        "call_id", "digest", "definition_fingerprint", "permission", "nonce",
    )):
        raise HTTPException(409, "The waiting action changed. Look at the new one before you answer.")
    computer_loop.decide_session(session, req.decision)
    return session.snapshot()

# Request bodies ---------------------------------------------------------------------------------
# FastAPI reads a whole body before it asks require_api_key, so without this any caller that reaches
# the router could make it take in an upload of any size. The largest legitimate bodies are two source
# images for image editing, a chat with images and an audio file, all as base64 or multipart.
MAX_REQUEST_BODY = 32 * 1024 * 1024
REQUEST_BODY_TOO_LARGE = f"Request too large (max {MAX_REQUEST_BODY // 1024 // 1024}MB)"


from starlette.datastructures import Headers  # noqa: E402
from starlette.middleware import Middleware  # noqa: E402


class RequestBodyGuard:
    """Hold back the body of a request without the key, and stop any body at MAX_REQUEST_BODY.

    A request without the key goes on with an empty body, so its route answers exactly as before (401,
    or 503 with no key configured) and nothing of the body is taken in.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        try:
            require_api_key(headers.get("x-api-key"))
            admitted = True
        except HTTPException:
            admitted = False
        declared = headers.get("content-length", "")
        if admitted and declared.isascii() and declared.isdigit() and int(declared[:20]) > MAX_REQUEST_BODY:
            return await JSONResponse({"detail": REQUEST_BODY_TOO_LARGE}, 413)(scope, receive, send)
        taken, ended = 0, False

        async def guarded():
            nonlocal taken, ended
            if not admitted and not ended:
                ended = True
                return {"type": "http.request", "body": b"", "more_body": False}
            message = await receive()
            if not admitted:
                while message["type"] == "http.request":  # never handed on, only waited past
                    message = await receive()
                return message
            taken += len(message.get("body", b""))
            if taken > MAX_REQUEST_BODY:
                raise HTTPException(413, REQUEST_BODY_TOO_LARGE)
            return message

        await self.app(scope, guarded, send)


# Last in the list is innermost, so its answers get the CORS headers like any other.
app.user_middleware.append(Middleware(RequestBodyGuard))


# Backend proof -----------------------------------------------------------------------------------
# The desktop shell sends the API key to whatever listens on the router's port. It asks for this proof
# first (desktop/main.js). Only a caller on this machine that did not come through a proxy gets one,
# and it names the address the router was really reached at, so an answer cannot be fetched from elsewhere.
import hmac  # noqa: E402

BACKEND_PROOF_CONTEXT = "davellm-backend-proof-v1"
FORWARDING_HEADERS = ("forwarded", "x-forwarded-for", "x-forwarded-host", "via")


def backend_proof(request: Request) -> Optional[str]:
    challenge = request.headers.get("x-dave-challenge", "")
    client, server = request.scope.get("client"), request.scope.get("server")
    if (API_KEY is None or not re.fullmatch(r"[0-9a-f]{64}", challenge) or not client or not server
            or client[0] not in ("127.0.0.1", "::1")
            or any(name in request.headers for name in FORWARDING_HEADERS)):
        return None
    text = f"{BACKEND_PROOF_CONTEXT}:{server[0]}:{server[1]}:{challenge}"
    return hmac.new(API_KEY.encode("utf-8"), text.encode("ascii"), "sha256").hexdigest()


# Serve only the explicit browser bundle. Source, Git metadata, and data stay private.
STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/", RevalidatedStaticFiles(directory=STATIC_DIR, html=True), name="static")

# ============================================================
# STARTUP/SHUTDOWN HOOKS
# ============================================================

async def startup_event():
    """Load conversations on startup."""
    print(f"✅ DaveLLM Router v{PRODUCT_VERSION} started")
    print(f"📁 Loaded {len(CONVERSATIONS)} conversations from disk")
    print(f"🖥️  Active nodes: {len(NODE_CONFIGS)}")
    try:
        IMAGE_STORE.prune()  # DLQ-09: retention at startup instead of on every library read
    except OSError as exc:
        record_error("image_prune", type(exc).__name__)
    BACKGROUND_TASKS.extend(
        [
            asyncio.create_task(background_summarizer()),
            asyncio.create_task(brain_compaction_worker()),
        ]
    )

async def shutdown_event():
    """Save conversations on shutdown."""
    computer_loop.stop_active_session()
    timers = tuple(APPROVAL_TIMERS.values())
    for timer in timers:
        timer.cancel()
    await asyncio.gather(*timers, return_exceptions=True)
    for run_id in tuple(HOST_RUN_BINDINGS):
        if HARNESS.snapshot(run_id).status not in TERMINAL_RUN_STATUSES:
            await HARNESS.cancel(run_id)
    for task in tuple(HOST_RUN_TASKS):
        task.cancel()
    if HOST_RUN_TASKS:
        await asyncio.gather(*HOST_RUN_TASKS, return_exceptions=True)
    for task in BACKGROUND_TASKS:
        task.cancel()
    if BACKGROUND_TASKS:
        await asyncio.gather(*BACKGROUND_TASKS, return_exceptions=True)
        BACKGROUND_TASKS.clear()
    try:
        save_conversations(CONVERSATIONS)
        print("💾 Conversations saved to disk")
    except PersistenceError:
        record_error("shutdown_save", PERSISTENCE_FAILED)


from contextlib import asynccontextmanager as _asynccontextmanager  # noqa: E402


@_asynccontextmanager
async def _router_lifespan(_app):
    """Startup and shutdown work (TA-05: replaces the deprecated on_event hooks).

    Wired through the router here, below the pinned tool handlers, so their
    provenance fingerprints in tests/test_tool_catalog_provenance.py hold.
    """
    await startup_event()
    try:
        yield
    finally:
        await shutdown_event()


app.router.lifespan_context = _router_lifespan


def chat_origin(conversation: dict) -> Optional[tuple[NodeConfig, str]]:
    """The node and model that wrote the chat's last reply, or None when the node is gone or unnamed."""
    for message in reversed(conversation.get("messages") or []):
        origin = message.get("origin")
        if message.get("role") == "assistant" and isinstance(origin, dict):
            node = next((item for item in NODE_CONFIGS if item.id == origin.get("node_id")), None)
            return (node, origin["model"]) if node is not None and origin.get("model") else None
    return None


async def summarize_stale_conversations() -> None:
    """One pass over long chats that have no summary for their next message yet (DLQ-04, DLQ-91).

    A summary is written only by the model that wrote the chat's last reply, and only while that
    model is in memory on its node and the router has nothing else running there, so this pass
    never loads a model and never makes a reply wait behind it. Any other chat is left for its next
    message. The pass walks a snapshot of ids; `remember_history` leaves a chat that changed
    meanwhile alone. It saves only when a summary was written.
    """
    changed = False
    for cid in list(CONVERSATIONS):
        convo = CONVERSATIONS.get(cid)
        if convo is None or len(convo.get("messages") or []) <= 20:
            continue
        plan = plan_prompt_history(list(convo["messages"]), convo)
        origin = chat_origin(convo) if plan.due else None
        if origin is None:
            continue
        node, model_id = origin
        loaded = await ollama_loaded_models(node.url, timeout=NODE_PS_TIMEOUT)
        if not loaded or not model_is_loaded(model_id, loaded) or NODE_ACTIVITY.in_flight(node.url):
            continue
        before = convo.get("memory")
        await remember_history(cid, convo, plan, node, model_id)
        changed = changed or convo.get("memory") is not before
    if changed:
        save_conversations(CONVERSATIONS)


async def background_summarizer():
    """Summarize long chats ahead of their next message, once an hour."""
    while True:
        await asyncio.sleep(3600)  # run hourly
        try:
            await summarize_stale_conversations()
        except Exception as e:
            record_error("summarizer", str(e))
