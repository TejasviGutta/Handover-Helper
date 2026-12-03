import { useEffect, useState } from "react";
import { handoverApi } from "../lib/handoverApi.js";
import "../styles/contacts-map.css";

export default function ContactsMap({ handover }) {
  const [contacts, setContacts] = useState([]);
  const [editing, setEditing] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [version, setVersion] = useState(0);
  const base = `/handovers/${handover.id}/contacts`;

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      setLoading(true);
      try {
        const entries = [];
        let page;
        do {
          page = await handoverApi(`${base}?offset=${entries.length}&limit=100`, { signal: controller.signal });
          entries.push(...page);
        } while (page.length === 100);
        if (!controller.signal.aborted) setContacts(entries);
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure.message);
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }
    load();
    return () => controller.abort();
  }, [base, version]);

  async function save(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const body = Object.fromEntries(new FormData(form));
    if (editing) body.revision = editing.revision;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await handoverApi(base + (editing ? `/${editing.id}` : ""), {
        method: editing ? "PUT" : "POST", body,
      });
      setMessage(editing ? "Contact updated." : "Contact added.");
      setEditing(null);
      form.reset();
      setVersion((value) => value + 1);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(contact) {
    if (!window.confirm(`Remove ${contact.name} from this handover's contacts?`)) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await handoverApi(`${base}/${contact.id}?revision=${contact.revision}`, { method: "DELETE" });
      if (editing?.id === contact.id) setEditing(null);
      setContacts((current) => current.filter(({ id }) => id !== contact.id));
      setMessage("Contact removed.");
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="dash-card contacts-map" aria-labelledby="contacts-heading">
      <h2 id="contacts-heading">Contacts map</h2>
      <p>Contacts found in uploaded documents. Review their details and correct them as needed.</p>
      {error && <div role="alert">{error} <button type="button" disabled={busy} onClick={() => {
        setError(""); setVersion((value) => value + 1);
      }}>Reload contacts</button></div>}
      {message && <p role="status">{message}</p>}
      {loading ? <p role="status">Loading contacts…</p> : contacts.length ? (
        <ul className="contacts-list">
          {contacts.map((contact) => <li key={contact.id}>
            <h3>{contact.name}</h3>
            <p className="contact-role">{contact.role}</p>
            {contact.source_document_id && <p className="contact-source">From an uploaded document</p>}
            {contact.responsibility && <p className="contact-responsibility">{contact.responsibility}</p>}
            <a href={`mailto:${encodeURIComponent(contact.email)}`}>{contact.email}</a>
            {handover.can_write && <div className="workflow-actions">
              <button type="button" className="dash-btn" disabled={busy} onClick={() => setEditing(contact)}
                aria-label={`Edit ${contact.name}`}>Edit</button>
              <button type="button" className="dash-btn" disabled={busy} onClick={() => remove(contact)}
                aria-label={`Remove ${contact.name}`}>Remove</button>
            </div>}
          </li>)}
        </ul>
      ) : !error && <p>Upload a document containing contact emails to populate this map.</p>}
      {handover.can_write && <form key={editing?.id ?? "new"} className="workflow-form" onSubmit={save}>
        <h3>{editing ? "Edit contact" : "Add contact"}</h3>
        <fieldset disabled={busy}>
          <label>Name<input name="name" required maxLength={200} defaultValue={editing?.name ?? ""} /></label>
          <label>Email<input name="email" type="email" required maxLength={254} defaultValue={editing?.email ?? ""} /></label>
          <label>Role or team<input name="role" required maxLength={200} defaultValue={editing?.role ?? ""} /></label>
          <label>Contact them about<textarea name="responsibility" maxLength={2000} rows={3} defaultValue={editing?.responsibility ?? ""} /></label>
          <div className="workflow-actions">
            <button className="dash-btn">{editing ? "Save contact" : "Add contact"}</button>
            {editing && <button type="button" className="dash-btn" onClick={() => setEditing(null)}>Cancel</button>}
          </div>
        </fieldset>
      </form>}
    </section>
  );
}
