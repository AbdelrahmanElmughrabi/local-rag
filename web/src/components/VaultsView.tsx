import { useEffect, useRef, useState } from "react";
import { formatAutoSync } from "../lib/answer";
import { api } from "../lib/api";
import { pollDelay, progressLabel, progressPercent } from "../lib/progress";
import type { AutoSyncStatus, SyncReport, Vault } from "../lib/types";
import { ErrorNote, errorText } from "./ErrorNote";
import { FolderIcon } from "./Icons";

interface Props {
  vaults: Vault[];
  autoSync?: AutoSyncStatus;
  onRefreshVaults: () => Promise<void>;
  onChanged: () => Promise<void>;
}

export function VaultsView({ vaults, autoSync, onRefreshVaults, onChanged }: Props) {
  const [path, setPath] = useState("");
  const [picking, setPicking] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);
  const pathInputRef = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState<Set<string>>(new Set()); // vault ids being synced, or "all" / "add"
  const [reports, setReports] = useState<Record<string, SyncReport>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftName, setDraftName] = useState("");
  const [draftDescription, setDraftDescription] = useState("");
  const [saving, setSaving] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);
  const inFlight = useRef(false);
  const refreshRef = useRef(onRefreshVaults);
  refreshRef.current = onRefreshVaults;
  const delay = pollDelay(vaults, busy.size > 0);

  useEffect(() => {
    const id = window.setInterval(() => {
      if (inFlight.current) return;
      inFlight.current = true;
      void refreshRef.current().finally(() => {
        inFlight.current = false;
      });
    }, delay);
    return () => window.clearInterval(id);
  }, [delay]);

  function mark(key: string, on: boolean) {
    setBusy((b) => {
      const n = new Set(b);
      if (on) n.add(key);
      else n.delete(key);
      return n;
    });
  }

  async function browse() {
    if (picking || busy.has("add")) return;
    setPicking(true);
    setAddError(null);
    try {
      const { path: chosen } = await api.pickFolder();
      if (chosen) {
        setPath(chosen);
        pathInputRef.current?.focus();
      }
    } catch (e) {
      setAddError(errorText(e));
    } finally {
      setPicking(false);
    }
  }

  async function add() {
    if (picking || busy.has("add")) return;
    let p = path.trim().replace(/^"(.*)"$/, "$1"); // Explorer's "Copy as path" adds quotes
    if (!p) {
      setPicking(true);
      setAddError(null);
      try {
        const { path: chosen } = await api.pickFolder();
        if (!chosen) return;
        p = chosen;
      } catch (e) {
        setAddError(errorText(e));
        return;
      } finally {
        setPicking(false);
      }
    }
    mark("add", true);
    setAddError(null);
    try {
      const v = await api.addVault(p);
      setPath("");
      await onChanged();
      await sync(v.id); // a new vault is useless until indexed
    } catch (e) {
      setAddError(errorText(e));
    } finally {
      mark("add", false);
    }
  }

  async function sync(id: string) {
    mark(id, true);
    setErrors((x) => ({ ...x, [id]: "" }));
    try {
      const r = await api.syncVault(id);
      setReports((x) => ({ ...x, [id]: r }));
    } catch (e) {
      setErrors((x) => ({ ...x, [id]: errorText(e) }));
    } finally {
      mark(id, false);
      await onChanged();
    }
  }

  async function syncAll() {
    mark("all", true);
    setErrors((x) => ({ ...x, all: "" }));
    try {
      const rs = await api.syncAll();
      setReports((x) => ({ ...x, ...Object.fromEntries(rs.map((r) => [r.vault_id, r])) }));
    } catch (e) {
      setErrors((x) => ({ ...x, all: errorText(e) }));
    } finally {
      mark("all", false);
      await onChanged();
    }
  }

  function startEdit(v: Vault) {
    setEditingId(v.id);
    setDraftName(v.name);
    setDraftDescription(v.description);
    setEditError(null);
  }

  function cancelEdit() {
    setEditingId(null);
    setEditError(null);
  }

  async function saveEdit(id: string) {
    if (saving || !draftName.trim()) return;
    setSaving(true);
    setEditError(null);
    try {
      await api.updateVault(id, { name: draftName, description: draftDescription });
      setEditingId(null);
      await onRefreshVaults();
    } catch (e) {
      setEditError(errorText(e));
    } finally {
      setSaving(false);
    }
  }

  async function remove(v: Vault) {
    if (!confirm(`Remove "${v.name}" from Local RAG? Its index is deleted; your notes are not touched.`)) return;
    try {
      await api.removeVault(v.id);
      if (editingId === v.id) cancelEdit();
      setReports(({ [v.id]: _drop, ...rest }) => rest);
      await onChanged();
    } catch (e) {
      setErrors((x) => ({ ...x, [v.id]: errorText(e) }));
    }
  }

  const syncingAll = busy.has("all");

  return (
    <div className="vaults">
      <header className="chat-header">
        <h2>Vaults</h2>
        {vaults.length > 0 && (
          <button onClick={syncAll} disabled={syncingAll}>
            {syncingAll ? "Syncing all…" : "Sync all"}
          </button>
        )}
      </header>
      <div className="vaults-body">
        {autoSync && (
          <div className="auto-sync-note">
            <p className="muted small">{formatAutoSync(autoSync)}</p>
            {autoSync.last_error && <ErrorNote message={`Auto-sync error: ${autoSync.last_error}`} />}
          </div>
        )}
        <form
          className="add-vault"
          onSubmit={(e) => {
            e.preventDefault();
            void add();
          }}
        >
          <label htmlFor="vault-path">Add an Obsidian vault folder</label>
          <div className="row">
            <input
              ref={pathInputRef}
              id="vault-path"
              value={path}
              onChange={(e) => setPath(e.target.value)}
              placeholder="Type a folder path or click Browse…"
              spellCheck={false}
            />
            <button
              type="button"
              className="browse-btn"
              onClick={() => void browse()}
              disabled={picking || busy.has("add")}
            >
              <FolderIcon />
              {picking ? "Choosing…" : "Browse…"}
            </button>
            <button type="submit" className="primary" disabled={picking || busy.has("add")}>
              {busy.has("add") ? "Adding…" : "Add"}
            </button>
          </div>
          <p className="muted small">Browse for or paste the folder that contains the .obsidian folder. It is synced right after adding.</p>
          {addError && <ErrorNote message={addError} />}
        </form>
        {errors.all && <ErrorNote message={errors.all} />}

        {vaults.length === 0 && <p className="muted">No vaults yet.</p>}
        <ul className="vault-list">
          {vaults.map((v) => {
            const syncing = busy.has(v.id) || syncingAll || v.sync_progress !== null;
            const editing = editingId === v.id;
            return (
              <li key={v.id} className="vault">
                {editing ? (
                  <form
                    className="vault-edit"
                    onSubmit={(e) => {
                      e.preventDefault();
                      void saveEdit(v.id);
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Escape") {
                        e.preventDefault();
                        cancelEdit();
                      }
                    }}
                  >
                    <input
                      value={draftName}
                      onChange={(e) => setDraftName(e.target.value)}
                      aria-label="Vault name"
                      maxLength={80}
                      autoFocus
                      disabled={saving}
                    />
                    <input
                      value={draftDescription}
                      onChange={(e) => setDraftDescription(e.target.value)}
                      aria-label="Vault description"
                      placeholder="What's in this vault? Shown to AI tools"
                      maxLength={300}
                      disabled={saving}
                    />
                    <div className="vault-edit-actions">
                      <button type="submit" className="primary" disabled={saving || syncing || !draftName.trim()}>
                        {saving ? "Saving…" : "Save"}
                      </button>
                      <button type="button" onClick={cancelEdit} disabled={saving}>
                        Cancel
                      </button>
                    </div>
                    {editError && <ErrorNote message={editError} />}
                  </form>
                ) : (
                  <div className="vault-head">
                    <div>
                      <div className="vault-name">{v.name}</div>
                      {v.description && <div className="muted small vault-description">{v.description}</div>}
                      <div className="muted small path">{v.path}</div>
                      <div className="muted small">
                        {v.note_count} notes · {v.last_sync ? `synced ${new Date(v.last_sync).toLocaleString()}` : "never synced"}
                      </div>
                    </div>
                    <div className="vault-actions">
                      <button onClick={() => startEdit(v)} disabled={syncing}>
                        Edit
                      </button>
                      <button onClick={() => sync(v.id)} disabled={syncing}>
                        {syncing ? "Syncing…" : "Sync"}
                      </button>
                      <button className="danger" onClick={() => remove(v)} disabled={syncing}>
                        Remove
                      </button>
                    </div>
                  </div>
                )}
                {v.sync_progress && (
                  <div className="sync-progress">
                    <div className="muted small">{progressLabel(v.sync_progress)}</div>
                    <div
                      className="sync-progress-track"
                      role="progressbar"
                      aria-valuenow={v.sync_progress.done}
                      aria-valuemin={0}
                      aria-valuemax={v.sync_progress.total}
                    >
                      <div
                        className="sync-progress-fill"
                        style={{ width: `${progressPercent(v.sync_progress)}%` }}
                      />
                    </div>
                  </div>
                )}
                {errors[v.id] && <ErrorNote message={errors[v.id]} />}
                {reports[v.id] && <SyncReportCard report={reports[v.id]} />}
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}

function SyncReportCard({ report: r }: { report: SyncReport }) {
  const items: [string, string[]][] = [
    ["Added", r.added],
    ["Updated", r.updated],
    ["Removed", r.removed],
  ];
  return (
    <div className="report">
      <div className="report-counts">
        {items.map(([label, list]) => (
          <span key={label}>
            {label} <b>{list.length}</b>
          </span>
        ))}
        <span>
          Unchanged <b>{r.unchanged}</b>
        </span>
        <span className={r.errors.length ? "bad" : ""}>
          Errors <b>{r.errors.length}</b>
        </span>
        <span className="muted">{r.seconds.toFixed(1)} s</span>
      </div>
      {items.map(
        ([label, list]) =>
          list.length > 0 && (
            <details key={label}>
              <summary>{label} notes</summary>
              <ul>
                {list.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            </details>
          ),
      )}
      {r.errors.length > 0 && (
        <details open>
          <summary>Errors</summary>
          <ul>
            {r.errors.map(([note, msg]) => (
              <li key={note}>
                <b>{note}</b>: {msg}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
