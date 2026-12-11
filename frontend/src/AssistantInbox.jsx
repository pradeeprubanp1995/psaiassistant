import { useCallback, useEffect, useState } from "react";

function formatDate(value) {
  return value ? new Date(value).toLocaleString() : "No messages";
}

export default function AssistantInbox({ api }) {
  const [conversations, setConversations] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [reply, setReply] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    api("/admin/assistant/conversations")
      .then((items) => {
        setConversations(items);
        setSelectedId((current) => items.some((item) => item.id === current) ? current : items[0]?.id ?? null);
      })
      .catch((requestError) => setError(requestError.message))
      .finally(() => setLoading(false));
  }, [api]);

  useEffect(load, [load]);

  useEffect(() => {
    if (selectedId === null) {
      setDetail(null);
      return;
    }
    api(`/admin/assistant/conversations/${selectedId}`)
      .then(setDetail)
      .catch((requestError) => setError(requestError.message));
  }, [api, selectedId]);

  const updateStatus = async (status) => {
    try {
      const updated = await api(`/admin/assistant/conversations/${selectedId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status }),
      });
      setDetail((current) => ({ ...current, conversation: updated }));
      setConversations((current) => current.map((item) => item.id === updated.id ? updated : item));
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  const sendReply = async (event) => {
    event.preventDefault();
    if (!detail || !reply.trim()) return;
    setSending(true);
    setError("");
    try {
      const message = await api(`/admin/assistant/conversations/${selectedId}/reply`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: reply }),
      });
      setReply("");
      setDetail((current) => ({
        ...current,
        conversation: { ...current.conversation, status: "open" },
        messages: [...current.messages, message],
      }));
      load();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSending(false);
    }
  };

  return (
    <section className="assistant-inbox">
      {error && <p className="catalog-error" role="alert">{error}</p>}
      <div className="assistant-layout">
        <aside>
          <div className="assistant-list-heading">
            <h2>Assistant enquiries</h2>
            <button type="button" className="off" onClick={load}>Refresh</button>
          </div>
          {loading && <p>Loading conversations…</p>}
          {!loading && conversations.length === 0 && <p>No assistant conversations yet.</p>}
          {conversations.map((conversation) => (
            <button type="button" key={conversation.id}
              className={`assistant-list-item${conversation.id === selectedId ? " selected" : ""}`}
              onClick={() => setSelectedId(conversation.id)}>
              <strong>{conversation.user.display_name || conversation.user.username}</strong>
              <span>{conversation.status.replace("_", " ")}</span>
              <small>{formatDate(conversation.last_message_at)}</small>
            </button>
          ))}
        </aside>
        <div className="assistant-detail">
          {!detail && <p>Select a conversation to view it.</p>}
          {detail && (
            <>
              <div className="assistant-detail-header">
                <div>
                  <h2>{detail.conversation.user.display_name || detail.conversation.user.username}</h2>
                  <p>Last activity: {formatDate(detail.conversation.last_message_at)}</p>
                </div>
                <label>
                  Status
                  <select value={detail.conversation.status}
                    onChange={(event) => updateStatus(event.target.value)}>
                    <option value="open">Open</option>
                    <option value="needs_human">Needs human</option>
                    <option value="closed">Closed</option>
                  </select>
                </label>
              </div>
              <div className="assistant-messages">
                {detail.messages.map((message) => (
                  <article className={`assistant-message ${message.role}`} key={message.id}>
                    <strong>{message.role === "user" ? "User" : message.role === "agent" ? "Staff" : "Assistant"}</strong>
                    <p>{message.text}</p>
                    <time>{formatDate(message.created_at)}</time>
                  </article>
                ))}
              </div>
              <form className="assistant-reply" onSubmit={sendReply}>
                <label htmlFor="assistant-reply">Reply to user</label>
                <textarea id="assistant-reply" rows="3" maxLength="2000" value={reply}
                  onChange={(event) => setReply(event.target.value)} />
                <button type="submit" disabled={sending || !reply.trim()}>
                  {sending ? "Sending…" : "Send reply"}
                </button>
              </form>
            </>
          )}
        </div>
      </div>
    </section>
  );
}
