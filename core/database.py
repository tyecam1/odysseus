import os
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlparse
from sqlalchemy import event, create_engine, Column, String, Text, Boolean, DateTime, Integer, ForeignKey, JSON, Index, UniqueConstraint, CheckConstraint, func, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.types import TypeDecorator
from sqlalchemy.ext.declarative import declarative_base, declared_attr
from sqlalchemy.orm import relationship, sessionmaker, backref

from src.runtime_paths import get_app_root
from core.platform_compat import safe_chmod, IS_WINDOWS

logger = logging.getLogger(__name__)

# Create base class for declarative models
Base = declarative_base()


def utcnow_naive() -> datetime:
    """Return naive UTC for existing DateTime columns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class TimestampMixin:
    """Mixin that adds timestamp fields to models"""
    @declared_attr
    def created_at(cls):
        return Column(DateTime, default=utcnow_naive, nullable=False)
    
    @declared_attr
    def updated_at(cls):
        return Column(DateTime, default=utcnow_naive, onupdate=utcnow_naive, nullable=False)

# Ensure the writable data directory exists before SQLite connects.
from src.constants import DATA_DIR, AUTH_FILE, MEMORY_FILE, USER_PREFS_FILE, SETTINGS_FILE
Path(DATA_DIR).mkdir(parents=True, exist_ok=True)


def _default_database_url() -> str:
    return f"sqlite:///{Path(DATA_DIR) / 'app.db'}"


def _normalize_sqlite_url(url: str) -> str:
    """Resolve relative ordinary SQLite paths without rewriting URI filenames."""
    try:
        parsed = make_url(url)
    except Exception:
        return url

    if parsed.get_backend_name() != "sqlite":
        return url

    db_path = parsed.database
    if (
        not db_path
        or db_path == ":memory:"
        or str(db_path).lower().startswith("file:")
        or os.path.isabs(str(db_path))
    ):
        return url

    absolute_path = (Path(get_app_root()) / str(db_path)).resolve().as_posix()
    return parsed.set(database=absolute_path).render_as_string(
        hide_password=False
    )


# Get database URL from environment, default to SQLite in DATA_DIR
DATABASE_URL = _normalize_sqlite_url(os.getenv("DATABASE_URL", _default_database_url()))

# Create engine
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if "sqlite" in DATABASE_URL else {}
)


# Sidecar files SQLite can create next to the main DB. -journal is the default
# rollback journal; -wal/-shm appear once WAL is enabled. Each can hold copies of
# secret-bearing pages, so they get the same 0o600 lockdown as the DB itself.
_SQLITE_SIDECARS = ("-journal", "-wal", "-shm")


def _sqlite_db_path(url) -> Optional[str]:
    """Return the filesystem path for a file-backed SQLite URL.

    SQLite query parameters such as ``mode=memory`` only affect filename
    semantics when SQLAlchemy enables URI handling with ``uri=true``. Ordinary
    file URLs must therefore remain file-backed even when they contain a query
    parameter named ``mode``.

    For SQLite ``file:`` URIs, an empty authority or ``localhost`` identifies a
    local path. Other authorities are retained as UNC-style paths.
    """
    if url.get_backend_name() != "sqlite":
        return None

    db_path = url.database
    if not db_path or db_path == ":memory:":
        return None

    db_path = str(db_path)
    query = {
        str(key).lower(): str(value).strip().lower()
        for key, value in dict(getattr(url, "query", {}) or {}).items()
    }
    uri_enabled = query.get("uri") in {"1", "true", "yes", "on"}
    is_file_uri = db_path.lower().startswith("file:")

    if not uri_enabled or not is_file_uri:
        return db_path

    if (
        db_path.lower().startswith("file::memory:")
        or query.get("mode") == "memory"
    ):
        return None

    parsed = urlparse(db_path)
    fs_path = parsed.path or ""
    if not fs_path or fs_path == ":memory:":
        return None

    authority = parsed.netloc
    if authority and authority.lower() != "localhost":
        fs_path = f"//{authority}{fs_path}"

    return unquote(fs_path)

# Create session factory
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


# Listening on the Engine class ensures this listener fires for all Engine
# instances created within the process, not just the primary application engine.
# The isinstance(sqlite3.Connection) check ensures that this PRAGMA foreign_keys=ON
# configuration remains a no-op when using non-SQLite database backends.
@event.listens_for(Engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


class EncryptedText(TypeDecorator):
    """Text column transparently encrypted at rest via src.secret_storage.

    Writes are Fernet-encrypted (`enc:` prefix); reads decrypt back to
    plaintext, so all consumers use the column normally. Legacy plaintext
    rows pass through unchanged until their next write (a startup migration
    encrypts them). Protects the SQLite file at rest (stolen backup / leaked
    image), not a live process that can read the key.
    """
    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        from src.secret_storage import encrypt
        return encrypt(value)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        from src.secret_storage import decrypt
        return decrypt(value)


class Session(TimestampMixin, Base):
    """
    SQLAlchemy model for Session table.
    Represents a chat session with its configuration and metadata.
    """
    __tablename__ = "sessions"
    
    # Primary key
    id = Column(String, primary_key=True, index=True)
    
    # Session metadata
    name = Column(String, nullable=False)
    endpoint_url = Column(String, nullable=False)
    model = Column(String, nullable=False)
    owner = Column(String, nullable=True, index=True)  # username; null = legacy/shared
    
    # Configuration flags
    rag = Column(Boolean, default=False)
    archived = Column(Boolean, default=False)

    # Organization
    folder = Column(String, nullable=True, default=None)
    
    # Headers stored as JSON
    headers = Column(JSON, default=dict)
    
    # Timestamps are provided by TimestampMixin
    last_accessed = Column(DateTime, default=func.now(), onupdate=func.now())
    # Timestamp of the last actual MESSAGE in this session. Set explicitly
    # only when a message is persisted (NOT onupdate) — so it's a clean
    # "last conversation" signal, immune to renames / model swaps / merely
    # opening the chat (all of which bump updated_at and last_accessed).
    # The "Last active" sort uses this.
    last_message_at = Column(DateTime, nullable=True, default=None)
    
    
    # Indexes - optimized composites
    __table_args__ = (
        Index('ix_sessions_active', 'archived', 'last_accessed'),
        Index('ix_sessions_search', 'name', 'archived'),
    )
    
    # Properties
    is_important = Column(Boolean, default=False)
    message_count = Column(Integer, default=0)
    total_input_tokens = Column(Integer, default=0)
    total_output_tokens = Column(Integer, default=0)
    mode = Column(String, nullable=True)  # 'agent', 'chat', or 'research'
    crew_member_id = Column(String, nullable=True)  # links to crew_members.id

    # Relationship to chat messages
    messages = relationship("ChatMessage", back_populates="session", cascade="all, delete-orphan")
    
    @property
    def is_active(self):
        """Check if session is active (not archived)"""
        return not self.archived
    
    def to_dict(self):
        """Convert session to dictionary for JSON serialization"""
        return {
            'id': self.id,
            'name': self.name,
            'model': self.model,
            'endpoint_url': self.endpoint_url,
            'rag': self.rag,
            'archived': self.archived,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
            'last_accessed': self.last_accessed.isoformat() if self.last_accessed else None,
            'last_message_at': self.last_message_at.isoformat() if self.last_message_at else None,
            'message_count': self.message_count,
            'is_important': self.is_important,
            'folder': self.folder,
            'total_input_tokens': self.total_input_tokens or 0,
            'total_output_tokens': self.total_output_tokens or 0,
            'crew_member_id': self.crew_member_id,
        }

class ChatMessage(Base):
    """
    SQLAlchemy model for ChatMessage table.
    Represents individual chat messages within a session.
    """
    __tablename__ = "chat_messages"
    
    # Primary key - using String to support UUIDs
    id = Column(String, primary_key=True, index=True)
    
    # Foreign key to Session
    session_id = Column(String, ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    
    # Message content
    role = Column(String, nullable=False)
    content = Column(Text, nullable=False)
    meta_data = Column("metadata", Text, nullable=True)  # JSON string for metrics etc.

    # Timestamp
    timestamp = Column(DateTime, default=utcnow_naive)
    
    # Relationship to Session
    session = relationship("Session", back_populates="messages")
    
    # Indexes - optimized composite
    __table_args__ = (
        Index('ix_messages_session_time', 'session_id', 'timestamp'),  # Composite for efficient message retrieval
    )

class Document(TimestampMixin, Base):
    """Living document that the AI can create and edit in-place."""
    __tablename__ = "documents"

    id              = Column(String, primary_key=True, index=True)
    session_id      = Column(String, ForeignKey("sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    title           = Column(String, nullable=False, default="Untitled")
    language        = Column(String, nullable=True)          # "python", "markdown", "text", etc.
    current_content = Column(Text, nullable=False, default="")
    version_count   = Column(Integer, default=1)
    is_active       = Column(Boolean, default=True)
    # Soft-archive: hidden from the Library's Documents list/search/Tidy until
    # restored. Distinct from is_active (which tracks "open in a session").
    archived        = Column(Boolean, default=False)
    # Owner of this document. Documents used to derive ownership from their
    # linked chat session, but a session can be deleted (session_id → NULL via
    # SET NULL), orphaning the doc and making it vanish from the owner's
    # Library + search. Owning the row directly is robust against that.
    owner           = Column(String, nullable=True, index=True)
    tidy_verdict    = Column(String, nullable=True)        # "keep", "junk", or None (not yet reviewed)
    # Provenance: if this document was created by opening an email attachment,
    # these point back to the source email so the "Sign and reply" flow can
    # thread a response on the original conversation.
    source_email_uid         = Column(String, nullable=True)
    source_email_folder      = Column(String, nullable=True)
    source_email_account_id  = Column(String, nullable=True)
    source_email_message_id  = Column(String, nullable=True, index=True)

    session  = relationship("Session", backref=backref("documents", cascade="save-update, merge"))
    versions = relationship("DocumentVersion", back_populates="document",
                           cascade="all, delete-orphan", order_by="DocumentVersion.version_number")


class DocumentVersion(Base):
    """Immutable snapshot of a document at a point in time."""
    __tablename__ = "document_versions"

    id             = Column(String, primary_key=True, index=True)
    document_id    = Column(String, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    version_number = Column(Integer, nullable=False)
    content        = Column(Text, nullable=False)
    summary        = Column(String, nullable=True)     # Edit description
    source         = Column(String, default="ai")      # "ai" or "user"
    created_at     = Column(DateTime, default=utcnow_naive)

    document = relationship("Document", back_populates="versions")


class GalleryAlbum(TimestampMixin, Base):
    """A photo album/folder."""
    __tablename__ = "gallery_albums"

    id          = Column(String, primary_key=True, index=True)
    name        = Column(String, nullable=False)
    description = Column(Text, default="")
    cover_id    = Column(String, nullable=True)  # GalleryImage.id for cover photo
    owner       = Column(String, nullable=True, index=True)

    images = relationship("GalleryImage", back_populates="album")


class GalleryImage(TimestampMixin, Base):
    """Stores metadata for photos and AI-generated images."""
    __tablename__ = "gallery_images"

    id         = Column(String, primary_key=True, index=True)
    filename   = Column(String, nullable=False, unique=True)
    prompt     = Column(Text, nullable=False, default="")
    caption    = Column(Text, nullable=True, default="")
    model      = Column(String, nullable=True)
    size       = Column(String, nullable=True)
    quality    = Column(String, nullable=True)
    tags       = Column(String, nullable=True, default="")
    ai_tags    = Column(Text, nullable=True, default="")       # AI-generated tags (comma-separated)
    session_id = Column(String, ForeignKey("sessions.id", ondelete="SET NULL"), nullable=True, index=True)
    album_id   = Column(String, ForeignKey("gallery_albums.id", ondelete="SET NULL"), nullable=True, index=True)
    owner      = Column(String, nullable=True, index=True)
    is_active  = Column(Boolean, default=True)
    favorite   = Column(Boolean, default=False)

    # File integrity
    file_hash  = Column(String(64), nullable=True, index=True)  # SHA-256

    # EXIF / photo metadata
    taken_at       = Column(DateTime, nullable=True, index=True)  # EXIF DateTimeOriginal
    camera_make    = Column(String, nullable=True)
    camera_model   = Column(String, nullable=True)
    gps_lat        = Column(String, nullable=True)  # stored as string for precision
    gps_lng        = Column(String, nullable=True)
    width          = Column(Integer, nullable=True)
    height         = Column(Integer, nullable=True)
    file_size      = Column(Integer, nullable=True)  # bytes

    session = relationship("Session", backref=backref("gallery_images"))
    album   = relationship("GalleryAlbum", back_populates="images")

    __table_args__ = (
        Index('ix_gallery_images_tags', 'tags'),
        Index('ix_gallery_images_model', 'model'),
        Index('ix_gallery_images_active', 'is_active', 'created_at'),
    )


class EmailAccount(TimestampMixin, Base):
    """A configured IMAP/SMTP account. Supports multiple accounts per user —
    exactly one row per owner has is_default=True.

    Security note: imap_password / smtp_password are stored Fernet-encrypted
    via src/secret_storage.py. The key lives at data/.app_key (mode 0o600,
    gitignored). Anyone with read access to that file can decrypt every
    row, so the threat model is "stolen SQLite backup" rather than
    "process compromise". On first start any legacy plaintext rows are
    migrated automatically (see _migrate_encrypt_email_passwords).
    """
    __tablename__ = "email_accounts"

    id             = Column(String, primary_key=True, index=True)
    owner          = Column(String, nullable=True, index=True)
    name           = Column(String, nullable=False)  # Display name: "Work", "Personal", etc.
    is_default     = Column(Boolean, default=False, nullable=False)
    enabled        = Column(Boolean, default=True, nullable=False)

    # IMAP (receiving)
    imap_host      = Column(String, default="")
    imap_port      = Column(Integer, default=993)
    imap_user      = Column(String, default="")
    imap_password  = Column(String, default="")
    imap_starttls  = Column(Boolean, default=True)

    # SMTP (sending)
    smtp_host      = Column(String, default="")
    smtp_port      = Column(Integer, default=465)
    smtp_security  = Column(String, default="ssl")  # ssl | starttls | none
    smtp_user      = Column(String, default="")
    smtp_password  = Column(String, default="")

    from_address   = Column(String, default="")
    display_name   = Column(String, nullable=True)   # "Hriday Ranka" — used in From: header

    # OAuth2 (Google / Google Workspace). Tokens stored encrypted via secret_storage.
    oauth_provider      = Column(String, nullable=True)   # "google" or None
    oauth_access_token  = Column(String, nullable=True)   # encrypted
    oauth_refresh_token = Column(String, nullable=True)   # encrypted
    oauth_token_expiry  = Column(String, nullable=True)   # unix timestamp string

    __table_args__ = (
        Index('ix_email_accounts_owner_default', 'owner', 'is_default'),
    )


class ModelEndpoint(TimestampMixin, Base):
    """Admin-configured model endpoints. Models are auto-discovered via /v1/models."""
    __tablename__ = "model_endpoints"

    id = Column(String, primary_key=True, index=True)
    name = Column(String, nullable=False)          # Display label, e.g. "Local vLLM", "OpenRouter"
    base_url = Column(String, nullable=False)      # Base URL, e.g. "http://localhost:8002/v1"
    api_key = Column(EncryptedText, nullable=True)  # Optional provider API key, encrypted at rest
    is_enabled = Column(Boolean, default=True)
    hidden_models = Column(Text, nullable=True)    # JSON list of model IDs that failed probing
    cached_models = Column(Text, nullable=True)    # JSON list of last-known model IDs (avoids probe on list)
    pinned_models = Column(Text, nullable=True)    # JSON list of admin-pinned model IDs (manual, may not appear in /v1/models)
    model_type = Column(String, nullable=True, default="llm")  # "llm" or "image"
    # auto = classify by URL; local = self-hosted server; api/proxy = external
    # OpenAI-compatible API even when reachable through a private/tailnet IP.
    endpoint_kind = Column(String, nullable=True, default="auto")
    # auto = background refresh with TTL/backoff; manual/disabled = cached-first
    # only unless an explicit endpoint probe is requested.
    model_refresh_mode = Column(String, nullable=True, default="auto")
    model_refresh_interval = Column(Integer, nullable=True, default=None)
    model_refresh_timeout = Column(Integer, nullable=True, default=None)
    # Whether models on this endpoint accept OpenAI-style function
    # schemas + emit `tool_calls`. Auto-detected at Cookbook auto-
    # register time from `--enable-auto-tool-choice` in the serve cmd;
    # can be toggled per-endpoint in the UI. NULL = unknown, falls
    # back to the model-name keyword heuristic in agent_loop.py.
    supports_tools = Column(Boolean, nullable=True, default=None)
    # Per-user ownership. NULL = legacy/shared (visible to every user) — this
    # is the historical default. When non-null, the model picker only shows
    # the endpoint to that user (admins always see everything).
    owner = Column(String, nullable=True, index=True)
    # Optional OAuth/session-backed credential row. Used by subscription-backed
    # providers that need refresh tokens instead of a static API key.
    provider_auth_id = Column(String, nullable=True, index=True)


class ProviderAuthSession(TimestampMixin, Base):
    """Encrypted OAuth/session credentials for refresh-aware model providers."""
    __tablename__ = "provider_auth_sessions"

    id = Column(String, primary_key=True, index=True)
    provider = Column(String, nullable=False, index=True)
    owner = Column(String, nullable=True, index=True)
    label = Column(String, nullable=True)
    base_url = Column(String, nullable=False)
    access_token = Column(EncryptedText, nullable=True)
    refresh_token = Column(EncryptedText, nullable=True)
    last_refresh = Column(DateTime, nullable=True)
    auth_mode = Column(String, nullable=True)

class McpServer(TimestampMixin, Base):
    """Admin-configured MCP (Model Context Protocol) tool servers."""
    __tablename__ = "mcp_servers"

    id = Column(String, primary_key=True, index=True)
    name = Column(String, nullable=False)
    transport = Column(String, nullable=False, default="stdio")  # "stdio" or "sse"
    command = Column(String, nullable=True)      # For stdio: executable path
    args = Column(Text, nullable=True)           # JSON array of command args
    env = Column(Text, nullable=True)            # JSON object of env vars
    url = Column(String, nullable=True)          # For SSE: server URL
    is_enabled = Column(Boolean, default=True)
    oauth_config = Column(Text, nullable=True)   # JSON: provider, keys_file, token_file, scopes
    disabled_tools = Column(Text, nullable=True)  # JSON array of tool names to hide from LLM
    oauth_tokens = Column(EncryptedText, nullable=True)  # JSON {tokens, client_info} for generic MCP OAuth, encrypted at rest


class Comparison(TimestampMixin, Base):
    """Stores A/B model comparison results."""
    __tablename__ = "comparisons"

    id = Column(String, primary_key=True, index=True)
    session_id = Column(String, nullable=True)     # Parent session context (optional)
    owner = Column(String, nullable=True, index=True)  # username
    prompt = Column(Text, nullable=False)
    model_a = Column(String, nullable=False)
    model_b = Column(String, nullable=False)
    endpoint_a = Column(String, nullable=False)
    endpoint_b = Column(String, nullable=False)
    response_a = Column(Text, nullable=True)
    response_b = Column(Text, nullable=True)
    metrics_a = Column(Text, nullable=True)         # JSON string
    metrics_b = Column(Text, nullable=True)         # JSON string
    winner = Column(String, nullable=True)           # "a", "b", "tie", or null
    is_blind = Column(Boolean, default=True)
    blind_mapping = Column(Text, nullable=True)      # JSON: {"left": "a"/"b", "right": "a"/"b"}
    voted_at = Column(DateTime, nullable=True)

    __table_args__ = (
        Index('ix_comparisons_voted_at', 'voted_at'),
    )


class Signature(TimestampMixin, Base):
    """User-saved visual signatures (image stamps).

    Reusable across PDF form filling, email composition, and document editing.
    `data_png` is a base64-encoded PNG (no `data:` prefix). The SVG vector
    column is reserved for future smooth vector storage. Both are stored
    Fernet-encrypted at rest (see EncryptedText / src.secret_storage); a
    handwritten signature is sensitive, so it must never sit plaintext in the
    DB file. Existing rows are migrated automatically on startup.
    """
    __tablename__ = "signatures"

    id = Column(String, primary_key=True, index=True)
    owner = Column(String, nullable=True, index=True)
    name = Column(String, nullable=False, default="Signature")
    data_png = Column(EncryptedText, nullable=False)   # base64 PNG, encrypted at rest
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    svg = Column(EncryptedText, nullable=True)         # vector signature, encrypted at rest


class ApiToken(TimestampMixin, Base):
    """API tokens for external integrations (n8n, Make, etc.)."""
    __tablename__ = "api_tokens"

    id = Column(String, primary_key=True, index=True)
    owner = Column(String, nullable=True, index=True)
    name = Column(String, nullable=False)
    token_hash = Column(String, nullable=False)
    token_prefix = Column(String, nullable=False)  # first 8 chars for display
    scopes = Column(String, nullable=False, default="chat")
    is_active = Column(Boolean, default=True)
    last_used_at = Column(DateTime, nullable=True)


class Webhook(TimestampMixin, Base):
    """Outgoing webhooks fired on events."""
    __tablename__ = "webhooks"

    id = Column(String, primary_key=True, index=True)
    name = Column(String, nullable=False)
    url = Column(String, nullable=False)
    secret = Column(String, nullable=True)  # HMAC-SHA256 signing secret
    events = Column(String, nullable=False)  # comma-separated event types
    is_active = Column(Boolean, default=True)
    last_triggered_at = Column(DateTime, nullable=True)
    last_status_code = Column(Integer, nullable=True)
    last_error = Column(String, nullable=True)


class UserTool(TimestampMixin, Base):
    """User-created sandboxed mini-apps/tools."""
    __tablename__ = "user_tools"

    id            = Column(String, primary_key=True, index=True)
    name          = Column(String, nullable=False)
    description   = Column(Text, nullable=True)
    icon          = Column(String, nullable=True, default="")
    html_content  = Column(Text, nullable=False)
    scope         = Column(String, nullable=False, default="global")  # "global" or session_id
    session_id    = Column(String, ForeignKey("sessions.id", ondelete="SET NULL"), nullable=True)
    owner         = Column(String, nullable=True, index=True)      # username
    is_pinned     = Column(Boolean, default=False)
    is_active     = Column(Boolean, default=True)
    version       = Column(Integer, default=1)
    author        = Column(String, nullable=True, default="ai")

    session = relationship("Session", backref=backref("user_tools", cascade="all, delete-orphan"))

    __table_args__ = (
        Index('ix_user_tools_scope', 'scope'),
        Index('ix_user_tools_active', 'is_active'),
    )


class UserToolData(Base):
    """Key-value storage for user tool persistent data."""
    __tablename__ = "user_tool_data"

    id         = Column(Integer, primary_key=True, autoincrement=True)
    tool_id    = Column(String, ForeignKey("user_tools.id", ondelete="CASCADE"), nullable=False)
    key        = Column(String, nullable=False)
    value      = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow_naive)
    updated_at = Column(DateTime, default=utcnow_naive, onupdate=utcnow_naive)

    tool = relationship("UserTool", backref=backref("data_entries", cascade="all, delete-orphan"))

    __table_args__ = (
        Index('ix_user_tool_data_tool_key', 'tool_id', 'key', unique=True),
    )


class CrewMember(TimestampMixin, Base):
    """A custom AI persona ('crew member') with its own personality, model, tools, and memory scope."""
    __tablename__ = "crew_members"

    id            = Column(String, primary_key=True, index=True)
    owner         = Column(String, nullable=True, index=True)
    name          = Column(String, nullable=False)
    avatar        = Column(String, nullable=True)
    user_name     = Column(String, nullable=True)          # what they call the user
    personality   = Column(Text, nullable=True)             # system prompt
    model         = Column(String, nullable=True)
    endpoint_url  = Column(String, nullable=True)
    greeting      = Column(Text, nullable=True)
    enabled_tools = Column(Text, nullable=True)             # JSON array or "all"
    session_id    = Column(String, ForeignKey("sessions.id", ondelete="SET NULL"), nullable=True)
    is_active     = Column(Boolean, default=True)
    sort_order    = Column(Integer, default=0)
    is_default_assistant = Column(Boolean, default=False)   # singleton per-owner "personal assistant"
    timezone      = Column(String, nullable=True)           # IANA tz name (e.g. "America/New_York") for scheduled check-ins

    session = relationship("Session", foreign_keys=[session_id],
                           backref=backref("crew_member", uselist=False))


class ScheduledTask(TimestampMixin, Base):
    """A recurring or one-off task — LLM-powered or direct action, time or event triggered."""
    __tablename__ = "scheduled_tasks"

    id             = Column(String, primary_key=True, index=True)
    owner          = Column(String, nullable=True, index=True)
    name           = Column(String, nullable=False, default="Untitled Task")
    prompt         = Column(Text, nullable=True)              # LLM prompt (for task_type="llm")
    task_type      = Column(String, default="llm")            # "llm" | "action"
    action         = Column(String, nullable=True)            # builtin action name (for task_type="action")
    schedule       = Column(String, nullable=True)            # "once", "daily", "weekly", "monthly"
    scheduled_time = Column(String, nullable=True)            # "HH:MM" (24h, stored UTC)
    scheduled_day  = Column(Integer, nullable=True)           # day-of-week 0=Mon for weekly, day-of-month for monthly
    scheduled_date = Column(DateTime, nullable=True)          # exact datetime for "once"
    trigger_type   = Column(String, default="schedule")       # "schedule" | "event"
    trigger_event  = Column(String, nullable=True)            # e.g. "session_created", "message_sent"
    trigger_count  = Column(Integer, nullable=True)           # fire every N events
    trigger_counter = Column(Integer, default=0)              # current count toward trigger_count
    next_run       = Column(DateTime, nullable=True, index=True)
    last_run       = Column(DateTime, nullable=True)
    status         = Column(String, default="active")         # "active", "paused", "completed"
    output_target  = Column(String, default="session")        # "session" (extensible later)
    session_id     = Column(String, ForeignKey("sessions.id", ondelete="SET NULL"), nullable=True)
    model          = Column(String, nullable=True)
    endpoint_url   = Column(String, nullable=True)
    run_count      = Column(Integer, default=0)

    cron_expression = Column(String, nullable=True)           # cron string e.g. "*/5 * * * *"
    then_task_id   = Column(String, ForeignKey("scheduled_tasks.id", ondelete="SET NULL"), nullable=True)
    webhook_token  = Column(String, nullable=True, unique=True)
    crew_member_id = Column(String, nullable=True)     # optional link to crew_members.id
    # character_id historically referenced an agent_characters table that was
    # never actually created. Keep the column for schema compatibility but
    # drop the ForeignKey so SQLAlchemy table sort doesn't fail on flush.
    character_id   = Column(String, nullable=True)
    max_steps      = Column(Integer, nullable=True)       # max agent loop iterations (null=unlimited)
    email_results  = Column(Boolean, default=True)        # email results to character.email_to
    notifications_enabled = Column(Boolean, default=True) # per-task on/off for completion notifications

    session = relationship("Session", backref=backref("scheduled_tasks", cascade="save-update, merge"))
    then_task = relationship("ScheduledTask", remote_side=[id], foreign_keys=[then_task_id])

    __table_args__ = (
        Index('ix_scheduled_tasks_due', 'status', 'next_run'),
        Index('ix_scheduled_tasks_event', 'trigger_type', 'trigger_event', 'status'),
    )


class EditorDraft(TimestampMixin, Base):
    """Persisted in-progress gallery-editor session — layered project state
    that the user can close and reopen later. Stores the full layer payload
    as JSON (with base64-encoded PNG dataURLs per layer) plus a small
    thumbnail for the landing-screen list.
    """
    __tablename__ = "editor_drafts"

    id              = Column(String, primary_key=True, index=True)
    owner           = Column(String, nullable=True, index=True)
    name            = Column(String, nullable=False, default="Untitled")
    # If the draft was opened FROM a gallery photo, point back at it so we
    # can show "Resuming edit of <photo>" and so reopening that photo picks
    # up the same draft rather than starting fresh.
    source_image_id = Column(String, nullable=True, index=True)
    width           = Column(Integer, nullable=True)
    height          = Column(Integer, nullable=True)
    # Full draft body — layer pixels (base64 PNG dataURLs), offsets,
    # opacities, visibility, active id, next id, etc. Kept as TEXT/JSON so
    # we don't have to re-shape the model every time the editor adds a
    # new piece of state.
    payload         = Column(Text, nullable=False, default="")
    # Tiny preview (data URL, ~128px wide) for the landing list. Stored
    # inline so the list endpoint can return everything in one shot.
    thumbnail       = Column(Text, nullable=True)
    is_active       = Column(Boolean, default=True)

    __table_args__ = (
        Index('ix_editor_drafts_owner_updated', 'owner', 'is_active', 'updated_at'),
    )


class TaskRun(Base):
    """Record of a single execution of a ScheduledTask."""
    __tablename__ = "task_runs"

    id          = Column(String, primary_key=True, index=True)
    task_id     = Column(String, ForeignKey("scheduled_tasks.id", ondelete="CASCADE"), nullable=False)
    started_at  = Column(DateTime, nullable=False, default=utcnow_naive)
    finished_at = Column(DateTime, nullable=True)
    status      = Column(String, default="running")  # "running", "success", "error"
    result      = Column(Text, nullable=True)
    error       = Column(Text, nullable=True)
    tokens_used = Column(Integer, nullable=True)
    steps       = Column(Text, nullable=True)             # JSON log of agent tool calls
    model       = Column(String, nullable=True)           # model that actually ran (resolved at execution)

    task = relationship("ScheduledTask", backref=backref("runs", cascade="all, delete-orphan",
                        order_by="TaskRun.started_at.desc()"))

    __table_args__ = (
        Index('ix_task_runs_task', 'task_id', 'started_at'),
    )


PARK_LEASE_SLOT_PREDICATE = "status IN ('active', 'preparing')"
ESTATE_EXECUTION_UNRESOLVED_PREDICATE = "worktree_resolution = 'unresolved'"


class ParkLease(TimestampMixin, Base):
    """Parking lease for estate repo access (canonical plan §8 / P3).

    The `ix_park_leases_active_repo_unique` partial unique index is the
    actual single-writer guarantee: SQLite rejects a second row with
    status='active' for the same repo_id at the constraint level, so two
    concurrent `agent park` calls for the same repo can't both succeed even
    under a race — the loser gets an IntegrityError, not a silently
    overwritten lease. host_id is recorded but is NOT part of the unique
    scope: a repo may only be parked on one host at a time, not one lease
    per host.

    `heartbeat_at` is renewed by `agent heartbeat <repo_id>` while work is
    in progress; `park_lease_is_stale()` is the one shared rule for when a
    lease has gone stale (holder crashed/killed without releasing) rather
    than each caller inventing its own threshold.
    """
    __tablename__ = "park_leases"

    id                  = Column(String, primary_key=True, index=True)
    repo_id             = Column(String, nullable=False, index=True)   # config/repositories.yaml id
    host_id             = Column(String, nullable=False, index=True)   # config/estate.yaml id
    worktree_path       = Column(String, nullable=False)
    branch              = Column(String, nullable=True)
    session_id          = Column(String, nullable=True)
    allowed_write_scope = Column(String, nullable=True, default="repo")
    # active | preparing | released. `preparing` (multihost Stage 6, S6.7)
    # is a reservation taken before any worktree mutation: it blocks
    # competing parks/routing but is never write authority, and while it
    # is `preparing`, `worktree_path` is the documented "not yet bound"
    # empty string.
    status              = Column(String, nullable=False, default="active")
    heartbeat_at        = Column(DateTime, nullable=False, default=utcnow_naive)
    released_at         = Column(DateTime, nullable=True)

    __table_args__ = (
        Index('ix_park_leases_repo_host_status', 'repo_id', 'host_id', 'status'),
        # S6.5/S6.7: a `preparing` reservation occupies the same single
        # slot as an active lease. Both dialect predicates are declared --
        # with only `sqlite_where`, PostgreSQL silently builds a *full*
        # unique index (plan §6.0 live evidence).
        Index('ix_park_leases_active_repo_unique', 'repo_id', unique=True,
              sqlite_where=text(PARK_LEASE_SLOT_PREDICATE),
              postgresql_where=text(PARK_LEASE_SLOT_PREDICATE)),
    )


# A lease whose holder stopped renewing `heartbeat_at` (crashed, killed,
# network dropped) must not block the repo forever — this is the one
# place staleness is defined so `scripts/agent` (park/release/heartbeat)
# and `src/estate_router.py` (routing's conflicting-lease check) apply the
# identical rule instead of drifting into two lease authorities.
PARK_LEASE_STALE_SECONDS = 1800  # 30 min without a heartbeat renewal


def park_lease_is_stale(lease: "ParkLease", *, now: Optional[datetime] = None) -> bool:
    now = now or utcnow_naive()
    return (now - lease.heartbeat_at).total_seconds() > PARK_LEASE_STALE_SECONDS


class SourceEvent(TimestampMixin, Base):
    """Provenance record for Aoteru memory (canonical plan §6.2 / P4).

    NOT a new memory-authority table — `src/misumi_memory.py`'s JSONL
    capsule/open-loop/handoff store remains the actual memory (see P0/P4
    correction in docs/aoteru-estate-p0-evidence.md; that file already
    existed and was wrongly reported missing). This table only answers
    "where did this memory fact come from" — a capsule optionally carries
    `source_event_id` linking back here. `content_hash` lets an ingest
    adapter (Claude Code sessions, ChatGPT export, etc. — plan §6.6) dedupe
    without re-importing the same event twice.
    """
    __tablename__ = "source_events"

    id            = Column(String, primary_key=True, index=True)
    source        = Column(String, nullable=False, index=True)   # e.g. "chat", "claude-code-session", "import",
                                                                    # or a future external adapter: "instagram", "whatsapp"
    external_id   = Column(String, nullable=True, index=True)    # stable id in the originating system, if any
    content_hash  = Column(String, nullable=True, index=True)    # sha256 of normalized content, for incremental/idempotent ingest
    domain        = Column(String, nullable=False, default="neutral")  # misumi | obsidian-phd | neutral | ...
    sensitivity   = Column(String, nullable=False, default="normal")
    payload       = Column(Text, nullable=True)  # small pointer/excerpt, not the full source content

    # --- External-ingest adapter contract fields (P1) ---
    # Added for src/source_events.py's record_source_event(): a small, generic
    # contract future importers (Instagram, WhatsApp, ...) call. Never store
    # raw exported media/private message text/secrets here — only a stable
    # reference + sha256 checksum, same philosophy as src/attachment_refs.py.
    payload_ref      = Column(Text, nullable=True)     # small pointer/metadata only (e.g. JSON), never raw payload bytes
    received_at      = Column(DateTime, nullable=True)  # when the adapter received/observed the event upstream
    status           = Column(String, nullable=False, default="received")  # received | revised
    # Revision trail: when the same (source, external_id) reappears with a
    # different content_hash, the prior hash is recorded here (not silently
    # dropped and not silently overwritten with no trace) and revision_count
    # is bumped. content_hash always holds the latest value.
    prior_content_hash = Column(String, nullable=True)
    revision_count     = Column(Integer, nullable=False, default=0)

    __table_args__ = (
        Index('ix_source_events_source_external', 'source', 'external_id'),
        # Idempotency guard for external-ingest adapters: at most one row per
        # (source, external_id) among rows that actually carry an external_id.
        # Partial (sqlite_where) so legacy/internal source_events rows with no
        # external_id (e.g. "chat") are unaffected — same pattern as
        # ParkLease.ix_park_leases_active_repo_unique above.
        Index('ix_source_events_source_external_unique', 'source', 'external_id',
              unique=True, sqlite_where=text("external_id IS NOT NULL")),
    )


class MemoryRelation(TimestampMixin, Base):
    """Typed link between two memory-adjacent things (canonical plan §6.2 /
    P4's `relation` table). Subject/object are (type, id) pairs rather than
    foreign keys, since they may point at JSONL capsule/open_loop/handoff
    ids (not SQL rows) as well as `source_events` rows — this table indexes
    across both stores rather than becoming a second authority for either.
    """
    __tablename__ = "memory_relations"

    id           = Column(String, primary_key=True, index=True)
    subject_type = Column(String, nullable=False)  # capsule | open_loop | handoff | source_event
    subject_id   = Column(String, nullable=False, index=True)
    predicate    = Column(String, nullable=False)  # e.g. derived_from, supersedes, relates_to
    object_type  = Column(String, nullable=False)
    object_id    = Column(String, nullable=False, index=True)

    __table_args__ = (
        Index('ix_memory_relations_subject', 'subject_type', 'subject_id'),
        Index('ix_memory_relations_object', 'object_type', 'object_id'),
    )


class LogicalSession(TimestampMixin, Base):
    """Logical Claude/Codex/local-agent session mapping (execution
    contract's "Laptop Claude routing skill" binding rule; P5, lab-first).

    Lets the laptop-side routing skill resume the correct native remote
    session instead of starting a fresh one each dispatch. Distinct from
    `ParkLease`: a session can exist read-only, before or without ever
    acquiring a mutation lease — `lease_id` is recorded when one was
    acquired, not required to create the session row.

    `status="active"` is written only once a native process actually
    starts; a dispatch that fails before launching (no binary, launch not
    implemented) is written as `status="failed"` directly, and
    `scripts/agent`'s `_reconcile_stale_sessions()` sweeps any row still
    `active` with no `claude_session_id` past a bounded staleness window
    to `failed` — a launch that started but whose wrapper process died
    must not read as permanently active.
    """
    __tablename__ = "logical_sessions"

    id                 = Column(String, primary_key=True, index=True)
    host_id            = Column(String, nullable=False, index=True)
    repo_id            = Column(String, nullable=True, index=True)
    worktree_path      = Column(String, nullable=True)
    claude_session_id  = Column(String, nullable=True)
    lease_id           = Column(String, nullable=True)
    engine             = Column(String, nullable=False, default="claude")  # claude | codex | local
    status             = Column(String, nullable=False, default="active")  # active | closed | failed
    last_result        = Column(Text, nullable=True)  # compact JSON summary, never the full transcript

    __table_args__ = (
        Index('ix_logical_sessions_host_repo_status', 'host_id', 'repo_id', 'status'),
    )


class RoutingDecision(TimestampMixin, Base):
    """Per-task routing telemetry (docs/aoteru-model-host-routing-contract.md
    "Continuous improvement contract", Phase B). One row per routed task —
    not a second job/queue system alongside `ScheduledTask`/`TaskRun`
    (routes/task_routes.py), which is cron/event automation, a different
    concern from ad-hoc model+host routing decisions.

    This is deliberately a plain outcome log, not yet the full
    replay/shadow evaluator the contract describes — that needs enough
    accumulated rows to be meaningful, which doesn't exist on day one.
    """
    __tablename__ = "routing_decisions"

    id                    = Column(String, primary_key=True, index=True)
    task_class            = Column(String, nullable=False, index=True)
    complexity            = Column(String, nullable=True)  # trivial | routine | hard | frontier
    consequence           = Column(String, nullable=True)  # low | medium | high
    host_id               = Column(String, nullable=False, index=True)
    executor              = Column(String, nullable=False)  # deterministic | local | codex | claude
    model_alias           = Column(String, nullable=True)
    concrete_model        = Column(String, nullable=True)
    context_tokens        = Column(Integer, nullable=True)
    paid_tokens           = Column(Integer, nullable=True)
    latency_ms            = Column(Integer, nullable=True)
    deterministic_gate    = Column(String, nullable=True)  # pass | fail | n/a
    retries               = Column(Integer, nullable=False, default=0)
    escalated             = Column(Boolean, nullable=False, default=False)
    escalation_reason     = Column(String, nullable=True)
    verification_outcome  = Column(String, nullable=True)
    nondelegation_reason  = Column(String, nullable=True)
    recommended_route     = Column(String, nullable=True)
    actual_route          = Column(String, nullable=True)
    executed_host_id      = Column(String, nullable=True, index=True)  # attested host that actually ran the work; null if nothing executed
    status                = Column(String, nullable=False)  # complete | blocked | failed | needs_escalation

    __table_args__ = (
        Index('ix_routing_decisions_class_host', 'task_class', 'host_id'),
    )


class EstateExecution(TimestampMixin, Base):
    """Durable record of one implementation-mode (write) Codex execution,
    decoupled from the HTTP request lifetime that submitted it (P12.4:
    "the >45s /api/estate/run problem must be solved structurally, not
    by increasing an HTTP timeout"). One row per `execute_codex_write`
    invocation dispatched through `run_task`'s implementation-mode lane.

    Deliberately its own table rather than reusing an existing one:
    `RoutingDecision` is explicitly "not a second job/queue system"
    per its own docstring above and predates any execution having a
    lifecycle at all; `LogicalSession` is native Claude/Codex/local
    *session* identity for the laptop routing skill to resume, not
    per-invocation execution state, and can exist without ever
    acquiring a lease; `ScheduledTask`/`TaskRun` are cron/event
    automation, tightly coupled to a recurring task definition an
    ad-hoc estate execution has no relationship to. This is the one
    authoritative lifecycle for an ad-hoc write execution's own
    accepted -> running -> terminal progression, its worker/process-
    group provenance, and its finalisation outcome — so a future
    incident can answer "what wrote this checkout?" from these rows
    instead of shell history, mtimes and /proc (see recovery/
    odysseus-live-dirty-20260901-162516 for what that reconstruction
    looked like without this table).

    `decision_id` links back to the `RoutingDecision` row `run_task()`
    already records for the same request — that row keeps recording
    the routing outcome; this one records the execution outcome. The
    two are updated independently since a decision is recorded at
    dispatch time but an execution may still be running.
    """
    __tablename__ = "estate_executions"

    id                = Column(String, primary_key=True, index=True)  # execution_id
    # Deliberately not a ForeignKey: decision recording and execution
    # creation are not atomically coupled (a test or edge-case caller
    # may supply a decision_id with no corresponding RoutingDecision
    # row), and this execution's own correctness must not depend on
    # that row existing.
    decision_id       = Column(String, nullable=True, index=True)
    objective         = Column(Text, nullable=False)
    executor          = Column(String, nullable=False)   # e.g. "codex-write"
    provider          = Column(String, nullable=False)   # e.g. "codex"
    host_id           = Column(String, nullable=False, index=True)
    repo_id           = Column(String, nullable=False, index=True)
    lease_id          = Column(String, nullable=True)
    worktree_path     = Column(String, nullable=True)
    branch            = Column(String, nullable=True)
    worker_pid        = Column(Integer, nullable=True)
    process_group_id  = Column(Integer, nullable=True)
    # Process/outcome only: accepted | running | succeeded | failed |
    # timed_out | interrupted | lost.
    #   interrupted -- the worker WAS reached and positively reported the
    #                  runner tree quiescent (dead) while the row was
    #                  accepted/running: an observed outcome.
    #   lost        -- the outcome cannot currently be determined (worker
    #                  unreachable / unobserved past the bounded window).
    #                  Never a synonym for "the process is dead".
    # Worktree reuse is decided by `worktree_resolution`, never by this.
    lifecycle_state   = Column(String, nullable=False, default="accepted", index=True)
    submitted_at      = Column(DateTime, nullable=False, default=utcnow_naive)
    started_at        = Column(DateTime, nullable=True)
    finished_at       = Column(DateTime, nullable=True)
    exit_status       = Column(String, nullable=True)
    result_json       = Column(Text, nullable=True)
    error             = Column(Text, nullable=True)
    finalization_json = Column(Text, nullable=True)
    # Multihost Stage 6 (docs/aoteru-multihost-execution-implementation-plan.md
    # §6.0). A NULL `worker_handle_json` bypasses worker observation. A
    # Stage-6 row carries a non-null dispatch placeholder from creation,
    # then the worker's canonical run.json handle once confirmed.
    worker_handle_json      = Column(Text, nullable=True)
    worker_attestation_json = Column(Text, nullable=True)
    advisory_ownership_json = Column(Text, nullable=True)
    last_observed_at        = Column(DateTime, nullable=True)
    # Set at write admission or at the owned advisory's start. Recovery
    # reads the durable deadline after a control-plane restart.
    execution_deadline_at   = Column(DateTime, nullable=True)
    # unresolved | not_started | finalized | recovered | legacy_closed
    # (S6.1) -- the only field admission/release/reclaim read to decide
    # whether a lease's worktree is reusable.
    worktree_resolution     = Column(String, nullable=False, default="unresolved",
                                     server_default="unresolved", index=True)
    admission_head_sha      = Column(String, nullable=True)   # S6.10 history bound
    spool_released_at       = Column(DateTime, nullable=True)  # S6.8 release ack

    __table_args__ = (
        Index('ix_estate_executions_host_state', 'host_id', 'lifecycle_state'),
        # Mirrors ParkLease's own ix_park_leases_active_repo_unique
        # pattern: the actual single-writer guarantee for admission
        # control, not just the in-Python check in
        # _in_flight_execution_for_lease, which is a read that cannot
        # be atomic with the later insert on its own. Two truly
        # concurrent callers can both pass that read; only one insert
        # can satisfy this constraint, so the loser gets a real
        # IntegrityError (_ConcurrentExecutionExists) to handle, not a
        # silently-overwritten admission decision.
        #
        # Stage 6 (S6.1): the predicate is worktree resolution, not process
        # state -- at most one *unresolved* execution per lease, whatever
        # its lifecycle_state, so a finished-but-unfinalized writer still
        # holds the slot. Both dialect predicates declared (S6.5).
        Index(
            'ix_estate_executions_active_lease_unique', 'lease_id', unique=True,
            sqlite_where=text(ESTATE_EXECUTION_UNRESOLVED_PREDICATE),
            postgresql_where=text(ESTATE_EXECUTION_UNRESOLVED_PREDICATE),
        ),
    )


class LazyUsageRun(TimestampMixin, Base):
    """Explicit bounded activation. EstateExecution and ParkLease retain task authority.

    Created by init_db/create_all alongside EstateExecution; existing tables
    need no migration. JSON checkpoints contain references and accounting only.
    The partial index serializes even simultaneous first activations.
    """
    __tablename__ = "lazy_usage_runs"

    id = Column(String, primary_key=True)
    state = Column(String, nullable=False, default="requested", index=True)
    created_by = Column(String, nullable=False)
    initializer = Column(String, nullable=False, default="estate-queue-priority-execution@v2")
    repo_scope = Column(JSON, nullable=False, default=lambda: ["odysseus", "misumi", "obsidian-phd"])
    budgets = Column(JSON, nullable=False, default=lambda: {
        "max_seconds": 14400, "max_paid_calls": 12, "max_tool_calls": 150,
        "max_no_delivery_turns": 8, "max_repeat_failures": 3,
    })
    counters = Column(JSON, nullable=False, default=lambda: {
        "paid_calls": 0, "tool_calls": 0, "no_delivery_turns": 0,
        "repeated_failures": 0, "last_failure_signature": None,
    })
    checkpoint = Column(JSON, nullable=False, default=dict)
    terminal_reason = Column(String, nullable=True)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)

    __table_args__ = (
        CheckConstraint("state IN ('requested', 'running', 'paused', 'stop_requested', 'stopping', "
                        "'completed', 'stopped', 'failed', 'budget_exhausted')", name="ck_lazy_usage_state"),
        Index("ix_lazy_usage_one_active", text("(1)"), unique=True,
              sqlite_where=text("state NOT IN ('completed', 'stopped', 'failed', 'budget_exhausted')"),
              postgresql_where=text("state NOT IN ('completed', 'stopped', 'failed', 'budget_exhausted')")),
    )


class LazyUsageChild(TimestampMixin, Base):
    """A slot and its admission context, linked to the existing execution by ID.

    The write lane creates its EstateExecution only after proving lease
    authority, so a reservation can exist before the execution row.
    """
    __tablename__ = "lazy_usage_children"

    execution_id = Column(String, primary_key=True)
    run_id = Column(String, ForeignKey("lazy_usage_runs.id"), nullable=False)
    repo_id = Column(String, nullable=False)
    task_id = Column(String, nullable=False)
    revision = Column(String, nullable=False)
    context = Column(JSON, nullable=False)
    token_reservation = Column(Integer, nullable=False)
    accounted = Column(Boolean, nullable=False, default=False)
    settled_at = Column(DateTime, nullable=True)

    __table_args__ = (
        Index("ix_lazy_usage_child_active", "run_id", "repo_id", "task_id", "revision", unique=True,
              sqlite_where=text("settled_at IS NULL"), postgresql_where=text("settled_at IS NULL")),
    )


class LazyUsageWipPolicy(Base):
    """Owner-wide opt-in and transaction lock for card admissions."""
    __tablename__ = "lazy_usage_wip_policies"

    owner = Column(String, primary_key=True)
    cap = Column(Integer, nullable=False, default=0)
    history_reconciled = Column(Boolean, nullable=False, default=False)

    __table_args__ = (CheckConstraint("cap BETWEEN 0 AND 2", name="ck_lazy_usage_wip_cap"),)


class LazyUsageWorkItem(TimestampMixin, Base):
    """A reservation survives its runs and is independent of worker leases."""
    __tablename__ = "lazy_usage_work_items"

    owner = Column(String, ForeignKey("lazy_usage_wip_policies.owner"), primary_key=True)
    repo_id = Column(String, primary_key=True)
    task_id = Column(String, primary_key=True)
    task_ref = Column(String, nullable=False)
    revision = Column(String, nullable=False)
    state = Column(String, nullable=False, default="active")
    stage = Column(String, nullable=False, default="reserved")
    run_id = Column(String, nullable=True)
    execution_id = Column(String, nullable=True)
    requires_review = Column(Boolean, nullable=False, default=False)
    requires_deployment = Column(Boolean, nullable=False, default=False)
    parking = Column(JSON, nullable=True)
    parking_exceptions = Column(JSON, nullable=False, default=list)

    __table_args__ = (
        CheckConstraint("state IN ('active', 'parked', 'complete')", name="ck_lazy_usage_work_item_state"),
        Index("ix_lazy_usage_work_items_owner_state", "owner", "state"),
    )


class BenchmarkResult(TimestampMixin, Base):
    """Per-model/task-class local benchmark evidence (LM1,
    docs/aoteru-local-model-benchmark-routing.agent-task.md). Extends the
    same SQLite/telemetry authority `RoutingDecision` already lives in
    rather than creating a second model-evaluation store — deliberately
    a different table because a benchmark run compares several concrete
    models against one frozen task deterministically (offline candidate
    screening), while `RoutingDecision` records one live routed
    production decision; conflating the two would make routing telemetry
    (real traffic) indistinguishable from benchmark sweeps (synthetic
    comparison runs).

    One row per (run_id, model, task_id[, context_point]) execution.
    `run_id` groups everything produced by one `scripts/run_local_model_
    benchmark.py` invocation so a screening pass and a later repeat pass
    over the same corpus stay distinguishable without a second table.
    """
    __tablename__ = "benchmark_results"

    id                 = Column(String, primary_key=True, index=True)
    run_id             = Column(String, nullable=False, index=True)
    corpus_id          = Column(String, nullable=False)
    task_id            = Column(String, nullable=False, index=True)
    task_class         = Column(String, nullable=False, index=True)
    source_pointer     = Column(String, nullable=True)
    concrete_model     = Column(String, nullable=False, index=True)
    upstream_repo      = Column(String, nullable=True)
    upstream_revision  = Column(String, nullable=True)
    artifact           = Column(String, nullable=True)
    quantization       = Column(String, nullable=True)
    runtime            = Column(String, nullable=False, default="ollama")
    runtime_version    = Column(String, nullable=True)
    runtime_base_url   = Column(String, nullable=True)
    context_point      = Column(Integer, nullable=True)
    gpu_placement       = Column(String, nullable=True)  # e.g. "100% GPU" | "partial CPU offload" | "unknown"
    peak_vram_mb        = Column(Integer, nullable=True)
    wall_time_ms         = Column(Integer, nullable=True)
    score              = Column(String, nullable=True)  # scorer-specific compact string, e.g. "pass"/"fail"/"3/3"
    schema_valid       = Column(Boolean, nullable=True)
    retries            = Column(Integer, nullable=False, default=0)
    status             = Column(String, nullable=False)  # pass | fail | na | error
    reason             = Column(Text, nullable=True)
    raw_output_pointer = Column(String, nullable=True)  # path to the raw result file, not the transcript itself
    raw_output_sha256  = Column(String, nullable=True)  # SHA-256 of the exact artefact contents, for integrity
                                                          # verification without duplicating the transcript here

    # LM4 (docs/aoteru-lm4-production-canary-adaptive-routing.agent-task.md):
    # minimal additive fields distinguishing a production canary pass (real
    # config/models.yaml alias, executed through the real production route)
    # from an LM1/LM2 offline benchmark sweep (candidate models compared
    # directly, no alias/routing involved). NULL on every pre-LM4 row —
    # NULL `run_kind` reads as "benchmark" by convention rather than
    # backfilling history that was never actually alias-routed.
    model_alias              = Column(String, nullable=True, index=True)  # capability alias exercised, e.g. "code-fast"
    run_kind                 = Column(String, nullable=True)  # "benchmark" | "canary"; NULL == benchmark (pre-LM4)
    routing_decision_id      = Column(String, nullable=True, index=True)  # links to routing_decisions.id for canary rows
    escalated                = Column(Boolean, nullable=True)
    escalation_reason        = Column(String, nullable=True)
    human_correction_observed = Column(Boolean, nullable=True)  # NULL = not yet checked, not "no correction"

    __table_args__ = (
        Index('ix_benchmark_results_run_model_task', 'run_id', 'concrete_model', 'task_id'),
    )


class TranscriptEvent(TimestampMixin, Base):
    """Durable, owner-scoped Misumi transcript event (append-oriented).

    NOT a semantic-memory table and NOT household truth: this is operational
    speech history, kept separate from `src/misumi_memory.py` capsules and from
    the Misumi Git knowledgebase. `(owner, domain, event_id)` is unique so a
    client retry after an ambiguous timeout can never create a second row.
    `owner` is NOT NULL (empty string = the local/no-auth owner) because SQLite
    treats NULLs as distinct inside a unique constraint. Raw audio is never
    stored here. See docs/misumi-durable-transcript-runtime.md.
    """
    __tablename__ = "misumi_transcript_events"

    seq                 = Column(Integer, primary_key=True, autoincrement=True)
    owner               = Column(String, nullable=False, default="")
    domain              = Column(String, nullable=False, default="misumi")
    event_id            = Column(String, nullable=False)   # client-generated idempotency key
    text                = Column(Text, nullable=False)     # verbatim STT text
    text_sha256         = Column(String, nullable=False)   # detects same-id/different-text conflicts
    capture_mode        = Column(String, nullable=False, default="ambient")  # ambient | ptt
    source              = Column(String, nullable=False, default="text-event")
    capture_started_at  = Column(DateTime, nullable=True)  # client capture time, naive UTC
    capture_ended_at    = Column(DateTime, nullable=True)
    persisted_at        = Column(DateTime, nullable=False, default=utcnow_naive)
    stt_provider        = Column(String, nullable=True)
    stt_model           = Column(String, nullable=True)
    stt_host            = Column(String, nullable=True)    # physical executor, never a guess
    stt_latency_ms      = Column(Integer, nullable=True)
    persona             = Column(String, nullable=True)    # presentation context only
    wake_result         = Column(Text, nullable=True)      # JSON, attached AFTER persistence
    wake_recorded_at    = Column(DateTime, nullable=True)
    session_id          = Column(String, nullable=True)
    response_request_id = Column(String, nullable=True)
    state               = Column(String, nullable=False, default="persisted")

    __table_args__ = (
        UniqueConstraint("owner", "domain", "event_id", name="uq_misumi_transcript_owner_domain_event"),
        Index("ix_misumi_transcript_owner_domain_seq", "owner", "domain", "seq"),
        Index("ix_misumi_transcript_owner_persisted", "owner", "persisted_at"),
    )


class MisumiRetentionPolicy(TimestampMixin, Base):
    """Per-owner retention policy for the dimensions the server itself enforces.

    Transcript archive defaults OFF (nothing is stored until explicitly enabled)
    and transcript retention defaults to a finite window (1-90 days, default 14).
    `transcript_retention_mode` makes "never expire" an explicit state, not a huge
    day count: 'finite' uses `transcript_retention_days`, 'permanent' keeps every
    accepted transcript row (the stored day count is only what a later switch back
    to 'finite' would use). Raw-audio retention is fixed at "off" in every mode.
    Conversation-history, semantic-promotion and artifact retention are enforced
    per request on /misumi/respond, not here.
    """
    __tablename__ = "misumi_retention_policies"

    owner                     = Column(String, primary_key=True)   # "" = local/no-auth owner
    transcript_archive        = Column(Boolean, nullable=False, default=False)
    transcript_retention_days = Column(Integer, nullable=False, default=14)
    transcript_retention_mode = Column(String, nullable=False, default="finite", server_default="finite")
    raw_audio_retention       = Column(String, nullable=False, default="off")


class Memory(Base):
    """
    SQLAlchemy model for Memory table.
    Represents persistent memory entries with metadata.
    """
    __tablename__ = "memories"
    
    # Primary key
    id = Column(String, primary_key=True, index=True)
    
    # Memory content
    text = Column(Text, nullable=False)
    
    # Categorization
    category = Column(String, default='fact')
    source = Column(String, default='user')

    # Owner (username)
    owner = Column(String, nullable=True, index=True)

    # Reference to session (nullable)
    session_id = Column(String, ForeignKey("sessions.id", ondelete="SET NULL"), nullable=True, index=True)

    # Timestamp as Unix timestamp
    timestamp = Column(Integer, default=lambda: int(utcnow_naive().timestamp()))

    # Relationship to Session
    session = relationship("Session", backref="memories")

    # Indexes - optimized composites
    __table_args__ = (
        Index('ix_memories_lookup', 'category', 'timestamp'),  # Composite for category-based queries
        Index('ix_memories_session', 'session_id', 'timestamp'),  # Composite for session-based queries
    )

def _migrate_add_last_message_at_column():
    """Add last_message_at to sessions + backfill from the latest message
    timestamp per session (fallback to last_accessed / created_at when a
    session has no messages). Idempotent: column-add is guarded, and the
    backfill only touches rows where last_message_at is still NULL so it
    won't clobber live values on later restarts."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(sessions)")
        columns = [row[1] for row in cursor.fetchall()]
        if "last_message_at" not in columns:
            conn.execute("ALTER TABLE sessions ADD COLUMN last_message_at DATETIME")
        # Backfill any NULL rows: newest message timestamp, else last_accessed,
        # else created_at. Only fills NULLs so it's safe on every startup.
        conn.execute(
            """
            UPDATE sessions
               SET last_message_at = COALESCE(
                   (SELECT MAX(timestamp) FROM chat_messages
                     WHERE chat_messages.session_id = sessions.id),
                   last_accessed,
                   created_at
               )
             WHERE last_message_at IS NULL
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS ix_sessions_last_message_at "
            "ON sessions(archived, last_message_at)"
        )
        conn.commit()
        logging.getLogger(__name__).info("Migrated: added + backfilled 'last_message_at' on sessions")
    except Exception as e:
        logging.getLogger(__name__).warning(f"last_message_at migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _migrate_add_document_archived_column():
    """Add `archived` to documents (soft-archive flag). Guarded + idempotent."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(documents)")
        columns = [row[1] for row in cursor.fetchall()]
        if "archived" not in columns:
            conn.execute("ALTER TABLE documents ADD COLUMN archived BOOLEAN DEFAULT 0")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added 'archived' to documents")
    except Exception as e:
        logging.getLogger(__name__).warning(f"documents.archived migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _migrate_add_owner_column():
    """Add owner column to sessions table if it doesn't exist."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(sessions)")
        columns = [row[1] for row in cursor.fetchall()]
        if "owner" not in columns:
            conn.execute("ALTER TABLE sessions ADD COLUMN owner TEXT")
            conn.execute("CREATE INDEX IF NOT EXISTS ix_sessions_owner ON sessions(owner)")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added 'owner' column to sessions")
    except Exception as e:
        logging.getLogger(__name__).warning(f"Migration check failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _migrate_model_endpoints():
    """Recreate model_endpoints table if schema changed (url->base_url)."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(model_endpoints)")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "base_url" not in columns:
            conn.execute("DROP TABLE IF EXISTS model_endpoints")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: dropped old model_endpoints table (schema change)")
    except Exception as e:
        logging.getLogger(__name__).warning(f"model_endpoints migration check failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _migrate_add_hidden_models_column():
    """Add hidden_models column to model_endpoints if it doesn't exist."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(model_endpoints)")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "hidden_models" not in columns:
            conn.execute("ALTER TABLE model_endpoints ADD COLUMN hidden_models TEXT")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added 'hidden_models' column to model_endpoints")
    except Exception as e:
        logging.getLogger(__name__).warning(f"hidden_models migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _migrate_add_model_endpoint_owner_column():
    """Add owner column to model_endpoints if it doesn't exist.

    Without this column, the per-user model picker query
    `(owner == user) | (owner IS NULL)` fails with `OperationalError:
    no such column: model_endpoints.owner`, leaving non-admin users
    with an empty picker even when `allowed_models` is unrestricted.
    Backfills NULL for existing rows (treated as shared by the filter).
    """
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(model_endpoints)")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "owner" not in columns:
            conn.execute("ALTER TABLE model_endpoints ADD COLUMN owner VARCHAR")
            conn.execute("CREATE INDEX IF NOT EXISTS ix_model_endpoints_owner ON model_endpoints(owner)")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added 'owner' column + index to model_endpoints")
    except Exception as e:
        logging.getLogger(__name__).warning(f"model_endpoints.owner migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _migrate_add_provider_auth_id_column():
    """Add provider_auth_id column to model_endpoints if it doesn't exist."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(model_endpoints)")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "provider_auth_id" not in columns:
            conn.execute("ALTER TABLE model_endpoints ADD COLUMN provider_auth_id VARCHAR")
            conn.execute("CREATE INDEX IF NOT EXISTS ix_model_endpoints_provider_auth_id ON model_endpoints(provider_auth_id)")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added 'provider_auth_id' column + index to model_endpoints")
    except Exception as e:
        logging.getLogger(__name__).warning(f"model_endpoints.provider_auth_id migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _migrate_add_model_type_column():
    """Add model_type column to model_endpoints if it doesn't exist."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(model_endpoints)")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "model_type" not in columns:
            conn.execute("ALTER TABLE model_endpoints ADD COLUMN model_type TEXT DEFAULT 'llm'")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added 'model_type' column to model_endpoints")
    except Exception as e:
        logging.getLogger(__name__).warning(f"model_type migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _migrate_add_model_endpoint_refresh_columns():
    """Add endpoint classification / refresh policy columns if missing."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(model_endpoints)")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "endpoint_kind" not in columns:
            conn.execute("ALTER TABLE model_endpoints ADD COLUMN endpoint_kind TEXT DEFAULT 'auto'")
        if columns and "model_refresh_mode" not in columns:
            conn.execute("ALTER TABLE model_endpoints ADD COLUMN model_refresh_mode TEXT DEFAULT 'auto'")
        if columns and "model_refresh_interval" not in columns:
            conn.execute("ALTER TABLE model_endpoints ADD COLUMN model_refresh_interval INTEGER")
        if columns and "model_refresh_timeout" not in columns:
            conn.execute("ALTER TABLE model_endpoints ADD COLUMN model_refresh_timeout INTEGER")
        conn.commit()
    except Exception as e:
        logging.getLogger(__name__).warning(f"model_endpoints refresh-policy migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _migrate_add_benchmark_raw_output_sha256_column():
    """Add raw_output_sha256 to benchmark_results if it doesn't exist (LM1
    audit-repair: pairs with the existing raw_output_pointer so a stored
    artefact's integrity can be verified without duplicating the transcript
    in SQLite, per docs/aoteru-lm1-audit-repair-lm2-design.agent-task.md)."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(benchmark_results)")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "raw_output_sha256" not in columns:
            conn.execute("ALTER TABLE benchmark_results ADD COLUMN raw_output_sha256 TEXT")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added 'raw_output_sha256' column to benchmark_results")
    except Exception as e:
        logging.getLogger(__name__).warning(f"benchmark_results raw_output_sha256 migration failed: {e}")
    finally:
        if conn:
            conn.close()


def _migrate_add_benchmark_canary_columns():
    """Add LM4's minimal canary-evidence columns to benchmark_results if
    they don't exist (docs/aoteru-lm4-production-canary-adaptive-routing.agent-task.md):
    model_alias, run_kind, routing_decision_id, escalated, escalation_reason,
    human_correction_observed. Same additive, non-destructive pattern as
    `_migrate_add_benchmark_raw_output_sha256_column`."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(benchmark_results)")
        columns = [row[1] for row in cursor.fetchall()]
        if not columns:
            return
        additions = [
            ("model_alias", "TEXT"),
            ("run_kind", "TEXT"),
            ("routing_decision_id", "TEXT"),
            ("escalated", "BOOLEAN"),
            ("escalation_reason", "TEXT"),
            ("human_correction_observed", "BOOLEAN"),
        ]
        added = []
        for col, coltype in additions:
            if col not in columns:
                conn.execute(f"ALTER TABLE benchmark_results ADD COLUMN {col} {coltype}")
                added.append(col)
        if added:
            conn.commit()
            logging.getLogger(__name__).info(f"Migrated: added {added} columns to benchmark_results")
    except Exception as e:
        logging.getLogger(__name__).warning(f"benchmark_results canary-columns migration failed: {e}")
    finally:
        if conn:
            conn.close()


def _migrate_add_task_run_model_column():
    """Add model column to task_runs if it doesn't exist (records which model ran)."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(task_runs)")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "model" not in columns:
            conn.execute("ALTER TABLE task_runs ADD COLUMN model TEXT")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added 'model' column to task_runs")
    except Exception as e:
        logging.getLogger(__name__).warning(f"task_runs model migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _migrate_add_supports_tools_column():
    """Add supports_tools column to model_endpoints if it doesn't exist."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(model_endpoints)")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "supports_tools" not in columns:
            conn.execute("ALTER TABLE model_endpoints ADD COLUMN supports_tools BOOLEAN")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added 'supports_tools' column to model_endpoints")
    except Exception as e:
        logging.getLogger(__name__).warning(f"supports_tools migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _migrate_add_cached_models_column():
    """Add cached_models column to model_endpoints if it doesn't exist."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(model_endpoints)")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "cached_models" not in columns:
            conn.execute("ALTER TABLE model_endpoints ADD COLUMN cached_models TEXT")
            conn.commit()
    except Exception as e:
        logging.getLogger(__name__).warning(f"cached_models migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _migrate_add_pinned_models_column():
    """Add pinned_models column to model_endpoints if it doesn't exist."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(model_endpoints)")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "pinned_models" not in columns:
            conn.execute("ALTER TABLE model_endpoints ADD COLUMN pinned_models TEXT")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added 'pinned_models' column to model_endpoints")
    except Exception as e:
        logging.getLogger(__name__).warning(f"pinned_models migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _migrate_add_notes_sort_order():
    """Add sort_order, image_url, repeat columns to notes if they don't exist."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(notes)")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "sort_order" not in columns:
            conn.execute("ALTER TABLE notes ADD COLUMN sort_order INTEGER DEFAULT 0")
        if columns and "image_url" not in columns:
            conn.execute("ALTER TABLE notes ADD COLUMN image_url TEXT")
        if columns and "repeat" not in columns:
            conn.execute("ALTER TABLE notes ADD COLUMN repeat TEXT DEFAULT 'none'")
        if columns and "ai_classification" not in columns:
            conn.execute("ALTER TABLE notes ADD COLUMN ai_classification TEXT")
        if columns and "ai_content_hash" not in columns:
            conn.execute("ALTER TABLE notes ADD COLUMN ai_content_hash TEXT")
        if columns and "agent_session_id" not in columns:
            conn.execute("ALTER TABLE notes ADD COLUMN agent_session_id TEXT")
        conn.commit()
    except Exception as e:
        logging.getLogger(__name__).warning(f"notes migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _migrate_add_mode_column():
    """Add mode column to sessions table if it doesn't exist."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(sessions)")
        columns = [row[1] for row in cursor.fetchall()]
        if "mode" not in columns:
            conn.execute("ALTER TABLE sessions ADD COLUMN mode TEXT")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added 'mode' column to sessions")
    except Exception as e:
        logging.getLogger(__name__).warning(f"Migration check for mode failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _migrate_add_folder_column():
    """Add folder column to sessions table if it doesn't exist."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(sessions)")
        columns = [row[1] for row in cursor.fetchall()]
        if "folder" not in columns:
            conn.execute("ALTER TABLE sessions ADD COLUMN folder TEXT")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added 'folder' column to sessions")
    except Exception as e:
        logging.getLogger(__name__).warning(f"Migration check for folder failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _migrate_add_token_columns():
    """Add cumulative token tracking columns to sessions table."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(sessions)")
        columns = [row[1] for row in cursor.fetchall()]
        if "total_input_tokens" not in columns:
            conn.execute("ALTER TABLE sessions ADD COLUMN total_input_tokens INTEGER DEFAULT 0")
            conn.execute("ALTER TABLE sessions ADD COLUMN total_output_tokens INTEGER DEFAULT 0")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added token tracking columns to sessions")
    except Exception as e:
        logging.getLogger(__name__).warning(f"Migration check for token columns failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _migrate_add_owner_to_table(table_name: str, index_name: str):
    """Generic helper: add owner TEXT column + index to a table if missing."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute(f"PRAGMA table_info({table_name})")
        columns = [row[1] for row in cursor.fetchall()]
        if "owner" not in columns:
            conn.execute(f"ALTER TABLE {table_name} ADD COLUMN owner TEXT")
            conn.execute(f"CREATE INDEX IF NOT EXISTS {index_name} ON {table_name}(owner)")
            conn.commit()
            logging.getLogger(__name__).info(f"Migrated: added 'owner' column to {table_name}")
    except Exception as e:
        logging.getLogger(__name__).warning(f"Migration owner column for {table_name} failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _migrate_add_multiuser_owner_columns():
    """Add owner column to memories, gallery_images, user_tools, comparisons."""
    _migrate_add_owner_to_table("memories", "ix_memories_owner")
    _migrate_add_owner_to_table("gallery_images", "ix_gallery_images_owner")
    _migrate_add_owner_to_table("user_tools", "ix_user_tools_owner")
    _migrate_add_owner_to_table("comparisons", "ix_comparisons_owner")
    _migrate_add_owner_to_table("api_tokens", "ix_api_tokens_owner")
    # documents derived ownership from their session join until this column
    # existed; the legacy-owner sweep (below) backfills it on the next boot.
    _migrate_add_owner_to_table("documents", "ix_documents_owner")


def _migrate_add_gallery_caption_column():
    """Add OCR/vision caption storage for gallery images."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        columns = [row[1] for row in conn.execute("PRAGMA table_info(gallery_images)").fetchall()]
        if columns and "caption" not in columns:
            conn.execute("ALTER TABLE gallery_images ADD COLUMN caption TEXT DEFAULT ''")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added caption column to gallery_images")
    except Exception as e:
        logging.getLogger(__name__).warning(f"Migration gallery caption column failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _migrate_add_api_token_scopes_column():
    """Add API token scopes for existing installs.

    Existing tokens get the current only-supported scope (`chat`) so they keep
    working after the schema migration, but route checks no longer treat tokens
    as an unscoped bearer credential.
    """
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        columns = [row[1] for row in conn.execute("PRAGMA table_info(api_tokens)").fetchall()]
        if columns and "scopes" not in columns:
            conn.execute("ALTER TABLE api_tokens ADD COLUMN scopes TEXT NOT NULL DEFAULT 'chat'")
            conn.execute("UPDATE api_tokens SET scopes = 'chat' WHERE scopes IS NULL OR scopes = ''")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added scopes column to api_tokens")
    except Exception as e:
        logging.getLogger(__name__).warning(f"api_tokens.scopes migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _migrate_assign_legacy_owner():
    """Assign all null-owner data to the first (admin) user.

    Runs at boot AND periodically (sweep_null_owners) so that data created
    while auth is disabled / middleware is bypassed via localhost doesn't
    sit in the DB as world-visible. Previously only swept 5 tables; the
    actual set of owner-bearing tables is much larger.
    """
    import sqlite3
    import json as _json

    # Find admin user from auth.json. The auth schema uses `is_admin: True`,
    # not `role: "admin"` — old code looked for the wrong field and silently
    # fell through to "first user" every time.
    auth_path = os.path.join(os.path.dirname(DATABASE_URL.replace("sqlite:///", "")), "auth.json")
    if not os.path.isabs(auth_path):
        auth_path = AUTH_FILE
    admin_user = None
    try:
        with open(auth_path, "r", encoding="utf-8") as f:
            auth_data = _json.load(f)
        users = auth_data.get("users", {})
        if users:
            for uname, udata in users.items():
                if udata.get("is_admin") is True:
                    admin_user = uname
                    break
            if not admin_user:
                admin_user = next(iter(users))
    except Exception:
        pass

    if not admin_user:
        return

    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return

    logger = logging.getLogger(__name__)
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        # Every table with an `owner` column. New tables added later will be
        # picked up automatically because we only UPDATE when the column
        # exists; the explicit list documents intent.
        tables = [
            "sessions", "memories", "gallery_images", "user_tools",
            "comparisons", "documents", "signatures", "notes",
            "calendars", "calendar_events", "integrations",
            "scheduled_tasks", "task_runs", "crew_members",
            "gallery_albums", "gallery_people", "user_tool_data",
            "api_tokens", "webhooks",
        ]
        for table in tables:
            try:
                cursor = conn.execute(f"PRAGMA table_info({table})")
                columns = [row[1] for row in cursor.fetchall()]
                if "owner" in columns:
                    res = conn.execute(f"UPDATE {table} SET owner = ? WHERE owner IS NULL", (admin_user,))
                    if res.rowcount > 0:
                        logger.info(f"Assigned {res.rowcount} legacy rows in {table} to '{admin_user}'")
            except Exception as e:
                logger.warning(f"Legacy owner assignment for {table} failed: {e}")
        conn.commit()
    except Exception as e:
        logger.warning(f"Legacy owner migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

    # Also migrate memory.json
    mem_path = MEMORY_FILE
    try:
        if os.path.exists(mem_path):
            with open(mem_path, "r", encoding="utf-8") as f:
                memories = _json.load(f)
            changed = False
            for m in memories:
                if not m.get("owner"):
                    m["owner"] = admin_user
                    changed = True
            if changed:
                with open(mem_path, "w", encoding="utf-8") as f:
                    _json.dump(memories, f, ensure_ascii=False, indent=2)
                logger.info(f"Assigned {sum(1 for _ in memories)} legacy memories in memory.json to '{admin_user}'")
    except Exception as e:
        logger.warning(f"memory.json legacy migration failed: {e}")

    # Also migrate user_prefs.json to per-user format
    prefs_path = USER_PREFS_FILE
    try:
        if os.path.exists(prefs_path):
            with open(prefs_path, "r", encoding="utf-8") as f:
                prefs = _json.load(f)
            if "_users" not in prefs and prefs:
                # Flat format → nest under admin user
                new_prefs = {"_users": {admin_user: prefs}}
                with open(prefs_path, "w", encoding="utf-8") as f:
                    _json.dump(new_prefs, f, indent=2)
                logger.info(f"Migrated user_prefs.json to per-user format under '{admin_user}'")
    except Exception as e:
        logger.warning(f"user_prefs.json migration failed: {e}")


def _migrate_backfill_document_owner_from_session():
    """Backfill documents.owner from the owner of the linked chat session.

    Must run AFTER the owner column is added and BEFORE the blanket
    legacy-owner sweep, so session-linked docs get their *true* owner
    while only genuinely orphaned (sessionless) docs fall through to the
    admin assignment. Idempotent — only touches NULL-owner rows."""
    try:
        with engine.connect() as conn:
            cols = [r[1] for r in conn.execute(text("PRAGMA table_info(documents)"))]
            if "owner" not in cols:
                return
            res = conn.execute(text(
                "UPDATE documents SET owner = ("
                "  SELECT s.owner FROM sessions s WHERE s.id = documents.session_id"
                ") WHERE owner IS NULL AND session_id IS NOT NULL "
                "AND EXISTS (SELECT 1 FROM sessions s WHERE s.id = documents.session_id "
                "            AND s.owner IS NOT NULL)"
            ))
            conn.commit()
            if res.rowcount:
                logging.getLogger(__name__).info(
                    f"Backfilled owner on {res.rowcount} session-linked documents")
    except Exception as e:
        logging.getLogger(__name__).warning(f"document owner backfill: {e}")


def _migrate_add_tidy_verdict():
    """Add tidy_verdict column to documents table if missing."""
    try:
        with engine.connect() as conn:
            cols = [r[1] for r in conn.execute(text("PRAGMA table_info(documents)"))]
            if "tidy_verdict" not in cols:
                conn.execute(text("ALTER TABLE documents ADD COLUMN tidy_verdict VARCHAR"))
                conn.commit()
                logging.getLogger(__name__).info("Added tidy_verdict column to documents")
    except Exception as e:
        logging.getLogger(__name__).warning(f"tidy_verdict migration: {e}")


def _migrate_add_doc_source_email_cols():
    """Add source-email provenance columns to documents (for the Sign-and-Reply flow)."""
    cols_to_add = {
        "source_email_uid":        "VARCHAR",
        "source_email_folder":     "VARCHAR",
        "source_email_account_id": "VARCHAR",
        "source_email_message_id": "VARCHAR",
    }
    try:
        with engine.connect() as conn:
            existing = {r[1] for r in conn.execute(text("PRAGMA table_info(documents)"))}
            for col, spec in cols_to_add.items():
                if col not in existing:
                    conn.execute(text(f"ALTER TABLE documents ADD COLUMN {col} {spec}"))
                    logging.getLogger(__name__).info(f"Added {col} column to documents")
            # Index for lookup-by-message-id (the "find existing draft" path)
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_documents_source_email_message_id "
                "ON documents (source_email_message_id)"
            ))
            conn.commit()
    except Exception as e:
        logging.getLogger(__name__).warning(f"doc source-email migration: {e}")

def _migrate_add_task_automation_columns():
    """Add automation columns to scheduled_tasks table if missing."""
    new_cols = {
        "task_type": "VARCHAR DEFAULT 'llm'",
        "action": "VARCHAR",
        "trigger_type": "VARCHAR DEFAULT 'schedule'",
        "trigger_event": "VARCHAR",
        "trigger_count": "INTEGER",
        "trigger_counter": "INTEGER DEFAULT 0",
    }
    try:
        with engine.connect() as conn:
            cols_info = list(conn.execute(text("PRAGMA table_info(scheduled_tasks)")))
            col_names = [r[1] for r in cols_info]
            for col_name, col_def in new_cols.items():
                if col_name not in col_names:
                    conn.execute(text(f"ALTER TABLE scheduled_tasks ADD COLUMN {col_name} {col_def}"))

            # Check if prompt/schedule/scheduled_time are still NOT NULL — need table rebuild
            notnull_map = {r[1]: r[3] for r in cols_info}
            needs_rebuild = (
                notnull_map.get("prompt", 0) == 1 or
                notnull_map.get("schedule", 0) == 1 or
                notnull_map.get("scheduled_time", 0) == 1
            )
            if needs_rebuild:
                logging.getLogger(__name__).info("Rebuilding scheduled_tasks to make prompt/schedule/scheduled_time nullable")
                conn.execute(text("ALTER TABLE scheduled_tasks RENAME TO _old_scheduled_tasks"))
                conn.execute(text("""
                    CREATE TABLE scheduled_tasks (
                        id VARCHAR PRIMARY KEY,
                        owner VARCHAR,
                        name VARCHAR NOT NULL,
                        prompt TEXT,
                        schedule VARCHAR,
                        scheduled_time VARCHAR,
                        scheduled_day INTEGER,
                        scheduled_date DATETIME,
                        next_run DATETIME,
                        last_run DATETIME,
                        status VARCHAR,
                        output_target VARCHAR,
                        session_id VARCHAR,
                        model VARCHAR,
                        endpoint_url VARCHAR,
                        run_count INTEGER,
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME NOT NULL,
                        task_type VARCHAR DEFAULT 'llm',
                        action VARCHAR,
                        trigger_type VARCHAR DEFAULT 'schedule',
                        trigger_event VARCHAR,
                        trigger_count INTEGER,
                        trigger_counter INTEGER DEFAULT 0
                    )
                """))
                conn.execute(text("""
                    INSERT INTO scheduled_tasks
                    SELECT id, owner, name, prompt, schedule, scheduled_time,
                           scheduled_day, scheduled_date, next_run, last_run,
                           status, output_target, session_id, model, endpoint_url,
                           run_count, created_at, updated_at,
                           task_type, action, trigger_type, trigger_event,
                           trigger_count, trigger_counter
                    FROM _old_scheduled_tasks
                """))
                conn.execute(text("DROP TABLE _old_scheduled_tasks"))

            conn.commit()
            logging.getLogger(__name__).info("Task automation columns migration complete")
    except Exception as e:
        logging.getLogger(__name__).warning(f"task automation migration: {e}")

def _migrate_add_email_oauth_columns():
    """Add Google OAuth and display_name columns to email_accounts if missing."""
    try:
        with engine.connect() as conn:
            cols = [r[1] for r in conn.execute(text("PRAGMA table_info(email_accounts)"))]
            for col, typedef in [
                ("oauth_provider",      "TEXT"),
                ("oauth_access_token",  "TEXT"),
                ("oauth_refresh_token", "TEXT"),
                ("oauth_token_expiry",  "TEXT"),
                ("display_name",        "TEXT"),
            ]:
                if col not in cols:
                    conn.execute(text(f"ALTER TABLE email_accounts ADD COLUMN {col} {typedef}"))
            conn.commit()
    except Exception as e:
        logging.getLogger(__name__).warning(f"email oauth columns migration: {e}")


def _migrate_add_oauth_config():
    """Add oauth_config column to mcp_servers table if missing."""
    try:
        with engine.connect() as conn:
            cols = [r[1] for r in conn.execute(text("PRAGMA table_info(mcp_servers)"))]
            if "oauth_config" not in cols:
                conn.execute(text("ALTER TABLE mcp_servers ADD COLUMN oauth_config TEXT"))
                conn.commit()
                logging.getLogger(__name__).info("Added oauth_config column to mcp_servers")
    except Exception as e:
        logging.getLogger(__name__).warning(f"oauth_config migration: {e}")

def _migrate_add_disabled_tools():
    """Add disabled_tools column to mcp_servers table if missing."""
    try:
        with engine.connect() as conn:
            cols = [r[1] for r in conn.execute(text("PRAGMA table_info(mcp_servers)"))]
            if "disabled_tools" not in cols:
                conn.execute(text("ALTER TABLE mcp_servers ADD COLUMN disabled_tools TEXT"))
                conn.commit()
                logging.getLogger(__name__).info("Added disabled_tools column to mcp_servers")
    except Exception as e:
        logging.getLogger(__name__).warning(f"disabled_tools migration: {e}")

def _migrate_add_mcp_oauth_tokens_column():
    """Add oauth_tokens column to mcp_servers table if missing.

    The model declares this column as EncryptedText, but the SQL type is plain
    TEXT on purpose: EncryptedText is a SQLAlchemy TypeDecorator that encrypts at
    the Python layer and stores the ciphertext as TEXT, so the DB column type is
    TEXT. This matches the existing encrypted columns (see _migrate_encrypt_*)."""
    try:
        with engine.connect() as conn:
            cols = [r[1] for r in conn.execute(text("PRAGMA table_info(mcp_servers)"))]
            if "oauth_tokens" not in cols:
                conn.execute(text("ALTER TABLE mcp_servers ADD COLUMN oauth_tokens TEXT"))
                conn.commit()
                logging.getLogger(__name__).info("Added oauth_tokens column to mcp_servers")
    except Exception as e:
        logging.getLogger(__name__).warning(f"oauth_tokens migration: {e}")

def _migrate_add_task_v2_columns():
    """Add cron_expression, then_task_id, webhook_token to scheduled_tasks."""
    new_cols = {
        "cron_expression": "VARCHAR",
        "then_task_id": "VARCHAR",
        "webhook_token": "VARCHAR",
    }
    try:
        with engine.connect() as conn:
            cols = [r[1] for r in conn.execute(text("PRAGMA table_info(scheduled_tasks)"))]
            for col_name, col_def in new_cols.items():
                if col_name not in cols:
                    conn.execute(text(f"ALTER TABLE scheduled_tasks ADD COLUMN {col_name} {col_def}"))
            if "webhook_token" not in cols:
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_scheduled_tasks_webhook ON scheduled_tasks(webhook_token)"))
            conn.commit()
            logging.getLogger(__name__).info("Task v2 columns migration complete")
    except Exception as e:
        logging.getLogger(__name__).warning(f"task v2 migration: {e}")

def _migrate_drop_ping_notes_tasks():
    """One-time cleanup: ping_notes and ping_events used to be seeded as
    user-facing tasks. They're now pure background scanners inside the
    scheduler (no LLM, don't belong in the Tasks UI). Remove existing rows
    + their runs for both. (tidy_sessions/documents/research stay as tasks.)"""
    targets = ("ping_notes", "ping_events")
    try:
        with engine.connect() as conn:
            for action in targets:
                conn.execute(text(
                    "DELETE FROM task_runs WHERE task_id IN "
                    "(SELECT id FROM scheduled_tasks WHERE action=:a)"
                ), {"a": action})
                r = conn.execute(text("DELETE FROM scheduled_tasks WHERE action=:a"), {"a": action})
                if r.rowcount:
                    logging.getLogger(__name__).info(f"Dropped {r.rowcount} {action} task row(s)")
            conn.commit()
    except Exception as e:
        logging.getLogger(__name__).debug(f"drop_ping_notes_tasks: {e}")


def _migrate_add_notifications_enabled():
    """Per-task notification on/off toggle (default ON)."""
    try:
        with engine.connect() as conn:
            cols = [r[1] for r in conn.execute(text("PRAGMA table_info(scheduled_tasks)"))]
            if "notifications_enabled" not in cols:
                conn.execute(text("ALTER TABLE scheduled_tasks ADD COLUMN notifications_enabled BOOLEAN DEFAULT 1"))
                conn.commit()
                logging.getLogger(__name__).info("Added notifications_enabled column to scheduled_tasks")
    except Exception as e:
        logging.getLogger(__name__).warning(f"notifications_enabled migration: {e}")


def _migrate_add_crew_member_id():
    """Add crew_member_id column to sessions and scheduled_tasks tables if missing."""
    try:
        with engine.connect() as conn:
            cols = [r[1] for r in conn.execute(text("PRAGMA table_info(sessions)"))]
            if "crew_member_id" not in cols:
                conn.execute(text("ALTER TABLE sessions ADD COLUMN crew_member_id TEXT"))
                conn.commit()
                logging.getLogger(__name__).info("Added crew_member_id column to sessions")
            cols2 = [r[1] for r in conn.execute(text("PRAGMA table_info(scheduled_tasks)"))]
            if "crew_member_id" not in cols2:
                conn.execute(text("ALTER TABLE scheduled_tasks ADD COLUMN crew_member_id TEXT"))
                conn.commit()
                logging.getLogger(__name__).info("Added crew_member_id column to scheduled_tasks")
    except Exception as e:
        logging.getLogger(__name__).warning(f"crew_member_id migration: {e}")

def _migrate_add_assistant_columns():
    """Add is_default_assistant + timezone columns to crew_members for the personal-assistant feature."""
    try:
        with engine.connect() as conn:
            cols = [r[1] for r in conn.execute(text("PRAGMA table_info(crew_members)"))]
            if "is_default_assistant" not in cols:
                conn.execute(text("ALTER TABLE crew_members ADD COLUMN is_default_assistant BOOLEAN DEFAULT 0"))
                conn.commit()
                logging.getLogger(__name__).info("Added is_default_assistant column to crew_members")
            if "timezone" not in cols:
                conn.execute(text("ALTER TABLE crew_members ADD COLUMN timezone TEXT"))
                conn.commit()
                logging.getLogger(__name__).info("Added timezone column to crew_members")
    except Exception as e:
        logging.getLogger(__name__).warning(f"assistant columns migration: {e}")





class Note(TimestampMixin, Base):
    """A Google Keep-style note or checklist."""
    __tablename__ = "notes"

    id         = Column(String, primary_key=True, index=True)
    owner      = Column(String, nullable=True, index=True)
    title      = Column(String, default="")
    content    = Column(Text, nullable=True)
    items      = Column(Text, nullable=True)       # JSON string of [{text, done}]
    note_type  = Column(String, default="note")     # "note" or "checklist"
    color      = Column(String, nullable=True)
    label      = Column(String, nullable=True)
    pinned     = Column(Boolean, default=False)
    archived   = Column(Boolean, default=False)
    due_date   = Column(String, nullable=True)
    source     = Column(String, default="user")     # "user" or "agent"
    session_id = Column(String, nullable=True)
    sort_order = Column(Integer, default=0)
    image_url  = Column(String, nullable=True)      # uploaded image URL (relative path)
    repeat     = Column(String, default="none")     # none, daily, weekly, monthly, yearly
    # Auto-AI fields — populated by /api/notes/{id}/classify. The classification
    # JSON shape is { kind, solvable, confidence, task_prompt, tools, items?: [...] }.
    # Content hash gates re-classification (avoid LLM spend on every save).
    ai_classification = Column(Text, nullable=True)
    ai_content_hash   = Column(String, nullable=True)
    # Chat session spawned by the note's "Agent" button (solve-this-todo).
    # The note shows a clickable tag that opens this session for review.
    agent_session_id  = Column(String, nullable=True)


class CalendarCal(TimestampMixin, Base):
    """A calendar (e.g. 'Personal', 'TimeTree')."""
    __tablename__ = "calendars"

    id    = Column(String, primary_key=True, index=True)
    owner = Column(String, nullable=True, index=True)
    name  = Column(String, nullable=False)
    color = Column(String, default="#5b8abf")
    source = Column(String, default="local")  # "local" or "caldav"
    # UUID of the CalDAV account in user prefs that owns this calendar.
    # NULL for local calendars and for CalDAV calendars created before
    # multi-account support was added (treated as "use any configured account").
    account_id = Column(String, nullable=True, index=True)
    caldav_base_url = Column(String, nullable=True)

    events = relationship("CalendarEvent", back_populates="calendar", cascade="all, delete-orphan")


class CalendarEvent(TimestampMixin, Base):
    """A calendar event."""
    __tablename__ = "calendar_events"

    uid         = Column(String, primary_key=True, index=True)
    calendar_id = Column(String, ForeignKey("calendars.id"), nullable=False, index=True)
    summary     = Column(String, nullable=False, default="")
    description = Column(Text, default="")
    location    = Column(String, default="")
    dtstart     = Column(DateTime, nullable=False, index=True)
    dtend       = Column(DateTime, nullable=False)
    all_day     = Column(Boolean, default=False)
    # True when dtstart/dtend are stored as UTC instants (set on import paths
    # that preserve the source TZID). False = legacy naive-local. Drives the
    # `Z`-suffix on serialization so the frontend interprets correctly.
    is_utc      = Column(Boolean, default=False, nullable=False)
    rrule       = Column(String, default="")
    recurrence_exdates = Column(Text, default="")  # JSON list of skipped occurrence starts
    color       = Column(String, nullable=True)  # per-event color override
    status      = Column(String, default="confirmed")  # confirmed, cancelled
    importance  = Column(String, default="normal")    # low | normal | high | critical
    event_type  = Column(String, nullable=True)        # work | personal | health | travel | meal | social | admin | other
    last_pinged = Column(DateTime, nullable=True)      # last time the assistant pinged about this event
    # "caldav" = pulled from a CalDAV server (so the sync may prune it when it
    # vanishes upstream). NULL/local = created locally (agent, email triage, or
    # a UI event whose write-back failed) and must NOT be pruned by the sync.
    origin      = Column(String, nullable=True, index=True)
    remote_href = Column(String, nullable=True)        # CalDAV object URL for updates/deletes
    remote_etag = Column(String, nullable=True)        # Last seen CalDAV ETag, when available
    caldav_sync_pending = Column(String, nullable=True) # create | update | delete retry marker

    calendar = relationship("CalendarCal", back_populates="events")


class CalendarDeletedEvent(TimestampMixin, Base):
    """Hidden CalDAV delete tombstone retained until remote delete succeeds."""
    __tablename__ = "caldav_deleted_events"

    uid = Column(String, primary_key=True, index=True)
    owner = Column(String, nullable=True, index=True)
    calendar_id = Column(String, nullable=True, index=True)
    remote_href = Column(String, nullable=True)
    remote_etag = Column(String, nullable=True)
    caldav_base_url = Column(String, nullable=True)
    summary = Column(String, nullable=True)
    last_error = Column(Text, nullable=True)


class Integration(TimestampMixin, Base):
    """An external service connection (email, RSS, webhook, etc.)."""
    __tablename__ = "integrations"

    id     = Column(String, primary_key=True, index=True)
    owner  = Column(String, nullable=True, index=True)
    name   = Column(String, nullable=False)
    type   = Column(String, nullable=False)  # "email", "rss", "webhook"
    config = Column(JSON, nullable=True)     # type-specific config
    enabled = Column(Boolean, default=True)





def _migrate_seed_email_account():
    """If email_accounts is empty and settings.json has legacy flat imap_host/smtp_host
    keys, create a single default account from them so nothing breaks for users who
    upgraded. Safe to run repeatedly — it short-circuits once any row exists."""
    try:
        with engine.connect() as conn:
            tables = [r[0] for r in conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='email_accounts'"
            ))]
            if "email_accounts" not in tables:
                return
            existing = conn.execute(text("SELECT COUNT(*) FROM email_accounts")).scalar() or 0
            if existing > 0:
                return

        import json as _json
        import uuid as _uuid
        from pathlib import Path
        settings_file = Path(SETTINGS_FILE)
        if not settings_file.exists():
            return
        try:
            s = _json.loads(settings_file.read_text(encoding="utf-8"))
        except Exception:
            return

        imap_host = (s.get("imap_host") or "").strip()
        smtp_host = (s.get("smtp_host") or "").strip()
        if not imap_host and not smtp_host:
            return  # nothing to migrate

        now = utcnow_naive()
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO email_accounts
                  (id, owner, name, is_default, enabled,
                   imap_host, imap_port, imap_user, imap_password, imap_starttls,
                   smtp_host, smtp_port, smtp_user, smtp_password,
                   from_address, created_at, updated_at)
                VALUES
                  (:id, :owner, :name, :is_default, :enabled,
                   :imap_host, :imap_port, :imap_user, :imap_password, :imap_starttls,
                   :smtp_host, :smtp_port, :smtp_user, :smtp_password,
                   :from_address, :created_at, :updated_at)
            """), {
                "id": _uuid.uuid4().hex,
                "owner": None,
                "name": "Default",
                "is_default": True,
                "enabled": True,
                "imap_host": imap_host,
                "imap_port": int(s.get("imap_port") or 993),
                "imap_user": s.get("imap_user") or "",
                "imap_password": s.get("imap_password") or "",
                "imap_starttls": bool(s.get("imap_starttls", True)),
                "smtp_host": smtp_host,
                "smtp_port": int(s.get("smtp_port") or 465),
                "smtp_user": s.get("smtp_user") or "",
                "smtp_password": s.get("smtp_password") or "",
                "from_address": s.get("email_from") or "",
                "created_at": now,
                "updated_at": now,
            })
            logging.getLogger(__name__).info("Seeded email_accounts 'Default' from settings.json")
    except Exception as e:
        logging.getLogger(__name__).warning(f"seed email account migration: {e}")


# WARNING: Foreign-key enforcement is enabled globally for all SQLite connections.
# Any future migrations or schema changes that temporarily violate foreign-key
# constraints will fail. To perform such operations, foreign_keys must be
# temporarily disabled around the migration workflow.
def _migrate_add_routing_delegation_columns():
    """Add delegation telemetry without replacing historical decisions."""
    db_path = _sqlite_db_path(engine.url)
    if db_path is None or not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        columns = [row[1] for row in conn.execute("PRAGMA table_info(routing_decisions)").fetchall()]
        if not columns:
            return
        for name in ("nondelegation_reason", "recommended_route", "actual_route", "executed_host_id"):
            if name not in columns:
                conn.execute(f"ALTER TABLE routing_decisions ADD COLUMN {name} TEXT")
        conn.commit()
    except Exception as e:
        logging.getLogger(__name__).warning(f"routing_decisions delegation migration failed: {e}")
    finally:
        if conn:
            conn.close()


_ESTATE_EXECUTION_WORKER_COLUMNS = (
    ("worker_handle_json", "TEXT"),
    ("worker_attestation_json", "TEXT"),
    ("advisory_ownership_json", "TEXT"),
    ("last_observed_at", "DATETIME"),
    ("execution_deadline_at", "DATETIME"),
    ("worktree_resolution", "VARCHAR NOT NULL DEFAULT 'unresolved'"),
    ("admission_head_sha", "VARCHAR"),
    ("spool_released_at", "DATETIME"),
)


def _recreate_partial_unique_index(conn, *, table, index, column, predicate, duplicate_sql) -> bool:
    """Drop and recreate a partial unique index with a new predicate,
    unless rows already violate it -- then log, keep the old index and
    return False (the in-Python rule still blocks; the next start retries).
    Idempotent: an index already carrying `predicate` is left alone."""
    log = logging.getLogger(__name__)
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'index' AND name = ?", (index,),
    ).fetchone()
    normalized = " ".join(predicate.split())
    if row and row[0] and normalized in " ".join(row[0].split()):
        return True
    duplicates = conn.execute(duplicate_sql).fetchall()
    if duplicates:
        log.error(
            "%s: cannot recreate %s with predicate %r -- duplicates %r; keeping the "
            "old index, affected leases stay blocked until recovery",
            table, index, predicate, duplicates,
        )
        return False
    conn.execute(f"DROP INDEX IF EXISTS {index}")
    conn.execute(f"CREATE UNIQUE INDEX {index} ON {table} ({column}) WHERE {predicate}")
    return True


def _migrate_add_estate_execution_worker_columns():
    """Multihost Stage 6 migration (S6.1/S6.5/S6.7/S6.8/S6.10): add the
    worker columns, backfill `worktree_resolution`, and recreate both
    partial unique indexes with their Stage 6 predicates. SQLite only,
    like most migrations in this module; the PostgreSQL counterpart is
    `_migrate_add_estate_execution_worker_columns_postgresql` (`create_all`
    only creates missing tables, never columns or replacement indexes)."""
    db_path = _sqlite_db_path(engine.url)
    if db_path is None or not os.path.exists(db_path):
        return
    conn = None
    try:
        # Explicit transaction around column addition + backfill + index
        # recreation: Python's sqlite3 would otherwise auto-commit each
        # DDL statement, and an interruption after ALTER but before the
        # backfill would make the retry skip the backfill (Stage 6a/6b
        # adjudication finding 2). SQLite DDL is transactional.
        conn = sqlite3.connect(db_path, isolation_level=None)
        conn.execute("BEGIN IMMEDIATE")
        columns = [row[1] for row in conn.execute("PRAGMA table_info(estate_executions)").fetchall()]
        if not columns:
            conn.execute("ROLLBACK")
            return
        adding_resolution = "worktree_resolution" not in columns
        for name, ddl in _ESTATE_EXECUTION_WORKER_COLUMNS:
            if name not in columns:
                conn.execute(f"ALTER TABLE estate_executions ADD COLUMN {name} {ddl}")
        if adding_resolution:
            # S6.1 backfill: a row whose lease is not currently active is
            # legacy_closed; every other row stays unresolved (blocking).
            conn.execute(
                "UPDATE estate_executions SET worktree_resolution = 'legacy_closed' "
                "WHERE lease_id IS NULL OR lease_id NOT IN "
                "(SELECT id FROM park_leases WHERE status = 'active')"
            )
        _recreate_partial_unique_index(
            conn, table="estate_executions", index="ix_estate_executions_active_lease_unique",
            column="lease_id", predicate=ESTATE_EXECUTION_UNRESOLVED_PREDICATE,
            duplicate_sql=(
                "SELECT lease_id, group_concat(id) FROM estate_executions "
                "WHERE worktree_resolution = 'unresolved' AND lease_id IS NOT NULL "
                "GROUP BY lease_id HAVING count(*) > 1"
            ),
        )
        _recreate_partial_unique_index(
            conn, table="park_leases", index="ix_park_leases_active_repo_unique",
            column="repo_id", predicate=PARK_LEASE_SLOT_PREDICATE,
            duplicate_sql=(
                "SELECT repo_id, group_concat(id) FROM park_leases "
                "WHERE status IN ('active', 'preparing') GROUP BY repo_id HAVING count(*) > 1"
            ),
        )
        conn.execute("COMMIT")
    except Exception as e:
        if conn is not None and conn.in_transaction:
            conn.execute("ROLLBACK")
        logging.getLogger(__name__).warning(f"estate_executions worker migration failed: {e}")
    finally:
        if conn:
            conn.close()


_ESTATE_EXECUTION_WORKER_COLUMNS_PG = tuple(
    (name, ddl.replace("DATETIME", "TIMESTAMP")) for name, ddl in _ESTATE_EXECUTION_WORKER_COLUMNS
)
# Arbitrary constant: serialises concurrent starts so two processes never run the DDL at once.
_PG_MIGRATION_LOCK_KEY = 0x0D155E06


def _pg_recreate_partial_unique_index(conn, *, table, index, column, predicate, duplicate_sql) -> bool:
    """PostgreSQL counterpart of `_recreate_partial_unique_index`.

    PostgreSQL stores an index predicate in its own normalised form (casts, parentheses, `= ANY (ARRAY[...])`),
    so comparing text with the declared predicate is unreliable. Idempotence is recorded instead as a comment
    on the index carrying the predicate it was built with: an index with that comment is left alone, anything
    else (a pre-Stage-6 index, or one `create_all` built) is replaced once, unless rows already violate the new
    predicate -- then log, keep the old index and return False (the in-Python rule still blocks; the next start
    retries), exactly like the SQLite path."""
    log = logging.getLogger(__name__)
    marker = "predicate: " + " ".join(predicate.split())
    current = conn.execute(text(
        "SELECT obj_description(c.oid, 'pg_class') FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE c.relname = :index AND c.relkind = 'i' AND n.nspname = current_schema()"
    ), {"index": index}).scalar()
    if current == marker:
        return True
    duplicates = conn.execute(text(duplicate_sql)).fetchall()
    if duplicates:
        log.error(
            "%s: cannot recreate %s with predicate %r -- duplicates %r; keeping the "
            "old index, affected leases stay blocked until recovery",
            table, index, predicate, [tuple(row) for row in duplicates],
        )
        return False
    conn.execute(text(f"DROP INDEX IF EXISTS {index}"))
    conn.execute(text(f"CREATE UNIQUE INDEX {index} ON {table} ({column}) WHERE {predicate}"))
    conn.execute(text(f"COMMENT ON INDEX {index} IS '{marker.replace(chr(39), chr(39) * 2)}'"))
    return True


def _migrate_add_estate_execution_worker_columns_postgresql():
    """Multihost Stage 6 migration for PostgreSQL: the same columns, backfill and partial-index predicates as
    the SQLite migration. `create_all` only creates MISSING TABLES -- on an existing pre-Stage-6 database it never
    adds columns or replaces an index -- so without this a PostgreSQL deployment would keep the pre-Stage-6
    schema and the write lane would fail at runtime.

    Additive and re-runnable: `ADD COLUMN IF NOT EXISTS`, the backfill only when `worktree_resolution` is being
    added, and index replacement guarded by the predicate comment. One transaction (PostgreSQL DDL is
    transactional) under an advisory lock. A no-op on any other dialect."""
    if engine.dialect.name != "postgresql":
        return
    from sqlalchemy import inspect as sa_inspect
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _PG_MIGRATION_LOCK_KEY})
            inspector = sa_inspect(conn)
            if not inspector.has_table("estate_executions"):
                return
            existing = {column["name"] for column in inspector.get_columns("estate_executions")}
            adding_resolution = "worktree_resolution" not in existing
            for name, ddl in _ESTATE_EXECUTION_WORKER_COLUMNS_PG:
                conn.execute(text(f"ALTER TABLE estate_executions ADD COLUMN IF NOT EXISTS {name} {ddl}"))
            if adding_resolution:
                # S6.1 backfill: a row whose lease is not currently active is legacy_closed; every other row
                # stays unresolved (blocking).
                conn.execute(text(
                    "UPDATE estate_executions SET worktree_resolution = 'legacy_closed' "
                    "WHERE lease_id IS NULL OR lease_id NOT IN "
                    "(SELECT id FROM park_leases WHERE status = 'active')"
                ))
            # `index=True` on the model only builds this when the table is created, never on an existing one.
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_estate_executions_worktree_resolution "
                "ON estate_executions (worktree_resolution)"
            ))
            _pg_recreate_partial_unique_index(
                conn, table="estate_executions", index="ix_estate_executions_active_lease_unique",
                column="lease_id", predicate=ESTATE_EXECUTION_UNRESOLVED_PREDICATE,
                duplicate_sql=(
                    "SELECT lease_id, string_agg(id::text, ',') FROM estate_executions "
                    "WHERE worktree_resolution = 'unresolved' AND lease_id IS NOT NULL "
                    "GROUP BY lease_id HAVING count(*) > 1"
                ),
            )
            if inspector.has_table("park_leases"):
                _pg_recreate_partial_unique_index(
                    conn, table="park_leases", index="ix_park_leases_active_repo_unique",
                    column="repo_id", predicate=PARK_LEASE_SLOT_PREDICATE,
                    duplicate_sql=(
                        "SELECT repo_id, string_agg(id::text, ',') FROM park_leases "
                        "WHERE status IN ('active', 'preparing') GROUP BY repo_id HAVING count(*) > 1"
                    ),
                )
    except Exception as e:
        logging.getLogger(__name__).warning(f"estate_executions worker migration (postgresql) failed: {e}")


def _migrate_add_transcript_retention_mode_column():
    """Additive, re-runnable, dialect-neutral: existing policy rows gain
    `transcript_retention_mode` = 'finite', i.e. exactly the behaviour they had."""
    try:
        from sqlalchemy import inspect as sa_inspect
        inspector = sa_inspect(engine)
        if not inspector.has_table("misumi_retention_policies"):
            return
        if "transcript_retention_mode" in {c["name"] for c in inspector.get_columns("misumi_retention_policies")}:
            return
        with engine.begin() as conn:
            conn.execute(text(
                "ALTER TABLE misumi_retention_policies "
                "ADD COLUMN transcript_retention_mode VARCHAR NOT NULL DEFAULT 'finite'"
            ))
    except Exception as e:
        logging.getLogger(__name__).warning(f"misumi retention mode migration failed: {e}")


class LeaseSerializationBusy(RuntimeError):
    """The serialized transaction could not take its lock within the
    bounded busy timeout. Retryable; the operation never proceeds unlocked."""


LEASE_SERIALIZATION_BUSY_TIMEOUT_S = 10.0


def _lease_lock_statement(*, lease_id: Optional[str] = None, repo_id: Optional[str] = None):
    """The first statement of a non-SQLite serialized transaction: lock the
    exact lease row, or (for park, where no row exists yet) every slot row
    for the repo, FOR UPDATE."""
    from sqlalchemy import select
    statement = select(ParkLease.id)
    if lease_id is not None:
        statement = statement.where(ParkLease.id == lease_id)
    elif repo_id is not None:
        statement = statement.where(ParkLease.repo_id == repo_id,
                                    ParkLease.status.in_(("active", "preparing")))
    else:
        raise ValueError("lease_serialized_transaction needs lease_id or repo_id")
    return statement.with_for_update()


@contextmanager
def lease_serialized_transaction(lease_id: Optional[str] = None, repo_id: Optional[str] = None):
    """S6.5: one transaction serializing lease authority changes against
    admission. Yields an ORM session; commits on normal exit, rolls back
    on exception.

    SQLite: a dedicated connection with driver-level autocommit whose
    first statement is `BEGIN IMMEDIATE`, so the database write lock is
    held before any read and every read inside is current. Only this
    connection's behaviour changes; the global engine is untouched.
    Other backends: an ordinary transaction whose first statement locks
    the lease row(s) `FOR UPDATE`.

    Never make a worker call while inside this block."""
    from sqlalchemy.exc import OperationalError
    from sqlalchemy.orm import Session

    bind = SessionLocal.kw.get("bind") or engine
    if bind.dialect.name == "sqlite":
        conn = bind.connect().execution_options(isolation_level="AUTOCOMMIT")
        previous_timeout = conn.exec_driver_sql("PRAGMA busy_timeout").scalar()
        try:
            conn.exec_driver_sql(f"PRAGMA busy_timeout = {int(LEASE_SERIALIZATION_BUSY_TIMEOUT_S * 1000)}")
            try:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            except OperationalError as exc:
                raise LeaseSerializationBusy(str(exc)) from exc
            session = Session(bind=conn, autoflush=False)
            try:
                yield session
                session.flush()
                conn.exec_driver_sql("COMMIT")
            except BaseException:
                session.rollback()
                try:
                    conn.exec_driver_sql("ROLLBACK")
                except OperationalError:
                    pass
                raise
            finally:
                session.close()
        finally:
            # Restore the pooled connection's own timeout so no unrelated
            # later user inherits ours (adjudication finding 4).
            try:
                conn.exec_driver_sql(f"PRAGMA busy_timeout = {int(previous_timeout or 0)}")
            finally:
                conn.close()
        return

    session = SessionLocal()
    try:
        session.execute(_lease_lock_statement(lease_id=lease_id, repo_id=repo_id)).all()
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


def init_db():
    """
    Initialize the database by creating all tables.
    Should be called when starting the application.
    """
    _migrate_model_endpoints()
    Base.metadata.create_all(bind=engine)
    _migrate_add_routing_delegation_columns()
    _migrate_add_estate_execution_worker_columns()
    _migrate_add_estate_execution_worker_columns_postgresql()
    _migrate_add_transcript_retention_mode_column()
    # Lock the DB file (and any SQLite sidecars) to 0o600 — it holds bearer-token
    # + bcrypt hashes and encrypted provider keys. POSIX only; safe_chmod no-ops
    # on Windows (ACL-restricted profile dir) and the path helper returns None for
    # Postgres / in-memory. Must stay AFTER create_all: the file is born here at
    # the umask default, and nothing below resets the mode. The path comes from
    # engine.url (SQLAlchemy's parsed URL), so a driver-qualified or query-tagged
    # DATABASE_URL still resolves to the real file instead of slipping through.
    db_path = _sqlite_db_path(engine.url)
    if db_path is not None:
        # Fail closed-loud on the main file: this is the only access control on
        # it, so if the chmod genuinely fails (read-only FS, foreign owner) an
        # operator should hear about it. safe_chmod also returns False as a
        # Windows no-op, so guard on IS_WINDOWS to avoid a spurious warning there.
        if not safe_chmod(db_path, 0o600) and not IS_WINDOWS:
            logger.warning(
                "Could not restrict %s to 0o600; it holds secrets and may be "
                "world-readable. Check filesystem permissions and ownership.",
                db_path,
            )
        # Re-lock any sidecars present at startup. New ones inherit the main
        # file's mode (now 0o600, since we set it first), and they're usually
        # absent here, but a stale -wal/-shm/-journal left by an older 0o644
        # install could still expose secret pages. Absent sidecars are the
        # normal case, not an error — only a failed chmod warrants a warning.
        for suffix in _SQLITE_SIDECARS:
            sidecar = db_path + suffix
            if (
                os.path.exists(sidecar)
                and not safe_chmod(sidecar, 0o600)
                and not IS_WINDOWS
            ):
                logger.warning(
                    "Could not restrict %s to 0o600; it may expose DB pages.",
                    sidecar,
                )
    _migrate_add_hidden_models_column()
    _migrate_add_cached_models_column()
    _migrate_add_pinned_models_column()
    _migrate_add_notes_sort_order()
    _migrate_add_model_type_column()
    _migrate_add_model_endpoint_refresh_columns()
    _migrate_add_model_endpoint_owner_column()
    _migrate_add_provider_auth_id_column()
    _migrate_add_supports_tools_column()
    _migrate_add_task_run_model_column()
    _migrate_add_benchmark_raw_output_sha256_column()
    _migrate_add_benchmark_canary_columns()
    _migrate_add_owner_column()
    _migrate_add_document_archived_column()
    _migrate_add_last_message_at_column()
    _migrate_add_folder_column()
    _migrate_add_token_columns()
    _migrate_add_mode_column()
    _migrate_add_multiuser_owner_columns()
    _migrate_add_gallery_caption_column()
    _migrate_add_api_token_scopes_column()
    _migrate_backfill_document_owner_from_session()
    _migrate_assign_legacy_owner()
    _migrate_add_tidy_verdict()
    _migrate_add_doc_source_email_cols()
    _migrate_add_oauth_config()
    _migrate_add_email_oauth_columns()
    _migrate_add_task_automation_columns()
    _migrate_add_disabled_tools()
    _migrate_add_mcp_oauth_tokens_column()
    _migrate_add_task_v2_columns()
    _migrate_add_notifications_enabled()
    _migrate_drop_ping_notes_tasks()
    _migrate_add_crew_member_id()
    _migrate_add_assistant_columns()
    _migrate_add_email_smtp_security()
    _migrate_seed_email_account()
    _migrate_add_calendar_metadata()
    _migrate_add_calendar_is_utc()
    _migrate_add_calendar_origin()
    _migrate_add_calendar_account_id()
    _migrate_add_caldav_sync_columns()
    _migrate_add_calendar_recurrence_exdates()
    _migrate_chat_messages_fts()
    _migrate_encrypt_email_passwords()
    _migrate_encrypt_signatures()
    _migrate_encrypt_endpoint_keys()
    _migrate_backfill_task_folders()
    _migrate_add_source_event_ingest_columns()


def _migrate_add_source_event_ingest_columns():
    """Add the external-ingest adapter columns to source_events (P1):
    payload_ref, received_at, status, prior_content_hash, revision_count.
    Additive/idempotent, same guarded ALTER TABLE pattern as every other
    _migrate_add_* helper in this module. Also (re)creates the partial
    unique index on (source, external_id) for rows that carry an
    external_id — skips silently if pre-existing data would violate it,
    same as the rest of this module treats a failed migration step (warn,
    don't crash startup)."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(source_events)")
        columns = [row[1] for row in cursor.fetchall()]
        if not columns:
            return
        additions = [
            ("payload_ref", "TEXT"),
            ("received_at", "DATETIME"),
            ("status", "TEXT DEFAULT 'received'"),
            ("prior_content_hash", "TEXT"),
            ("revision_count", "INTEGER DEFAULT 0"),
        ]
        added = []
        for col, coltype in additions:
            if col not in columns:
                conn.execute(f"ALTER TABLE source_events ADD COLUMN {col} {coltype}")
                added.append(col)
        if added:
            conn.execute("UPDATE source_events SET status = 'received' WHERE status IS NULL")
            conn.execute("UPDATE source_events SET revision_count = 0 WHERE revision_count IS NULL")
            conn.commit()
            logging.getLogger(__name__).info(f"Migrated: added {added} columns to source_events")
        try:
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_source_events_source_external_unique "
                "ON source_events(source, external_id) WHERE external_id IS NOT NULL"
            )
            conn.commit()
        except Exception as e:
            logging.getLogger(__name__).warning(
                f"source_events (source, external_id) unique index creation skipped: {e}"
            )
    except Exception as e:
        logging.getLogger(__name__).warning(f"source_events ingest-columns migration failed: {e}")
    finally:
        if conn:
            conn.close()


def _migrate_backfill_task_folders():
    """Backfill folder='Tasks' on pre-existing task/research sessions.

    Sessions created by the task scheduler (LLM tasks, action tasks, research
    runs) now set folder='Tasks' at creation time.  This migration tags any
    older sessions that predate that assignment.  Idempotent — only touches
    rows where folder is NULL or empty and the title matches known prefixes.
    """
    try:
        with engine.connect() as conn:
            cols = [r[1] for r in conn.execute(text("PRAGMA table_info(sessions)"))]
            if "folder" not in cols:
                return
            res = conn.execute(text(
                "UPDATE sessions SET folder = 'Tasks' "
                "WHERE (folder IS NULL OR folder = '') "
                "AND (name LIKE '[Task] %' OR name LIKE '[Research] %')"
            ))
            conn.commit()
            if res.rowcount:
                logging.getLogger(__name__).info(
                    f"Backfilled folder='Tasks' on {res.rowcount} task/research sessions")
    except Exception as e:
        logging.getLogger(__name__).warning(f"task folder backfill: {e}")


def _migrate_chat_messages_fts():
    """Create and backfill the session transcript FTS index for SQLite."""
    if not DATABASE_URL.startswith("sqlite"):
        return

    db_path = DATABASE_URL.replace("sqlite:///", "")
    if db_path == ":memory:":
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        fts_content_expr_new = (
            "CASE WHEN instr(COALESCE(new.content, ''), ';base64,') > 0 "
            "OR instr(COALESCE(new.content, ''), 'data:image/') > 0 "
            "OR instr(COALESCE(new.content, ''), 'data:audio/') > 0 "
            "THEN '[inline media omitted from search index]' "
            "ELSE COALESCE(new.content, '') END"
        )
        fts_content_expr_cm = (
            "CASE WHEN instr(COALESCE(cm.content, ''), ';base64,') > 0 "
            "OR instr(COALESCE(cm.content, ''), 'data:image/') > 0 "
            "OR instr(COALESCE(cm.content, ''), 'data:audio/') > 0 "
            "THEN '[inline media omitted from search index]' "
            "ELSE COALESCE(cm.content, '') END"
        )
        try:
            conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS temp._odysseus_fts5_probe USING fts5(content)")
            conn.execute("DROP TABLE IF EXISTS temp._odysseus_fts5_probe")
        except Exception as e:
            logging.getLogger(__name__).warning(f"chat_messages FTS migration skipped; FTS5 unavailable: {e}")
            return

        conn.executescript(
            f"""
            CREATE VIRTUAL TABLE IF NOT EXISTS chat_messages_fts USING fts5(
                content,
                message_id UNINDEXED,
                session_id UNINDEXED,
                role UNINDEXED
            );

            DROP TRIGGER IF EXISTS chat_messages_fts_ai;
            DROP TRIGGER IF EXISTS chat_messages_fts_ad;
            DROP TRIGGER IF EXISTS chat_messages_fts_au;

            CREATE TRIGGER IF NOT EXISTS chat_messages_fts_ai
            AFTER INSERT ON chat_messages BEGIN
                INSERT INTO chat_messages_fts(content, message_id, session_id, role)
                VALUES ({fts_content_expr_new}, new.id, new.session_id, new.role);
            END;

            CREATE TRIGGER IF NOT EXISTS chat_messages_fts_ad
            AFTER DELETE ON chat_messages BEGIN
                DELETE FROM chat_messages_fts WHERE message_id = old.id;
            END;

            CREATE TRIGGER IF NOT EXISTS chat_messages_fts_au
            AFTER UPDATE ON chat_messages BEGIN
                DELETE FROM chat_messages_fts WHERE message_id = old.id;
                INSERT INTO chat_messages_fts(content, message_id, session_id, role)
                VALUES ({fts_content_expr_new}, new.id, new.session_id, new.role);
            END;
            """
        )
        conn.execute(
            f"""
            INSERT INTO chat_messages_fts(content, message_id, session_id, role)
            SELECT {fts_content_expr_cm}, cm.id, cm.session_id, cm.role
            FROM chat_messages cm
            WHERE NOT EXISTS (
                SELECT 1 FROM chat_messages_fts fts
                WHERE fts.message_id = cm.id
            )
            """
        )
        _scrub_legacy_chat_message_fts_media(conn)
        conn.commit()
    except Exception as e:
        logging.getLogger(__name__).warning(f"chat_messages FTS migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _scrub_legacy_chat_message_fts_media(conn) -> None:
    """Replace already-indexed inline media rows with searchable text only."""
    try:
        from src.attachment_refs import search_index_text
    except Exception as e:
        logging.getLogger(__name__).warning(f"chat_messages FTS media scrub skipped: {e}")
        return

    try:
        rows = conn.execute(
            """
            SELECT id, session_id, role, content
            FROM chat_messages
            WHERE instr(COALESCE(content, ''), ';base64,') > 0
               OR instr(COALESCE(content, ''), 'data:image/') > 0
               OR instr(COALESCE(content, ''), 'data:audio/') > 0
            """
        ).fetchall()
        for message_id, session_id, role, content in rows:
            conn.execute("DELETE FROM chat_messages_fts WHERE message_id = ?", (message_id,))
            conn.execute(
                """
                INSERT INTO chat_messages_fts(content, message_id, session_id, role)
                VALUES (?, ?, ?, ?)
                """,
                (search_index_text(content), message_id, session_id, role),
            )
    except Exception as e:
        logging.getLogger(__name__).warning(f"chat_messages FTS media scrub failed: {e}")


def _migrate_add_email_smtp_security():
    """Add explicit SMTP security mode for Proton Bridge/custom local SMTP."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(email_accounts)")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "smtp_security" not in columns:
            conn.execute("ALTER TABLE email_accounts ADD COLUMN smtp_security TEXT DEFAULT 'ssl'")
            conn.execute(
                "UPDATE email_accounts SET smtp_security = CASE "
                "WHEN COALESCE(smtp_port, 465) = 587 THEN 'starttls' "
                "WHEN COALESCE(smtp_port, 465) = 465 THEN 'ssl' "
                "ELSE 'ssl' END "
                "WHERE smtp_security IS NULL OR smtp_security = ''"
            )
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added smtp_security column to email_accounts")
    except Exception as e:
        logging.getLogger(__name__).warning(f"smtp_security migration skipped: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _migrate_encrypt_endpoint_keys():
    """Encrypt any plaintext provider API keys in model_endpoints. Idempotent;
    raw SQL so the EncryptedText decorator isn't applied twice."""
    try:
        from src.secret_storage import encrypt, is_encrypted
    except Exception as e:
        logger.warning(f"secret_storage import failed; skipping endpoint-key migration: {e}")
        return
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT id, api_key FROM model_endpoints")).fetchall()
            migrated = 0
            for rid, key in rows:
                if key and not is_encrypted(key):
                    conn.execute(text("UPDATE model_endpoints SET api_key = :k WHERE id = :id"),
                                 {"k": encrypt(key), "id": rid})
                    migrated += 1
            if migrated:
                conn.commit()
                logger.info(f"Encrypted plaintext API key on {migrated} endpoint row(s)")
    except Exception as e:
        logger.warning(f"Endpoint-key encryption migration skipped: {e}")


def _migrate_encrypt_signatures():
    """Encrypt any plaintext signature images still in the signatures table.
    Idempotent — rows already prefixed with `enc:` are skipped. Uses raw SQL
    so the EncryptedText type decorator isn't applied twice."""
    try:
        from src.secret_storage import encrypt, is_encrypted
    except Exception as e:
        logger.warning(f"secret_storage import failed; skipping signature migration: {e}")
        return
    try:
        with engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT id, data_png, svg FROM signatures"
            )).fetchall()
            migrated = 0
            for rid, data_png, svg in rows:
                updates = {}
                if data_png and not is_encrypted(data_png):
                    updates["data_png"] = encrypt(data_png)
                if svg and not is_encrypted(svg):
                    updates["svg"] = encrypt(svg)
                if updates:
                    sets = ", ".join(f"{k} = :{k}" for k in updates)
                    conn.execute(text(f"UPDATE signatures SET {sets} WHERE id = :id"), {**updates, "id": rid})
                    migrated += 1
            if migrated:
                conn.commit()
                logger.info(f"Encrypted plaintext signature(s) on {migrated} row(s)")
    except Exception as e:
        logger.warning(f"Signature encryption migration skipped: {e}")


def _migrate_encrypt_email_passwords():
    """Encrypt any plaintext IMAP/SMTP passwords still in the email_accounts
    table. Idempotent — rows already prefixed with `enc:` are skipped.
    Safe to run on every startup."""
    try:
        from src.secret_storage import encrypt, is_encrypted
    except Exception as e:
        logger.warning(f"secret_storage import failed; skipping password migration: {e}")
        return
    try:
        with engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT id, imap_password, smtp_password FROM email_accounts"
            )).fetchall()
            migrated = 0
            for row in rows:
                rid, imap_pw, smtp_pw = row
                updates = {}
                if imap_pw and not is_encrypted(imap_pw):
                    updates["imap_password"] = encrypt(imap_pw)
                if smtp_pw and not is_encrypted(smtp_pw):
                    updates["smtp_password"] = encrypt(smtp_pw)
                if updates:
                    sets = ", ".join(f"{k} = :{k}" for k in updates)
                    params = {**updates, "id": rid}
                    conn.execute(text(f"UPDATE email_accounts SET {sets} WHERE id = :id"), params)
                    migrated += 1
            if migrated:
                conn.commit()
                logger.info(f"Encrypted plaintext passwords on {migrated} email account row(s)")
    except Exception as e:
        logger.warning(f"Password migration failed (will retry next start): {e}")


def _migrate_add_calendar_is_utc():
    """Add is_utc column to calendar_events so imported events can preserve
    their original UTC timestamps (Z-suffix on the wire) without touching
    legacy naive-local rows."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(calendar_events)")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "is_utc" not in columns:
            conn.execute("ALTER TABLE calendar_events ADD COLUMN is_utc BOOLEAN DEFAULT 0 NOT NULL")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added 'is_utc' column to calendar_events")
    except Exception as e:
        logging.getLogger(__name__).warning(f"is_utc migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _migrate_add_calendar_origin():
    """Add `origin` to calendar_events so the CalDAV sync can tell server-pulled
    rows (prunable when they vanish upstream) from locally-created ones (agent /
    email triage / failed write-back), which must never be pruned. Idempotent."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(calendar_events)")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "origin" not in columns:
            conn.execute("ALTER TABLE calendar_events ADD COLUMN origin TEXT")
            conn.execute("CREATE INDEX IF NOT EXISTS ix_calendar_events_origin ON calendar_events(origin)")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added 'origin' column to calendar_events")
    except Exception as e:
        logging.getLogger(__name__).warning(f"calendar_events.origin migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _migrate_add_calendar_account_id():
    """Add `account_id` to calendars so each CalDAV-backed calendar knows which
    credential set (from caldav_accounts in user prefs) owns it. Idempotent."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(calendars)")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "account_id" not in columns:
            conn.execute("ALTER TABLE calendars ADD COLUMN account_id TEXT")
            conn.execute("CREATE INDEX IF NOT EXISTS ix_calendars_account_id ON calendars(account_id)")
            conn.commit()
            logging.getLogger(__name__).info("Migrated: added 'account_id' column to calendars")
    except Exception as e:
        logging.getLogger(__name__).warning(f"calendars.account_id migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _migrate_add_caldav_sync_columns():
    """Add remote CalDAV metadata used for bidirectional sync."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    try:
        conn = sqlite3.connect(db_path)
        ev_columns = [row[1] for row in conn.execute("PRAGMA table_info(calendar_events)").fetchall()]
        if ev_columns and "remote_href" not in ev_columns:
            conn.execute("ALTER TABLE calendar_events ADD COLUMN remote_href TEXT")
        if ev_columns and "remote_etag" not in ev_columns:
            conn.execute("ALTER TABLE calendar_events ADD COLUMN remote_etag TEXT")
        if ev_columns and "caldav_sync_pending" not in ev_columns:
            conn.execute("ALTER TABLE calendar_events ADD COLUMN caldav_sync_pending TEXT")

        cal_columns = [row[1] for row in conn.execute("PRAGMA table_info(calendars)").fetchall()]
        if cal_columns and "caldav_base_url" not in cal_columns:
            conn.execute("ALTER TABLE calendars ADD COLUMN caldav_base_url TEXT")
        conn.commit()
        conn.close()
    except Exception as e:
        logging.getLogger(__name__).warning(f"CalDAV sync metadata migration failed: {e}")


def _migrate_add_calendar_metadata():
    """Add importance/event_type/last_pinged columns to calendar_events table."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.execute("PRAGMA table_info(calendar_events)")
        columns = [row[1] for row in cursor.fetchall()]
        if columns and "importance" not in columns:
            conn.execute("ALTER TABLE calendar_events ADD COLUMN importance TEXT DEFAULT 'normal'")
        if columns and "event_type" not in columns:
            conn.execute("ALTER TABLE calendar_events ADD COLUMN event_type TEXT")
        if columns and "last_pinged" not in columns:
            conn.execute("ALTER TABLE calendar_events ADD COLUMN last_pinged DATETIME")
        conn.commit()
    except Exception as e:
        logging.getLogger(__name__).warning(f"calendar_events migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _migrate_add_calendar_recurrence_exdates():
    """Add skipped recurrence occurrences for deleting one instance of a series."""
    import sqlite3
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if not os.path.exists(db_path):
        return
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        columns = [row[1] for row in conn.execute("PRAGMA table_info(calendar_events)").fetchall()]
        if columns and "recurrence_exdates" not in columns:
            conn.execute("ALTER TABLE calendar_events ADD COLUMN recurrence_exdates TEXT DEFAULT ''")
        conn.commit()
    except Exception as e:
        logging.getLogger(__name__).warning(f"calendar_events recurrence_exdates migration failed: {e}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

def get_db():
    """
    Dependency to get a database session.
    Used in FastAPI routes to inject database sessions.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

from contextlib import contextmanager
from typing import Generator

@contextmanager
def get_db_session() -> Generator:
    """Context manager for database sessions"""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

def bulk_insert_messages(session_id: str, messages: list):
    """Efficiently insert multiple messages"""
    with get_db_session() as db:
        db.bulk_insert_mappings(
            ChatMessage,
            [
                {
                    'session_id': session_id,
                    'role': msg['role'],
                    'content': msg['content'],
                    'timestamp': utcnow_naive()
                }
                for msg in messages
            ]
        )

def cleanup_old_sessions(days: int = 30):
    """Remove sessions older than specified days"""
    from datetime import timedelta
    
    with get_db_session() as db:
        cutoff_date = utcnow_naive() - timedelta(days=days)
        
        deleted_count = db.query(Session).filter(
            Session.archived == True,
            Session.last_accessed < cutoff_date,
            Session.is_important == False
        ).delete()
        
        return deleted_count

def get_session_stats():
    """Get database statistics"""
    with get_db_session() as db:
        stats = {
            'total_sessions': db.query(Session).count(),
            'active_sessions': db.query(Session).filter(Session.archived == False).count(),
            'archived_sessions': db.query(Session).filter(Session.archived == True).count(),
            'total_messages': db.query(ChatMessage).count(),
            'total_memories': db.query(Memory).count()
        }
        return stats

def get_detailed_stats():
    """Get comprehensive database statistics including file size"""
    stats = get_session_stats()  # Use existing function
    
    # Add database file size
    db_size_mb = 0.0
    if "sqlite" in DATABASE_URL:
        db_path = DATABASE_URL.replace("sqlite:///", "")
        if not os.path.isabs(db_path):
            db_path = os.path.abspath(db_path)
        
        if os.path.exists(db_path):
            db_size = os.path.getsize(db_path)
            db_size_mb = round(db_size / (1024 * 1024), 2)
    
    stats['database_size_mb'] = db_size_mb
    return stats

def update_session_last_accessed(session_id: str):
    """Update the last_accessed timestamp for a session"""
    with get_db_session() as db:
        db_session = db.query(Session).filter(Session.id == session_id).first()
        if db_session:
            db_session.last_accessed = utcnow_naive()
            db.commit()
            return True
    return False

def get_session_mode(session_id: str):
    """Return a session's persisted `mode`, or None if unset/unknown.

    Best-effort: never raises (returns None on any DB error) so callers on hot
    request paths needn't guard it. Routed through get_db_session() so the
    connection is always returned to the pool."""
    try:
        with get_db_session() as db:
            return db.query(Session.mode).filter(Session.id == session_id).scalar()
    except Exception:
        logger.warning("Failed to read mode for session %s", session_id)
        return None

def set_session_mode(session_id: str, mode: str) -> bool:
    """Persist a session's `mode`. Best-effort: never raises, returns success.

    Routed through get_db_session() so a failure mid-write (e.g. a SQLite
    'database is locked' under concurrent streams) still returns the connection
    to the pool instead of leaking it — repeated leaks would exhaust it."""
    try:
        with get_db_session() as db:
            db.query(Session).filter(Session.id == session_id).update({"mode": mode})
        return True
    except Exception:
        logger.warning("Failed to persist mode %r for session %s", mode, session_id)
        return False

def get_session_by_id(session_id: str):
    """Get a session by ID"""
    with get_db_session() as db:
        return db.query(Session).filter(Session.id == session_id).first()

def get_upcoming_events(owner, horizon_days: int = 60, limit: int = 40):
    """Upcoming, non-cancelled events as {uid, title, start} dicts, soonest first.

    owner=None means NO owner scoping (single-user / legacy). Multi-user callers
    MUST pass the owning username — otherwise they read every tenant's events.
    The autonomous email->calendar pass relies on this to avoid disclosing (and
    acting on) other users' calendars."""
    from datetime import timedelta
    now = utcnow_naive()
    with get_db_session() as db:
        q = db.query(CalendarEvent).join(CalendarCal).filter(
            CalendarEvent.dtstart >= now,
            CalendarEvent.dtstart <= now + timedelta(days=horizon_days),
            CalendarEvent.status != "cancelled",
        )
        if owner is not None:
            q = q.filter(CalendarCal.owner == owner)
        return [
            {
                "uid": e.uid,
                "title": e.summary or "",
                "start": e.dtstart.isoformat() if e.dtstart else "",
            }
            for e in q.order_by(CalendarEvent.dtstart).limit(limit).all()
        ]

def archive_session(session_id: str):
    """Archive a session"""
    with get_db_session() as db:
        session = db.query(Session).filter(Session.id == session_id).first()
        if session:
            session.archived = True
            db.commit()
            return True
    return False

# Initialize the database by creating all tables


init_db()
