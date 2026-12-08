import { useEffect, useState } from "react";

const PAGE_SIZE = 20;
const MESSAGE_PAGE_SIZE = 50;
const STATUSES = ["new", "open", "needs_human", "follow_up", "converted", "closed"];

function displayStatus(status) {
  return status.replace("_", " ");
}

function formatDate(value) {
  return value ? new Date(value).toLocaleString() : "No messages yet";
}

function defaultFollowupTime() {
  const date = new Date(Date.now() + 60 * 60 * 1000);
  date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
  return date.toISOString().slice(0, 16);
}

export default function EnquiryInbox({ api }) {
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [statusFilter, setStatusFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [selectedId, setSelectedId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [savedStatus, setSavedStatus] = useState(null);
  const [messageOffset, setMessageOffset] = useState(0);
  const [listLoading, setListLoading] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [sendingReply, setSendingReply] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [replyText, setReplyText] = useState("");
  const [followupKind, setFollowupKind] = useState("service");
  const [followupMessage, setFollowupMessage] = useState("");
  const [followupDueAt, setFollowupDueAt] = useState(defaultFollowupTime);
  const [schedulingFollowup, setSchedulingFollowup] = useState(false);

  useEffect(() => {
    let active = true;
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
    if (statusFilter) params.set("status", statusFilter);
    setListLoading(true);
    setError("");

    api(`/enquiries?${params}`)
      .then((data) => {
        if (!active) return;
        setItems(data.items);
        setTotal(data.total);
        setSelectedId((current) =>
          data.items.some((item) => item.id === current) ? current : data.items[0]?.id ?? null
        );
      })
      .catch((requestError) => {
        if (!active) return;
        setItems([]);
        setTotal(0);
        setSelectedId(null);
        setError(requestError.message);
      })
      .finally(() => {
        if (active) setListLoading(false);
      });

    return () => {
      active = false;
    };
  }, [api, offset, refresh, statusFilter]);

  useEffect(() => {
    if (selectedId === null) {
      setDetail(null);
      setSavedStatus(null);
      setDetailLoading(false);
      return undefined;
    }

    let active = true;
    setDetailLoading(true);
    setError("");
    api(`/enquiries/${selectedId}?limit=${MESSAGE_PAGE_SIZE}&offset=${messageOffset}`)
      .then((data) => {
        if (active) {
          setDetail(data);
          setSavedStatus(data.status);
        }
      })
      .catch((requestError) => {
        if (active) {
          setDetail(null);
          setSavedStatus(null);
          setError(requestError.message);
        }
      })
      .finally(() => {
        if (active) setDetailLoading(false);
      });

    return () => {
      active = false;
    };
  }, [api, messageOffset, refresh, selectedId]);

  const save = async () => {
    if (!detail) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const updated = await api(`/enquiries/${detail.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: detail.status, assigned_to: detail.assigned_to }),
      });
      setDetail((current) => ({ ...current, ...updated }));
      setSavedStatus(updated.status);
      setRefresh((value) => value + 1);
      setNotice("Enquiry updated.");
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSaving(false);
    }
  };

  const sendReply = async (event) => {
    event.preventDefault();
    const text = replyText.trim();
    if (!detail || savedStatus !== "needs_human" || !text) return;
    setSendingReply(true);
    setError("");
    setNotice("");
    try {
      const message = await api(`/enquiries/${detail.id}/reply`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      setReplyText("");
      setRefresh((value) => value + 1);
      setNotice("WhatsApp reply sent.");
      setDetail((current) => ({
        ...current,
        messages: [...current.messages, message],
        message_total: current.message_total + 1,
        last_message_at: message.at,
      }));
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSendingReply(false);
    }
  };

  const scheduleFollowup = async (event) => {
    event.preventDefault();
    if (!detail) return;
    setSchedulingFollowup(true);
    setError("");
    setNotice("");
    try {
      const scheduled = await api(`/enquiries/${detail.id}/followups`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          kind: followupKind,
          message: followupMessage.trim(),
          due_at: new Date(followupDueAt).toISOString(),
        }),
      });
      setFollowupMessage("");
      setFollowupDueAt(defaultFollowupTime());
      setDetail((current) => ({
        ...current,
        followups: [...current.followups, scheduled].sort(
          (left, right) => new Date(left.due_at) - new Date(right.due_at)
        ),
      }));
      setRefresh((value) => value + 1);
      setNotice("Follow-up scheduled.");
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSchedulingFollowup(false);
    }
  };

  const refreshInbox = () => setRefresh((value) => value + 1);
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const currentPage = Math.floor(offset / PAGE_SIZE) + 1;
  const hasOlderMessages = detail && detail.offset > 0;
  const hasNewerMessages = detail && detail.offset + detail.messages.length < detail.message_total;

  return (
    <section className="enquiries">
      {error && <p className="inbox-error" role="alert">{error}</p>}
      {notice && <p className="inbox-notice" role="status">{notice}</p>}
      <div className="inbox-layout">
        <aside className="inbox-list">
          <div className="inbox-list-header">
            <div className="inbox-heading">
              <h2>Enquiries <span>({total})</span></h2>
              <button type="button" className="off" disabled={listLoading || detailLoading}
                onClick={refreshInbox}>Refresh</button>
            </div>
            <label>
              <span className="sr-only">Filter enquiries by status</span>
              <select value={statusFilter} onChange={(event) => {
                setStatusFilter(event.target.value);
                setOffset(0);
              }}>
                <option value="">All statuses</option>
                {STATUSES.map((status) => (
                  <option value={status} key={status}>{displayStatus(status)}</option>
                ))}
              </select>
            </label>
          </div>
          {listLoading && <p className="inbox-empty">Loading enquiries…</p>}
          {!listLoading && items.length === 0 && (
            <p className="inbox-empty">No enquiries found for this filter.</p>
          )}
          <div className="inbox-items">
            {items.map((item) => (
              <button
                type="button"
                className={`inbox-item${item.id === selectedId ? " selected" : ""}`}
                key={item.id}
                aria-pressed={item.id === selectedId}
                onClick={() => {
                  setSelectedId(item.id);
                  setMessageOffset(0);
                  setSavedStatus(null);
                  setNotice("");
                }}
              >
                <span className="inbox-item-title">{item.name || item.phone}</span>
                <span className="inbox-item-subtitle">{item.name ? item.phone : "WhatsApp customer"}</span>
                <span className={`status-badge status-${item.status}`}>{displayStatus(item.status)}</span>
                <span className="inbox-item-time">{formatDate(item.last_message_at)}</span>
              </button>
            ))}
          </div>
          <div className="inbox-pagination">
            <button type="button" className="off" disabled={offset === 0 || listLoading}
              onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Previous</button>
            <span>{currentPage} / {pageCount}</span>
            <button type="button" className="off" disabled={offset + PAGE_SIZE >= total || listLoading}
              onClick={() => setOffset(offset + PAGE_SIZE)}>Next</button>
          </div>
        </aside>

        <div className="inbox-detail">
          {detailLoading && <p className="inbox-empty">Loading conversation…</p>}
          {!detailLoading && !detail && (
            <p className="inbox-empty">Select an enquiry to view its conversation.</p>
          )}
          {!detailLoading && detail && (
            <>
              <div className="conversation-header">
                <div>
                  <h2>{detail.name || detail.phone}</h2>
                  <p className="conversation-contact">
                    <strong>WhatsApp number:</strong>
                    <span className="conversation-phone">{detail.phone || "Unavailable"}</span>
                    <span>Last activity: {formatDate(detail.last_message_at)}</span>
                  </p>
                </div>
                <div className="conversation-controls">
                  <label>
                    Status
                    <select value={detail.status}
                      onChange={(event) => setDetail({ ...detail, status: event.target.value })}>
                      {STATUSES.map((status) => (
                        <option value={status} key={status}>{displayStatus(status)}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Assigned to
                    <input maxLength={120} value={detail.assigned_to}
                      onChange={(event) => setDetail({ ...detail, assigned_to: event.target.value })} />
                  </label>
                  <button type="button" disabled={saving} onClick={save}>
                    {saving ? "Saving…" : "Save changes"}
                  </button>
                </div>
              </div>

              <div className="conversation-messages" aria-live="polite">
                {detail.messages.length === 0 && <p className="inbox-empty">No messages in this enquiry yet.</p>}
                {detail.messages.map((message) => (
                  <article className={`message-bubble ${message.role}`} key={message.id}>
                    <strong>{message.role === "user" ? "Customer" : message.role === "agent" ? "Staff" : "psAIAssistant"}</strong>
                    <p>{message.text}</p>
                    <time>{formatDate(message.at)}</time>
                  </article>
                ))}
              </div>
              {savedStatus === "needs_human" && (
                <form className="reply-form" onSubmit={sendReply}>
                  <label htmlFor="staff-reply">Reply to customer on WhatsApp</label>
                  <textarea id="staff-reply" rows="3" maxLength="4096" value={replyText}
                    onChange={(event) => setReplyText(event.target.value)} />
                  <button type="submit" disabled={sendingReply || !replyText.trim()}>
                    {sendingReply ? "Sending…" : "Send WhatsApp reply"}
                  </button>
                </form>
              )}
              <section className="followup-panel">
                <h3>Follow-ups</h3>
                <form className="followup-form" onSubmit={scheduleFollowup}>
                  <label>
                    Type
                    <select value={followupKind} onChange={(event) => setFollowupKind(event.target.value)}>
                      <option value="service">Service</option>
                      <option value="appointment">Appointment</option>
                      <option value="payment">Payment</option>
                    </select>
                  </label>
                  <label>
                    Due at
                    <input type="datetime-local" required value={followupDueAt}
                      onChange={(event) => setFollowupDueAt(event.target.value)} />
                  </label>
                  <label className="followup-message">
                    WhatsApp message
                    <textarea rows="2" maxLength="4096" required value={followupMessage}
                      onChange={(event) => setFollowupMessage(event.target.value)} />
                  </label>
                  <button type="submit" disabled={schedulingFollowup || !followupMessage.trim()}>
                    {schedulingFollowup ? "Scheduling…" : "Schedule follow-up"}
                  </button>
                </form>
                {detail.followups.length === 0 ? (
                  <p className="inbox-empty">No follow-ups scheduled for this enquiry.</p>
                ) : (
                  <ul className="followup-list">
                    {detail.followups.map((followup) => (
                      <li key={followup.id}>
                        <div>
                          <strong>{followup.kind}</strong>
                          <span>{formatDate(followup.due_at)}</span>
                        </div>
                        <p>{followup.message}</p>
                        <span className={`followup-state${followup.sent ? " sent" : ""}`}>
                          {followup.sent ? "Sent" : new Date(followup.due_at) <= new Date() ? "Overdue" : "Scheduled"}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
              <div className="message-pagination">
                <button type="button" className="off" disabled={!hasOlderMessages || detailLoading}
                  onClick={() => setMessageOffset(Math.max(0, detail.offset - MESSAGE_PAGE_SIZE))}>
                  Previous messages
                </button>
                <span>{detail.message_total} messages</span>
                <button type="button" className="off" disabled={!hasNewerMessages || detailLoading}
                  onClick={() => setMessageOffset(detail.offset + MESSAGE_PAGE_SIZE)}>
                  Next messages
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </section>
  );
}
