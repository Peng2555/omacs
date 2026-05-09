#!/usr/bin/env python3
"""Small second-stage backend for the lab multi-omics platform.

The server intentionally uses only the Python standard library so a research
group can run it on an ordinary workstation before moving to FastAPI/Celery or
Nextflow in a later deployment.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import hmac
import json
import math
import mimetypes
import os
import queue
import re
import secrets
import shutil
import sqlite3
import statistics
import subprocess
import threading
import time
import traceback
import uuid
from datetime import datetime, timedelta, timezone
from http import cookies
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import urlopen


ROOT_DIR = Path(__file__).resolve().parents[1]
SERVER_DIR = Path(__file__).resolve().parent
DATA_DIR = SERVER_DIR / "data"
DB_PATH = DATA_DIR / "bioinfo.sqlite3"
SESSION_COOKIE = "bioinfo_session"
SESSION_DAYS = 7
PBKDF2_ROUNDS = 210_000
JSON_HEADERS = {"Content-Type": "application/json; charset=utf-8"}
TEXT_HEADERS = {"Content-Type": "text/plain; charset=utf-8"}

job_wakeup: queue.Queue[str] = queue.Queue()
worker_started = False


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def db_connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with db_connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
              id TEXT PRIMARY KEY,
              username TEXT NOT NULL UNIQUE,
              password_hash TEXT NOT NULL,
              salt TEXT NOT NULL,
              role TEXT NOT NULL CHECK(role IN ('admin', 'researcher', 'viewer')),
              auth_provider TEXT NOT NULL DEFAULT 'password',
              wechat_openid TEXT,
              display_name TEXT,
              avatar_url TEXT,
              created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
              token TEXT PRIMARY KEY,
              user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
              expires_at TEXT NOT NULL,
              created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS wechat_login_states (
              token TEXT PRIMARY KEY,
              status TEXT NOT NULL CHECK(status IN ('pending', 'confirmed', 'used', 'expired')),
              user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
              openid TEXT,
              nickname TEXT,
              avatar_url TEXT,
              created_at TEXT NOT NULL,
              expires_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS projects (
              id TEXT PRIMARY KEY,
              name TEXT NOT NULL,
              organism TEXT,
              description TEXT,
              created_by TEXT REFERENCES users(id),
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS project_members (
              project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
              user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
              role TEXT NOT NULL CHECK(role IN ('owner', 'editor', 'viewer')),
              PRIMARY KEY (project_id, user_id)
            );

            CREATE TABLE IF NOT EXISTS datasets (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
              name TEXT NOT NULL,
              omics_type TEXT NOT NULL,
              data_type TEXT NOT NULL,
                source_file TEXT,
              columns_json TEXT NOT NULL,
              rows_json TEXT NOT NULL,
              profile_json TEXT NOT NULL,
              created_by TEXT REFERENCES users(id),
              created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS jobs (
              id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
              workflow TEXT NOT NULL,
              status TEXT NOT NULL CHECK(status IN ('queued', 'running', 'succeeded', 'failed')),
              params_json TEXT NOT NULL,
              result_json TEXT,
              result_dataset_id TEXT REFERENCES datasets(id) ON DELETE SET NULL,
              message TEXT,
              created_by TEXT REFERENCES users(id),
              created_at TEXT NOT NULL,
              started_at TEXT,
              finished_at TEXT
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
              action TEXT NOT NULL,
              entity_type TEXT NOT NULL,
              entity_id TEXT,
              payload_json TEXT,
              created_at TEXT NOT NULL
            );
            """
        )
        migrate_db(conn)
        ensure_bootstrap_admin(conn)


def migrate_db(conn: sqlite3.Connection) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
    additions = {
        "auth_provider": "TEXT NOT NULL DEFAULT 'password'",
        "wechat_openid": "TEXT",
        "display_name": "TEXT",
        "avatar_url": "TEXT",
    }
    for column, definition in additions.items():
        if column not in columns:
            conn.execute(f"ALTER TABLE users ADD COLUMN {column} {definition}")


def ensure_bootstrap_admin(conn: sqlite3.Connection) -> None:
    count = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
    if count:
        return
    username = os.environ.get("BIOINFO_ADMIN_USER", "admin")
    password = os.environ.get("BIOINFO_ADMIN_PASSWORD", "admin123")
    user_id = new_id("user")
    salt, password_hash = hash_password(password)
    conn.execute(
        "INSERT INTO users (id, username, password_hash, salt, role, created_at) VALUES (?, ?, ?, ?, 'admin', ?)",
        (user_id, username, password_hash, salt, utc_now()),
    )
    audit(conn, user_id, "bootstrap_admin", "user", user_id, {"username": username})


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), PBKDF2_ROUNDS)
    return salt, digest.hex()


def verify_password(password: str, salt: str, expected: str) -> bool:
    _, digest = hash_password(password, salt)
    return hmac.compare_digest(digest, expected)


def create_session(conn: sqlite3.Connection, user_id: str) -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)
    conn.execute(
        "INSERT INTO sessions (token, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
        (token, user_id, expires.isoformat(timespec="seconds"), utc_now()),
    )
    return token, expires.isoformat(timespec="seconds")


def session_cookie_header(token: str, max_age: int | None = None) -> str:
    age = SESSION_DAYS * 86400 if max_age is None else max_age
    return f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={age}"


def find_or_create_wechat_user(
    conn: sqlite3.Connection, *, openid: str, nickname: str = "", avatar_url: str = ""
) -> sqlite3.Row:
    existing = conn.execute("SELECT * FROM users WHERE wechat_openid = ?", (openid,)).fetchone()
    if existing:
        conn.execute(
            "UPDATE users SET display_name = COALESCE(NULLIF(?, ''), display_name), avatar_url = COALESCE(NULLIF(?, ''), avatar_url) WHERE id = ?",
            (nickname, avatar_url, existing["id"]),
        )
        return conn.execute("SELECT * FROM users WHERE id = ?", (existing["id"],)).fetchone()

    user_id = new_id("user")
    base = nickname.strip() or f"微信用户{openid[-6:]}"
    username = unique_username(conn, f"wx_{openid[-10:]}")
    salt, password_hash = hash_password(secrets.token_urlsafe(24))
    conn.execute(
        """
        INSERT INTO users
        (id, username, password_hash, salt, role, auth_provider, wechat_openid, display_name, avatar_url, created_at)
        VALUES (?, ?, ?, ?, 'researcher', 'wechat', ?, ?, ?, ?)
        """,
        (user_id, username, password_hash, salt, openid, base, avatar_url, utc_now()),
    )
    audit(conn, user_id, "create_wechat_user", "user", user_id, {"username": username})
    return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def unique_username(conn: sqlite3.Connection, base: str) -> str:
    candidate = re.sub(r"[^a-zA-Z0-9_]+", "_", base).strip("_") or "wechat_user"
    if not conn.execute("SELECT id FROM users WHERE username = ?", (candidate,)).fetchone():
        return candidate
    for index in range(2, 10_000):
        proposed = f"{candidate}_{index}"
        if not conn.execute("SELECT id FROM users WHERE username = ?", (proposed,)).fetchone():
            return proposed
    return f"{candidate}_{uuid.uuid4().hex[:8]}"


def audit(
    conn: sqlite3.Connection,
    user_id: str | None,
    action: str,
    entity_type: str,
    entity_id: str | None = None,
    payload: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_logs (user_id, action, entity_type, entity_id, payload_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (user_id, action, entity_type, entity_id, json.dumps(payload or {}, ensure_ascii=False), utc_now()),
    )


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def json_response(handler: SimpleHTTPRequestHandler, status: int, payload: Any) -> None:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    handler.send_response(status)
    for key, value in getattr(handler, "pending_headers", []):
        handler.send_header(key, value)
    for key, value in JSON_HEADERS.items():
        handler.send_header(key, value)
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def text_response(handler: SimpleHTTPRequestHandler, status: int, text: str) -> None:
    body = text.encode("utf-8")
    handler.send_response(status)
    for key, value in TEXT_HEADERS.items():
        handler.send_header(key, value)
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def redirect_response(handler: SimpleHTTPRequestHandler, location: str, headers: list[tuple[str, str]] | None = None) -> None:
    body = b""
    handler.send_response(302)
    for key, value in headers or []:
        handler.send_header(key, value)
    handler.send_header("Location", location)
    handler.send_header("Content-Length", "0")
    handler.end_headers()
    handler.wfile.write(body)


def read_json_body(handler: SimpleHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length") or 0)
    if length <= 0:
        return {}
    body = handler.rfile.read(length).decode("utf-8")
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ApiError(400, f"Invalid JSON body: {exc.msg}") from exc
    if not isinstance(payload, dict):
        raise ApiError(400, "JSON body must be an object")
    return payload


def request_origin(handler: SimpleHTTPRequestHandler) -> str:
    host = handler.headers.get("Host") or "127.0.0.1:8080"
    scheme = "https" if handler.headers.get("X-Forwarded-Proto") == "https" else "http"
    return f"{scheme}://{host}"


def read_url_json(url: str, timeout: int = 15) -> dict[str, Any]:
    with urlopen(url, timeout=timeout) as response:
        text = response.read().decode("utf-8")
    payload = json.loads(text)
    if "errcode" in payload and payload.get("errcode") not in (0, "0"):
        raise ApiError(502, f"WeChat API error {payload.get('errcode')}: {payload.get('errmsg')}")
    return payload


def session_token_from_request(handler: SimpleHTTPRequestHandler) -> str | None:
    header = handler.headers.get("Cookie")
    if not header:
        return None
    jar = cookies.SimpleCookie(header)
    morsel = jar.get(SESSION_COOKIE)
    return morsel.value if morsel else None


def current_user(handler: SimpleHTTPRequestHandler, conn: sqlite3.Connection) -> sqlite3.Row | None:
    token = session_token_from_request(handler)
    if not token:
        return None
    row = conn.execute(
        """
        SELECT users.* FROM sessions
        JOIN users ON users.id = sessions.user_id
        WHERE sessions.token = ? AND sessions.expires_at > ?
        """,
        (token, utc_now()),
    ).fetchone()
    return row


def require_user(handler: SimpleHTTPRequestHandler, conn: sqlite3.Connection) -> sqlite3.Row:
    user = current_user(handler, conn)
    if not user:
        raise ApiError(401, "Please log in")
    return user


def require_admin(user: sqlite3.Row) -> None:
    if user["role"] != "admin":
        raise ApiError(403, "Admin role required")


def require_project_access(conn: sqlite3.Connection, user: sqlite3.Row, project_id: str, mode: str = "read") -> sqlite3.Row:
    project = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not project:
        raise ApiError(404, "Project not found")
    if user["role"] == "admin":
        return project
    member = conn.execute(
        "SELECT role FROM project_members WHERE project_id = ? AND user_id = ?",
        (project_id, user["id"]),
    ).fetchone()
    if not member:
        raise ApiError(403, "No access to this project")
    if mode == "write" and member["role"] not in ("owner", "editor"):
        raise ApiError(403, "Project editor role required")
    return project


def require_dataset_access(
    conn: sqlite3.Connection, user: sqlite3.Row, dataset_id: str, mode: str = "read"
) -> sqlite3.Row:
    dataset = conn.execute("SELECT * FROM datasets WHERE id = ?", (dataset_id,)).fetchone()
    if not dataset:
        raise ApiError(404, "Dataset not found")
    require_project_access(conn, user, dataset["project_id"], mode)
    return dataset


def parse_table(text: str) -> tuple[list[str], list[dict[str, str]], str]:
    text = text.replace("\ufeff", "", 1).replace("\r\n", "\n").replace("\r", "\n")
    lines = [line for line in text.split("\n") if line.strip()]
    if not lines:
        return [], [], "\t"
    delimiter = detect_delimiter(lines[0])
    reader = csv.reader(lines, delimiter=delimiter)
    matrix = [[cell.strip() for cell in row] for row in reader]
    if not matrix:
        return [], [], delimiter
    columns = unique_headers(matrix[0])
    rows: list[dict[str, str]] = []
    for raw in matrix[1:]:
        if not any(cell.strip() for cell in raw):
            continue
        row = {column: raw[index] if index < len(raw) else "" for index, column in enumerate(columns)}
        rows.append(row)
    return columns, rows, delimiter


def parse_fasta(text: str) -> tuple[list[str], list[dict[str, str]], str]:
    text = text.replace("\ufeff", "", 1).replace("\r\n", "\n").replace("\r", "\n")
    rows: list[dict[str, str]] = []
    current_header: str | None = None
    sequence_parts: list[str] = []

    def flush_record() -> None:
        if current_header is None:
            return
        header = current_header.strip()
        if not header:
            return
        first, _, description = header.partition(" ")
        sequence = "".join(sequence_parts).replace(" ", "").upper()
        if not sequence:
            return
        sequence_type = infer_sequence_type(sequence)
        rows.append(
            {
                "sequence_id": first,
                "description": description,
                "sequence": sequence,
                "sequence_type": sequence_type,
                "length": str(len(sequence)),
            }
        )

    for raw_line in text.split("\n"):
        line = raw_line.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith(">"):
            flush_record()
            current_header = line[1:]
            sequence_parts = []
        else:
            if current_header is None:
                raise ApiError(400, "FASTA content must start with a header line beginning with >")
            sequence_parts.append(line)
    flush_record()
    if not rows:
        raise ApiError(400, "No FASTA records were found")
    return ["sequence_id", "description", "sequence", "sequence_type", "length"], rows, "fasta"


def infer_sequence_type(sequence: str) -> str:
    letters = [base for base in sequence.upper() if base.isalpha() or base in "*-"]
    if not letters:
        return "unknown"
    nucleotide = set("ACGTUNRYKMSWBDHVX-")
    nucleotide_count = sum(1 for base in letters if base in nucleotide)
    return "nucleotide" if nucleotide_count / len(letters) >= 0.9 else "protein"


def detect_delimiter(header: str) -> str:
    candidates = ["\t", ",", ";"]
    return max(candidates, key=lambda delim: header.count(delim))


def unique_headers(headers: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    result = []
    for index, header in enumerate(headers):
        base = header.strip() or f"column_{index + 1}"
        seen[base] = seen.get(base, 0) + 1
        result.append(base if seen[base] == 1 else f"{base}_{seen[base]}")
    return result


def normalize_key(value: Any) -> str:
    return "".join(ch for ch in str(value or "").lower() if ch.isalnum())


def find_column(columns: list[str], candidates: list[str]) -> str | None:
    keys = {normalize_key(candidate) for candidate in candidates}
    for column in columns:
        if normalize_key(column) in keys:
            return column
    return None


def to_number(value: Any) -> float:
    if value is None:
        return math.nan
    text = str(value).strip().replace(",", "")
    if not text or text.lower() in {"na", "nan", "null", "none", "inf", "-inf"}:
        return math.nan
    try:
        return float(text)
    except ValueError:
        return math.nan


def numeric_ratio(rows: list[dict[str, Any]], column: str) -> float:
    if not rows:
        return 0.0
    tested = rows[: min(len(rows), 200)]
    numeric = sum(1 for row in tested if math.isfinite(to_number(row.get(column))))
    return numeric / len(tested)


def detect_profile(data_type: str, columns: list[str], rows: list[dict[str, Any]]) -> dict[str, Any]:
    id_column = find_column(
        columns,
        [
            "gene",
            "gene_id",
            "geneid",
            "feature_id",
            "featureid",
            "sequence_id",
            "seq_id",
            "symbol",
            "id",
            "name",
            "metabolite",
            "metabolite_id",
            "protein",
            "protein_id",
            "accession",
            "variant",
            "locus",
            "feature",
        ],
    ) or (columns[0] if columns else None)
    numeric_columns = [column for column in columns if numeric_ratio(rows, column) >= 0.5]
    logfc_column = find_column(columns, ["log2foldchange", "log2fc", "logfc", "lfc", "foldchange", "fc"])
    padj_column = find_column(columns, ["padj", "fdr", "qvalue", "q_value", "adjpvalue", "adjustedpvalue", "p_adjust"])
    pvalue_column = find_column(columns, ["pvalue", "p_value", "p.value", "pval", "p"])
    symbol_column = find_column(columns, ["symbol", "gene_symbol", "name", "description", "compound", "metabolite"])
    sample_column = find_column(columns, ["sample", "sampleid", "sample_id", "sample_name"])
    group_column = find_column(columns, ["group", "condition", "treatment", "class", "phenotype"])
    quality_column = find_column(columns, ["qual", "quality", "score", "filter_score"])
    impact_column = find_column(columns, ["impact", "effect", "annotation", "consequence"])
    gene_column = find_column(columns, ["gene", "gene_id", "geneid", "feature_id", "featureid", "symbol", "gene_symbol"])
    sequence_column = find_column(columns, ["sequence", "seq", "fasta", "protein_sequence", "nucleotide_sequence"])
    sample_columns = (
        [column for column in columns if column != id_column and column in numeric_columns]
        if data_type == "expression"
        else [column for column in numeric_columns if column not in {logfc_column, padj_column, pvalue_column}]
    )
    return {
        "id_column": id_column,
        "symbol_column": symbol_column,
        "numeric_columns": numeric_columns,
        "sample_columns": sample_columns,
        "logfc_column": logfc_column,
        "pvalue_column": pvalue_column,
        "padj_column": padj_column,
        "sample_column": sample_column,
        "group_column": group_column,
        "quality_column": quality_column,
        "impact_column": impact_column,
        "gene_column": gene_column,
        "sequence_column": sequence_column,
    }


def serialize_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row else None


def serialize_project(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "organism": row["organism"] or "",
        "description": row["description"] or "",
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def serialize_dataset(row: sqlite3.Row, include_rows: bool = False, limit: int | None = None) -> dict[str, Any]:
    columns = json.loads(row["columns_json"])
    rows = json.loads(row["rows_json"])
    if limit is not None:
        rows = rows[:limit]
    payload = {
        "id": row["id"],
        "project_id": row["project_id"],
        "name": row["name"],
        "omics_type": row["omics_type"],
        "data_type": row["data_type"],
        "source_file": row["source_file"] or "",
        "columns": columns,
        "profile": json.loads(row["profile_json"]),
        "row_count": len(json.loads(row["rows_json"])),
        "created_at": row["created_at"],
    }
    if include_rows:
        payload["rows"] = rows
    return payload


def serialize_job(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "workflow": row["workflow"],
        "status": row["status"],
        "params": json.loads(row["params_json"]),
        "result": json.loads(row["result_json"]) if row["result_json"] else None,
        "result_dataset_id": row["result_dataset_id"],
        "message": row["message"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
    }


def create_dataset(
    conn: sqlite3.Connection,
    *,
    project_id: str,
    name: str,
    omics_type: str,
    data_type: str,
    source_file: str,
    columns: list[str],
    rows: list[dict[str, Any]],
    created_by: str | None,
) -> str:
    dataset_id = new_id("dataset")
    profile = detect_profile(data_type, columns, rows)
    now = utc_now()
    conn.execute(
        """
        INSERT INTO datasets
        (id, project_id, name, omics_type, data_type, source_file, columns_json, rows_json, profile_json, created_by, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            dataset_id,
            project_id,
            name,
            omics_type,
            data_type,
            source_file,
            json.dumps(columns, ensure_ascii=False),
            json.dumps(rows, ensure_ascii=False),
            json.dumps(profile, ensure_ascii=False),
            created_by,
            now,
        ),
    )
    conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (now, project_id))
    audit(conn, created_by, "create_dataset", "dataset", dataset_id, {"project_id": project_id, "name": name})
    return dataset_id


WORKFLOWS = [
    {
        "id": "matrix_qc",
        "name": "矩阵质控",
        "description": "统计每个数值列的缺失率、均值、标准差和数值覆盖度。",
        "omics": ["transcriptome", "metabolome", "proteome", "custom"],
        "requires": ["dataset_id"],
    },
    {
        "id": "group_differential",
        "name": "按样本分组差异分析",
        "description": "根据样本信息表计算两组均值、log2FC、近似 P 值和 BH-FDR。",
        "omics": ["transcriptome", "metabolome", "proteome"],
        "requires": ["dataset_id", "metadata_dataset_id", "sample_column", "group_column", "control_group", "case_group"],
    },
    {
        "id": "significant_filter",
        "name": "显著对象筛选",
        "description": "从已有差异结果中按 |log2FC| 和 P/FDR 阈值筛选候选对象。",
        "omics": ["transcriptome", "metabolome", "proteome"],
        "requires": ["dataset_id", "fc_threshold", "p_threshold"],
    },
    {
        "id": "gene_annotation",
        "name": "差异基因注释",
        "description": "将差异结果表与基因注释表按 Gene ID 或 Symbol 匹配，并追加 GO/KEGG/描述等注释列。",
        "omics": ["transcriptome", "genome", "custom"],
        "requires": ["dataset_id", "annotation_dataset_id"],
    },
    {
        "id": "sequence_function_annotation",
        "name": "基于序列的功能注释",
        "description": "解析 FASTA 序列，计算序列特征、最长 ORF，并用内置或自定义 motif 规则扫描功能线索。",
        "omics": ["transcriptome", "genome", "proteome", "custom"],
        "requires": ["dataset_id"],
    },
    {
        "id": "homology_search_annotation",
        "name": "BLAST/DIAMOND 同源比对注释",
        "description": "调用本机 BLAST+ 或 DIAMOND 对 FASTA 序列进行数据库比对，解析 outfmt 6 并生成同源注释结果表。",
        "omics": ["transcriptome", "genome", "proteome", "custom"],
        "requires": ["dataset_id", "search_engine", "program", "database_path"],
    },
    {
        "id": "variant_filter",
        "name": "基因组变异筛选",
        "description": "基于质量分数、影响等级和基因关键词筛选 SNP/InDel/SV 表。",
        "omics": ["genome"],
        "requires": ["dataset_id"],
    },
]


def run_workflow(conn: sqlite3.Connection, job: sqlite3.Row) -> tuple[dict[str, Any], str | None]:
    workflow = job["workflow"]
    params = json.loads(job["params_json"])
    project_id = job["project_id"]
    created_by = job["created_by"]
    if workflow == "matrix_qc":
        return workflow_matrix_qc(conn, project_id, created_by, params)
    if workflow == "group_differential":
        return workflow_group_differential(conn, project_id, created_by, params)
    if workflow == "significant_filter":
        return workflow_significant_filter(conn, project_id, created_by, params)
    if workflow == "gene_annotation":
        return workflow_gene_annotation(conn, project_id, created_by, params)
    if workflow == "sequence_function_annotation":
        return workflow_sequence_function_annotation(conn, project_id, created_by, params)
    if workflow == "homology_search_annotation":
        return workflow_homology_search_annotation(conn, project_id, created_by, params)
    if workflow == "variant_filter":
        return workflow_variant_filter(conn, project_id, created_by, params)
    raise ApiError(400, f"Unknown workflow: {workflow}")


def load_dataset_payload(conn: sqlite3.Connection, dataset_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM datasets WHERE id = ?", (dataset_id,)).fetchone()
    if not row:
        raise ApiError(404, "Dataset not found")
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "name": row["name"],
        "omics_type": row["omics_type"],
        "data_type": row["data_type"],
        "columns": json.loads(row["columns_json"]),
        "rows": json.loads(row["rows_json"]),
        "profile": json.loads(row["profile_json"]),
    }


def workflow_matrix_qc(
    conn: sqlite3.Connection, project_id: str, created_by: str | None, params: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    dataset = load_dataset_payload(conn, str(params.get("dataset_id") or ""))
    if dataset["project_id"] != project_id:
        raise ApiError(400, "Dataset does not belong to project")
    rows = dataset["rows"]
    result_rows: list[dict[str, Any]] = []
    for column in dataset["columns"]:
        values = [to_number(row.get(column)) for row in rows]
        finite = [value for value in values if math.isfinite(value)]
        missing = len(rows) - len([row for row in rows if str(row.get(column, "")).strip()])
        result_rows.append(
            {
                "column": column,
                "numeric": "yes" if numeric_ratio(rows, column) >= 0.5 else "no",
                "row_count": len(rows),
                "missing_count": missing,
                "missing_ratio": round(missing / len(rows), 6) if rows else 0,
                "numeric_count": len(finite),
                "mean": round(statistics.fmean(finite), 6) if finite else "",
                "sd": round(statistics.stdev(finite), 6) if len(finite) > 1 else "",
                "min": round(min(finite), 6) if finite else "",
                "max": round(max(finite), 6) if finite else "",
            }
        )
    result_dataset_id = create_dataset(
        conn,
        project_id=project_id,
        name=f"QC_{dataset['name']}",
        omics_type=dataset["omics_type"],
        data_type="annotation",
        source_file=f"workflow:{dataset['id']}",
        columns=list(result_rows[0].keys()) if result_rows else ["column"],
        rows=result_rows,
        created_by=created_by,
    )
    summary = {
        "input_dataset": dataset["name"],
        "columns_checked": len(dataset["columns"]),
        "rows_checked": len(rows),
        "numeric_columns": sum(1 for row in result_rows if row["numeric"] == "yes"),
    }
    return summary, result_dataset_id


def workflow_group_differential(
    conn: sqlite3.Connection, project_id: str, created_by: str | None, params: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    dataset = load_dataset_payload(conn, str(params.get("dataset_id") or ""))
    metadata = load_dataset_payload(conn, str(params.get("metadata_dataset_id") or ""))
    if dataset["project_id"] != project_id or metadata["project_id"] != project_id:
        raise ApiError(400, "Input datasets must belong to project")
    sample_column = str(params.get("sample_column") or metadata["profile"].get("sample_column") or "")
    group_column = str(params.get("group_column") or metadata["profile"].get("group_column") or "")
    control_group = str(params.get("control_group") or "")
    case_group = str(params.get("case_group") or "")
    pseudocount = float(params.get("pseudocount") or 1.0)
    if sample_column not in metadata["columns"] or group_column not in metadata["columns"]:
        raise ApiError(400, "Metadata sample/group columns are invalid")
    sample_groups = {row.get(sample_column): row.get(group_column) for row in metadata["rows"] if row.get(sample_column)}
    control_samples = [sample for sample, group in sample_groups.items() if str(group) == control_group]
    case_samples = [sample for sample, group in sample_groups.items() if str(group) == case_group]
    if not control_samples or not case_samples:
        raise ApiError(400, "Both control and case groups must contain samples")
    available_control = [sample for sample in control_samples if sample in dataset["columns"]]
    available_case = [sample for sample in case_samples if sample in dataset["columns"]]
    if not available_control or not available_case:
        raise ApiError(400, "No metadata samples matched matrix columns")

    profile = dataset["profile"]
    id_column = profile.get("id_column") or dataset["columns"][0]
    symbol_column = profile.get("symbol_column")
    result_rows: list[dict[str, Any]] = []
    for row in dataset["rows"]:
        control_values = [to_number(row.get(sample)) for sample in available_control]
        case_values = [to_number(row.get(sample)) for sample in available_case]
        control_values = [value for value in control_values if math.isfinite(value)]
        case_values = [value for value in case_values if math.isfinite(value)]
        if not control_values or not case_values:
            continue
        control_mean = statistics.fmean(control_values)
        case_mean = statistics.fmean(case_values)
        log2fc = math.log2((case_mean + pseudocount) / (control_mean + pseudocount))
        pvalue = welch_pvalue(control_values, case_values)
        result_rows.append(
            {
                "feature_id": row.get(id_column, ""),
                "symbol": row.get(symbol_column, "") if symbol_column else "",
                "control_group": control_group,
                "case_group": case_group,
                "control_mean": round(control_mean, 6),
                "case_mean": round(case_mean, 6),
                "log2FC": round(log2fc, 6),
                "pvalue": pvalue,
                "n_control": len(control_values),
                "n_case": len(case_values),
                "regulation": "up" if log2fc > 0 else "down" if log2fc < 0 else "stable",
            }
        )
    adjusted = bh_adjust([to_number(row["pvalue"]) for row in result_rows])
    for row, padj in zip(result_rows, adjusted):
        row["padj"] = padj
    result_rows.sort(key=lambda item: (to_number(item["padj"]), -abs(to_number(item["log2FC"]))))
    columns = [
        "feature_id",
        "symbol",
        "control_group",
        "case_group",
        "control_mean",
        "case_mean",
        "log2FC",
        "pvalue",
        "padj",
        "n_control",
        "n_case",
        "regulation",
    ]
    result_dataset_id = create_dataset(
        conn,
        project_id=project_id,
        name=f"DE_{dataset['name']}_{case_group}_vs_{control_group}",
        omics_type=dataset["omics_type"],
        data_type="differential",
        source_file=f"workflow:{dataset['id']}",
        columns=columns,
        rows=result_rows,
        created_by=created_by,
    )
    summary = {
        "input_dataset": dataset["name"],
        "metadata_dataset": metadata["name"],
        "control_samples": available_control,
        "case_samples": available_case,
        "features_tested": len(result_rows),
        "note": "P values use a normal approximation to Welch's t statistic; use R/scipy backend for publication-grade inference.",
    }
    return summary, result_dataset_id


def welch_pvalue(group_a: list[float], group_b: list[float]) -> float:
    if len(group_a) < 2 or len(group_b) < 2:
        return 1.0
    mean_a = statistics.fmean(group_a)
    mean_b = statistics.fmean(group_b)
    var_a = statistics.variance(group_a)
    var_b = statistics.variance(group_b)
    se = math.sqrt(var_a / len(group_a) + var_b / len(group_b))
    if se <= 0:
        return 1.0
    t_stat = abs(mean_b - mean_a) / se
    # Standard normal two-sided approximation. This keeps the prototype
    # dependency-free; the workflow result explicitly records this limitation.
    return max(0.0, min(1.0, math.erfc(t_stat / math.sqrt(2))))


def bh_adjust(pvalues: list[float]) -> list[float]:
    n = len(pvalues)
    indexed = sorted(enumerate(pvalues), key=lambda item: item[1])
    adjusted = [1.0] * n
    running = 1.0
    for rank, (index, pvalue) in reversed(list(enumerate(indexed, start=1))):
        value = min(running, pvalue * n / rank)
        running = value
        adjusted[index] = round(value, 8)
    return adjusted


def workflow_significant_filter(
    conn: sqlite3.Connection, project_id: str, created_by: str | None, params: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    dataset = load_dataset_payload(conn, str(params.get("dataset_id") or ""))
    if dataset["project_id"] != project_id:
        raise ApiError(400, "Dataset does not belong to project")
    profile = dataset["profile"]
    fc_column = str(params.get("fc_column") or profile.get("logfc_column") or "log2FC")
    p_column = str(params.get("p_column") or profile.get("padj_column") or profile.get("pvalue_column") or "padj")
    fc_threshold = float(params.get("fc_threshold") or 1.0)
    p_threshold = float(params.get("p_threshold") or 0.05)
    if fc_column not in dataset["columns"] or p_column not in dataset["columns"]:
        raise ApiError(400, "log2FC or P/FDR column was not found")
    result_rows = []
    for row in dataset["rows"]:
        fc = to_number(row.get(fc_column))
        p = to_number(row.get(p_column))
        if math.isfinite(fc) and math.isfinite(p) and abs(fc) >= fc_threshold and p <= p_threshold:
            copied = dict(row)
            copied["significant"] = "yes"
            copied["regulation"] = "up" if fc > 0 else "down" if fc < 0 else "stable"
            result_rows.append(copied)
    columns = list(dataset["columns"])
    for extra in ["significant", "regulation"]:
        if extra not in columns:
            columns.append(extra)
    result_dataset_id = create_dataset(
        conn,
        project_id=project_id,
        name=f"SIG_{dataset['name']}",
        omics_type=dataset["omics_type"],
        data_type="differential",
        source_file=f"workflow:{dataset['id']}",
        columns=columns,
        rows=result_rows,
        created_by=created_by,
    )
    summary = {
        "input_dataset": dataset["name"],
        "fc_column": fc_column,
        "p_column": p_column,
        "fc_threshold": fc_threshold,
        "p_threshold": p_threshold,
        "significant_count": len(result_rows),
        "up": sum(1 for row in result_rows if row.get("regulation") == "up"),
        "down": sum(1 for row in result_rows if row.get("regulation") == "down"),
    }
    return summary, result_dataset_id


def workflow_gene_annotation(
    conn: sqlite3.Connection, project_id: str, created_by: str | None, params: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    dataset = load_dataset_payload(conn, str(params.get("dataset_id") or ""))
    annotation = load_dataset_payload(conn, str(params.get("annotation_dataset_id") or ""))
    if dataset["project_id"] != project_id or annotation["project_id"] != project_id:
        raise ApiError(400, "Input datasets must belong to project")

    input_id_column = str(
        params.get("input_id_column")
        or dataset["profile"].get("gene_column")
        or dataset["profile"].get("id_column")
        or "feature_id"
    )
    annotation_id_column = str(
        params.get("annotation_id_column")
        or annotation["profile"].get("gene_column")
        or annotation["profile"].get("id_column")
        or ""
    )
    if input_id_column not in dataset["columns"]:
        raise ApiError(400, f"Input ID column not found: {input_id_column}")
    if annotation_id_column not in annotation["columns"]:
        raise ApiError(400, f"Annotation ID column not found: {annotation_id_column}")

    requested_columns = params.get("annotation_columns")
    if isinstance(requested_columns, list) and requested_columns:
        annotation_columns = [str(column) for column in requested_columns if column in annotation["columns"]]
    else:
        annotation_columns = [column for column in annotation["columns"] if column != annotation_id_column]
    if not annotation_columns:
        raise ApiError(400, "No annotation columns selected")

    prefix = str(params.get("annotation_prefix") or "ann_")
    output_columns = list(dataset["columns"])
    annotation_column_map: dict[str, str] = {}
    for column in annotation_columns:
        output_column = unique_column_name(output_columns, f"{prefix}{column}")
        output_columns.append(output_column)
        annotation_column_map[column] = output_column
    status_column = unique_column_name(output_columns, "annotation_status")
    output_columns.append(status_column)
    match_count_column = unique_column_name(output_columns, "annotation_match_count")
    output_columns.append(match_count_column)

    index: dict[str, list[dict[str, Any]]] = {}
    duplicate_keys = 0
    for row in annotation["rows"]:
        key = gene_annotation_key(row.get(annotation_id_column))
        if not key:
            continue
        if key in index:
            duplicate_keys += 1
        index.setdefault(key, []).append(row)

    result_rows: list[dict[str, Any]] = []
    matched_rows = 0
    unmatched_rows = 0
    multi_match_rows = 0
    for row in dataset["rows"]:
        copied = dict(row)
        key = gene_annotation_key(row.get(input_id_column))
        matches = index.get(key, []) if key else []
        if matches:
            matched_rows += 1
            if len(matches) > 1:
                multi_match_rows += 1
            copied[status_column] = "matched"
            copied[match_count_column] = len(matches)
            for source_column, output_column in annotation_column_map.items():
                copied[output_column] = collapse_annotation_values(match.get(source_column) for match in matches)
        else:
            unmatched_rows += 1
            copied[status_column] = "unmatched"
            copied[match_count_column] = 0
            for output_column in annotation_column_map.values():
                copied[output_column] = ""
        result_rows.append(copied)

    result_dataset_id = create_dataset(
        conn,
        project_id=project_id,
        name=f"ANNOTATED_{dataset['name']}",
        omics_type=dataset["omics_type"],
        data_type=dataset["data_type"],
        source_file=f"workflow:{dataset['id']}+{annotation['id']}",
        columns=output_columns,
        rows=result_rows,
        created_by=created_by,
    )
    summary = {
        "input_dataset": dataset["name"],
        "annotation_dataset": annotation["name"],
        "input_id_column": input_id_column,
        "annotation_id_column": annotation_id_column,
        "annotation_columns": annotation_columns,
        "input_rows": len(dataset["rows"]),
        "annotation_rows": len(annotation["rows"]),
        "annotated_rows": matched_rows,
        "unmatched_rows": unmatched_rows,
        "multi_match_rows": multi_match_rows,
        "duplicate_annotation_keys": duplicate_keys,
        "match_rule": "case-insensitive; strips trailing version suffix like .1 from IDs",
    }
    return summary, result_dataset_id


def gene_annotation_key(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    return re.sub(r"\.\d+$", "", text).lower()


def unique_column_name(existing: list[str], candidate: str) -> str:
    if candidate not in existing:
        return candidate
    suffix = 2
    while f"{candidate}_{suffix}" in existing:
        suffix += 1
    return f"{candidate}_{suffix}"


def collapse_annotation_values(values: Any) -> str:
    seen: set[str] = set()
    collapsed: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        collapsed.append(text)
    return "; ".join(collapsed)


BUILTIN_SEQUENCE_MOTIFS = [
    {
        "motif_id": "polyA_signal",
        "pattern": "AATAAA|ATTAAA",
        "target_type": "nucleotide",
        "description": "putative mRNA polyadenylation signal",
        "GO": "",
        "KEGG": "",
        "pathway": "mRNA processing",
    },
    {
        "motif_id": "tata_box",
        "pattern": "TATA[AT]A[AT]",
        "target_type": "nucleotide",
        "description": "putative TATA-box promoter motif",
        "GO": "GO:0006355",
        "KEGG": "",
        "pathway": "transcription regulation",
    },
    {
        "motif_id": "walker_a_p_loop",
        "pattern": "[AG].{4}GK[ST]",
        "target_type": "protein",
        "description": "putative Walker A / P-loop NTP-binding motif",
        "GO": "GO:0005524",
        "KEGG": "",
        "pathway": "ATP/GTP binding",
    },
    {
        "motif_id": "c2h2_zinc_finger",
        "pattern": "C.{2,4}C.{12}H.{3,5}H",
        "target_type": "protein",
        "description": "putative C2H2 zinc-finger DNA-binding motif",
        "GO": "GO:0003677",
        "KEGG": "",
        "pathway": "transcription regulation",
    },
    {
        "motif_id": "basic_nls",
        "pattern": "[KR]{4,}",
        "target_type": "protein",
        "description": "basic nuclear localization-like cluster",
        "GO": "",
        "KEGG": "",
        "pathway": "protein targeting",
    },
    {
        "motif_id": "n_glycosylation",
        "pattern": "N[^P][ST][^P]",
        "target_type": "protein",
        "description": "putative N-linked glycosylation sequon",
        "GO": "GO:0006486",
        "KEGG": "",
        "pathway": "protein glycosylation",
    },
    {
        "motif_id": "leucine_zipper_like",
        "pattern": "L.{6}L.{6}L.{6}L",
        "target_type": "protein",
        "description": "leucine zipper-like repeat",
        "GO": "GO:0043565",
        "KEGG": "",
        "pathway": "transcription factor dimerization",
    },
]


CODON_TABLE = {
    "TTT": "F",
    "TTC": "F",
    "TTA": "L",
    "TTG": "L",
    "TCT": "S",
    "TCC": "S",
    "TCA": "S",
    "TCG": "S",
    "TAT": "Y",
    "TAC": "Y",
    "TAA": "*",
    "TAG": "*",
    "TGT": "C",
    "TGC": "C",
    "TGA": "*",
    "TGG": "W",
    "CTT": "L",
    "CTC": "L",
    "CTA": "L",
    "CTG": "L",
    "CCT": "P",
    "CCC": "P",
    "CCA": "P",
    "CCG": "P",
    "CAT": "H",
    "CAC": "H",
    "CAA": "Q",
    "CAG": "Q",
    "CGT": "R",
    "CGC": "R",
    "CGA": "R",
    "CGG": "R",
    "ATT": "I",
    "ATC": "I",
    "ATA": "I",
    "ATG": "M",
    "ACT": "T",
    "ACC": "T",
    "ACA": "T",
    "ACG": "T",
    "AAT": "N",
    "AAC": "N",
    "AAA": "K",
    "AAG": "K",
    "AGT": "S",
    "AGC": "S",
    "AGA": "R",
    "AGG": "R",
    "GTT": "V",
    "GTC": "V",
    "GTA": "V",
    "GTG": "V",
    "GCT": "A",
    "GCC": "A",
    "GCA": "A",
    "GCG": "A",
    "GAT": "D",
    "GAC": "D",
    "GAA": "E",
    "GAG": "E",
    "GGT": "G",
    "GGC": "G",
    "GGA": "G",
    "GGG": "G",
}


AA_WEIGHTS = {
    "A": 89.09,
    "R": 174.2,
    "N": 132.12,
    "D": 133.1,
    "C": 121.16,
    "E": 147.13,
    "Q": 146.15,
    "G": 75.07,
    "H": 155.16,
    "I": 131.17,
    "L": 131.17,
    "K": 146.19,
    "M": 149.21,
    "F": 165.19,
    "P": 115.13,
    "S": 105.09,
    "T": 119.12,
    "W": 204.23,
    "Y": 181.19,
    "V": 117.15,
}


def workflow_sequence_function_annotation(
    conn: sqlite3.Connection, project_id: str, created_by: str | None, params: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    dataset = load_dataset_payload(conn, str(params.get("dataset_id") or ""))
    if dataset["project_id"] != project_id:
        raise ApiError(400, "Dataset does not belong to project")
    sequence_column = str(params.get("sequence_column") or dataset["profile"].get("sequence_column") or "sequence")
    id_column = str(params.get("id_column") or dataset["profile"].get("id_column") or "sequence_id")
    if sequence_column not in dataset["columns"]:
        raise ApiError(400, f"Sequence column not found: {sequence_column}")
    if id_column not in dataset["columns"]:
        raise ApiError(400, f"Sequence ID column not found: {id_column}")

    motifs = list(BUILTIN_SEQUENCE_MOTIFS)
    motif_dataset_id = str(params.get("motif_dataset_id") or "")
    motif_source = "built-in motif catalog"
    if motif_dataset_id:
        motif_dataset = load_dataset_payload(conn, motif_dataset_id)
        if motif_dataset["project_id"] != project_id:
            raise ApiError(400, "Motif dataset must belong to project")
        motifs.extend(load_sequence_motifs(motif_dataset))
        motif_source = f"built-in motif catalog + {motif_dataset['name']}"

    result_columns = [
        "sequence_id",
        "source_description",
        "sequence_type",
        "length",
        "gc_content",
        "n_count",
        "longest_orf_nt",
        "longest_orf_aa_length",
        "longest_orf_frame",
        "longest_orf_start",
        "longest_orf_end",
        "translated_orf_preview",
        "protein_mw_kda",
        "hydrophobic_run_max",
        "motif_hits",
        "inferred_functions",
        "GO",
        "KEGG",
        "pathway",
        "annotation_note",
    ]
    result_rows: list[dict[str, Any]] = []
    nucleotide_count = 0
    protein_count = 0
    motif_hit_rows = 0
    for row in dataset["rows"]:
        sequence_id = str(row.get(id_column) or "").strip()
        sequence = clean_sequence(row.get(sequence_column))
        sequence_type = infer_sequence_type(sequence)
        description = str(row.get("description") or row.get("desc") or "").strip()
        protein_sequence = ""
        orf = empty_orf()
        gc_content: float | str = ""
        n_count: int | str = ""
        if sequence_type == "nucleotide":
            nucleotide_count += 1
            gc_content = round(calculate_gc_content(sequence), 6)
            n_count = sum(1 for base in sequence if base in {"N", "X"})
            orf = find_longest_orf(sequence)
            protein_sequence = orf["protein"]
        elif sequence_type == "protein":
            protein_count += 1
            protein_sequence = sequence.replace("*", "")

        motif_matches = scan_sequence_motifs(sequence, protein_sequence, sequence_type, motifs)
        if motif_matches:
            motif_hit_rows += 1
        result_rows.append(
            {
                "sequence_id": sequence_id,
                "source_description": description,
                "sequence_type": sequence_type,
                "length": len(sequence),
                "gc_content": gc_content,
                "n_count": n_count,
                "longest_orf_nt": orf["nt_length"],
                "longest_orf_aa_length": orf["aa_length"],
                "longest_orf_frame": orf["frame"],
                "longest_orf_start": orf["start"],
                "longest_orf_end": orf["end"],
                "translated_orf_preview": truncate_text(protein_sequence, 80),
                "protein_mw_kda": round(protein_molecular_weight_kda(protein_sequence), 3) if protein_sequence else "",
                "hydrophobic_run_max": longest_hydrophobic_run(protein_sequence) if protein_sequence else "",
                "motif_hits": collapse_annotation_values(match["motif_id"] for match in motif_matches),
                "inferred_functions": collapse_annotation_values(match["description"] for match in motif_matches),
                "GO": collapse_annotation_values(match.get("GO") for match in motif_matches),
                "KEGG": collapse_annotation_values(match.get("KEGG") for match in motif_matches),
                "pathway": collapse_annotation_values(match.get("pathway") for match in motif_matches),
                "annotation_note": "motif-based prediction; validate with BLAST/DIAMOND/eggNOG/InterProScan for publication use",
            }
        )

    result_dataset_id = create_dataset(
        conn,
        project_id=project_id,
        name=f"SEQ_ANNOTATION_{dataset['name']}",
        omics_type=dataset["omics_type"],
        data_type="annotation",
        source_file=f"workflow:{dataset['id']}",
        columns=result_columns,
        rows=result_rows,
        created_by=created_by,
    )
    summary = {
        "input_dataset": dataset["name"],
        "sequence_column": sequence_column,
        "id_column": id_column,
        "sequences_annotated": len(result_rows),
        "nucleotide_sequences": nucleotide_count,
        "protein_sequences": protein_count,
        "motif_source": motif_source,
        "motif_rules_used": len(motifs),
        "sequences_with_motif_hits": motif_hit_rows,
        "note": "This built-in workflow performs sequence feature and motif annotation. Homology annotation can be added later through BLAST/DIAMOND/eggNOG/InterProScan runners.",
    }
    return summary, result_dataset_id


def clean_sequence(value: Any) -> str:
    return "".join(ch for ch in str(value or "").upper() if ch.isalpha() or ch == "*")


def empty_orf() -> dict[str, Any]:
    return {"nt_length": "", "aa_length": "", "frame": "", "start": "", "end": "", "protein": ""}


def calculate_gc_content(sequence: str) -> float:
    bases = [base for base in sequence.upper().replace("U", "T") if base in {"A", "C", "G", "T", "N"}]
    if not bases:
        return 0.0
    return sum(1 for base in bases if base in {"G", "C"}) / len(bases)


def reverse_complement(sequence: str) -> str:
    table = str.maketrans("ACGTUNRYKMSWBDHVX", "TGCAANYRMKSWVHDBX")
    return sequence.upper().replace("U", "T").translate(table)[::-1]


def translate_dna(sequence: str) -> str:
    dna = sequence.upper().replace("U", "T")
    return "".join(CODON_TABLE.get(dna[index : index + 3], "X") for index in range(0, len(dna) - 2, 3))


def find_longest_orf(sequence: str) -> dict[str, Any]:
    dna = "".join(base for base in sequence.upper().replace("U", "T") if base in "ACGTN")
    best = {"nt_length": 0, "aa_length": 0, "frame": "", "start": "", "end": "", "protein": ""}
    for strand, seq in [("+", dna), ("-", reverse_complement(dna))]:
        for frame in range(3):
            active_start: int | None = None
            for index in range(frame, len(seq) - 2, 3):
                codon = seq[index : index + 3]
                if active_start is None and codon == "ATG":
                    active_start = index
                if codon in {"TAA", "TAG", "TGA"} and active_start is not None:
                    candidate = build_orf_candidate(strand, frame, active_start, index + 3, seq)
                    if candidate["nt_length"] > best["nt_length"]:
                        best = candidate
                    active_start = None
            if active_start is not None:
                candidate = build_orf_candidate(strand, frame, active_start, len(seq) - ((len(seq) - active_start) % 3), seq)
                if candidate["nt_length"] > best["nt_length"]:
                    best = candidate
    if best["nt_length"] == 0:
        return empty_orf()
    return best


def build_orf_candidate(strand: str, frame: int, start: int, end: int, sequence: str) -> dict[str, Any]:
    nt = sequence[start:end]
    protein = translate_dna(nt).rstrip("*")
    return {
        "nt_length": len(nt),
        "aa_length": len(protein),
        "frame": f"{strand}{frame + 1}",
        "start": start + 1,
        "end": end,
        "protein": protein,
    }


def protein_molecular_weight_kda(sequence: str) -> float:
    residues = [residue for residue in sequence.upper() if residue in AA_WEIGHTS]
    if not residues:
        return 0.0
    water_loss = 18.015 * max(0, len(residues) - 1)
    return (sum(AA_WEIGHTS[residue] for residue in residues) - water_loss) / 1000


def longest_hydrophobic_run(sequence: str) -> int:
    hydrophobic = set("AILMFWVY")
    longest = 0
    current = 0
    for residue in sequence.upper():
        if residue in hydrophobic:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return longest


def load_sequence_motifs(dataset: dict[str, Any]) -> list[dict[str, str]]:
    pattern_column = find_column(dataset["columns"], ["pattern", "motif", "regex", "signature"])
    if not pattern_column:
        raise ApiError(400, "Motif dataset must contain a pattern/motif/regex column")
    id_column = find_column(dataset["columns"], ["motif_id", "id", "name", "motif_name"]) or pattern_column
    target_column = find_column(dataset["columns"], ["target_type", "sequence_type", "type"])
    description_column = find_column(dataset["columns"], ["description", "function", "annotation", "name"])
    go_column = find_column(dataset["columns"], ["go", "go_id", "go_term"])
    kegg_column = find_column(dataset["columns"], ["kegg", "ko", "ko_id"])
    pathway_column = find_column(dataset["columns"], ["pathway", "pathway_name"])
    motifs: list[dict[str, str]] = []
    for row in dataset["rows"]:
        pattern = str(row.get(pattern_column) or "").strip()
        if not pattern:
            continue
        motifs.append(
            {
                "motif_id": str(row.get(id_column) or pattern).strip(),
                "pattern": pattern,
                "target_type": str(row.get(target_column) or "any").strip().lower() if target_column else "any",
                "description": str(row.get(description_column) or "").strip() if description_column else "",
                "GO": str(row.get(go_column) or "").strip() if go_column else "",
                "KEGG": str(row.get(kegg_column) or "").strip() if kegg_column else "",
                "pathway": str(row.get(pathway_column) or "").strip() if pathway_column else "",
            }
        )
    return motifs


def scan_sequence_motifs(
    nucleotide_sequence: str, protein_sequence: str, sequence_type: str, motifs: list[dict[str, str]]
) -> list[dict[str, str]]:
    matches: list[dict[str, str]] = []
    for motif in motifs:
        target_type = str(motif.get("target_type") or "any").lower()
        target_sequence = protein_sequence if target_type == "protein" else nucleotide_sequence
        if target_type == "protein" and not protein_sequence:
            continue
        if target_type == "nucleotide" and sequence_type != "nucleotide":
            continue
        if target_type == "any" and not target_sequence:
            target_sequence = protein_sequence or nucleotide_sequence
        pattern = str(motif.get("pattern") or "")
        if not pattern:
            continue
        try:
            if re.search(pattern, target_sequence, flags=re.IGNORECASE):
                matches.append(motif)
        except re.error:
            if pattern.upper() in target_sequence.upper():
                matches.append(motif)
    return matches


def truncate_text(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[:limit - 3]}..."


HOMOLOGY_OUTFMT_FIELDS = [
    "qseqid",
    "sseqid",
    "pident",
    "length",
    "mismatch",
    "gapopen",
    "qstart",
    "qend",
    "sstart",
    "send",
    "evalue",
    "bitscore",
    "stitle",
]


def workflow_homology_search_annotation(
    conn: sqlite3.Connection, project_id: str, created_by: str | None, params: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    dataset = load_dataset_payload(conn, str(params.get("dataset_id") or ""))
    if dataset["project_id"] != project_id:
        raise ApiError(400, "Dataset does not belong to project")
    sequence_column = str(params.get("sequence_column") or dataset["profile"].get("sequence_column") or "sequence")
    id_column = str(params.get("id_column") or dataset["profile"].get("id_column") or "sequence_id")
    if sequence_column not in dataset["columns"]:
        raise ApiError(400, f"Sequence column not found: {sequence_column}")
    if id_column not in dataset["columns"]:
        raise ApiError(400, f"Sequence ID column not found: {id_column}")

    search_engine = str(params.get("search_engine") or "blast").lower()
    program = str(params.get("program") or ("blastn" if search_engine == "blast" else "blastp")).lower()
    database_path = str(params.get("database_path") or "").strip()
    executable = str(params.get("executable") or "").strip()
    evalue = str(params.get("evalue") or "1e-5")
    max_targets = int(params.get("max_target_seqs") or 5)
    threads = max(1, int(params.get("threads") or 1))
    timeout_seconds = max(30, int(params.get("timeout_seconds") or 3600))

    validate_homology_params(search_engine, program, database_path, evalue, max_targets, threads)
    query_records = dataset_to_fasta_records(dataset, id_column, sequence_column)
    if not query_records:
        raise ApiError(400, "No sequences are available for homology search")

    work_dir = DATA_DIR / "job_work" / new_id("homology")
    work_dir.mkdir(parents=True, exist_ok=True)
    query_path = work_dir / "query.fasta"
    output_path = work_dir / "hits.tsv"
    query_path.write_text(fasta_records_to_text(query_records), encoding="utf-8")

    mock_outfmt6 = params.get("mock_outfmt6")
    if isinstance(mock_outfmt6, str) and mock_outfmt6.strip():
        output_path.write_text(mock_outfmt6, encoding="utf-8")
        command = ["mock_homology_search"]
        return_code = 0
        stderr = ""
    else:
        command = build_homology_command(
            search_engine=search_engine,
            program=program,
            executable=executable,
            query_path=query_path,
            database_path=database_path,
            output_path=output_path,
            evalue=evalue,
            max_targets=max_targets,
            threads=threads,
            diamond_sensitivity=str(params.get("diamond_sensitivity") or "default"),
        )
        completed = subprocess.run(
            command,
            cwd=str(work_dir),
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        return_code = completed.returncode
        stderr = (completed.stderr or "").strip()
        if return_code != 0:
            raise ApiError(
                500,
                f"Homology search failed with exit code {return_code}: {truncate_text(stderr or completed.stdout, 1000)}",
            )

    raw_hits = output_path.read_text(encoding="utf-8") if output_path.exists() else ""
    rows = parse_homology_outfmt6(raw_hits)
    for row in rows:
        row["search_engine"] = search_engine
        row["program"] = program
        row["database"] = database_path
    rank_homology_hits(rows)

    output_columns = [
        "query_rank",
        "search_engine",
        "program",
        "database",
        *HOMOLOGY_OUTFMT_FIELDS,
        "subject_annotation",
    ]
    for row in rows:
        row["subject_annotation"] = infer_subject_annotation(row.get("stitle", ""))

    result_dataset_id = create_dataset(
        conn,
        project_id=project_id,
        name=f"HOMOLOGY_{search_engine.upper()}_{program}_{dataset['name']}",
        omics_type=dataset["omics_type"],
        data_type="annotation",
        source_file=f"workflow:{dataset['id']}",
        columns=output_columns,
        rows=rows,
        created_by=created_by,
    )
    summary = {
        "input_dataset": dataset["name"],
        "search_engine": search_engine,
        "program": program,
        "database_path": database_path,
        "query_sequences": len(query_records),
        "hits": len(rows),
        "queries_with_hits": len({row["qseqid"] for row in rows}),
        "evalue": evalue,
        "max_target_seqs": max_targets,
        "threads": threads,
        "return_code": return_code,
        "command": command_to_text(command),
        "work_dir": str(work_dir),
        "stderr": truncate_text(stderr, 1000),
        "note": "Database must already be prepared with makeblastdb for BLAST+ or diamond makedb for DIAMOND.",
    }
    return summary, result_dataset_id


def validate_homology_params(
    search_engine: str, program: str, database_path: str, evalue: str, max_targets: int, threads: int
) -> None:
    if search_engine not in {"blast", "diamond"}:
        raise ApiError(400, "search_engine must be blast or diamond")
    allowed = {"blast": {"blastn", "blastp", "blastx", "tblastn"}, "diamond": {"blastp", "blastx"}}
    if program not in allowed[search_engine]:
        raise ApiError(400, f"{search_engine} does not support program: {program}")
    if not database_path:
        raise ApiError(400, "database_path is required")
    if not homology_database_exists(database_path):
        raise ApiError(400, f"Database path or prefix was not found: {database_path}")
    try:
        float(evalue)
    except ValueError as exc:
        raise ApiError(400, "evalue must be numeric, for example 1e-5") from exc
    if max_targets < 1 or max_targets > 10_000:
        raise ApiError(400, "max_target_seqs must be between 1 and 10000")
    if threads < 1 or threads > 256:
        raise ApiError(400, "threads must be between 1 and 256")


def homology_database_exists(database_path: str) -> bool:
    path = Path(database_path)
    if path.exists():
        return True
    parent = path.parent if str(path.parent) else Path(".")
    if not parent.exists():
        return False
    return any(parent.glob(f"{path.name}.*"))


def dataset_to_fasta_records(dataset: dict[str, Any], id_column: str, sequence_column: str) -> list[tuple[str, str, str]]:
    records: list[tuple[str, str, str]] = []
    for index, row in enumerate(dataset["rows"], start=1):
        sequence_id = sanitize_fasta_id(row.get(id_column) or f"sequence_{index}")
        description = str(row.get("description") or row.get("source_description") or "").strip()
        sequence = clean_sequence(row.get(sequence_column))
        if not sequence:
            continue
        records.append((sequence_id, description, sequence))
    return records


def sanitize_fasta_id(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return "sequence"
    return re.sub(r"\s+", "_", text)


def fasta_records_to_text(records: list[tuple[str, str, str]]) -> str:
    lines: list[str] = []
    for sequence_id, description, sequence in records:
        header = f">{sequence_id} {description}".rstrip()
        lines.append(header)
        for index in range(0, len(sequence), 80):
            lines.append(sequence[index : index + 80])
    return "\n".join(lines) + "\n"


def build_homology_command(
    *,
    search_engine: str,
    program: str,
    executable: str,
    query_path: Path,
    database_path: str,
    output_path: Path,
    evalue: str,
    max_targets: int,
    threads: int,
    diamond_sensitivity: str,
) -> list[str]:
    fields = HOMOLOGY_OUTFMT_FIELDS
    if search_engine == "blast":
        exe = resolve_executable(executable, program)
        return [
            exe,
            "-query",
            str(query_path),
            "-db",
            database_path,
            "-out",
            str(output_path),
            "-outfmt",
            f"6 {' '.join(fields)}",
            "-evalue",
            evalue,
            "-max_target_seqs",
            str(max_targets),
            "-num_threads",
            str(threads),
        ]

    exe = resolve_executable(executable, "diamond")
    command = [
        exe,
        program,
        "--query",
        str(query_path),
        "--db",
        database_path,
        "--out",
        str(output_path),
        "--outfmt",
        "6",
        *fields,
        "--evalue",
        evalue,
        "--max-target-seqs",
        str(max_targets),
        "--threads",
        str(threads),
    ]
    if diamond_sensitivity in {"fast", "mid-sensitive", "sensitive", "more-sensitive", "very-sensitive", "ultra-sensitive"}:
        command.append(f"--{diamond_sensitivity}")
    return command


def resolve_executable(custom: str, fallback: str) -> str:
    if custom:
        path = Path(custom)
        if path.exists():
            return str(path)
        found_custom = shutil.which(custom)
        if found_custom:
            return found_custom
        raise ApiError(400, f"Executable was not found: {custom}")
    found = shutil.which(fallback)
    if not found:
        raise ApiError(400, f"Executable was not found in PATH: {fallback}")
    return found


def parse_homology_outfmt6(text: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < len(HOMOLOGY_OUTFMT_FIELDS):
            parts = line.split(maxsplit=len(HOMOLOGY_OUTFMT_FIELDS) - 1)
        if len(parts) < len(HOMOLOGY_OUTFMT_FIELDS):
            continue
        row = {field: parts[index] for index, field in enumerate(HOMOLOGY_OUTFMT_FIELDS)}
        for numeric_field in ["pident", "length", "mismatch", "gapopen", "qstart", "qend", "sstart", "send", "evalue", "bitscore"]:
            value = to_number(row[numeric_field])
            row[numeric_field] = value if math.isfinite(value) else row[numeric_field]
        rows.append(row)
    return rows


def rank_homology_hits(rows: list[dict[str, Any]]) -> None:
    rows.sort(key=lambda row: (str(row.get("qseqid", "")), to_number(row.get("evalue")), -to_number(row.get("bitscore"))))
    current_query = None
    rank = 0
    for row in rows:
        query = row.get("qseqid")
        if query != current_query:
            current_query = query
            rank = 1
        else:
            rank += 1
        row["query_rank"] = rank


def infer_subject_annotation(title: str) -> str:
    text = str(title or "").strip()
    if not text:
        return ""
    cleaned = re.sub(r"\s+", " ", text)
    return truncate_text(cleaned, 240)


def command_to_text(command: list[str]) -> str:
    return " ".join(quote_command_part(part) for part in command)


def quote_command_part(part: str) -> str:
    text = str(part)
    if re.search(r"\s", text):
        return f'"{text}"'
    return text


def workflow_variant_filter(
    conn: sqlite3.Connection, project_id: str, created_by: str | None, params: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    dataset = load_dataset_payload(conn, str(params.get("dataset_id") or ""))
    if dataset["project_id"] != project_id:
        raise ApiError(400, "Dataset does not belong to project")
    profile = dataset["profile"]
    quality_column = str(params.get("quality_column") or profile.get("quality_column") or "")
    impact_column = str(params.get("impact_column") or profile.get("impact_column") or "")
    gene_column = str(params.get("gene_column") or profile.get("gene_column") or "")
    min_quality = float(params.get("min_quality") or 0)
    impact_terms = [term.strip().lower() for term in str(params.get("impact_terms") or "").split(",") if term.strip()]
    gene_query = str(params.get("gene_query") or "").strip().lower()
    result_rows = []
    for row in dataset["rows"]:
        if quality_column and quality_column in dataset["columns"]:
            quality = to_number(row.get(quality_column))
            if math.isfinite(quality) and quality < min_quality:
                continue
        if impact_terms and impact_column and impact_column in dataset["columns"]:
            impact = str(row.get(impact_column, "")).lower()
            if not any(term in impact for term in impact_terms):
                continue
        if gene_query and gene_column and gene_column in dataset["columns"]:
            if gene_query not in str(row.get(gene_column, "")).lower():
                continue
        result_rows.append(dict(row))
    result_dataset_id = create_dataset(
        conn,
        project_id=project_id,
        name=f"VARIANT_FILTER_{dataset['name']}",
        omics_type="genome",
        data_type="annotation",
        source_file=f"workflow:{dataset['id']}",
        columns=dataset["columns"],
        rows=result_rows,
        created_by=created_by,
    )
    summary = {
        "input_dataset": dataset["name"],
        "input_variants": len(dataset["rows"]),
        "retained_variants": len(result_rows),
        "quality_column": quality_column,
        "impact_column": impact_column,
        "gene_column": gene_column,
    }
    return summary, result_dataset_id


class BioinfoHandler(SimpleHTTPRequestHandler):
    server_version = "BioinfoPlatform/0.2"

    def translate_path(self, path: str) -> str:
        parsed = urlparse(path)
        requested = parsed.path.lstrip("/") or "backend.html"
        safe = Path(requested)
        if any(part == ".." for part in safe.parts):
            return str(ROOT_DIR / "index.html")
        return str(ROOT_DIR / safe)

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store" if self.path.startswith("/api/") else "no-cache")
        super().end_headers()

    def do_GET(self) -> None:
        if self.path.startswith("/api/"):
            self.handle_api("GET")
            return
        self.serve_static()

    def do_POST(self) -> None:
        if self.path.startswith("/api/"):
            self.handle_api("POST")
            return
        self.send_error(405)

    def do_PUT(self) -> None:
        if self.path.startswith("/api/"):
            self.handle_api("PUT")
            return
        self.send_error(405)

    def do_DELETE(self) -> None:
        if self.path.startswith("/api/"):
            self.handle_api("DELETE")
            return
        self.send_error(405)

    def serve_static(self) -> None:
        path = Path(self.translate_path(self.path))
        if path.is_dir():
            path = path / "index.html"
        if not path.exists():
            self.send_error(404)
            return
        content_type = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_api(self, method: str) -> None:
        self.pending_headers: list[tuple[str, str]] = []
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)
            with db_connect() as conn:
                payload = self.route(conn, method, path, query)
            if payload is not None:
                json_response(self, 200, payload)
        except ApiError as exc:
            json_response(self, exc.status, {"error": exc.message})
        except Exception as exc:
            traceback.print_exc()
            json_response(self, 500, {"error": f"Internal server error: {exc}"})

    def route(
        self, conn: sqlite3.Connection, method: str, path: str, query: dict[str, list[str]]
    ) -> dict[str, Any] | None:
        parts = [part for part in path.split("/") if part]

        if method == "GET" and path == "/api/health":
            return {"ok": True, "time": utc_now(), "database": str(DB_PATH)}

        if path == "/api/auth/login" and method == "POST":
            body = read_json_body(self)
            username = str(body.get("username") or "")
            password = str(body.get("password") or "")
            user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
            if not user or not verify_password(password, user["salt"], user["password_hash"]):
                raise ApiError(401, "Invalid username or password")
            token, _expires = create_session(conn, user["id"])
            audit(conn, user["id"], "login", "session", None, {})
            self.pending_headers.append(("Set-Cookie", session_cookie_header(token)))
            return {"user": public_user(user)}

        if path == "/api/auth/logout" and method == "POST":
            token = session_token_from_request(self)
            if token:
                conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            self.pending_headers.append(("Set-Cookie", f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"))
            return {"ok": True}

        if path == "/api/auth/wechat/start" and method == "POST":
            body = read_json_body(self)
            force_local = bool(body.get("force_local"))
            token = new_id("wx")
            expires_at = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(timespec="seconds")
            conn.execute(
                """
                INSERT INTO wechat_login_states (token, status, created_at, expires_at)
                VALUES (?, 'pending', ?, ?)
                """,
                (token, utc_now(), expires_at),
            )
            app_id = os.environ.get("WECHAT_APP_ID", "").strip()
            app_secret = os.environ.get("WECHAT_APP_SECRET", "").strip()
            if app_id and app_secret and not force_local:
                redirect_uri = os.environ.get("WECHAT_REDIRECT_URI") or f"{request_origin(self)}/api/auth/wechat/callback"
                auth_url = "https://open.weixin.qq.com/connect/qrconnect?" + urlencode(
                    {
                        "appid": app_id,
                        "redirect_uri": redirect_uri,
                        "response_type": "code",
                        "scope": "snsapi_login",
                        "state": token,
                    }
                ) + "#wechat_redirect"
                return {"mode": "wechat_open", "auth_url": auth_url, "token": token, "expires_at": expires_at}

            scan_url = f"{request_origin(self)}/wechat_scan.html?token={token}"
            return {
                "mode": "local_demo",
                "token": token,
                "scan_url": scan_url,
                "expires_at": expires_at,
                "message": "未配置 WECHAT_APP_ID/WECHAT_APP_SECRET，当前使用本地扫码演示模式。",
            }

        if path == "/api/auth/wechat/status" and method == "GET":
            token = (query.get("token") or [""])[0]
            row = conn.execute("SELECT * FROM wechat_login_states WHERE token = ?", (token,)).fetchone()
            if not row:
                raise ApiError(404, "WeChat login token not found")
            if row["expires_at"] <= utc_now() and row["status"] == "pending":
                conn.execute("UPDATE wechat_login_states SET status = 'expired' WHERE token = ?", (token,))
                return {"status": "expired"}
            if row["status"] == "confirmed" and row["user_id"]:
                user = conn.execute("SELECT * FROM users WHERE id = ?", (row["user_id"],)).fetchone()
                session_token, _expires = create_session(conn, user["id"])
                conn.execute("UPDATE wechat_login_states SET status = 'used' WHERE token = ?", (token,))
                self.pending_headers.append(("Set-Cookie", session_cookie_header(session_token)))
                audit(conn, user["id"], "wechat_login", "session", None, {"mode": "local_demo"})
                return {"status": "confirmed", "user": public_user(user)}
            return {"status": row["status"], "expires_at": row["expires_at"]}

        if path == "/api/auth/wechat/local/confirm" and method == "POST":
            body = read_json_body(self)
            token = str(body.get("token") or "")
            nickname = str(body.get("nickname") or "微信用户").strip() or "微信用户"
            row = conn.execute("SELECT * FROM wechat_login_states WHERE token = ?", (token,)).fetchone()
            if not row:
                raise ApiError(404, "WeChat login token not found")
            if row["status"] != "pending":
                raise ApiError(400, "This login token is no longer pending")
            if row["expires_at"] <= utc_now():
                conn.execute("UPDATE wechat_login_states SET status = 'expired' WHERE token = ?", (token,))
                raise ApiError(400, "This login token has expired")
            openid = "local_" + hashlib.sha256(nickname.encode("utf-8")).hexdigest()[:24]
            user = find_or_create_wechat_user(conn, openid=openid, nickname=nickname, avatar_url="")
            conn.execute(
                """
                UPDATE wechat_login_states
                SET status = 'confirmed', user_id = ?, openid = ?, nickname = ?
                WHERE token = ?
                """,
                (user["id"], openid, nickname, token),
            )
            return {"ok": True, "user": public_user(user)}

        if path == "/api/auth/wechat/callback" and method == "GET":
            state = (query.get("state") or [""])[0]
            code = (query.get("code") or [""])[0]
            row = conn.execute("SELECT * FROM wechat_login_states WHERE token = ?", (state,)).fetchone()
            if not row or row["status"] != "pending":
                text_response(self, 400, "Invalid or expired WeChat login state")
                return None
            app_id = os.environ.get("WECHAT_APP_ID", "").strip()
            app_secret = os.environ.get("WECHAT_APP_SECRET", "").strip()
            if not app_id or not app_secret:
                text_response(self, 400, "WECHAT_APP_ID/WECHAT_APP_SECRET are not configured")
                return None
            token_payload = read_url_json(
                "https://api.weixin.qq.com/sns/oauth2/access_token?"
                + urlencode({"appid": app_id, "secret": app_secret, "code": code, "grant_type": "authorization_code"})
            )
            access_token = token_payload.get("access_token")
            openid = token_payload.get("openid")
            user_payload = read_url_json(
                "https://api.weixin.qq.com/sns/userinfo?"
                + urlencode({"access_token": access_token, "openid": openid, "lang": "zh_CN"})
            )
            user = find_or_create_wechat_user(
                conn,
                openid=str(openid),
                nickname=str(user_payload.get("nickname") or "微信用户"),
                avatar_url=str(user_payload.get("headimgurl") or ""),
            )
            conn.execute("UPDATE wechat_login_states SET status = 'used', user_id = ?, openid = ?, nickname = ? WHERE token = ?", (user["id"], openid, user["display_name"], state))
            session_token, _expires = create_session(conn, user["id"])
            audit(conn, user["id"], "wechat_login", "session", None, {"mode": "wechat_open"})
            redirect_response(self, "/", [("Set-Cookie", session_cookie_header(session_token))])
            return None

        if path == "/api/me" and method == "GET":
            user = require_user(self, conn)
            return {"user": public_user(user)}

        if path == "/api/users" and method == "GET":
            user = require_user(self, conn)
            require_admin(user)
            rows = conn.execute("SELECT id, username, role, auth_provider, display_name, created_at FROM users ORDER BY created_at DESC").fetchall()
            return {"users": [dict(row) for row in rows]}

        if path == "/api/users" and method == "POST":
            user = require_user(self, conn)
            require_admin(user)
            body = read_json_body(self)
            username = str(body.get("username") or "").strip()
            password = str(body.get("password") or "")
            role = str(body.get("role") or "researcher")
            if not username or not password:
                raise ApiError(400, "username and password are required")
            if role not in {"admin", "researcher", "viewer"}:
                raise ApiError(400, "Invalid role")
            new_user_id = new_id("user")
            salt, password_hash = hash_password(password)
            conn.execute(
                "INSERT INTO users (id, username, password_hash, salt, role, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (new_user_id, username, password_hash, salt, role, utc_now()),
            )
            audit(conn, user["id"], "create_user", "user", new_user_id, {"username": username, "role": role})
            return {"user": {"id": new_user_id, "username": username, "role": role}}

        if path == "/api/projects" and method == "GET":
            user = require_user(self, conn)
            if user["role"] == "admin":
                rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT projects.* FROM projects
                    JOIN project_members ON project_members.project_id = projects.id
                    WHERE project_members.user_id = ?
                    ORDER BY projects.updated_at DESC
                    """,
                    (user["id"],),
                ).fetchall()
            return {"projects": [serialize_project(row) for row in rows]}

        if path == "/api/projects" and method == "POST":
            user = require_user(self, conn)
            if user["role"] == "viewer":
                raise ApiError(403, "Viewer cannot create projects")
            body = read_json_body(self)
            name = str(body.get("name") or "").strip()
            if not name:
                raise ApiError(400, "Project name is required")
            project_id = new_id("project")
            now = utc_now()
            conn.execute(
                """
                INSERT INTO projects (id, name, organism, description, created_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    name,
                    str(body.get("organism") or ""),
                    str(body.get("description") or ""),
                    user["id"],
                    now,
                    now,
                ),
            )
            conn.execute(
                "INSERT INTO project_members (project_id, user_id, role) VALUES (?, ?, 'owner')",
                (project_id, user["id"]),
            )
            audit(conn, user["id"], "create_project", "project", project_id, {"name": name})
            project = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            return {"project": serialize_project(project)}

        if len(parts) == 3 and parts[:2] == ["api", "projects"]:
            user = require_user(self, conn)
            project_id = parts[2]
            if method == "GET":
                project = require_project_access(conn, user, project_id, "read")
                return {"project": serialize_project(project)}
            if method == "PUT":
                require_project_access(conn, user, project_id, "write")
                body = read_json_body(self)
                conn.execute(
                    """
                    UPDATE projects SET name = ?, organism = ?, description = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        str(body.get("name") or "").strip(),
                        str(body.get("organism") or ""),
                        str(body.get("description") or ""),
                        utc_now(),
                        project_id,
                    ),
                )
                audit(conn, user["id"], "update_project", "project", project_id, {})
                project = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
                return {"project": serialize_project(project)}
            if method == "DELETE":
                require_project_access(conn, user, project_id, "write")
                conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
                audit(conn, user["id"], "delete_project", "project", project_id, {})
                return {"ok": True}

        if len(parts) == 4 and parts[:2] == ["api", "projects"] and parts[3] == "datasets":
            user = require_user(self, conn)
            project_id = parts[2]
            if method == "GET":
                require_project_access(conn, user, project_id, "read")
                rows = conn.execute(
                    "SELECT * FROM datasets WHERE project_id = ? ORDER BY created_at DESC", (project_id,)
                ).fetchall()
                return {"datasets": [serialize_dataset(row) for row in rows]}
            if method == "POST":
                require_project_access(conn, user, project_id, "write")
                body = read_json_body(self)
                text = str(body.get("text") or "")
                rows = body.get("rows")
                columns = body.get("columns")
                data_type = str(body.get("data_type") or "annotation")
                if text:
                    if data_type == "sequence":
                        columns, rows, _delimiter = parse_fasta(text)
                    else:
                        columns, rows, _delimiter = parse_table(text)
                if not isinstance(columns, list) or not isinstance(rows, list):
                    raise ApiError(400, "Provide text or columns/rows")
                dataset_id = create_dataset(
                    conn,
                    project_id=project_id,
                    name=str(body.get("name") or body.get("source_file") or "dataset"),
                    omics_type=str(body.get("omics_type") or "custom"),
                    data_type=data_type,
                    source_file=str(body.get("source_file") or ""),
                    columns=[str(column) for column in columns],
                    rows=[dict(row) for row in rows],
                    created_by=user["id"],
                )
                dataset = conn.execute("SELECT * FROM datasets WHERE id = ?", (dataset_id,)).fetchone()
                return {"dataset": serialize_dataset(dataset, include_rows=True, limit=100)}

        if len(parts) == 3 and parts[:2] == ["api", "datasets"]:
            user = require_user(self, conn)
            dataset_id = parts[2]
            if method == "GET":
                row = require_dataset_access(conn, user, dataset_id, "read")
                limit = int((query.get("limit") or ["500"])[0])
                return {"dataset": serialize_dataset(row, include_rows=True, limit=limit)}
            if method == "DELETE":
                row = require_dataset_access(conn, user, dataset_id, "write")
                conn.execute("DELETE FROM datasets WHERE id = ?", (dataset_id,))
                conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (utc_now(), row["project_id"]))
                audit(conn, user["id"], "delete_dataset", "dataset", dataset_id, {})
                return {"ok": True}

        if path == "/api/workflows" and method == "GET":
            require_user(self, conn)
            return {"workflows": WORKFLOWS}

        if path == "/api/jobs" and method == "GET":
            user = require_user(self, conn)
            project_id = (query.get("project_id") or [""])[0]
            params: tuple[Any, ...]
            if project_id:
                require_project_access(conn, user, project_id, "read")
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE project_id = ? ORDER BY created_at DESC LIMIT 100",
                    (project_id,),
                ).fetchall()
            elif user["role"] == "admin":
                rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT 100").fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT jobs.* FROM jobs
                    JOIN project_members ON project_members.project_id = jobs.project_id
                    WHERE project_members.user_id = ?
                    ORDER BY jobs.created_at DESC LIMIT 100
                    """,
                    (user["id"],),
                ).fetchall()
            return {"jobs": [serialize_job(row) for row in rows]}

        if path == "/api/jobs" and method == "POST":
            user = require_user(self, conn)
            body = read_json_body(self)
            project_id = str(body.get("project_id") or "")
            workflow = str(body.get("workflow") or "")
            params = body.get("params") or {}
            if workflow not in {item["id"] for item in WORKFLOWS}:
                raise ApiError(400, "Unknown workflow")
            require_project_access(conn, user, project_id, "write")
            job_id = new_id("job")
            conn.execute(
                """
                INSERT INTO jobs
                (id, project_id, workflow, status, params_json, created_by, created_at)
                VALUES (?, ?, ?, 'queued', ?, ?, ?)
                """,
                (job_id, project_id, workflow, json.dumps(params, ensure_ascii=False), user["id"], utc_now()),
            )
            audit(conn, user["id"], "create_job", "job", job_id, {"workflow": workflow})
            job_wakeup.put(job_id)
            job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return {"job": serialize_job(job)}

        if len(parts) == 3 and parts[:2] == ["api", "jobs"] and method == "GET":
            user = require_user(self, conn)
            job_id = parts[2]
            job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not job:
                raise ApiError(404, "Job not found")
            require_project_access(conn, user, job["project_id"], "read")
            return {"job": serialize_job(job)}

        raise ApiError(404, "API route not found")


def public_user(user: sqlite3.Row) -> dict[str, str]:
    return {
        "id": user["id"],
        "username": user["username"],
        "role": user["role"],
        "auth_provider": user["auth_provider"] if "auth_provider" in user.keys() else "password",
        "display_name": user["display_name"] if "display_name" in user.keys() and user["display_name"] else user["username"],
        "avatar_url": user["avatar_url"] if "avatar_url" in user.keys() and user["avatar_url"] else "",
    }


def job_worker(stop_event: threading.Event) -> None:
    with db_connect() as conn:
        conn.execute("UPDATE jobs SET status = 'queued', message = 'Requeued after server restart' WHERE status = 'running'")
    while not stop_event.is_set():
        try:
            job_wakeup.get(timeout=1.0)
        except queue.Empty:
            pass
        while True:
            with db_connect() as conn:
                job = conn.execute(
                    "SELECT * FROM jobs WHERE status = 'queued' ORDER BY created_at ASC LIMIT 1"
                ).fetchone()
                if not job:
                    break
                try:
                    conn.execute(
                        "UPDATE jobs SET status = 'running', started_at = ?, message = ? WHERE id = ?",
                        (utc_now(), "Workflow is running", job["id"]),
                    )
                    summary, result_dataset_id = run_workflow(conn, job)
                    conn.execute(
                        """
                        UPDATE jobs
                        SET status = 'succeeded', finished_at = ?, result_json = ?, result_dataset_id = ?, message = ?
                        WHERE id = ?
                        """,
                        (
                            utc_now(),
                            json.dumps(summary, ensure_ascii=False),
                            result_dataset_id,
                            "Workflow completed",
                            job["id"],
                        ),
                    )
                    audit(conn, job["created_by"], "finish_job", "job", job["id"], {"status": "succeeded"})
                except Exception as exc:  # noqa: BLE001 - worker must persist and mark the job.
                    conn.execute(
                        "UPDATE jobs SET status = 'failed', finished_at = ?, message = ? WHERE id = ?",
                        (utc_now(), str(exc), job["id"]),
                    )
                    audit(conn, job["created_by"], "finish_job", "job", job["id"], {"status": "failed", "error": str(exc)})


def start_worker() -> threading.Event:
    stop_event = threading.Event()
    thread = threading.Thread(target=job_worker, args=(stop_event,), daemon=True)
    thread.start()
    return stop_event


def run_server(host: str, port: int) -> None:
    init_db()
    stop_event = start_worker()
    server = ThreadingHTTPServer((host, port), BioinfoHandler)
    print(f"Bioinfo backend running at http://{host}:{port}/backend.html")
    print(f"SQLite database: {DB_PATH}")
    if not os.environ.get("BIOINFO_ADMIN_PASSWORD"):
        print("Default admin login: admin / admin123")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server...")
    finally:
        stop_event.set()
        server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the bioinformatics platform backend.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8080, type=int)
    args = parser.parse_args()
    run_server(args.host, args.port)


if __name__ == "__main__":
    main()
