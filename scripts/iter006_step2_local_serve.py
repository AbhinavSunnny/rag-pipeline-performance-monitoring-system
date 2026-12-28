"""ITER-006 Step 2 local-only backend + dev IdP + Streamlit launcher.

Starts the documented local development stack on the conflict-free ports:
backend 127.0.0.1:8010, local OIDC test IdP (DevOidcIssuer) on port 8765 and
Streamlit frontend on 127.0.0.1:8510 with RAG_API_URL pointed at 8010.
Uses configs/local.env, the existing locked libraries and local-only keys.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import sys
import threading
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import uvicorn
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.api.app import create_app  # noqa: E402
from backend.api.auth import DevOidcIssuer  # noqa: E402
from backend.db.engine import make_engine  # noqa: E402
from backend.db.evaluation_store import make_evaluation_engine  # noqa: E402
from backend.services.answering import AnsweringService, DeterministicTestProvider  # noqa: E402
from backend.services.crypto import load_raw_content_cipher  # noqa: E402
from backend.services.evaluation import EvaluationService  # noqa: E402
from backend.services.ingestion import IngestionService, PipelineConfig  # noqa: E402
from backend.services.object_store import LocalFilesystemObjectStore  # noqa: E402
from backend.services.retrieval import HybridRetriever, RetrievalConfig  # noqa: E402
from backend.services.sources import SourceService, SourceSyncService  # noqa: E402
from backend.services.suggestions import SuggestionService  # noqa: E402
from rag.config import Settings  # noqa: E402

API_PORT = 8010
UI_PORT = 8510
IDP_PORT = 8765
TENANT = "tenant_iter006_dev"
OWNER_SUBJECT = "sub-iter006-owner"
CONFIG_ID = "cfg_retrieval_iter006"


def _key_paths(settings: Settings) -> tuple[Path, Path]:
    if settings.oidc_public_key_file is None:
        raise RuntimeError("RAG_OIDC_PUBLIC_KEY_FILE must be configured for local dev")
    public_path = Path(settings.oidc_public_key_file)
    private_path = public_path.with_name("oidc_private.pem")
    return public_path, private_path


def _load_or_create_issuer(settings: Settings) -> DevOidcIssuer:
    public_path, private_path = _key_paths(settings)
    public_path.parent.mkdir(parents=True, exist_ok=True)
    if private_path.exists() and public_path.exists():
        private_key = serialization.load_pem_private_key(private_path.read_bytes(), password=None)
        if not isinstance(private_key, Ed25519PrivateKey):
            raise RuntimeError("local OIDC private key must be Ed25519")
    else:
        private_key = Ed25519PrivateKey.generate()
        private_path.write_bytes(
            private_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            )
        )
        os.chmod(private_path, 0o600)
        public_path.write_bytes(
            private_key.public_key().public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )
        os.chmod(public_path, 0o644)
    return DevOidcIssuer(
        issuer=settings.oidc_issuer,
        audience=settings.oidc_audience,
        private_key=private_key,
        kid=settings.oidc_key_id,
    )


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class _IdpState:
    def __init__(self, issuer: DevOidcIssuer) -> None:
        self.issuer = issuer
        self.codes: dict[str, dict[str, str]] = {}


def _idp_handler(state: _IdpState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            return

        def _send(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/jwks":
                self._send(200, state.issuer.jwks)
                return
            if parsed.path == "/authorize":
                query = urllib.parse.parse_qs(parsed.query)
                code = f"idp-code-{uuid.uuid4().hex}"
                state.codes[code] = {
                    "nonce": query.get("nonce", [""])[0],
                    "code_challenge": query.get("code_challenge", [""])[0],
                    "redirect_uri": query.get("redirect_uri", [""])[0],
                }
                redirect_uri = query.get("redirect_uri", [""])[0]
                callback_state = query.get("state", [""])[0]
                parsed_redirect = urllib.parse.urlparse(redirect_uri)
                callback_query = urllib.parse.parse_qsl(
                    parsed_redirect.query, keep_blank_values=True
                )
                callback_query.extend([("code", code), ("state", callback_state)])
                location = urllib.parse.urlunparse(
                    parsed_redirect._replace(query=urllib.parse.urlencode(callback_query))
                )
                self.send_response(302)
                self.send_header("Location", location)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self._send(404, {"error": "not_found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/token":
                self._send(404, {"error": "not_found"})
                return
            length = int(self.headers.get("Content-Length", "0"))
            form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8"))
            code = form.get("code", [""])[0]
            record = state.codes.pop(code, None)
            if record is None:
                self._send(400, {"error": "invalid_grant"})
                return
            verifier = form.get("code_verifier", [""])[0]
            challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
            if challenge != record["code_challenge"]:
                self._send(400, {"error": "invalid_grant"})
                return
            id_token = state.issuer.issue_id_token(
                subject=OWNER_SUBJECT,
                tenant_id=TENANT,
                nonce=record["nonce"],
                ttl_seconds=3600,
            )
            self._send(
                200,
                {
                    "access_token": "local-provider-access-token",
                    "refresh_token": "local-provider-refresh-token",
                    "id_token": id_token,
                    "token_type": "Bearer",
                    "expires_in": 3600,
                },
            )

    return Handler


def _retrieval_config() -> RetrievalConfig:
    return RetrievalConfig(
        config_version_id=CONFIG_ID,
        top_k=5,
        min_vector_score=0.3,
        min_lexical_score=0.01,
        fusion_alpha=0.5,
        min_coverage_score=0.6,
        sufficiency_threshold=0.25,
        out_of_scope_threshold=0.1,
        min_question_tokens=2,
        claim_support_min_overlap=0.6,
    )


def main() -> None:
    os.chdir(ROOT)
    settings = Settings()
    issuer = _load_or_create_issuer(settings)
    state = _IdpState(issuer)
    idp_server = ThreadingHTTPServer(("127.0.0.1", IDP_PORT), _idp_handler(state))
    threading.Thread(target=idp_server.serve_forever, daemon=True).start()

    engine = make_engine(settings.database_url)
    with engine.begin() as connection:
        connection.execute(text("SELECT 1"))
    store = LocalFilesystemObjectStore(settings.object_store_path)
    ingestion = IngestionService(
        engine,
        store,
        config=PipelineConfig(tokenizer_encoding=settings.tokenizer_encoding),
    )
    retrieval_config = _retrieval_config()
    answering = AnsweringService(
        engine,
        retriever=HybridRetriever(),
        provider=DeterministicTestProvider(),
        config=retrieval_config,
        cipher=load_raw_content_cipher(settings),
    )
    source_service = SourceService(engine, store, settings.source_fixture_root)
    source_sync_service = SourceSyncService(engine, store, settings.source_fixture_root, ingestion)
    suggestion_service = SuggestionService(engine, answering)
    eval_engine = make_evaluation_engine(settings.database_url)
    evaluation_service = EvaluationService(engine, eval_engine, store, answering)
    app = create_app(
        settings,
        engine=engine,
        ingestion_service=ingestion,
        answering_service=answering,
        source_service=source_service,
        source_sync_service=source_sync_service,
        suggestion_service=suggestion_service,
        evaluation_service=evaluation_service,
    )

    ui_env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "RAG_API_URL": f"http://127.0.0.1:{API_PORT}",
        "RAG_UI_ACCESS_TOKEN": "",
        "STREAMLIT_BROWSER_GATHER_USAGE_STATS": "false",
    }
    ui = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            "frontend/streamlit_app/app.py",
            "--server.port",
            str(UI_PORT),
            "--server.headless",
            "true",
            "--server.address",
            "127.0.0.1",
        ],
        cwd=ROOT,
        env=ui_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    try:
        uvicorn.run(
            app,
            host="127.0.0.1",
            port=API_PORT,
            log_level="info",
            access_log=False,
        )
    finally:
        ui.terminate()
        idp_server.shutdown()


if __name__ == "__main__":
    main()
