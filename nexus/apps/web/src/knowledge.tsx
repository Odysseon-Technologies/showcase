import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api } from "./api";

type Document = {
  id: string; slug: string; title: string; visibility: "public" | "staff";
  published_version: number | null; latest_version: number;
};
type Chunk = { ordinal: number; section: string; page: number | null; body: string };

async function encode(file: File) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (const value of bytes) binary += String.fromCharCode(value);
  return btoa(binary);
}

export function Knowledge({ token, role }: { token: string; role: string }) {
  const [documents, setDocuments] = useState<Document[]>([]);
  const [selected, setSelected] = useState<Document | null>(null);
  const [chunks, setChunks] = useState<Chunk[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);
  const canEdit = role === "admin" || role === "supervisor";

  useEffect(() => {
    let active = true;
    api<Document[]>("/knowledge/documents", token).then((value) => {
      if (active) setDocuments(value);
    }).catch((failure: Error) => { if (active) setError(failure.message); })
      .finally(() => { if (active) setLoaded(true); });
    return () => { active = false; };
  }, [token]);

  async function run(operation: () => Promise<void>) {
    setBusy(true);
    setError("");
    try { await operation(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Knowledge action failed."); }
    finally { setBusy(false); }
  }

  function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const source = form.get("file");
    if (!(source instanceof File)) return;
    const kind = source.name.split(".").at(-1)?.toLowerCase();
    void run(async () => {
      if (!kind || !["md", "txt", "pdf"].includes(kind) || source.size > 262144) {
        throw new Error("Choose a Markdown, text or PDF file smaller than 256 KiB.");
      }
      await api("/knowledge/documents", token, {
        slug: form.get("slug"), title: form.get("title"), visibility: form.get("visibility"),
        file_type: kind, source_base64: await encode(source),
      });
      setDocuments(await api<Document[]>("/knowledge/documents", token));
      formElement.reset();
    });
  }

  function review(document: Document) {
    void run(async () => {
      setChunks(await api<Chunk[]>("/knowledge/documents/" + document.id + "/versions/" + document.latest_version, token));
      setSelected(document);
    });
  }

  function publish(version: number | null) {
    if (!selected) return;
    void run(async () => {
      await api("/knowledge/documents/" + selected.id + "/publish", token, { version, approved: true });
      const updated = await api<Document[]>("/knowledge/documents", token);
      setDocuments(updated);
      setSelected(updated.find((document) => document.id === selected.id) ?? null);
    });
  }

  return <section aria-labelledby="knowledge-heading">
    <div className="section-head"><div><h3 id="knowledge-heading">Knowledge</h3>
      <p>Review source versions and manage workspace visibility.</p></div></div>
    {(!loaded || busy) && <p role="status">Loading…</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {loaded && !documents.length && <p>No documents are available.</p>}
    {!!documents.length && <ul className="slots" aria-label="Knowledge documents">{documents.map((document) =>
      <li key={document.id}><div><strong>{document.title}</strong>
        <small>{document.visibility} · {document.published_version ? "Published v" + document.published_version : "Unpublished"}</small></div>
        <button type="button" disabled={busy} onClick={() => review(document)}>Review</button>
      </li>)}</ul>}
    {selected && <div className="detail">
      <h4>{selected.title} · version {selected.latest_version}</h4>
      <ul className="sources">{chunks.map((chunk) => <li key={chunk.ordinal}><strong>{chunk.section}</strong>
        <p>{chunk.body}</p></li>)}</ul>
      {canEdit && <div className="actions">
        {selected.published_version !== selected.latest_version && <button className="primary" disabled={busy}
          onClick={() => publish(selected.latest_version)}>Publish reviewed version</button>}
        {selected.published_version !== null && <button disabled={busy} onClick={() => publish(null)}>Unpublish</button>}
      </div>}
    </div>}
    {canEdit && <form onSubmit={upload} className="detail">
      <h4>Upload a source</h4>
      <label>Document key<input name="slug" required pattern="[a-z0-9\-]{1,60}" /></label>
      <label>Title<input name="title" required maxLength={120} /></label>
      <label>Visibility<select name="visibility"><option value="staff">Staff only</option>
        <option value="public">Public after review</option></select></label>
      <label>Source file<input type="file" name="file" accept=".md,.txt,.pdf" required /></label>
      <button className="primary" disabled={busy}>Upload draft</button>
    </form>}
  </section>;
}
