"""Versioned knowledge, reviewed publication, conversation messages and model usage."""
from alembic import op

revision = "0003_knowledge"
down_revision = "0002_scheduling"
branch_labels = None
depends_on = None

SCHEMA = (
    """CREATE TABLE knowledge_documents (
        tenant_id uuid NOT NULL REFERENCES tenants ON DELETE CASCADE, id uuid NOT NULL,
        slug text NOT NULL, title text NOT NULL, visibility text NOT NULL CHECK (visibility IN ('public','staff')),
        published_version integer,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id,id), UNIQUE (tenant_id,slug)
    )""",
    """CREATE TABLE document_versions (
        tenant_id uuid NOT NULL, document_id uuid NOT NULL, version integer NOT NULL CHECK (version > 0),
        file_type text NOT NULL CHECK (file_type IN ('md','txt','pdf')), checksum char(64) NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id,document_id,version), UNIQUE (tenant_id,document_id,checksum),
        FOREIGN KEY (tenant_id,document_id) REFERENCES knowledge_documents ON DELETE CASCADE
    )""",
    """ALTER TABLE knowledge_documents ADD CONSTRAINT current_document_version
        FOREIGN KEY (tenant_id,id,published_version)
        REFERENCES document_versions (tenant_id,document_id,version)""",
    """CREATE TABLE knowledge_chunks (
        tenant_id uuid NOT NULL, document_id uuid NOT NULL, version integer NOT NULL,
        ordinal integer NOT NULL, section text NOT NULL, page integer, body text NOT NULL,
        search_vector tsvector GENERATED ALWAYS AS (to_tsvector('english', section || ' ' || body)) STORED,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id,document_id,version,ordinal),
        FOREIGN KEY (tenant_id,document_id,version) REFERENCES document_versions ON DELETE CASCADE
    )""",
    "CREATE INDEX knowledge_chunks_search ON knowledge_chunks USING gin(search_vector)",
    """ALTER TABLE conversations ADD COLUMN version integer NOT NULL DEFAULT 1""",
    """CREATE TABLE messages (
        tenant_id uuid NOT NULL, id bigint GENERATED ALWAYS AS IDENTITY, conversation_id uuid NOT NULL,
        author text NOT NULL CHECK (author IN ('customer','assistant','operator','system')), body text NOT NULL,
        channel text NOT NULL DEFAULT 'web', citations jsonb NOT NULL DEFAULT '[]'::jsonb, action text,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id,id), FOREIGN KEY (tenant_id,conversation_id) REFERENCES conversations
    )""",
    "CREATE INDEX messages_conversation ON messages (tenant_id,conversation_id,id DESC)",
    """CREATE TABLE usage_events (
        tenant_id uuid NOT NULL, id bigint GENERATED ALWAYS AS IDENTITY, conversation_id uuid NOT NULL,
        provider text NOT NULL, model text NOT NULL, prompt_version text NOT NULL, outcome text NOT NULL,
        latency_ms integer NOT NULL CHECK (latency_ms >= 0),
        prompt_tokens integer, completion_tokens integer,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (tenant_id,id), FOREIGN KEY (tenant_id,conversation_id) REFERENCES conversations
    )""",
)


def upgrade():
    for statement in SCHEMA:
        op.execute(statement)


def downgrade():
    op.drop_table("usage_events")
    op.drop_table("messages")
    op.drop_column("conversations", "version")
    op.drop_constraint("current_document_version", "knowledge_documents", type_="foreignkey")
    for table in ("knowledge_chunks", "document_versions", "knowledge_documents"):
        op.drop_table(table)
